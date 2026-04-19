"""
CodeHawk Worker — Celery Application 定義
"""
from __future__ import annotations

import os

from celery import Celery

REDIS_URL = os.getenv("REDIS_URL", "redis://mdl-redis:6379/0")

celery_app = Celery(
    "codehawk",
    broker=REDIS_URL,
    backend=REDIS_URL,
    include=["src.worker.tasks"],
)

celery_app.conf.update(
    # シリアライザ
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    # タイムゾーン
    timezone="Asia/Tokyo",
    enable_utc=True,
    # 信頼性設定
    task_acks_late=True,              # 処理完了後にACK（再送保証）
    task_reject_on_worker_lost=True,  # Workerがクラッシュした場合に再キュー
    task_track_started=True,
    # タイムアウト（静的解析も考慮した余裕のある値）
    task_soft_time_limit=300,         # 300秒でSoftTimeLimitExceeded
    task_time_limit=360,              # 360秒で強制終了
    # リトライ
    task_max_retries=3,
    task_default_retry_delay=60,      # 60秒のバックオフ
    # キュー
    task_routes={
        "src.worker.tasks.review_pull_request": {"queue": "review"},
    },
    task_default_queue="review",
    # 結果の有効期限
    result_expires=3600,               # 1時間
)
