import os
from dotenv import dotenv_values, load_dotenv
from . import create_app
from rq import Worker
import argparse

load_dotenv()

environment = os.getenv('ENV', 'local')
config = dotenv_values(".env")


def create_rq_app():
    flask_app = create_app(f"config.{environment.title()}")
    rq_app = flask_app.extensions['rq']
    return rq_app


def create_task_worker():
    rq_app = create_rq_app()
    with rq_app.app_context():
        worker = Worker(rq_app.task_queue,
                        connection=rq_app.redis
                        )
        worker.work()


def create_ops_worker():
    rq_app = create_rq_app()
    with rq_app.app_context():
        worker = Worker(rq_app.ops_queue,
                        connection=rq_app.redis
                        )
        worker.work()


def create_scheduler_worker():
    rq_app = create_rq_app()
    with rq_app.app_context():
        worker = Worker(rq_app.scheduler_queue,
                        connection=rq_app.redis
                        )
        worker.work(with_scheduler=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Create RQ worker")
    parser.add_argument("worker", choices=["task",
                                           "ops",
                                           "scheduler"], help="Worker type")
    args = parser.parse_args()
    if args.worker == "task":
        create_task_worker()
    elif args.worker == "scheduler":
        create_scheduler_worker()
    else:
        create_ops_worker()
