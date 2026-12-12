"""离线冒烟测试：不依赖外网、密钥或 pytest 插件。"""
from __future__ import annotations

import json
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from app.adapters.base import ExecutionContext
from app.adapters.news import NewsAdapter
from app.db import get_db, new_id, set_db_path
from app.executor import Executor
from app.scheduler import SchedulerEngine
from app.service import create_task
from app.timeutil import TZ, compute_next_run, fmt, now


class SmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = set_db_path(Path(cls.tmp.name) / "test.db")
        cls.executor = Executor(cls.db)
        cls.scheduler = SchedulerEngine(cls.db, cls.executor)

    @classmethod
    def tearDownClass(cls):
        cls.executor.shutdown(wait=True)
        cls.db.close()
        cls.tmp.cleanup()

    def test_01_compute_next_run_daily(self):
        task = {
            "repeat_type": "daily", "time_of_day": "07:30",
            "start_date": "2026-12-01", "end_date": "2026-12-31",
        }
        nxt = compute_next_run(task, datetime(2026, 12, 2, 7, 29, tzinfo=TZ))
        self.assertEqual(nxt.isoformat(), "2026-12-02T07:30:00+08:00")
        self.assertIsNone(compute_next_run(task, datetime(2026, 12, 31, 23, 0, tzinfo=TZ)))

    def test_02_monthly_clamps_last_day(self):
        task = {
            "repeat_type": "monthly", "time_of_day": "09:00", "month_day": 31,
            "start_date": "2026-01-01", "end_date": "2026-12-31",
        }
        nxt = compute_next_run(task, datetime(2026, 2, 1, 0, 0, tzinfo=TZ))
        self.assertEqual(nxt.date().isoformat(), "2026-02-28")

    def test_03_news_dedupe_by_url(self):
        db = self.db
        task = create_task(db, {
            "name": "去重测试", "type": "news", "repeat_type": "once",
            "start_date": "2026-12-01", "end_date": "2026-12-01",
            "conversation_mode": "new",
        })
        at = datetime(2026, 12, 1, 7, 30, tzinfo=TZ)
        at2 = at + timedelta(minutes=1)
        ids = [new_id("exec"), new_id("exec")]
        for eid, stamp in zip(ids, (at, at2)):
            db.execute(
                """INSERT INTO executions(id,task_id,scheduled_at,status,attempt,created_at,updated_at,metadata_json)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (eid, task["id"], fmt(stamp), "dedupe_test", 1, fmt(now()), fmt(now()), "{}"),
            )
        row = db.one("SELECT * FROM tasks WHERE id=?", (task["id"],))
        r1 = NewsAdapter().fetch(row, ExecutionContext(ids[0], task["id"], at, db))
        for s in r1.sources:
            db.execute(
                "INSERT INTO sources(id,execution_id,kind,title,url,published_at,raw_json) VALUES(?,?,?,?,?,?,?)",
                (new_id("src"), ids[0], s.kind, s.title, s.url, s.published_at, json.dumps(s.raw)),
            )
        r2 = NewsAdapter().fetch(row, ExecutionContext(ids[1], task["id"], at2, db))
        self.assertGreater(len(r1.data["items"]), 0)
        self.assertEqual(len(r2.data["items"]), 0)

    def test_04_end_to_end_execution(self):
        db = self.db
        task = create_task(db, {
            "name": "天气冒烟", "type": "weather", "repeat_type": "once",
            "start_date": "2026-12-01", "end_date": "2026-12-01",
            "time_of_day": "08:00", "conversation_mode": "new",
            "source_config": {"source": "mock", "city": "合肥"},
        })
        at = now() - timedelta(seconds=30)
        db.execute("UPDATE tasks SET next_run_at=? WHERE id=?", (fmt(at), task["id"]))
        self.assertEqual(self.scheduler.scan_due(), 1)
        self.assertEqual(self.executor.process_queue(), 1)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            ex = db.one("SELECT status FROM executions WHERE task_id=?", (task["id"],))
            if ex and ex["status"] in {"success", "failed"}:
                break
            time.sleep(0.05)
        self.assertEqual(ex["status"], "success")
        self.assertEqual(db.one("SELECT COUNT(*) c FROM results WHERE task_id=?", (task["id"],))["c"], 1)
        self.assertEqual(db.one("SELECT COUNT(*) c FROM messages WHERE task_id=?", (task["id"],))["c"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
