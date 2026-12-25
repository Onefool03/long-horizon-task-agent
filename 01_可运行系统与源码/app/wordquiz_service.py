"""「英语单词周测」服务：汇总「英语单词」本周所有新学与复习单词，并提供交互测验。

口径
- 周范围：周一 00:00 至周日 23:59（Asia/Shanghai），支持查看历史周。
- 单词来源：仅取「英语单词」主任务的学习数据，包括
  1) word_study_feedback（交互练习的新学 / 复习 / 巩固作答）；
  2) word_review_schedule（首次学习日 / 最近复习日落在本周）；
  3) learning_records（定时适配器在本周写入的学习记录）。
- 词条释义、音标、例句与四选一干扰项来自「英语单词」当前所选的 Access 词库；
  词库中查不到的词回退到 learning_records 中保存的释义与例句。
- 周测作答独立记入 word_quiz_results，不改动每日艾宾浩斯进度；
  点「完成并归档」时写入周测任务的执行归档，保持调度归档链路完整。
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Set, Tuple

from . import wordbank, wordstudy_service as ws
from .db import Database, new_id
from .records import get_recorder
from .timeutil import fmt, now, today

QUIZ_TASK_NAME = "英语单词周测"


def get_quiz_task(db: Database, task_id: Optional[str] = None) -> Optional[dict]:
    if task_id:
        return db.one("SELECT * FROM tasks WHERE id=? AND status<>'deleted'", (task_id,))
    row = db.one("SELECT * FROM tasks WHERE name=? AND type='english' AND status<>'deleted'", (QUIZ_TASK_NAME,))
    if row:
        return row
    return db.one("SELECT * FROM tasks WHERE name LIKE '%周测%' AND type='english' AND status<>'deleted'")


def week_bounds(day: Optional[date] = None, week_offset: int = 0,
                week_start: Optional[str] = None) -> Tuple[date, date]:
    """返回 (周一, 周日)。week_offset=0 为本周，-1 为上周。"""
    if week_start:
        start = date.fromisoformat(week_start)
    else:
        d = (day or today()) + timedelta(days=7 * int(week_offset or 0))
        start = d - timedelta(days=d.weekday())
    return start, start + timedelta(days=6)


def _in_week(day_str: Optional[str], start: date, end: date) -> bool:
    if not day_str:
        return False
    try:
        d = date.fromisoformat(str(day_str)[:10])
    except ValueError:
        return False
    return start <= d <= end


def _collect_words(db: Database, study_task_id: str, start: date, end: date) -> Dict[str, Dict[str, Any]]:
    """汇总本周新学与复习单词，并保留来源日期、作答情况。"""
    info: Dict[str, Dict[str, Any]] = {}

    def touch(word: str) -> Dict[str, Any]:
        word = str(word or "").strip()
        if not word:
            return {}
        item = info.setdefault(word, {
            "word": word, "roles": set(), "new_dates": set(), "review_dates": set(),
            "known": 0, "unknown": 0, "last_result": "", "sources": set(),
        })
        return item

    # 1) 交互练习作答明细
    for r in db.query(
        """SELECT word, mode, result, created_at FROM word_study_feedback
           WHERE task_id=? AND substr(created_at,1,10) BETWEEN ? AND ?""",
        (study_task_id, start.isoformat(), end.isoformat()),
    ):
        item = touch(r["word"])
        if not item:
            continue
        day = str(r["created_at"])[:10]
        mode = r.get("mode") or ""
        if mode == "new":
            item["roles"].add("new")
            item["new_dates"].add(day)
        elif mode in ("review", "relearn"):
            item["roles"].add("review")
            item["review_dates"].add(day)
        if r["result"] == "know":
            item["known"] += 1
        elif r["result"] == "unknown":
            item["unknown"] += 1
        item["last_result"] = r["result"]
        item["sources"].add("交互练习")

    # 2) 艾宾浩斯复习计划（覆盖定时适配器推送的新学与复习）
    schedule_rows = db.query("SELECT * FROM word_review_schedule WHERE task_id=?", (study_task_id,))
    schedule_map = {r["word"]: r for r in schedule_rows}
    for r in schedule_rows:
        first = r.get("first_learned_on")
        reviewed = r.get("last_reviewed_on")
        hit_new = _in_week(first, start, end)
        hit_review = _in_week(reviewed, start, end)
        if not (hit_new or hit_review):
            continue
        item = touch(r["word"])
        if not item:
            continue
        if hit_new:
            item["roles"].add("new")
            item["new_dates"].add(str(first)[:10])
        if hit_review:
            item["roles"].add("review")
            item["review_dates"].add(str(reviewed)[:10])
        item["sources"].add("复习计划")

    # 3) 学习记录兜底（定时适配器写入的词义与测验）
    for r in db.query(
        """SELECT word, status, feedback, created_at FROM learning_records
           WHERE task_id=? AND substr(created_at,1,10) BETWEEN ? AND ?""",
        (study_task_id, start.isoformat(), end.isoformat()),
    ):
        item = touch(r["word"])
        if not item:
            continue
        day = str(r["created_at"])[:10]
        if not item["roles"]:
            sched = schedule_map.get(word) or {}
            if str(sched.get("first_learned_on") or "")[:10] == day:
                item["roles"].add("new")
                item["new_dates"].add(day)
            else:
                item["roles"].add("review")
                item["review_dates"].add(day)
        if not item["last_result"]:
            item["last_result"] = "know" if r.get("status") == "correct" else "unknown"
        item["sources"].add("学习记录")

    return info


def build_weekly_quiz(db: Database, task_id: Optional[str] = None,
                      week_offset: int = 0, week_start: Optional[str] = None,
                      day: Optional[date] = None) -> Dict[str, Any]:
    """生成周测会话：本周所有新学 + 复习单词、四选一测验、统计与已作答结果。"""
    quiz_task = get_quiz_task(db, task_id)
    if not quiz_task:
        raise ValueError("未找到「英语单词周测」任务")
    study_task = ws.get_study_task(db)
    if not study_task:
        raise ValueError("未找到「英语单词」任务")
    start, end = week_bounds(day, week_offset, week_start)
    profile = ws.get_profile(db, study_task["id"])
    bank = wordbank.read_bank(profile["bank_table"]) if profile else []
    bank_map = {it["word"]: it for it in bank}
    fallback_bank = bank or wordbank.read_bank("词汇总表")
    fallback_map = {it["word"]: it for it in fallback_bank}

    collected = _collect_words(db, study_task["id"], start, end)
    words: List[Dict[str, Any]] = []
    for word, meta in collected.items():
        entry = bank_map.get(word) or fallback_map.get(word) or {}
        lr = db.one(
            "SELECT meaning, example, quiz_json FROM learning_records WHERE task_id=? AND word=? ORDER BY created_at DESC",
            (study_task["id"], word),
        )
        meaning = entry.get("meaning") or (lr or {}).get("meaning") or ""
        example = entry.get("example") or (lr or {}).get("example") or ""
        item = {
            "word": word,
            "phonetic": entry.get("phonetic", ""),
            "pos": entry.get("pos", ""),
            "meaning": meaning,
            "example": example,
            "example_translation": entry.get("example_translation", ""),
            "roles": sorted(meta["roles"]),
            "mode": "new" if "new" in meta["roles"] else "review",
            "new_dates": sorted(meta["new_dates"]),
            "review_dates": sorted(meta["review_dates"]),
            "known": meta["known"],
            "unknown": meta["unknown"],
            "last_result": meta["last_result"],
            "wrong_in_week": meta["unknown"] > 0 or meta["last_result"] == "unknown",
            "sources": sorted(meta["sources"]),
        }
        quiz = ws._quiz_options(item, fallback_bank)
        if not quiz and lr and lr.get("quiz_json"):
            try:
                old = json.loads(lr["quiz_json"])
                if len(old.get("options") or []) == 4 and old.get("answer"):
                    quiz = old
            except (ValueError, TypeError):
                pass
        item["quiz"] = quiz
        words.append(item)

    words.sort(key=lambda w: (0 if w["mode"] == "new" else 1, w["word"].lower()))

    answered = {
        r["word"]: bool(r["correct"])
        for r in db.query(
            "SELECT word, correct FROM word_quiz_results WHERE task_id=? AND week_start=?",
            (quiz_task["id"], start.isoformat()),
        )
    }
    new_words = [w for w in words if "new" in w["roles"]]
    review_words = [w for w in words if "review" in w["roles"]]
    wrong_words = [w for w in words if w["wrong_in_week"]]
    return {
        "task_id": quiz_task["id"],
        "task_name": quiz_task["name"],
        "study_task_id": study_task["id"],
        "study_task_name": study_task["name"],
        "week_start": start.isoformat(),
        "week_end": end.isoformat(),
        "week_offset": int(week_offset or 0),
        "bank_table": profile["bank_table"] if profile else "",
        "bank_label": profile["bank_label"] if profile else "",
        "words": words,
        "new_words": new_words,
        "review_words": review_words,
        "wrong_words": wrong_words,
        "answered": answered,
        "stats": {
            "total": len(words),
            "new_count": len(new_words),
            "review_count": len(review_words),
            "both_count": sum(1 for w in words if len(w["roles"]) == 2),
            "wrong_count": len(wrong_words),
            "quiz_answered": len(answered),
            "quiz_correct": sum(1 for v in answered.values() if v),
            "quiz_wrong": sum(1 for v in answered.values() if not v),
        },
    }


def submit_answer(db: Database, task_id: str, word: str, correct: bool,
                  week_start: str) -> Dict[str, Any]:
    """记录一道周测作答，返回最新统计。"""
    quiz_task = get_quiz_task(db, task_id)
    if not quiz_task:
        raise ValueError("未找到「英语单词周测」任务")
    word = str(word or "").strip()
    if not word:
        raise ValueError("单词不能为空")
    stamp = fmt(now())
    existing = db.one(
        "SELECT id FROM word_quiz_results WHERE task_id=? AND week_start=? AND word=?",
        (quiz_task["id"], week_start, word),
    )
    if existing:
        db.execute("UPDATE word_quiz_results SET correct=? WHERE id=?", (1 if correct else 0, existing["id"]))
    else:
        db.execute(
            "INSERT INTO word_quiz_results(id,task_id,week_start,word,mode,correct,created_at) VALUES(?,?,?,?,?,?,?)",
            (new_id("wqr"), quiz_task["id"], week_start, word, "review", 1 if correct else 0, stamp),
        )
    quiz = build_weekly_quiz(db, quiz_task["id"], week_start=week_start)
    return {"word": word, "correct": bool(correct), "stats": quiz["stats"], "answered": quiz["answered"]}


def reset_answers(db: Database, task_id: str, week_start: str) -> Dict[str, Any]:
    """重置本周测验作答，允许重新测验。"""
    quiz_task = get_quiz_task(db, task_id)
    if not quiz_task:
        raise ValueError("未找到「英语单词周测」任务")
    db.execute("DELETE FROM word_quiz_results WHERE task_id=? AND week_start=?",
               (quiz_task["id"], week_start))
    return {"ok": True, "stats": build_weekly_quiz(db, quiz_task["id"], week_start=week_start)["stats"]}


def finish_quiz(db: Database, task_id: str, week_start: str,
                words: Optional[List[str]] = None) -> Dict[str, Any]:
    """把本次周测结果写入执行归档，保持调度归档链路完整。"""
    quiz_task = get_quiz_task(db, task_id)
    if not quiz_task:
        raise ValueError("未找到「英语单词周测」任务")
    quiz = build_weekly_quiz(db, quiz_task["id"], week_start=week_start)
    stats = quiz["stats"]
    stamp = fmt(now())
    ex_id = new_id("exec")
    conv_id = quiz_task.get("conversation_id")
    if quiz_task.get("conversation_mode") == "fixed" and not conv_id:
        conv_id = new_id("conv")
        db.execute(
            "INSERT INTO conversations(id,title,mode,created_at,summary) VALUES(?,?,?,?,?)",
            (conv_id, f"固定对话-{quiz_task['name']}", "fixed", stamp, ""),
        )
        db.execute("UPDATE tasks SET conversation_id=? WHERE id=?", (conv_id, quiz_task["id"]))
    summary = (
        f"本周（{quiz['week_start']} ~ {quiz['week_end']}）英语单词周测："
        f"汇总新学 {stats['new_count']} 词、复习 {stats['review_count']} 词（去重共 {stats['total']} 词）；"
        f"测验 {stats['quiz_answered']} 题，正确 {stats['quiz_correct']} 题；"
        f"词库 {quiz['bank_label'] or '—'}。"
    )
    payload = {
        "title": f"英语单词周测（{quiz['week_start']} ~ {quiz['week_end']}）",
        "data": {
            "week_start": quiz["week_start"],
            "week_end": quiz["week_end"],
            "study_task_id": quiz["study_task_id"],
            "bank_table": quiz["bank_table"],
            "total_words": stats["total"],
            "new_count": stats["new_count"],
            "review_count": stats["review_count"],
            "quiz_answered": stats["quiz_answered"],
            "quiz_correct": stats["quiz_correct"],
            "words": (words or [w["word"] for w in quiz["words"]])[:300],
            "source_mode": "weekly_word_quiz",
            "interactive": True,
        },
        "summary": summary,
        "tips": [],
        "missing_fields": [],
        "engine": "interactive_word_quiz",
    }
    sources = [{
        "kind": "word_bank",
        "title": quiz["bank_label"] or "英语单词词库",
        "url": f"file:///{wordbank.wordbank_path().as_posix()}",
        "published_at": stamp,
        "raw": {"week_start": quiz["week_start"], "bank_table": quiz["bank_table"], "interactive": True},
    }]
    with db.transaction():
        db.execute(
            """INSERT INTO executions(id,task_id,scheduled_at,status,attempt,conversation_id,
                   started_at,finished_at,duration_ms,result_json,message_json,sources_json,metadata_json,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (ex_id, quiz_task["id"], stamp, "success", 1, conv_id, stamp, stamp, 0,
             json.dumps(payload, ensure_ascii=False), "{}",
             json.dumps(sources, ensure_ascii=False),
             json.dumps({"interactive": True, "week_start": quiz["week_start"]}, ensure_ascii=False),
             stamp, stamp),
        )
        if conv_id:
            db.execute(
                """INSERT INTO messages(id,conversation_id,execution_id,task_id,role,content,metadata_json,created_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (new_id("msg"), conv_id, ex_id, quiz_task["id"], "assistant", summary,
                 json.dumps({"task_id": quiz_task["id"], "execution_id": ex_id, "interactive": True}, ensure_ascii=False), stamp),
            )
        db.execute("INSERT INTO results(id,execution_id,task_id,result_type,payload_json,created_at) VALUES(?,?,?,?,?,?)",
                   (new_id("res"), ex_id, quiz_task["id"], quiz_task["type"], json.dumps(payload, ensure_ascii=False), stamp))
        for src in sources:
            db.execute(
                "INSERT INTO sources(id,execution_id,kind,title,url,published_at,raw_json) VALUES(?,?,?,?,?,?,?)",
                (new_id("src"), ex_id, src["kind"], src["title"], src["url"], src["published_at"],
                 json.dumps(src["raw"], ensure_ascii=False)),
            )
        db.execute("UPDATE tasks SET last_status='success', last_run_at=?, updated_at=? WHERE id=?",
                   (stamp, stamp, quiz_task["id"]))
    try:
        get_recorder(db).sync(ex_id)
    except Exception:
        pass
    db.log("word_quiz", f"完成英语单词周测（{quiz['week_start']} ~ {quiz['week_end']}）",
           {"task_id": quiz_task["id"], "execution_id": ex_id, "words": stats["total"]}, stamp)
    return {"execution_id": ex_id, "summary": summary, "stats": stats}
