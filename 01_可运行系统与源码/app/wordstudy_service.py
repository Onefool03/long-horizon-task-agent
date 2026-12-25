"""「英语单词」交互练习服务：词库选择、每日新学/复习会话、作答反馈与艾宾浩斯排程。

设计口径
- 首次使用时由用户从本地 Access 词库（英语单词词库.accdb 六表）中选择一本，
  选择结果持久化到 word_study_profile；此后默认按所选词库取词，可随时切换。
- 每日新学词与到期复习词由 word_review_schedule 驱动，复习节点沿用
  wordstudy.py 的 1/2/4/7/15/30 天间隔；作答结果写入 word_study_feedback
  与 learning_records，保证归档与统计口径一致。
- 新词点「不认识」时不计入已学进度，留在当日巩固队列；复习词点「不认识」
  时阶段归零、当日继续到期，点「认识」则推进到下一复习节点。
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from . import wordbank
from .db import Database, new_id
from .records import get_recorder
from .timeutil import fmt, now, today
from .wordstudy import due_rows, next_review_date, normalize_intervals, review_label, stage_label

DEFAULT_INTERVALS = (1, 2, 4, 7, 15, 30)


def get_study_task(db: Database, task_id: Optional[str] = None) -> Optional[dict]:
    """定位「英语单词」主任务；未显式传入时按名称与类型回退匹配。"""
    if task_id:
        return db.one("SELECT * FROM tasks WHERE id=? AND status<>'deleted'", (task_id,))
    row = db.one("SELECT * FROM tasks WHERE name='英语单词' AND type='english' AND status<>'deleted'")
    if row:
        return row
    return db.one("SELECT * FROM tasks WHERE type='english' AND status<>'deleted'")


def get_profile(db: Database, task_id: str) -> Optional[dict]:
    row = db.one("SELECT * FROM word_study_profile WHERE task_id=?", (task_id,))
    if not row:
        return None
    row["intervals"] = list(normalize_intervals(json.loads(row.get("intervals_json") or "[]")))
    meta = wordbank.bank_meta(row["bank_table"])
    row["bank_label"] = meta["label"]
    row["bank_description"] = meta["description"]
    row["bank_source"] = meta["source"]
    row["bank_accent"] = meta["accent"]
    row["bank_count"] = 0
    try:
        row["bank_count"] = len(wordbank.read_bank(row["bank_table"]))
    except Exception:
        pass
    return row


def list_banks(db: Database, task_id: Optional[str] = None) -> Dict[str, Any]:
    task = get_study_task(db, task_id)
    tid = task["id"] if task else ""
    profile = get_profile(db, tid) if tid else None
    banks = wordbank.list_banks()
    for b in banks:
        b["selected"] = bool(profile and profile["bank_table"] == b["table"])
    return {
        "task_id": tid,
        "task_name": task["name"] if task else "英语单词",
        "needs_selection": profile is None,
        "profile": profile,
        "banks": banks,
        "path": str(wordbank.wordbank_path()),
    }


def select_bank(
    db: Database,
    task_id: str,
    bank_table: str,
    daily_new_count: int = 10,
    daily_review_limit: int = 120,
    reset_progress: bool = False,
) -> Dict[str, Any]:
    """选择并持久化词库；同步更新任务 source_config，使定时适配器按同一词库取词。"""
    if not wordbank.is_valid_table(bank_table):
        raise ValueError(f"未知词库表：{bank_table}")
    task = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not task:
        raise ValueError("任务不存在")
    # 先验证词库可读，避免选中空库
    words = wordbank.read_bank(bank_table)
    if not words:
        raise ValueError("所选词库为空，无法学习")

    daily_new_count = max(1, min(200, int(daily_new_count or 10)))
    daily_review_limit = max(1, min(500, int(daily_review_limit or 120)))
    intervals = list(DEFAULT_INTERVALS)
    previous = get_profile(db, task_id)
    if previous:
        intervals = previous["intervals"]
        if not daily_new_count:
            daily_new_count = previous["daily_new_count"]
    stamp = fmt(now())
    path = wordbank.wordbank_path()

    with db.transaction():
        if reset_progress:
            db.execute("DELETE FROM word_review_schedule WHERE task_id=?", (task_id,))
            db.execute("DELETE FROM word_study_feedback WHERE task_id=?", (task_id,))
            db.execute("DELETE FROM learning_records WHERE task_id=?", (task_id,))
        db.execute(
            """INSERT INTO word_study_profile
               (task_id,bank_table,bank_file,selected_at,daily_new_count,daily_review_limit,intervals_json,updated_at)
               VALUES(?,?,?,?,?,?,?,?)
               ON CONFLICT(task_id) DO UPDATE SET
                 bank_table=excluded.bank_table, bank_file=excluded.bank_file,
                 daily_new_count=excluded.daily_new_count, daily_review_limit=excluded.daily_review_limit,
                 updated_at=excluded.updated_at""",
            (task_id, bank_table, str(path), stamp, daily_new_count, daily_review_limit,
             json.dumps(intervals), stamp),
        )
        cfg = {}
        try:
            cfg = json.loads(task.get("source_config") or "{}")
        except json.JSONDecodeError:
            cfg = {}
        cfg.update({
            "source": "access_word_bank",
            "bank_source": "access",
            "bank_table": bank_table,
            "bank_file": str(path),
            "new_word_count": daily_new_count,
            "review_limit": daily_review_limit,
            "intervals": intervals,
        })
        db.execute("UPDATE tasks SET source_config=?, updated_at=? WHERE id=?",
                   (json.dumps(cfg, ensure_ascii=False), stamp, task_id))
    db.log("word_study", f"选择词库：{bank_table}", {"task_id": task_id, "bank_table": bank_table, "words": len(words)}, stamp)
    return get_profile(db, task_id)


def update_settings(db: Database, task_id: str, daily_new_count: Optional[int] = None,
                    daily_review_limit: Optional[int] = None) -> Dict[str, Any]:
    profile = get_profile(db, task_id)
    if not profile:
        raise ValueError("请先选择词库")
    new_count = max(1, min(200, int(daily_new_count or profile["daily_new_count"])))
    review_limit = max(1, min(500, int(daily_review_limit or profile["daily_review_limit"])))
    stamp = fmt(now())
    db.execute(
        "UPDATE word_study_profile SET daily_new_count=?, daily_review_limit=?, updated_at=? WHERE task_id=?",
        (new_count, review_limit, stamp, task_id),
    )
    task = db.one("SELECT source_config FROM tasks WHERE id=?", (task_id,))
    cfg = {}
    try:
        cfg = json.loads((task or {}).get("source_config") or "{}")
    except json.JSONDecodeError:
        cfg = {}
    cfg["new_word_count"] = new_count
    cfg["review_limit"] = review_limit
    db.execute("UPDATE tasks SET source_config=?, updated_at=? WHERE id=?",
               (json.dumps(cfg, ensure_ascii=False), stamp, task_id))
    return get_profile(db, task_id)


def _quiz_options(word_entry: Dict[str, Any], bank: List[Dict[str, Any]]) -> Dict[str, Any]:
    """基于同词库生成四选一释义测验（按词哈希稳定抽样，刷新不变化）。"""
    answer = word_entry.get("meaning") or ""
    if not answer:
        return {}
    digest = hashlib.md5(word_entry["word"].encode("utf-8")).digest()
    start = int.from_bytes(digest[:4], "big") % max(1, len(bank))
    distractors: List[str] = []
    seen = {answer}
    for offset in range(1, min(len(bank), 200)):
        candidate = (bank[(start + offset * 7) % len(bank)].get("meaning") or "").strip()
        if candidate and candidate not in seen:
            seen.add(candidate)
            distractors.append(candidate)
            if len(distractors) == 3:
                break
    if len(distractors) < 3:
        return {}
    options = [answer] + distractors
    # 稳定打乱：仍由同一个哈希决定顺序
    order = sorted(range(4), key=lambda i: (digest[4 + i], i))
    shuffled = [options[i] for i in order]
    return {
        "question": f"请选择 {word_entry['word']} 的正确释义：",
        "options": shuffled,
        "answer": answer,
    }


def _enrich(entry: Dict[str, Any], bank: List[Dict[str, Any]], **extra: Any) -> Dict[str, Any]:
    item = dict(entry)
    item.update(extra)
    item.setdefault("phonetic", "")
    item.setdefault("pos", "")
    item.setdefault("meaning", "")
    item.setdefault("example", "")
    item.setdefault("example_translation", "")
    item.setdefault("frequency", None)
    item.setdefault("bank", "")
    item.setdefault("note", "")
    item.setdefault("source", "")
    item["quiz"] = _quiz_options(item, bank)
    return item


def _stats(db: Database, task_id: str, bank_total: int, day: date,
           rows: List[dict], profile: dict) -> Dict[str, Any]:
    due_all = due_rows(rows, day)
    learned = {r["word"] for r in rows}
    today_iso = day.isoformat()
    feedback_today = db.query(
        "SELECT word, result, mode, created_at FROM word_study_feedback WHERE task_id=? AND substr(created_at,1,10)=? ORDER BY created_at",
        (task_id, today_iso),
    )
    known = sum(1 for r in feedback_today if r["result"] == "know")
    unknown = sum(1 for r in feedback_today if r["result"] == "unknown")
    today_new = sum(1 for r in rows if r.get("first_learned_on") == today_iso)
    # 连续学习天数
    days = {r["created_at"][:10] for r in db.query("SELECT DISTINCT substr(created_at,1,10) created_at FROM word_study_feedback WHERE task_id=?", (task_id,))}
    streak = 0
    cursor = day
    if cursor.isoformat() not in days:
        cursor -= timedelta(days=1)
    while cursor.isoformat() in days:
        streak += 1
        cursor -= timedelta(days=1)
    return {
        "bank_total": bank_total,
        "learned_total": len(learned),
        "mastered_total": sum(1 for r in rows if r["status"] == "done"),
        "due_total": len(due_all),
        "today_new_done": today_new,
        "daily_new_count": profile["daily_new_count"],
        "today_known": known,
        "today_unknown": unknown,
        "today_feedback": len(feedback_today),
        "streak_days": streak,
        "progress_percent": round(len(learned) / bank_total * 100, 1) if bank_total else 0,
    }


def build_session(db: Database, task_id: str, day: Optional[date] = None) -> Dict[str, Any]:
    """生成今日练习会话：新学词、到期复习词、需巩固词与统计。"""
    day = day or today()
    task = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not task:
        raise ValueError("任务不存在")
    profile = get_profile(db, task_id)
    if not profile:
        return {
            "task_id": task_id, "task_name": task["name"],
            "needs_selection": True, "profile": None,
            "banks": wordbank.list_banks(),
        }
    bank = wordbank.read_bank(profile["bank_table"])
    bank_map = {it["word"]: it for it in bank}
    intervals = normalize_intervals(profile["intervals"])
    rows = db.query("SELECT * FROM word_review_schedule WHERE task_id=?", (task_id,))
    learned = {r["word"] for r in rows}
    due = due_rows(rows, day)[:profile["daily_review_limit"]]

    today_iso = day.isoformat()
    today_new_started = sum(1 for r in rows if r.get("first_learned_on") == today_iso)
    remaining_new = max(0, profile["daily_new_count"] - today_new_started)
    fresh = [it for it in bank if it["word"] not in learned][:remaining_new]

    new_words = [_enrich(it, bank, mode="new", stage_label=stage_label(0)) for it in fresh]
    review_words: List[Dict[str, Any]] = []
    for row in due:
        entry = bank_map.get(row["word"], {})
        if not entry:
            lr = db.one(
                "SELECT meaning, example FROM learning_records WHERE task_id=? AND word=? ORDER BY created_at DESC",
                (task_id, row["word"]),
            )
            entry = {"word": row["word"], "meaning": (lr or {}).get("meaning", ""), "example": (lr or {}).get("example", "")}
        stage_before = int(row.get("stage") or 0)
        nxt = next_review_date(day, stage_before + 1, intervals)
        review_words.append(_enrich(
            entry, bank, mode="review", stage=stage_before,
            stage_label=review_label(stage_before), due_on=row.get("next_review_on"),
            late_days=int(row.get("_late") or 0), first_learned_on=row.get("first_learned_on"),
            next_review_on=nxt.isoformat() if nxt else "",
        ))

    # 今日「不认识」的词：本次会话可再巩固一轮
    fb = db.query(
        "SELECT word, result, created_at FROM word_study_feedback WHERE task_id=? AND substr(created_at,1,10)=?",
        (task_id, today_iso),
    )
    last_result: Dict[str, str] = {}
    for r in fb:
        last_result[r["word"]] = r["result"]
    unknown_words = [w for w, res in last_result.items() if res == "unknown"]
    relearn_words = [_enrich(bank_map[w], bank, mode="relearn") for w in unknown_words if w in bank_map]

    stats = _stats(db, task_id, len(bank), day, rows, profile)
    return {
        "task_id": task_id,
        "task_name": task["name"],
        "date": today_iso,
        "needs_selection": False,
        "profile": profile,
        "new_words": new_words,
        "review_words": review_words,
        "relearn_words": relearn_words,
        "stats": stats,
        "intervals": intervals,
    }


def submit_feedback(db: Database, task_id: str, word: str, result: str, mode: str = "new") -> Dict[str, Any]:
    """记录一次「认识 / 不认识」作答，并推进艾宾浩斯复习计划。"""
    if result not in {"know", "unknown"}:
        raise ValueError("result 必须为 know 或 unknown")
    if mode not in {"new", "review", "relearn"}:
        raise ValueError("mode 必须为 new / review / relearn")
    profile = get_profile(db, task_id)
    if not profile:
        raise ValueError("请先选择词库")
    word = str(word or "").strip()
    if not word:
        raise ValueError("单词不能为空")
    bank = wordbank.read_bank(profile["bank_table"])
    entry = next((it for it in bank if it["word"] == word), None) or {"word": word, "meaning": "", "example": ""}
    intervals = normalize_intervals(profile["intervals"])
    day = today()
    stamp = fmt(now())

    with db.transaction():
        existing = db.one(
            "SELECT * FROM word_review_schedule WHERE task_id=? AND word=?", (task_id, word)
        )
        stage = 0
        next_on: Optional[str] = None
        if existing is None and result == "know":
            next_on = (next_review_date(day, 0, intervals) or day).isoformat()
            db.execute(
                """INSERT INTO word_review_schedule
                   (id,task_id,word,first_learned_on,stage,last_reviewed_on,next_review_on,status,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (new_id("wrs"), task_id, word, day.isoformat(), 0, None, next_on, "learning", stamp, stamp),
            )
        elif existing is not None:
            stage_before = int(existing.get("stage") or 0)
            if result == "know":
                stage = stage_before + 1
                nxt = next_review_date(day, stage, intervals)
                next_on = nxt.isoformat() if nxt else None
                db.execute(
                    """UPDATE word_review_schedule
                       SET stage=?, last_reviewed_on=?, next_review_on=?, status=?, updated_at=?
                       WHERE id=?""",
                    (stage, day.isoformat(), next_on, "done" if next_on is None else "learning", stamp, existing["id"]),
                )
            else:
                stage = 0
                next_on = day.isoformat()
                db.execute(
                    """UPDATE word_review_schedule
                       SET stage=0, last_reviewed_on=?, next_review_on=?, status='learning', updated_at=?
                       WHERE id=?""",
                    (day.isoformat(), next_on, stamp, existing["id"]),
                )
        db.execute(
            """INSERT INTO word_study_feedback
               (id,task_id,bank_table,word,mode,result,stage,next_review_on,created_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (new_id("wsf"), task_id, profile["bank_table"], word, mode, result, stage, next_on, stamp),
        )
        db.execute(
            """INSERT INTO learning_records
               (id,execution_id,task_id,word,meaning,example,quiz_json,status,feedback,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (new_id("lr"), None, task_id, word, entry.get("meaning", ""), entry.get("example", ""),
             "{}", "correct" if result == "know" else "wrong",
             "认识" if result == "know" else "不认识", stamp, stamp),
        )

    rows = db.query("SELECT * FROM word_review_schedule WHERE task_id=?", (task_id,))
    stats = _stats(db, task_id, len(bank), day, rows, profile)
    return {
        "word": word, "result": result, "mode": mode,
        "stage": stage, "next_review_on": next_on,
        "schedule_status": "已掌握" if next_on is None and result == "know" else
                           ("已加入复习计划" if result == "know" else "需巩固，今日继续复习"),
        "stats": stats,
    }


def search_words(db: Database, task_id: str, keyword: str = "", limit: int = 50,
                 offset: int = 0, scope: str = "bank") -> Dict[str, Any]:
    """浏览所选词库词条（带学习状态），支持按单词/释义筛选。"""
    profile = get_profile(db, task_id)
    if not profile:
        raise ValueError("请先选择词库")
    bank = wordbank.read_bank(profile["bank_table"])
    schedule = {r["word"]: r for r in db.query("SELECT * FROM word_review_schedule WHERE task_id=?", (task_id,))}
    day = today()
    kw = (keyword or "").strip().lower()
    filtered = []
    for it in bank:
        if kw and kw not in it["word"].lower() and kw not in it["meaning"].lower():
            continue
        row = schedule.get(it["word"])
        if scope == "learning" and not row:
            continue
        if scope == "unlearned" and row:
            continue
        if scope == "due" and (not row or row["status"] != "learning" or (row.get("next_review_on") or "9999") > day.isoformat()):
            continue
        item = dict(it)
        item["learned"] = bool(row)
        item["stage"] = int(row["stage"] or 0) if row else 0
        item["status"] = row["status"] if row else "unlearned"
        item["next_review_on"] = row.get("next_review_on") if row else None
        item["due"] = bool(row and row["status"] == "learning" and (row.get("next_review_on") or "9999") <= day.isoformat())
        filtered.append(item)
    return {
        "bank_table": profile["bank_table"],
        "total": len(filtered),
        "offset": offset,
        "rows": filtered[offset:offset + limit],
    }


def finish_session(db: Database, task_id: str, new_count: int, review_count: int,
                   known_count: int, unknown_count: int, words: Optional[List[str]] = None) -> Dict[str, Any]:
    """把一次交互学习写入任务执行归档，保证调度归档链路完整。"""
    profile = get_profile(db, task_id)
    if not profile:
        raise ValueError("请先选择词库")
    task = db.one("SELECT * FROM tasks WHERE id=?", (task_id,))
    if not task:
        raise ValueError("任务不存在")
    stamp = fmt(now())
    ex_id = new_id("exec")
    conv_id = task.get("conversation_id")
    if task.get("conversation_mode") == "fixed" and not conv_id:
        conv_id = new_id("conv")
        db.execute(
            "INSERT INTO conversations(id,title,mode,created_at,summary) VALUES(?,?,?,?,?)",
            (conv_id, f"固定对话-{task['name']}", "fixed", stamp, ""),
        )
        db.execute("UPDATE tasks SET conversation_id=? WHERE id=?", (conv_id, task_id))
    summary = (
        f"本次交互学习：新学 {new_count} 词、复习 {review_count} 词，"
        f"认识 {known_count} 次、不认识 {unknown_count} 次；词库 {profile['bank_table']}。"
    )
    payload = {
        "title": f"英语单词交互练习（{profile['bank_label']}）",
        "data": {
            "date": today().isoformat(),
            "bank_table": profile["bank_table"],
            "new_count": new_count, "review_count": review_count,
            "known_count": known_count, "unknown_count": unknown_count,
            "words": (words or [])[:200],
            "source_mode": "access_word_bank",
            "interactive": True,
        },
        "summary": summary,
        "tips": [],
        "missing_fields": [],
        "engine": "interactive_word_study",
    }
    sources = [{
        "kind": "word_bank",
        "title": profile["bank_label"],
        "url": f"file:///{wordbank.wordbank_path().as_posix()}",
        "published_at": stamp,
        "raw": {"bank_table": profile["bank_table"], "interactive": True},
    }]
    with db.transaction():
        db.execute(
            """INSERT INTO executions(id,task_id,scheduled_at,status,attempt,conversation_id,
                   started_at,finished_at,duration_ms,result_json,message_json,sources_json,metadata_json,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (ex_id, task_id, stamp, "success", 1, conv_id, stamp, stamp, 0,
             json.dumps(payload, ensure_ascii=False), "{}",
             json.dumps(sources, ensure_ascii=False),
             json.dumps({"interactive": True, "bank_table": profile["bank_table"]}, ensure_ascii=False),
             stamp, stamp),
        )
        if conv_id:
            db.execute(
                """INSERT INTO messages(id,conversation_id,execution_id,task_id,role,content,metadata_json,created_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (new_id("msg"), conv_id, ex_id, task_id, "assistant", summary,
                 json.dumps({"task_id": task_id, "execution_id": ex_id, "interactive": True}, ensure_ascii=False), stamp),
            )
        db.execute("INSERT INTO results(id,execution_id,task_id,result_type,payload_json,created_at) VALUES(?,?,?,?,?,?)",
                   (new_id("res"), ex_id, task_id, task["type"], json.dumps(payload, ensure_ascii=False), stamp))
        for src in sources:
            db.execute(
                "INSERT INTO sources(id,execution_id,kind,title,url,published_at,raw_json) VALUES(?,?,?,?,?,?,?)",
                (new_id("src"), ex_id, src["kind"], src["title"], src["url"], src["published_at"],
                 json.dumps(src["raw"], ensure_ascii=False)),
            )
        db.execute(
            "INSERT INTO word_study_sessions(id,task_id,bank_table,session_date,new_count,review_count,known_count,unknown_count,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (new_id("wss"), task_id, profile["bank_table"], today().isoformat(),
             new_count, review_count, known_count, unknown_count, stamp),
        )
        db.execute("UPDATE tasks SET last_status='success', last_run_at=?, updated_at=? WHERE id=?",
                   (stamp, stamp, task_id))
    try:
        get_recorder(db).sync(ex_id)
    except Exception:
        pass
    db.log("word_study", f"完成英语单词交互练习（{profile['bank_label']}）",
           {"task_id": task_id, "execution_id": ex_id, "new_count": new_count, "review_count": review_count}, stamp)
    return {"execution_id": ex_id, "summary": summary}
