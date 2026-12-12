"""应用入口：FastAPI + APScheduler + SQLite。"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .api import router
from .config import BASE_DIR
from .db import get_db
from .executor import Executor
from .scheduler import SchedulerEngine

app = FastAPI(title="长周期定时任务 Agent 调度与结果归档系统", version="1.0.0")

db = get_db()
executor = Executor(db)
scheduler_engine = SchedulerEngine(db, executor)

app.include_router(router)


@app.on_event("startup")
def on_startup() -> None:
    scheduler_engine.start()


@app.on_event("shutdown")
def on_shutdown() -> None:
    scheduler_engine.shutdown(wait=False)
    executor.shutdown(wait=False)


static_dir = BASE_DIR / "app" / "static"
static_dir.mkdir(parents=True, exist_ok=True)
app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="static")
