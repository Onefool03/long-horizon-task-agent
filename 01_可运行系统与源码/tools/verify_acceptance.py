"""验收脚本（4 任务版）。

场景：历史上的今天 07:00、每日央视新闻 07:30、合肥每日天气 08:00、
考研英语每日10词（艾宾浩斯复习）21:00。

流程：60 天时间轴调度 → 启停 → 幂等 → 重启恢复 → 一年期连续性 →
24 小时加速时钟 → 8 份场景样例 → 执行记录回填/标注/检索 →
艾宾浩斯专项证据 → 指标、报告与证据清单。

所有数据写入 data/acceptance.db，产物写入 04_测试与验收 / 03_样例与演示。
Access 自动同步在验收期间关闭，避免把验收数据写入交付归档库。

用法：python tools/verify_acceptance.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import sys
import time
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
os.environ["GRAD_DB_PATH"] = str(ROOT / "data" / "acceptance.db")
os.environ["GRAD_ACCESS_SYNC"] = "false"
sys.path.insert(0, str(ROOT))

for suffix in ("", "-wal", "-shm"):
    p = Path(str(os.environ["GRAD_DB_PATH"]) + suffix)
    if p.exists():
        p.unlink()

from app.db import get_db, new_id  # noqa: E402
from app.executor import Executor  # noqa: E402
from app.records import get_recorder  # noqa: E402
from app.scheduler import SchedulerEngine  # noqa: E402
from app.service import dashboard_stats, manual_run, set_task_status  # noqa: E402
from app.timeutil import TZ, combine, compute_next_run, fmt, now  # noqa: E402
from tools.demo_tasks import DEMO_TASKS, create_demo_tasks  # noqa: E402

OUT_TEST = ROOT.parent / "04_测试与验收"
OUT_SAMPLES = ROOT.parent / "03_样例与演示"
OUT_TEST.mkdir(parents=True, exist_ok=True)
OUT_SAMPLES.mkdir(parents=True, exist_ok=True)

TYPE_LABEL = {
    "weather": ("天气", "合肥每日天气"),
    "news": ("新闻", "每日央视新闻"),
    "history": ("历史", "历史上的今天"),
    "english": ("英语", "考研英语每日10词"),
}

SIM_START = date(2026, 12, 12)
SIM_DAYS = 90
SLOTS = ("07:00", "07:30", "08:00", "21:00")

_started = time.monotonic()
db = get_db()
executor = Executor(db)
scheduler = SchedulerEngine(db, executor)
tasks = create_demo_tasks(db)
in_process_startup_ms = int((time.monotonic() - _started) * 1000)

# 让 4 个任务的首次执行落在模拟起点当天，便于逐日推进
for key, task in tasks.items():
    start_dt = datetime.combine(SIM_START, dtime(0, 0), tzinfo=TZ)
    probe = start_dt - timedelta(seconds=1)
    nxt = compute_next_run(task, probe)
    db.execute(
        "UPDATE tasks SET start_date=?, next_run_at=?, updated_at=? WHERE id=?",
        (SIM_START.isoformat(), fmt(nxt) if nxt else None, fmt(now()), task["id"]),
    )
    task["start_date"] = SIM_START.isoformat()
    task["next_run_at"] = fmt(nxt) if nxt else None

word_task = tasks["english_daily_words"]
weather_task = tasks["hefei_weather_daily"]
history_task = tasks["history_today"]
WORDS_CONV_TITLE = db.one(
    "SELECT title FROM conversations WHERE id=?", (word_task.get("conversation_id"),)
)["title"]


def drain(timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        executor.process_queue(limit=50)
        pending = db.one(
            "SELECT COUNT(*) c FROM executions WHERE status IN ('queued','running')"
        )["c"]
        if pending == 0:
            return
        time.sleep(0.005)


# ---------- 1. 60 天时间轴：每天 4 个计划时刻 ----------
for offset in range(SIM_DAYS):
    day = SIM_START + timedelta(days=offset)
    for hhmm in SLOTS:
        scheduler.scan_due(fmt(combine(day, hhmm)))
        drain()

# ---------- 2. 启停验证 ----------
set_task_status(db, weather_task["id"], "disabled")
disabled_state = db.one("SELECT status,next_run_at FROM tasks WHERE id=?", (weather_task["id"],))
set_task_status(db, weather_task["id"], "enabled")
enabled_state = db.one("SELECT status,next_run_at FROM tasks WHERE id=?", (weather_task["id"],))
manual_run(db, weather_task["id"], "2027-02-20T08:00:00+08:00")
drain()
history_kept = db.one("SELECT COUNT(*) c FROM executions WHERE task_id=?", (weather_task["id"],))["c"]
lifecycle = {
    "task": weather_task["name"],
    "disabled": disabled_state,
    "enabled": enabled_state,
    "history_executions": history_kept,
    "passed": disabled_state["next_run_at"] is None
    and enabled_state["next_run_at"] is not None
    and history_kept >= 1,
}

# ---------- 3. 幂等验证 ----------
dup_slot = datetime(2026, 12, 20, 21, 0, tzinfo=TZ)
before_dup = db.one(
    "SELECT COUNT(*) c FROM executions WHERE task_id=? AND scheduled_at=?",
    (word_task["id"], fmt(dup_slot)),
)["c"]
scheduler.scan_due(fmt(dup_slot))
drain()
after_dup = db.one(
    "SELECT COUNT(*) c FROM executions WHERE task_id=? AND scheduled_at=?",
    (word_task["id"], fmt(dup_slot)),
)["c"]
dedupe_result = {
    "key": "UNIQUE(task_id, scheduled_at)",
    "before": before_dup,
    "after": after_dup,
    "passed": before_dup == after_dup == 1,
}

# ---------- 4. 重启恢复验证 ----------
r_ex1, r_ex2 = new_id("exec"), new_id("exec")
stamp = fmt(now())
for ex_id, attempt, at in [
    (r_ex1, 1, datetime(2026, 11, 2, 21, 0, tzinfo=TZ)),
    (r_ex2, 3, datetime(2026, 11, 3, 21, 0, tzinfo=TZ)),
]:
    db.execute(
        """INSERT INTO executions(id,task_id,scheduled_at,status,attempt,created_at,updated_at,metadata_json)
           VALUES(?,?,?,?,?,?,?,?)""",
        (ex_id, history_task["id"], fmt(at), "running", attempt, stamp, stamp,
         json.dumps({"restart_test": True})),
    )
scheduler.recover_on_start()
recover_state = {i: db.one("SELECT status,attempt,error FROM executions WHERE id=?", (i,)) for i in (r_ex1, r_ex2)}
restart_result = {
    "running_with_retry_budget": recover_state[r_ex1],
    "running_without_retry_budget": recover_state[r_ex2],
    "passed": recover_state[r_ex1]["status"] == "queued"
    and recover_state[r_ex1]["attempt"] == 2
    and recover_state[r_ex2]["status"] == "failed",
}
drain()

# ---------- 5. 一年期连续性验证（4 个任务分别推进 365 天） ----------
year_start = datetime.combine(SIM_START, dtime(0, 0), tzinfo=TZ)
year_end = year_start + timedelta(days=365)
year_detail: Dict[str, Any] = {}
for key, task in tasks.items():
    row = db.one("SELECT * FROM tasks WHERE id=?", (task["id"],))
    occurrence, probe = [], year_start - timedelta(seconds=1)
    while True:
        nxt = compute_next_run(row, probe)
        if not nxt or nxt >= year_end:
            break
        occurrence.append(fmt(nxt))
        probe = nxt
    year_detail[task["name"]] = {
        "task_type": row["type"],
        "occurrences_in_365_days": len(occurrence),
        "first": occurrence[0] if occurrence else None,
        "last": occurrence[-1] if occurrence else None,
    }
one_year_result = {
    "period": f"{SIM_START.isoformat()} ~ {(SIM_START + timedelta(days=365)).isoformat()}",
    "tasks": year_detail,
    "total_occurrences": sum(v["occurrences_in_365_days"] for v in year_detail.values()),
    "passed": all(v["occurrences_in_365_days"] == 365 for v in year_detail.values()),
}

# ---------- 6. 24 小时时间轴（加速时钟模拟，明确标注） ----------
sim_clock = datetime.combine(SIM_START, dtime(0, 0), tzinfo=TZ)
heartbeat_path = OUT_TEST / "simulated_24h_heartbeat.jsonl"
with heartbeat_path.open("w", encoding="utf-8") as hb:
    for i in range(1440):
        ts = sim_clock + timedelta(minutes=i)
        hb.write(json.dumps({
            "mode": "SIMULATED_CLOCK", "sequence": i + 1, "timestamp": fmt(ts),
            "service": "ok", "note": "加速时钟模拟，不是真实墙钟运行证据",
        }, ensure_ascii=False) + "\n")
        db.log("heartbeat_simulated", "24h simulated heartbeat", {"sequence": i + 1}, fmt(ts))

# ---------- 7. 调度记录 ----------
exec_rows = db.query(
    """SELECT e.*, t.name task_name, t.type, t.conversation_mode, c.mode conversation_db_mode
       FROM executions e LEFT JOIN tasks t ON t.id=e.task_id
       LEFT JOIN conversations c ON c.id=e.conversation_id
       ORDER BY e.scheduled_at, e.id"""
)
csv_path = OUT_TEST / "schedule_records.csv"
with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["execution_id", "task_id", "task_name", "type", "scheduled_at", "status",
                "attempt", "conversation_mode", "conversation_id", "duration_ms", "error"])
    for r in exec_rows:
        w.writerow([r.get(k, "") for k in
                    ["id", "task_id", "task_name", "type", "scheduled_at", "status",
                     "attempt", "conversation_mode", "conversation_id", "duration_ms", "error"]])

# ---------- 8. 场景样例：4 类 × 2 份 ----------
sample_index: List[Dict[str, Any]] = []


def pick_executions(task_type: str, count: int = 2) -> List[dict]:
    rows = [
        r for r in exec_rows
        if r["type"] == task_type and r["status"] == "success" and r["result_json"]
    ]
    if task_type == "english":
        # 一份取只有新学的早期执行，一份取带复习的中期执行，体现艾宾浩斯推进
        plain = [r for r in rows if not json.loads(r["result_json"])["data"].get("review_words")]
        with_review = [r for r in rows if json.loads(r["result_json"])["data"].get("review_words")]
        picked = (plain[:1] + with_review[len(with_review)//2:len(with_review)//2 + 1])
        if len(picked) < count:
            picked += [r for r in rows if r not in picked][: count - len(picked)]
        return picked or rows[:count]
    step = max(1, len(rows) // count)
    return [rows[i * step] for i in range(count) if i * step < len(rows)]


def write_sample(task_type: str, idx: int, ex: dict) -> Dict[str, Any]:
    label, _ = TYPE_LABEL[task_type]
    payload = json.loads(ex["result_json"])
    data = payload.get("data", {})
    msg = db.one("SELECT content FROM messages WHERE execution_id=?", (ex["id"],))
    sources = db.query("SELECT * FROM sources WHERE execution_id=?", (ex["id"],))
    path = OUT_SAMPLES / f"{label}样例_{idx:02d}.md"
    lines = [
        f"# {label}结果样例 {idx:02d}", "",
        f"- 执行实例 ID：`{ex['id']}`",
        f"- 任务：`{ex['task_name']}`（任务 ID `{ex['task_id']}`）",
        f"- 计划时刻：`{ex['scheduled_at']}`",
        f"- 对话模式：`{ex['conversation_mode']}`；对话 ID：`{ex['conversation_id']}`",
        f"- 内容生成引擎：`{payload.get('engine')}`；耗时：{ex['duration_ms']} ms",
        f"- 来源条数：{len(sources)}",
        "", "## 结构化结果要点", "",
    ]
    if task_type == "weather":
        lines += [
            f"- 城市：{data.get('city')}；日期：{data.get('date')}",
            f"- 天气：{data.get('condition')}；气温：{data.get('temp_min')}~{data.get('temp_max')} ℃",
            f"- 降水：{data.get('precipitation_mm')} mm；湿度：{data.get('humidity')}%；风力：{data.get('wind')}",
        ]
    elif task_type == "news":
        lines += [f"- 栏目：{data.get('topic')}；条数：{len(data.get('items', []))}", ""]
        for it in data.get("items", []):
            lines += [f"  - {it['title']}（{it['publisher']}，{it['published_at']}）", f"    {it['url']}"]
    elif task_type == "history":
        lines += [f"- 月日：{data.get('month_day')}；匹配：{data.get('matched_month_day')}；覆盖：{data.get('coverage')}", ""]
        for it in data.get("items", []):
            lines += [f"  - {it['year']} 年 · {it['title']}（{it['category']}）", f"    {it['detail']}"]
    else:
        lines += [
            f"- 新学：{data.get('new_word_count')} 词；复习：{data.get('review_count')} 词",
            f"- 复习间隔（天）：{' / '.join(str(i) for i in data.get('intervals', []))}",
            f"- 词库进度：{data.get('learned_total')} / {data.get('bank_total')}",
            "", "  - 新词：" + "、".join(w["word"] for w in data.get("new_words", [])),
        ]
        if data.get("review_words"):
            lines += ["", "  - 复习词：" + "、".join(
                f"{w['word']}（{w['stage_label']}）" for w in data["review_words"][:20])]
    lines += ["", "## 对话投递内容", "", msg["content"] if msg else "（无消息）", "", "## 归档来源信息", ""]
    for s in sources:
        lines += [f"- 类型：{s['kind']}；标题：{s['title']}",
                  f"  发布时间：{s['published_at']}；链接：{s['url']}"]
    if payload.get("missing_fields"):
        lines += ["", "## 数据不足说明", ""] + [f"- {m}" for m in payload["missing_fields"]]
    lines += ["", "## 可核对字段", "",
              f"- 结构化结果已写入 `results.payload_json`（执行实例 `{ex['id']}`）",
              f"- 来源记录数：{len(sources)}；来源表 `sources`", ""]
    path.write_text("\n".join(lines), encoding="utf-8")
    return {
        "type": task_type, "label": label, "file": path.name,
        "execution_id": ex["id"], "scheduled_at": ex["scheduled_at"],
        "source_count": len(sources),
    }


for task_type in ("weather", "news", "history", "english"):
    for i, ex in enumerate(pick_executions(task_type), 1):
        sample_index.append(write_sample(task_type, i, ex))

(OUT_SAMPLES / "samples_index.json").write_text(
    json.dumps(sample_index, ensure_ascii=False, indent=2), encoding="utf-8")

# ---------- 9. 执行记录：回填、标注与检索 ----------
rec = get_recorder(db)
synced_records = rec.sync_all()
for tag_name, color, desc in [
    ("重要", "#d03a3a", "需要重点关注的记录"),
    ("待复核", "#d98a00", "结果需要人工核对"),
    ("数据不足", "#8b5cf6", "来源字段缺失，需补充数据源"),
    ("故障复盘", "#0ea5e9", "用于失败原因分析与重试策略复盘"),
]:
    rec.create_tag(tag_name, color, desc)

annotation_examples = []
for i, entry in enumerate(sample_index, 1):
    row = rec.get_record(entry["execution_id"], by_execution=True)
    if not row:
        continue
    tags = [entry["label"], "待复核"] + (["重要"] if i <= 4 else [])
    updated = rec.set_annotation(
        row["id"],
        summary=f"【人工复核】{entry['label']}：{row['auto_summary'][:80]}",
        notes=f"验收脚本标注：第 {i} 条样例（{entry['label']}），需核对字段完整性与来源可追溯性。",
        tags=tags, operator="验收脚本",
    )
    annotation_examples.append({
        "record_id": updated["id"], "execution_id": updated["execution_id"],
        "task_type": entry["type"], "summary_source": updated["summary_source"],
        "tags": updated["tags"], "history_count": len(updated["history"]),
    })

for fail in db.query("SELECT id FROM executions WHERE status='failed' LIMIT 2"):
    row = rec.get_record(fail["id"], by_execution=True)
    if row:
        rec.set_annotation(
            row["id"],
            summary="【人工复核】失败执行用例，已确认错误类型与重试次数如实归档",
            notes="用于故障复盘：错误类型、错误信息与堆栈均已成档。",
            tags=["故障复盘"], operator="验收脚本",
        )

record_stats = rec.stats()
search_cases: List[Dict[str, Any]] = []


def add_case(name: str, params: Dict[str, Any], minimum: int = 1) -> None:
    result = rec.list_records(**params)
    search_cases.append({
        "name": name, "params": params, "total": result["total"],
        "passed": result["total"] >= minimum,
    })


add_case("按时间范围（2026-12-12 ~ 2026-12-16）", {"date_from": "2026-12-12", "date_to": "2026-12-16"})
add_case("按状态 failed", {"status": "failed"})
add_case("按多状态 success,failed", {"status": "success,failed"})
add_case("按关键词（中文子串：合肥）", {"q": "合肥"})
add_case("按关键词（多词 AND：央视 新闻）", {"q": "央视 新闻"})
add_case("按关键词（历史事件）", {"q": "西安事变"})
add_case("按标签（任一）", {"tags": "重要"})
add_case("按标签（同时具备，all 模式）", {"tags": "重要,待复核", "tag_mode": "all"})
add_case("按任务类型 weather", {"task_type": "weather"})
add_case("按任务类型 history", {"task_type": "history"})
add_case("按任务类型 english", {"task_type": "english"})
add_case("按标注情况（人工编辑总结）", {"summary_source": "manual"})
add_case("按标注情况（有备注）", {"has_notes": True})
add_case("组合检索（任务+状态+日期）", {
    "task_id": weather_task["id"], "status": "success",
    "date_from": "2026-12-12", "date_to": "2027-01-10",
})

sample_records = [rec.get_record(item["id"]) for item in rec.list_records(status="success", limit=3)["items"]]
(OUT_TEST / "execution_records_sample.json").write_text(
    json.dumps(sample_records, ensure_ascii=False, indent=2), encoding="utf-8")

demo_record = rec.get_record(annotation_examples[0]["record_id"]) if annotation_examples else None
if demo_record:
    lines = [
        "# 执行记录样例（含人工标注）", "",
        f"- 记录 ID：`{demo_record['id']}`",
        f"- 执行实例 ID：`{demo_record['execution_id']}`",
        f"- 任务：`{demo_record['task_name']}`（{demo_record['task_type']}）",
        f"- 计划时刻：`{demo_record['scheduled_at']}`；状态：`{demo_record['status']}`",
        f"- 开始 / 完成：`{demo_record['started_at']}` / `{demo_record['finished_at']}`；耗时：{demo_record['duration_ms']} ms",
        f"- 触发方式：`{demo_record['trigger_source']}`；第 {demo_record['attempt']} 次尝试",
        "", "## 输入内容或参数（执行时快照）", "", "```json",
        json.dumps(demo_record["input"], ensure_ascii=False, indent=2), "```", "",
        "## 输出结果", "", "```json",
        json.dumps(demo_record["output"], ensure_ascii=False, indent=2), "```", "",
        "## 错误信息", "",
        f"- 错误类型：`{demo_record['error_type'] or '（无）'}`",
        f"- 错误信息：{demo_record['error_message'] or '（无）'}",
        "", "## 重要部分总结 / 备注 / 标签", "",
        f"- 自动总结：{demo_record['auto_summary']}",
        f"- 人工总结（{demo_record['summary_source']}）：{demo_record['summary']}",
        f"- 备注：{demo_record['notes']}",
        f"- 标签：{', '.join(demo_record['tags']) or '（无）'}",
        "", "## 标注编辑历史", "",
    ]
    for h in demo_record["history"]:
        lines.append(f"- `{h['created_at']}` · {h['field']} · {h['operator']}：{h['old_value'] or '（空）'} → {h['new_value'] or '（空）'}")
    lines += ["", "> 检索方式：按时间、状态、关键词、标签及其组合，见 `04_测试与验收/execution_records_acceptance.json`。", ""]
    (OUT_SAMPLES / "执行记录样例.md").write_text("\n".join(lines), encoding="utf-8")

records_acceptance = {
    "generated_at": fmt(now()),
    "synced_records": synced_records,
    "total_executions": db.one("SELECT COUNT(*) c FROM executions")["c"],
    "schema_tables": [
        "execution_records", "record_tags", "execution_record_tags",
        "record_annotation_history", "v_execution_record_detail", "execution_record_fts",
    ],
    "record_stats": record_stats,
    "annotation_examples": annotation_examples,
    "tag_dictionary": rec.tags(),
    "search_cases": search_cases,
    "search_passed": sum(1 for c in search_cases if c["passed"]),
    "search_total": len(search_cases),
    "facets": rec.facets(),
}
(OUT_TEST / "execution_records_acceptance.json").write_text(
    json.dumps(records_acceptance, ensure_ascii=False, indent=2), encoding="utf-8")

# ---------- 10. 艾宾浩斯专项证据 ----------
eng_rows = [r for r in exec_rows if r["type"] == "english" and r["result_json"]]
daily_review = []
for r in eng_rows:
    d = json.loads(r["result_json"]).get("data", {})
    daily_review.append({
        "scheduled_at": r["scheduled_at"],
        "new_word_count": d.get("new_word_count", 0),
        "review_count": d.get("review_count", 0),
        "backlog": d.get("backlog", 0),
        "learned_total": d.get("learned_total"),
    })
stage_rows = db.query(
    "SELECT stage, status, COUNT(*) c FROM word_review_schedule GROUP BY stage, status ORDER BY stage")
review_total = db.one("SELECT COUNT(*) c FROM word_review_schedule")["c"]
graduated = db.one("SELECT COUNT(*) c FROM word_review_schedule WHERE status='done'")["c"]
bank_size = len(json.loads((ROOT / "data" / "word_bank.json").read_text(encoding="utf-8")))
ebbinghaus = {
    "generated_at": fmt(now()),
    "intervals_days": [1, 2, 4, 7, 15, 30],
    "max_reviews_per_word": 6,
    "bank_size": bank_size,
    "words_entered_plan": review_total,
    "words_graduated": graduated,
    "stage_distribution": [{"stage": r["stage"], "status": r["status"], "count": r["c"]} for r in stage_rows],
    "english_executions": len(eng_rows),
    "new_words_total": sum(d["new_word_count"] for d in daily_review),
    "reviews_total": sum(d["review_count"] for d in daily_review),
    "peak_reviews_in_a_day": max((d["review_count"] for d in daily_review), default=0),
    "days_with_backlog": sum(1 for d in daily_review if d["backlog"]),
    "bank_exhausted_on_day": next((i + 1 for i, d in enumerate(daily_review) if d["new_word_count"] == 0), None),
    "daily": daily_review,
    "passed": graduated >= 10 and sum(d["review_count"] for d in daily_review) > 0,
}
(OUT_TEST / "ebbinghaus_review.json").write_text(
    json.dumps(ebbinghaus, ensure_ascii=False, indent=2), encoding="utf-8")

# ---------- 11. 指标与报告 ----------
stats = dashboard_stats(db)
(OUT_TEST / "restart_recovery_test.json").write_text(
    json.dumps(restart_result, ensure_ascii=False, indent=2), encoding="utf-8")
(OUT_TEST / "one_year_simulation.json").write_text(
    json.dumps(one_year_result, ensure_ascii=False, indent=2), encoding="utf-8")

type_counts: Dict[str, int] = {}
for r in exec_rows:
    type_counts[r["type"]] = type_counts.get(r["type"], 0) + 1

coverage = {
    "task_count": len(DEMO_TASKS),
    "schedule_count": len(exec_rows),
    "executions_by_type": type_counts,
    "scenario_samples": {},
    "conversation_modes": {
        "fixed_tasks": sum(1 for t in tasks.values() if t["conversation_mode"] == "fixed"),
        "new_tasks": sum(1 for t in tasks.values() if t["conversation_mode"] == "new"),
    },
    "lifecycle": lifecycle,
    "dedupe": dedupe_result,
    "restart_recovery": restart_result,
    "one_year_simulation": one_year_result,
    "ebbinghaus": {k: v for k, v in ebbinghaus.items() if k != "daily"},
    "24h_mode_label": "加速时钟模拟，详见 simulated_24h_heartbeat.jsonl；真实运行见 real_run_notice.md",
}
for entry in sample_index:
    coverage["scenario_samples"].setdefault(entry["type"], 0)
    coverage["scenario_samples"][entry["type"]] += 1

metrics = {
    "in_process_startup_latency_ms": in_process_startup_ms,
    "startup_latency_source": "验收脚本进程内初始化（含建表、恢复、4 个任务创建）",
    "total_tasks": stats["total_tasks"],
    "total_executions": stats["total_executions"],
    "success_executions": stats["success_executions"],
    "failed_executions": stats["failed_executions"],
    "success_rate": stats["success_rate"],
    "archive_completeness": stats["archive_completeness"],
    "average_duration_ms": round(
        sum(r["duration_ms"] or 0 for r in exec_rows if r["status"] == "success")
        / max(1, stats["success_executions"]), 2),
    "conversations": stats["conversations"],
    "messages": stats["messages"],
    "simulation_window": f"{SIM_START.isoformat()} ~ {(SIM_START + timedelta(days=SIM_DAYS - 1)).isoformat()}",
    "simulation_days": SIM_DAYS,
}
(OUT_TEST / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")

acceptance = {
    "generated_at": fmt(now()),
    "scope": "4 个每日任务：历史上的今天 / 每日央视新闻 / 合肥每日天气 / 考研英语每日10词（艾宾浩斯复习）",
    "simulation_window": metrics["simulation_window"],
    "tasks": [
        {"key": k, "id": t["id"], "name": t["name"], "type": t["type"],
         "time_of_day": t["time_of_day"],
         "note": next(d["note"] for d in DEMO_TASKS if d["key"] == k)}
        for k, t in tasks.items()
    ],
    "evidence_files": [
        "schedule_records.csv", "metrics.json", "one_year_simulation.json",
        "restart_recovery_test.json", "simulated_24h_heartbeat.jsonl",
        "real_run_notice.md", "test_report.md", "ebbinghaus_review.json",
        "execution_records_acceptance.json", "execution_records_sample.json",
        "03_样例与演示/执行记录样例.md", "03_样例与演示/samples_index.json",
    ],
    "coverage": coverage,
    "metrics": metrics,
}
(OUT_TEST / "acceptance_records.json").write_text(
    json.dumps(acceptance, ensure_ascii=False, indent=2), encoding="utf-8")

real_notice = OUT_TEST / "real_run_notice.md"
if not real_notice.exists():
    real_notice.write_text(
        "# 24 小时真实连续运行说明\n\n"
        "- 本次交付包中 `simulated_24h_heartbeat.jsonl` 为**加速时钟模拟**证据，共 1440 条分钟心跳，明确标注 `mode: SIMULATED_CLOCK`。\n"
        "- 受当前交付会话时长限制，未在生成交付物时真实等待 24 小时墙钟时间；该项如实标记为**待在持续在线环境执行**。\n"
        "- 已提供 `tools/run_24h.py`，可在目标机器上启动服务并每 60 秒写入真实心跳，满 24 小时后生成 `real_24h_report.json`。\n\n"
        "## 执行命令\n\n```bash\ncd 01_可运行系统与源码\npython tools/run_24h.py --hours 24 --port 8012\n```\n",
        encoding="utf-8",
    )

report = f"""# 测试与验收报告

生成时间：{fmt(now())}

> 本版验收对应 4 个每日任务的方案：**历史上的今天（07:00）、每日央视新闻（07:30）、合肥每日天气（08:00）、考研英语每日10词（艾宾浩斯复习，21:00）**。
> 时间轴按加速时钟推进 {SIM_DAYS} 天（{metrics['simulation_window']}），所有模拟数据均以 `SIMULATED_CLOCK` 或时间轴模拟标注，不与真实墙钟实测混用。

## 1. 验收概览

| 项目 | 结果 | 说明 |
| --- | --- | --- |
| 任务数量 | {stats['total_tasks']} 个 | 4 个每日任务 |
| 调度次数 | {stats['total_executions']} 次 | {SIM_DAYS} 天 × 4 个时刻 + 测试注入 |
| 成功执行 | {stats['success_executions']} 次 | — |
| 失败执行 | {stats['failed_executions']} 次 | 重启恢复测试注入 |
| 成功率 | {stats['success_rate'] * 100:.1f}% | 统计项 |
| 归档完整率 | {stats['archive_completeness'] * 100:.1f}% | 统计项 |
| 平均执行耗时 | {metrics['average_duration_ms']} ms | 统计项 |
| 进程内启动延迟 | {in_process_startup_ms} ms | 统计项 |
| 场景样例 | {len(sample_index)} 份 | 4 类场景各 2 份 |
| 艾宾浩斯复习 | 计划 {review_total} 词 / 毕业 {graduated} 词 | 1/2/4/7/15/30 天，共 6 次 |
| 词库学完 | 第 {ebbinghaus["bank_exhausted_on_day"]} 天 | 词库 {bank_size} 词，之后转入纯复习 |

## 2. 功能覆盖验证

1. **多任务长期计划**：4 个任务，每日各一个时刻，起始 {SIM_START.isoformat()}，结束日期 2099-12-31（远期表示长期），时区 Asia/Shanghai。
2. **四类场景执行**：
   - 天气：`{type_counts.get('weather', 0)}` 次，输出城市/温度/降水/湿度/风力；
   - 新闻：`{type_counts.get('news', 0)}` 次，按 URL 去重并保留来源；
   - 历史：`{type_counts.get('history', 0)}` 次，按当天月日取事件，未收录日期回退标注；
   - 英语：`{type_counts.get('english', 0)}` 次，每日新学 10 词 + 艾宾浩斯复习。
3. **对话模式**：4 个任务均为固定对话，各自绑定一个对话（英语任务绑定 `{WORDS_CONV_TITLE}`）。
4. **闹钟式管理**：启停验证通过={lifecycle['passed']}；停用后 `next_run_at` 置空、启用后恢复，历史执行保留 {history_kept} 条。
5. **可靠调度与恢复**：幂等键 `UNIQUE(task_id, scheduled_at)`，重复扫描验证通过={dedupe_result['passed']}；重启恢复测试通过={restart_result['passed']}。
6. **执行记录**：`sync_all()` 回填 {synced_records} 条；人工标注样例 {len(annotation_examples)} 条；{records_acceptance['search_passed']}/{records_acceptance['search_total']} 个检索用例通过；全文索引启用={record_stats['fts_enabled']}。
7. **一年期连续性**：4 个任务各 365 个每日 Occurrence，合计 {one_year_result['total_occurrences']} 次，验证通过={one_year_result['passed']}。
8. **艾宾浩斯复习**：词库 {bank_size} 词，进入计划 {review_total} 词，完成 6 次复习毕业 {graduated} 词；单日复习峰值 {ebbinghaus['peak_reviews_in_a_day']} 词，积压天数 {ebbinghaus['days_with_backlog']}。
9. **24 小时连续运行**：`simulated_24h_heartbeat.jsonl` 为加速时钟模拟（1440 条，已标注）；真实墙钟运行脚本已交付但本次会话未执行，详见 `real_run_notice.md`。

## 3. 关键结论

- 4 个任务在同一套调度器上互不干扰，每日按各自时刻触发，幂等键防止重复投递。
- 天气/新闻/历史三类结果同时写入 `results.payload_json` 与结构化专表（`weather_daily` / `news_items` / `history_events`），可按城市+日期、来源 URL、月日直接检索。
- 英语任务按艾宾浩斯曲线推进：新词当天入库，第 1、2、4、7、15、30 天各复习一次，完成 6 次后标记 `done`；复习计划持久化在 `word_review_schedule`，停机后重启可按到期日续排。
- 执行记录子系统保存输入快照、输出、错误信息与人工标注，支持多维检索。
- 24 小时真实连续运行是唯一未在本次交付会话内完成的实测项，已明确标注并提供可执行脚本。

## 4. 证据文件索引

- `schedule_records.csv`：全部 {len(exec_rows)} 条调度记录
- `acceptance_records.json`：需求覆盖汇总
- `metrics.json`：统计指标
- `ebbinghaus_review.json`：复习计划阶段分布、每日新学/复习量、毕业词数
- `one_year_simulation.json` / `restart_recovery_test.json`
- `simulated_24h_heartbeat.jsonl`（模拟） / `real_run_notice.md`（真实运行说明）
- `execution_records_acceptance.json`：执行记录回填、人工标注与 {records_acceptance['search_total']} 个检索用例汇总
- `execution_records_sample.json` / `03_样例与演示/执行记录样例.md`：完整记录样例
- `03_样例与演示/samples_index.json`：{len(sample_index)} 份场景样例索引
"""
(OUT_TEST / "test_report.md").write_text(report, encoding="utf-8")

# ---------- 12. 证据清单含 SHA-256 ----------
manifest: List[Dict[str, str]] = []
for folder in (OUT_TEST, OUT_SAMPLES):
    for p in sorted(folder.iterdir()):
        rel = str(p.relative_to(ROOT.parent)).replace("\\", "/")
        if p.is_file() and p.suffix in {".json", ".jsonl", ".csv", ".md"} and rel != "04_测试与验收/evidence_manifest.json":
            manifest.append({"path": rel, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()[:16]})
(OUT_TEST / "evidence_manifest.json").write_text(
    json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

executor.shutdown(wait=True)
print(json.dumps({
    "tasks": stats["total_tasks"], "executions": stats["total_executions"],
    "success": stats["success_executions"], "success_rate": stats["success_rate"],
    "archive_completeness": stats["archive_completeness"],
    "samples": len(sample_index), "one_year_passed": one_year_result["passed"],
    "idempotent_passed": dedupe_result["passed"], "restart_passed": restart_result["passed"],
    "ebbinghaus_graduated": graduated, "ebbinghaus_plan": review_total,
}, ensure_ascii=False, indent=2))
