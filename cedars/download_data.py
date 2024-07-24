import os
from dotenv import load_dotenv
import argparse
import logging
from io import StringIO, BytesIO
import pandas as pd
from minio import Minio
from typing import List, Any
from multiprocessing import Pool, cpu_count, Manager
from pymongo import MongoClient
from contextlib import contextmanager
from tqdm import tqdm

load_dotenv()
# Set up logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# MinIO client
# Assuming you have a global minio client and bucket name
minio_client = Minio(f'localhost:{os.getenv("MINIO_PORT")}',
                     access_key=os.getenv("MINIO_ACCESS_KEY"),
                     secret_key=os.getenv("MINIO_SECRET_KEY"),
                     secure=False)
# BUCKET_NAME = "cedars-8b9491dc-c3db-42fe-8dcd-88bf13025560"
BUCKET_NAME = "cedars-7655ea35-9167-4544-8b5b-d1800b44ef3d"


# MongoDB connection context manager
@contextmanager
def get_db():
    client = MongoClient('mongodb://admin:password@localhost:27018/', maxPoolSize=None)
    try:
        db = client['cedars']
        yield db
    finally:
        client.close()


def get_all_patients():
    with get_db() as db:
        return list(db.PATIENTS.find())


def get_all_notes(patient_id):
    with get_db() as db:
        return list(db.NOTES.find({"patient_id": patient_id}))


def get_patient_notes(patient_id, reviewed=False):
    with get_db() as db:
        return list(db.NOTES.find({"patient_id": patient_id, "reviewed": reviewed}))


def get_note_prediction_from_db(note_id):
    with get_db() as db:
        pines_pred = db.PINES.find_one({"text_id": note_id})
        if pines_pred:
            return round(pines_pred.get("predicted_score"), 2)
    return None


def get_patient_annotation_ids(patient_id, reviewed=False, key="sentence"):
    with get_db() as db:
        query = {"patient_id": patient_id, "reviewed": reviewed}
        annotations = db.ANNOTATIONS.find(query).sort([("note_id", 1), ('text_date', 1), ("sentence_number", 1)])
        if key == "sentence":
            return [f'{a["note_id"]}:{str(a["text_date"])[:10]}:{" ".join(a[key].split())}' for a in annotations]
        return [str(ann[key]) for ann in annotations]


def get_event_date_sentences(patient_id):
    with get_db() as db:
        annotations = db.ANNOTATIONS.find({"patient_id": patient_id,
                                           "event_date": {"$ne": None}}).sort([("event_date", 1)])
        return [f'{annotation["note_id"]}: {annotation["sentence"]}' for annotation in annotations]


def get_event_date(patient_id):
    with get_db() as db:
        annotation = db.ANNOTATIONS.find_one({"patient_id": patient_id,
                                              "event_date": {"$ne": None}
                                              },
                                             sort=[("event_date", 1)])
        return annotation["event_date"] if annotation else None


def get_first_note_date_for_patient(patient_id):
    with get_db() as db:
        note = db.NOTES.find_one({"patient_id": patient_id}, sort=[("text_date", 1)])
        return note["text_date"] if note else None


def get_last_note_date_for_patient(patient_id):
    with get_db() as db:
        note = db.NOTES.find_one({"patient_id": patient_id}, sort=[("text_date", -1)])
        return note["text_date"] if note else None


def get_note_date(note_id):
    with get_db() as db:
        note = db.NOTES.find_one({"text_id": note_id})
        return note["text_date"] if note else None


def get_max_prediction_score(patient_id):
    with get_db() as db:
        return db.PINES.aggregate([
            {'$match': {'patient_id': patient_id}},
            {'$group': {'_id': '$patient_id', 'max_score': {'$max': '$predicted_score'}}},
            {'$lookup': {
                'from': 'PINES',
                'let': {'patient_id': '$_id', 'max_score': '$max_score'},
                'pipeline': [
                    {'$match': {
                        '$expr': {
                            '$and': [
                                {'$eq': ['$patient_id', '$$patient_id']},
                                {'$eq': ['$predicted_score', '$$max_score']}
                            ]
                        }
                    }},
                    {'$project': {'text_id': 1, '_id': 0}}
                ],
                'as': 'max_score_texts'
            }},
            {'$addFields': {'text_id': {'$arrayElemAt': ['$max_score_texts.text_id', 0]}}},
            {'$project': {'_id': 1, 'max_score': 1, 'text_id': 1}}
        ])


def process_patient(args: tuple) -> List[Any]:
    patient, get_sentences, progress_queue = args
    patient_id = patient["patient_id"]

    try:
        logger.debug(f"Processing patient {patient_id}")
        notes = get_all_notes(patient_id)
        reviewed_notes = get_patient_notes(patient_id, reviewed=True)
        note_details = []
        for note in notes:
            note_id = note["text_id"]
            note_date = str(note["text_date"])[:10]
            predicted_score = get_note_prediction_from_db(note_id)
            if predicted_score is not None:
                note_details.append(f"{note_id}:{note_date}:{predicted_score}")
        all_note_details = "\n".join(note_details)

        if get_sentences:
            reviewed_sentences = get_patient_annotation_ids(patient_id, reviewed=True, key="sentence")
            unreviewed_sentences = get_patient_annotation_ids(patient_id, reviewed=False, key="sentence")
            sentences_to_show = reviewed_sentences + unreviewed_sentences
        else:
            reviewed_sentences = get_patient_annotation_ids(patient_id, reviewed=True)
            unreviewed_sentences = get_patient_annotation_ids(patient_id, reviewed=False)
            sentences_to_show = get_event_date_sentences(patient_id)

        sentences = reviewed_sentences + unreviewed_sentences
        total_sentences = len(sentences)
        event_date = get_event_date(patient_id)
        first_note_date = get_first_note_date_for_patient(patient_id)
        last_note_date = get_last_note_date_for_patient(patient_id)

        max_score = None
        max_score_note_id = None
        max_score_note_date = None
        comments = "\n".join(patient.get("comments", []))

        try:
            res = list(get_max_prediction_score(patient_id))
            if len(res) > 0:
                res = res[0]
                max_score = res["max_score"]
                max_score_note_id = res["text_id"]
                max_score_note_date = get_note_date(max_score_note_id)
        except Exception:
            logger.info(f"PINES results not available for patient: {patient_id}")

        progress_queue.put(1)  # Increment progress
        return [patient_id, len(notes), len(reviewed_notes), total_sentences,
                len(reviewed_sentences), "\n".join(sentences_to_show), event_date,
                first_note_date, last_note_date, max_score_note_id, max_score_note_date,
                max_score, comments, all_note_details]
    except Exception as e:
        logger.error(f"Error processing patient {patient_id}: {str(e)}")
        progress_queue.put(1)  # Ensure progress is updated even if an error occurs
        return None


def data_generator(get_sentences: bool, num_processes: int) -> List[Any]:
    patients = get_all_patients()
    total_patients = len(patients)
    logger.info(f"Total patients to process: {total_patients}")

    manager = Manager()
    progress_queue = manager.Queue()

    with Pool(processes=num_processes) as pool:
        results = []
        with tqdm(total=total_patients, desc="Processing patients") as pbar:
            for result in pool.imap_unordered(process_patient, [(patient,
                                                                 get_sentences,
                                                                 progress_queue
                                                                 ) for patient in patients]):
                if result:
                    results.append(result)
                pbar.update(progress_queue.get())

    logger.info(f"Processed {len(results)} patients successfully")
    return results


def download_annotations(filename: str, get_sentences: bool, num_processes: int) -> bool:
    column_names = ["patient_id", "total_notes", "reviewed_notes", "total_sentences",
                    "reviewed_sentences", "sentences", "event_date", "first_note_date",
                    "last_note_date", "max_score_note_id", "max_score_note_date", "max_score",
                    "comments", "predicted_notes"]

    try:
        logger.info(f"Starting annotation download process for file: {filename}")
        csv_buffer = StringIO()
        writer = pd.DataFrame(columns=column_names)
        writer.to_csv(csv_buffer, index=False, header=True)

        data = data_generator(get_sentences, num_processes)
        total_rows = len(data)
        logger.info(f"Total rows to write: {total_rows}")

        for i, chunk in enumerate(pd.DataFrame(data, columns=column_names).to_csv(header=False,
                                                                                  index=False,
                                                                                  chunksize=1000)):
            csv_buffer.write(chunk)
            logger.debug(f"Wrote chunk {i+1}")

        csv_buffer.seek(0)
        data_bytes = csv_buffer.getvalue().encode('utf-8')
        data_stream = BytesIO(data_bytes)

        logger.info(f"Uploading file to MinIO: {filename}")
        minio_client.put_object(
            BUCKET_NAME,
            f"annotated_files/{filename}",
            data_stream,
            length=len(data_bytes),
            content_type="application/csv"
        )
        logger.info(f"Successfully uploaded annotations to MinIO: {filename}")
        return True
    except Exception as e:
        logger.error(f"Failed to upload annotations to MinIO: {filename}, error: {str(e)}")
        return False


def main():
    parser = argparse.ArgumentParser(description="Download annotations and upload to MinIO")
    parser.add_argument("--filename", type=str, default="annotations.csv", help="Name of the output file")
    parser.add_argument("--get-sentences", action="store_true", help="Include all sentences")
    parser.add_argument("--processes", type=int, default=cpu_count(), help="Number of processes to use")
    parser.add_argument("--log-level", type=str, default="INFO", choices=["DEBUG",
                                                                          "INFO",
                                                                          "WARNING",
                                                                          "ERROR",
                                                                          "CRITICAL"], help="Set the logging level")
    args = parser.parse_args()

    logging.getLogger().setLevel(args.log_level)

    logger.info(f"Starting script with arguments: {args}")
    success = download_annotations(args.filename, args.get_sentences, args.processes)
    if success:
        logger.info(f"Successfully uploaded annotations to {args.filename}")
    else:
        logger.error("Failed to upload annotations")


if __name__ == "__main__":
    main()
