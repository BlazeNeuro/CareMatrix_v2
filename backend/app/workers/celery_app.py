"""Celery application configured with Redis broker and Asia/Kolkata timezone."""

from celery import Celery

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "medilink",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=[
        "app.workers.broadcast_tasks",
        "app.workers.chain_tasks",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="Asia/Kolkata",
    enable_utc=True,
    task_track_started=True,
    task_always_eager=settings.CELERY_TASK_ALWAYS_EAGER,
    beat_schedule={
        "flush-pending-besu-audit-events": {
            "task": "app.workers.chain_tasks.flush_pending_chain_events_task",
            "schedule": 30.0,
        },
    },
)
