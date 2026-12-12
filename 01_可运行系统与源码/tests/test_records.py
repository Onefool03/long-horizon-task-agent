"""执行记录子系统单元测试：结构、采集、标注、检索与回填。"""
from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from app.db import set_db_path
from app.executor import Executor
from app.records import get_recorder
from app.service import create_task, manual_run, update_task


class ExecutionRecordTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = set_db_path(Path(cls.tmp.name) / "records.db")
        cls.executor = Executor(cls.db)
        cls.rec = get_recorder(cls.db)

    @classmethod
    def tearDownClass(cls):
        cls.executor.shutdown(wait=True)
        cls.db.close()
        cls.tmp.cleanup()

    def _task(self, name: str = "记录测试任务", **kwargs):
        payload = {
            "name": name, "type": "weather", "time_of_day": "07:30",
            "repeat_type": "daily", "start_date": "2026-12-01", "end_date": "2026-12-31",
            "conversation_mode": "new", "source_config": {"city": "北京"},
        }
        payload.update(kwargs)
        return create_task(self.db, payload)

    def _drain(self, timeout: float = 6.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.executor.process_queue(limit=20)
            pending = self.db.one(
                "SELECT COUNT(*) c FROM executions WHERE status IN ('queued','running')"
            )["c"]
            if pending == 0:
                return
            time.sleep(0.02)

    def test_01_schema_objects_exist(self):
        names = {r["name"] for r in self.db.query(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view')"
        )}
        for expected in {
            "execution_records", "record_tags", "execution_record_tags",
            "record_annotation_history", "v_execution_record_detail",
        }:
            self.assertIn(expected, names)
        self.assertEqual(self.db.one("SELECT COUNT(*) c FROM execution_records")["c"], 0)

    def test_02_input_snapshot_is_immutable(self):
        task = self._task("输入快照任务")
        ex = manual_run(self.db, task["id"])
        row = self.rec.get_record(ex["id"], by_execution=True)
        self.assertIsNotNone(row)
        self.assertEqual(row["status"], "queued")
        self.assertEqual(row["input"]["parameters"]["source_config"]["city"], "北京")
        self.assertIn("北京", row["input_text"])
        original_snapshot = row["input"]["task_snapshot"]["name"]

        update_task(self.db, task["id"], {"name": "任务已被改名"})
        self.rec.sync(ex["id"])
        again = self.rec.get_record(ex["id"], by_execution=True)
        self.assertEqual(again["input"]["task_snapshot"]["name"], original_snapshot)
        self.assertEqual(again["input"]["captured_at"], row["input"]["captured_at"])

    def test_03_success_captures_output(self):
        task = self._task("成功输出任务")
        ex = manual_run(self.db, task["id"])
        self._drain()
        row = self.rec.get_record(ex["id"], by_execution=True)
        self.assertEqual(row["status"], "success")
        self.assertEqual(row["output"]["counts"]["results"], 1)
        self.assertGreater(row["output"]["counts"]["sources"], 0)
        self.assertTrue(row["output"]["message"])
        self.assertTrue(row["auto_summary"])
        self.assertEqual(row["error_message"], "")
        self.assertEqual(row["summary_source"], "auto")

    def test_04_failure_captures_error(self):
        task = self._task("失败注入任务", source_config={"source": "unsupported_source"}, max_retries=0)
        ex = manual_run(self.db, task["id"])
        self._drain()
        row = self.rec.get_record(ex["id"], by_execution=True)
        self.assertEqual(row["status"], "failed")
        self.assertTrue(row["error_message"])
        self.assertTrue(row["error_type"])
        self.assertIn("执行失败", row["auto_summary"])

    def test_05_annotation_history_and_tags(self):
        task = self._task("标注任务")
        ex = manual_run(self.db, task["id"])
        row = self.rec.get_record(ex["id"], by_execution=True)
        rid = row["id"]
        updated = self.rec.set_annotation(
            rid, summary="人工总结-需复核", notes="备注-来源待核对",
            tags=["重要", "待复核"], operator="单元测试",
        )
        self.assertEqual(updated["summary"], "人工总结-需复核")
        self.assertEqual(updated["summary_source"], "manual")
        self.assertEqual(set(updated["tags"]), {"重要", "待复核"})
        self.assertGreaterEqual(len(updated["history"]), 3)
        self.assertEqual(updated["annotated_by"], "单元测试")

        # 再次 sync 不得覆盖人工标注
        self.rec.sync(ex["id"])
        again = self.rec.get_record(rid)
        self.assertEqual(again["summary"], "人工总结-需复核")
        self.assertEqual(again["notes"], "备注-来源待核对")
        self.assertEqual(set(again["tags"]), {"重要", "待复核"})

    def test_06_search_dimensions(self):
        # 独立造一条带标注的成功记录，保证本用例可单独运行
        task = self._task("检索维度任务")
        ex = manual_run(self.db, task["id"])
        self._drain()
        row = self.rec.get_record(ex["id"], by_execution=True)
        self.rec.set_annotation(row["id"], summary="检索用人工总结", notes="检索用备注", tags=["检索标签"])

        self.assertGreaterEqual(self.rec.list_records(q="北京")["total"], 1)
        self.assertGreaterEqual(self.rec.list_records(q="北京 天气")["total"], 1)
        self.assertGreaterEqual(self.rec.list_records(status="failed")["total"], 1)
        self.assertGreaterEqual(self.rec.list_records(status="success,failed")["total"], 2)
        self.assertGreaterEqual(self.rec.list_records(date_from="2026-12-01", date_to="2026-12-31")["total"], 1)
        self.assertGreaterEqual(self.rec.list_records(tags="检索标签")["total"], 1)
        self.assertEqual(self.rec.list_records(tags="检索标签,重要", tag_mode="all")["total"], 0)
        self.assertGreaterEqual(self.rec.list_records(summary_source="manual")["total"], 1)
        self.assertGreaterEqual(self.rec.list_records(has_notes=True)["total"], 1)
        self.assertGreaterEqual(self.rec.list_records(q="检索用人工总结")["total"], 1)

        detail = self.rec.get_record(row["id"])
        self.assertEqual(detail["summary"], "检索用人工总结")
        facets = self.rec.facets()
        self.assertGreaterEqual(facets["total"], 1)
        self.assertTrue(any(t["value"] == "检索标签" for t in facets["by_tag"]))

    def test_07_sync_all_keeps_annotations(self):
        task = self._task("回填保护任务")
        ex = manual_run(self.db, task["id"])
        row = self.rec.get_record(ex["id"], by_execution=True)
        self.rec.set_annotation(row["id"], summary="回填前的人工总结", tags=["回填保护"])
        before = self.db.one("SELECT COUNT(*) c FROM execution_records")["c"]
        synced = self.rec.sync_all()
        self.assertGreaterEqual(synced, before)
        after = self.rec.get_record(row["id"])
        self.assertEqual(after["summary"], "回填前的人工总结")
        self.assertEqual(after["tags"], ["回填保护"])
        stats = self.rec.stats()
        self.assertEqual(stats["coverage"], 1.0)
        self.assertEqual(stats["input_captured"], stats["total_records"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
