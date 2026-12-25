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


@app.middleware("http")
async def refresh_ui_assets(request, call_next):
    """页面与脚本禁用缓存，避免后端改了归档视图、前端仍显示旧模板（如 null~null℃）。"""
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.endswith((".html", ".js", ".css")):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return response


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
