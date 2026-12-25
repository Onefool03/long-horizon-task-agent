"""英语复习适配器。

三种模式（由 source_config.mode 决定）：
- ebbinghaus（默认用于「英语单词」任务）：每日新学固定数量单词，并按艾宾浩斯间隔推送当日到期复习词
- weekly（用于「英语单词周测」任务）：汇总「英语单词」本周所有新学与复习单词生成周测
- legacy：从词库随机抽取若干词并做 3/7 天抽查，保留给历史任务与验收脚本

选词、复习节点全部由数据库中的 word_review_schedule 驱动，重复执行不会重复推词。
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List

from ..config import resolve_path
from ..models import AdapterResult, SourceItem
from ..timeutil import fmt
from ..wordstudy import due_rows, next_review_date, normalize_intervals, review_label, stage_label
from .base import BaseAdapter, ExecutionContext, registry


def _quiz_for(word: Dict[str, Any], enabled: bool) -> Dict[str, Any]:
    if not enabled:
        return {}
    options = word.get("options", [])
    return {
        "question": f"请选择 {word['word']} 的正确释义：",
        "options": options,
        "answer": word.get("answer") or (options[0] if options else word.get("meaning", "")),
    }


def _load_bank(cfg: Dict[str, Any]):
    """按任务配置加载词库：优先本地 Access 词库，未选词库时回退历史 JSON 词库。"""
    from .. import wordbank

    table = str(cfg.get("bank_table") or "")
    use_access = cfg.get("bank_source") == "access" or bool(table) or str(cfg.get("source") or "").startswith("access")
    if use_access:
        table = table or "词汇总表"
        if not wordbank.is_valid_table(table):
            raise ValueError(f"未知词库表：{table}")
        items = wordbank.read_bank(table)
        bank: List[Dict[str, Any]] = []
        for idx, it in enumerate(items):
            q = wordbank_word_quiz(it, items)
            bank.append({
                "word": it["word"],
                "meaning": it.get("meaning", ""),
                "example": it.get("example", ""),
                "phonetic": it.get("phonetic", ""),
                "example_translation": it.get("example_translation", ""),
                "options": q["options"],
                "answer": q["answer"],
                "priority": 1,
                "_order": idx,
            })
        meta = wordbank.bank_meta(table)
        return bank, f"{meta['label']}（本地 Access）", f"file:///{wordbank.wordbank_path().as_posix()}"

    bank_path = resolve_path(cfg.get("source_file", "data/word_bank.json"))
    raw: List[Dict[str, Any]] = json.loads(Path(bank_path).read_text(encoding="utf-8"))
    bank = [dict(w, _order=idx) for idx, w in enumerate(raw)]
    return bank, "考研英语词库", f"file:///{bank_path.as_posix()}"


def wordbank_word_quiz(entry: Dict[str, Any], bank: List[Dict[str, Any]]) -> Dict[str, Any]:
    """为 Access 词条生成四选一释义选项（correct 置首，按词哈希稳定抽样）。"""
    import hashlib

    answer = (entry.get("meaning") or "").strip()
    if not answer or len(bank) < 4:
        return {"options": [], "answer": answer}
    digest = hashlib.md5(entry["word"].encode("utf-8")).digest()
    start = int.from_bytes(digest[:4], "big") % len(bank)
    distractors: List[str] = []
    seen = {answer}
    for offset in range(1, min(len(bank), 200)):
        cand = (bank[(start + offset * 7) % len(bank)].get("meaning") or "").strip()
        if cand and cand not in seen:
            seen.add(cand)
            distractors.append(cand)
            if len(distractors) == 3:
                break
    if len(distractors) < 3:
        return {"options": [], "answer": answer}
    options = [answer] + distractors
    order = sorted(range(4), key=lambda i: (digest[4 + i], i))
    shuffled = [options[i] for i in order]
    return {"options": shuffled, "answer": answer}


class EnglishAdapter(BaseAdapter):
    type_name = "english"

    def fetch(self, task: dict, context: ExecutionContext) -> AdapterResult:
        cfg: Dict[str, Any] = json.loads(task.get("source_config") or "{}")
        mode = str(cfg.get("mode") or "legacy")
        if mode == "ebbinghaus":
            return self._fetch_ebbinghaus(task, context, cfg)
        if mode == "weekly":
            return self._fetch_weekly(task, context, cfg)
        return self._fetch_legacy(task, context, cfg)

    # ------------------------------------------------------------------ 周测
    def _fetch_weekly(self, task: dict, context: ExecutionContext, cfg: Dict[str, Any]) -> AdapterResult:
        """汇总「英语单词」本周所有新学与复习单词，生成周测内容。"""
        from .. import wordquiz_service as wq
        from .. import wordbank

        quiz = wq.build_weekly_quiz(context.db, task["id"], day=context.scheduled_at.date())
        words = [{
            "word": w["word"],
            "phonetic": w.get("phonetic", ""),
            "meaning": w.get("meaning", ""),
            "example": w.get("example", ""),
            "roles": w["roles"],
            "mode": w["mode"],
            "new_dates": w["new_dates"],
            "review_dates": w["review_dates"],
            "quiz": w.get("quiz", {}),
        } for w in quiz["words"]]
        stats = quiz["stats"]
        bank_title = quiz.get("bank_label") or "英语单词词库"
        source_item = SourceItem(
            kind="word_bank",
            title=bank_title,
            url=f"file:///{wordbank.wordbank_path().as_posix()}",
            published_at=fmt(context.scheduled_at - timedelta(days=1)),
            raw={
                "week_start": quiz["week_start"],
                "week_end": quiz["week_end"],
                "study_task_id": quiz["study_task_id"],
                "new_words": [w["word"] for w in quiz["new_words"]],
                "review_words": [w["word"] for w in quiz["review_words"]],
            },
        )
        missing = []
        if not words:
            missing.append("本周「英语单词」暂无新学或复习单词，请先完成每日单词学习。")
        return AdapterResult(
            title=f"英语单词周测（{quiz['week_start']} ~ {quiz['week_end']}）",
            data={
                "week_start": quiz["week_start"],
                "week_end": quiz["week_end"],
                "study_task_id": quiz["study_task_id"],
                "bank_table": quiz["bank_table"],
                "words": words,
                "new_words": [w["word"] for w in quiz["new_words"]],
                "review_words": [w["word"] for w in quiz["review_words"]],
                "total_words": stats["total"],
                "new_word_count": stats["new_count"],
                "review_count": stats["review_count"],
                "quiz_enabled": bool(cfg.get("quiz", True)),
                "source_mode": "weekly_word_quiz",
                "interactive": True,
            },
            sources=[source_item],
            missing_fields=missing,
            metadata={"source_mode": "weekly_word_quiz", "mode": "weekly", "bank_size": 0},
        )

    # ------------------------------------------------------------------ 艾宾浩斯
    def _fetch_ebbinghaus(self, task: dict, context: ExecutionContext, cfg: Dict[str, Any]) -> AdapterResult:
        new_count = int(cfg.get("new_word_count", 10))
        review_limit = int(cfg.get("review_limit", 120))
        intervals = normalize_intervals(cfg.get("intervals"))
        quiz = bool(cfg.get("quiz", True))
        bank, bank_title, bank_url = _load_bank(cfg)
        by_word = {str(w.get("word", "")).strip(): w for w in bank}

        today = context.scheduled_at.date()
        rows = context.db.query(
            "SELECT * FROM word_review_schedule WHERE task_id = ?", (context.task_id,)
        )
        learned = {row["word"] for row in rows}
        due = due_rows(rows, today)
        backlog = max(0, len(due) - review_limit)
        due = due[:review_limit]

        # 新词：优先取高优先级词，再按词库原有顺序取词，保证可复现且 O(n)
        fresh = [w for w in bank if str(w.get("word", "")).strip() not in learned]
        fresh.sort(key=lambda w: (int(w.get("priority") or 2), int(w.get("_order") or 0)))
        picked = fresh[:new_count] if new_count > 0 else []

        new_words: List[Dict[str, Any]] = []
        learning_rows: List[Dict[str, Any]] = []
        schedule_rows: List[Dict[str, Any]] = []
        for w in picked:
            word = str(w["word"]).strip()
            quiz_payload = _quiz_for(w, quiz)
            new_words.append(
                {
                    "word": word,
                    "phonetic": w.get("phonetic", ""),
                    "meaning": w.get("meaning", ""),
                    "example": w.get("example", ""),
                    "example_translation": w.get("example_translation", ""),
                    "quiz": quiz_payload,
                    "stage_label": stage_label(0),
                    "next_review_on": (next_review_date(today, 0, intervals) or today).isoformat(),
                }
            )
            learning_rows.append(
                {
                    "word": word,
                    "meaning": w.get("meaning", ""),
                    "example": w.get("example", ""),
                    "quiz_json": quiz_payload,
                    "status": "pending",
                }
            )
            schedule_rows.append(
                {
                    "kind": "new",
                    "word": word,
                    "stage": 0,
                    "first_learned_on": today.isoformat(),
                    "last_reviewed_on": None,
                    "next_review_on": (next_review_date(today, 0, intervals) or today).isoformat(),
                    "status": "learning",
                }
            )

        review_words: List[Dict[str, Any]] = []
        for row in due:
            word = row["word"]
            known = by_word.get(word, {})
            stage_before = int(row.get("stage") or 0)
            stage_after = stage_before + 1
            nxt = next_review_date(today, stage_after, intervals)
            review_words.append(
                {
                    "word": word,
                    "phonetic": known.get("phonetic", ""),
                    "meaning": known.get("meaning", ""),
                    "example": known.get("example", ""),
                    "example_translation": known.get("example_translation", ""),
                    "stage": stage_before,
                    "stage_label": review_label(stage_before),
                    "due_on": row.get("next_review_on"),
                    "late_days": int(row.get("_late") or 0),
                    "first_learned_on": row.get("first_learned_on"),
                    "next_review_on": nxt.isoformat() if nxt else "",
                }
            )
            schedule_rows.append(
                {
                    "kind": "review",
                    "word": word,
                    "stage": stage_after,
                    "first_learned_on": row.get("first_learned_on") or today.isoformat(),
                    "last_reviewed_on": today.isoformat(),
                    "next_review_on": nxt.isoformat() if nxt else None,
                    "status": "learning" if nxt else "done",
                }
            )

        missing: List[str] = []
        if not picked and not due:
            if not fresh and not rows:
                missing.append("词库为空，无法生成学习内容。")
            elif not fresh and not due:
                missing.append("词库已全部学完且今日无到期复习词。")
        if not fresh and picked == [] and rows:
            missing.append("词库中的单词已全部进入学习计划，新词名额为 0。")
        if backlog:
            missing.append(f"另有 {backlog} 个到期复习词超出单日上限，将在后续日期继续推送。")

        source_item = SourceItem(
            kind="word_bank",
            title=bank_title,
            url=bank_url,
            published_at=fmt(context.scheduled_at - timedelta(days=1)),
            raw={
                "bank_size": len(bank),
                "new_words": [w["word"] for w in new_words],
                "review_words": [w["word"] for w in review_words],
                "intervals": list(intervals),
            },
        )
        return AdapterResult(
            title=f"英语单词每日学习（{today.isoformat()}）",
            data={
                "date": today.isoformat(),
                "new_words": new_words,
                "review_words": review_words,
                "new_word_count": len(new_words),
                "review_count": len(review_words),
                "backlog": backlog,
                "intervals": list(intervals),
                "quiz_enabled": quiz,
                "learned_total": len(learned),
                "bank_total": len(bank),
                "dedupe_key": "word_review_schedule(task_id, word)",
            },
            sources=[source_item],
            missing_fields=missing,
            metadata={
                "source_mode": "word_bank",
                "mode": "ebbinghaus",
                "learning_records": learning_rows,
                "word_schedule": schedule_rows,
                "bank_size": len(bank),
            },
        )

    # ------------------------------------------------------------------ 旧逻辑
    def _fetch_legacy(self, task: dict, context: ExecutionContext, cfg: Dict[str, Any]) -> AdapterResult:
        count = int(cfg.get("word_count", 3))
        quiz = bool(cfg.get("quiz", True))
        bank_path = resolve_path(cfg.get("source_file", "data/word_bank.json"))
        bank: List[Dict[str, Any]] = json.loads(Path(bank_path).read_text(encoding="utf-8"))
        if not bank:
            return AdapterResult(
                title="英语复习",
                data={"words": []},
                missing_fields=["词库为空，无法生成复习内容。"],
            )

        history = context.db.query(
            """SELECT word, status, feedback, created_at FROM learning_records
               WHERE task_id = ? ORDER BY created_at DESC""",
            (context.task_id,),
        )
        mastered = {r["word"] for r in history if r["status"] == "correct"}
        wrong = [r["word"] for r in history if r["status"] == "wrong" or "错" in (r["feedback"] or "")]

        # 按日期记录已推送单词的台账（去重依据），保留每个词首次推送日期。
        pushed_ledger: Dict[str, str] = {}
        for r in sorted(history, key=lambda x: (x.get("created_at") or "")):
            w = r["word"]
            if w and w not in pushed_ledger:
                pushed_ledger[w] = (r.get("created_at") or "")[:10]
        # 新词池：排除全部历史已推送词，避免重复。
        pool = [w for w in bank if w["word"] not in pushed_ledger]
        if len(pool) < count:
            pool += [w for w in bank if w["word"] in wrong and w not in pool]
        if len(pool) < count:
            pool = list(bank)

        day_seed = int(context.scheduled_at.strftime("%Y%m%d"))
        start = day_seed % max(1, len(pool))
        selected = [pool[(start + i) % len(pool)] for i in range(min(count, len(pool)))]

        # 复习抽查：优先取 3 天前、7 天前推送的词，不占用新词名额。
        today = context.scheduled_at.date()
        review_candidates = []
        for word, day in pushed_ledger.items():
            try:
                age = (today - date.fromisoformat(day)).days
            except (ValueError, TypeError):
                continue
            review_candidates.append((abs(age - 3) + abs(age - 7), word, day, age))
        review_candidates.sort()
        review_words = [
            {"word": w, "first_pushed": day, "days_ago": age}
            for _, w, day, age in review_candidates[:10]
        ]

        words: List[Dict[str, Any]] = []
        learning_rows: List[Dict[str, Any]] = []
        for idx, w in enumerate(selected):
            quiz_payload = _quiz_for(w, quiz)
            words.append(
                {
                    "word": w["word"],
                    "meaning": w.get("meaning", ""),
                    "example": w.get("example", ""),
                    "quiz": quiz_payload,
                }
            )
            learning_rows.append(
                {
                    "word": w["word"],
                    "meaning": w.get("meaning", ""),
                    "example": w.get("example", ""),
                    "quiz_json": quiz_payload,
                    "status": "pending",
                }
            )

        source_item = SourceItem(
            kind="word_bank",
            title="英语复习词库",
            url=f"file:///{bank_path.as_posix()}",
            published_at=fmt(context.scheduled_at - timedelta(days=1)),
            raw={"bank_size": len(bank), "selected": [w["word"] for w in selected]},
        )
        return AdapterResult(
            title="英语复习卡片",
            data={
                "date": context.scheduled_at.date().isoformat(),
                "words": words,
                "quiz_enabled": quiz,
                "word_count": len(words),
                "dedupe_key": "小写拼写",
                "pushed_ledger": pushed_ledger,
                "review_words": review_words,
            },
            sources=[source_item],
            missing_fields=[],
            metadata={"source_mode": "word_bank", "learning_records": learning_rows, "bank_size": len(bank)},
        )


registry.register(EnglishAdapter())
