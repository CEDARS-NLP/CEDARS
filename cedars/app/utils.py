from flask import current_app as app
from rq.registry import StartedJobRegistry, FailedJobRegistry, FinishedJobRegistry


def get_job_registry(queue_name):
    """Get job registry for task queue"""
    if queue_name == "task":
        queue = app.task_queue
    else:
        queue = app.ops_queue
    started_job_registry = StartedJobRegistry(queue=queue)
    queue_length = len(started_job_registry)
    failed_job_registry = FailedJobRegistry(queue=queue)
    failed_jobs = len(failed_job_registry)
    finished_job_registry = FinishedJobRegistry(queue=queue)
    successful_jobs = len(finished_job_registry)
    return {
        "queue_length": queue_length,
        "failed_jobs": failed_jobs,
        "successful_jobs": successful_jobs
    }


def check_task_queue_status():
    """Check task queue status"""
    task_queue_status = get_job_registry("task")
    if task_queue_status["queue_length"] == 0:
        return True
    
    raise Exception("Task queue is not empty")
