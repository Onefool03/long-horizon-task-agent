"""SQLite 数据访问层：线程安全连接、建表、事务与常用查询。"""
from __future__ import annotations

import sqlite3
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, List, Optional

from .config import CONFIG, resolve_path

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    type TEXT NOT NULL,
    instruction TEXT NOT NULL DEFAULT '',
    source_config TEXT NOT NULL DEFAULT '{}',
    time_of_day TEXT NOT NULL DEFAULT '07:30',
    repeat_type TEXT NOT NULL DEFAULT 'daily',
    weekdays TEXT NOT NULL DEFAULT '',
    month_day INTEGER NOT NULL DEFAULT 1,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    timezone TEXT NOT NULL DEFAULT 'Asia/Shanghai',
    conversation_mode TEXT NOT NULL DEFAULT 'fixed',
    conversation_id TEXT,
    delivery TEXT NOT NULL DEFAULT 'conversation',
    timeout_seconds INTEGER NOT NULL DEFAULT 30,
    max_retries INTEGER NOT NULL DEFAULT 2,
    misfire_policy TEXT NOT NULL DEFAULT 'skip',
    status TEXT NOT NULL DEFAULT 'enabled',
    next_run_at TEXT,
    last_status TEXT,
    last_run_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status, next_run_at);

CREATE TABLE IF NOT EXISTS executions (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    scheduled_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    attempt INTEGER NOT NULL DEFAULT 1,
    conversation_id TEXT,
    started_at TEXT,
    finished_at TEXT,
    duration_ms INTEGER,
    error TEXT,
    result_json TEXT,
    message_json TEXT,
    sources_json TEXT,
    metadata_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(task_id, scheduled_at)
);
CREATE INDEX IF NOT EXISTS idx_exec_task_time ON executions(task_id, scheduled_at);
CREATE INDEX IF NOT EXISTS idx_exec_status ON executions(status, scheduled_at);

CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'fixed',
    created_at TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    execution_id TEXT,
    task_id TEXT,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_messages_exec_assistant
    ON messages(execution_id, role)
    WHERE execution_id IS NOT NULL AND role = 'assistant';

CREATE TABLE IF NOT EXISTS results (
    id TEXT PRIMARY KEY,
    execution_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    result_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_results_exec ON results(execution_id);

CREATE TABLE IF NOT EXISTS sources (
    id TEXT PRIMARY KEY,
    execution_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    published_at TEXT NOT NULL DEFAULT '',
    raw_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_sources_exec ON sources(execution_id);
CREATE INDEX IF NOT EXISTS idx_sources_url ON sources(url);

CREATE TABLE IF NOT EXISTS learning_records (
    id TEXT PRIMARY KEY,
    execution_id TEXT,
    task_id TEXT NOT NULL,
    word TEXT NOT NULL,
    meaning TEXT NOT NULL DEFAULT '',
    example TEXT NOT NULL DEFAULT '',
    quiz_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending',
    feedback TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_learning_task ON learning_records(task_id, word);

-- 艾宾浩斯复习计划：每个单词一行，记录学习日、已完成复习阶段与下次复习日
CREATE TABLE IF NOT EXISTS word_review_schedule (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    word TEXT NOT NULL,
    first_learned_on TEXT NOT NULL,
    stage INTEGER NOT NULL DEFAULT 0,
    last_reviewed_on TEXT,
    next_review_on TEXT,
    status TEXT NOT NULL DEFAULT 'learning',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(task_id, word)
);
CREATE INDEX IF NOT EXISTS idx_wrs_due ON word_review_schedule(task_id, status, next_review_on);
CREATE INDEX IF NOT EXISTS idx_wrs_word ON word_review_schedule(task_id, word);

-- ===== 英语单词交互练习：词库选择、作答反馈与学习会话 =====
-- 首次执行「英语单词」时选择本地 Access 词库并持久化；之后按该词库进行新学与复习。
CREATE TABLE IF NOT EXISTS word_study_profile (
    task_id TEXT PRIMARY KEY,
    bank_table TEXT NOT NULL,
    bank_file TEXT NOT NULL DEFAULT '',
    selected_at TEXT NOT NULL,
    daily_new_count INTEGER NOT NULL DEFAULT 10,
    daily_review_limit INTEGER NOT NULL DEFAULT 120,
    intervals_json TEXT NOT NULL DEFAULT '[1,2,4,7,15,30]',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS word_study_feedback (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    bank_table TEXT NOT NULL DEFAULT '',
    word TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'new',
    result TEXT NOT NULL,
    stage INTEGER NOT NULL DEFAULT 0,
    next_review_on TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_wsf_task_time ON word_study_feedback(task_id, created_at);
CREATE TABLE IF NOT EXISTS word_study_sessions (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    bank_table TEXT NOT NULL,
    session_date TEXT NOT NULL,
    new_count INTEGER NOT NULL DEFAULT 0,
    review_count INTEGER NOT NULL DEFAULT 0,
    known_count INTEGER NOT NULL DEFAULT 0,
    unknown_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_wss_task_date ON word_study_sessions(task_id, session_date);
CREATE TABLE IF NOT EXISTS word_quiz_results (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    week_start TEXT NOT NULL,
    word TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'review',
    correct INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_wqr_week ON word_quiz_results(task_id, week_start);

-- ===== 分任务类型的结构化结果表 =====
-- 设计：results.payload_json 保存完整原始结果（不可变归档），下列专表是同一份结果的结构化投影，
-- 便于按城市/日期、来源 URL、月日等维度直接检索与导出；两者由执行器在同一事务内写入。
CREATE TABLE IF NOT EXISTS weather_daily (
    id TEXT PRIMARY KEY,
    execution_id TEXT NOT NULL UNIQUE,
    task_id TEXT NOT NULL,
    city TEXT NOT NULL,
    target_date TEXT NOT NULL,
    condition TEXT NOT NULL DEFAULT '',
    temp_min INTEGER,
    temp_max INTEGER,
    precipitation_mm INTEGER NOT NULL DEFAULT 0,
    humidity INTEGER,
    wind TEXT NOT NULL DEFAULT '',
    update_time TEXT NOT NULL DEFAULT '',
    source_mode TEXT NOT NULL DEFAULT 'mock',
    created_at TEXT NOT NULL,
    FOREIGN KEY (execution_id) REFERENCES executions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_weather_city_date ON weather_daily(city, target_date);
CREATE INDEX IF NOT EXISTS idx_weather_task ON weather_daily(task_id, target_date);

CREATE TABLE IF NOT EXISTS news_items (
    id TEXT PRIMARY KEY,
    execution_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    topic TEXT NOT NULL DEFAULT '',
    item_index INTEGER NOT NULL DEFAULT 0,
    title TEXT NOT NULL,
    publisher TEXT NOT NULL DEFAULT '',
    published_at TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(execution_id, item_index),
    FOREIGN KEY (execution_id) REFERENCES executions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_news_url ON news_items(url);
CREATE INDEX IF NOT EXISTS idx_news_task_time ON news_items(task_id, published_at);

CREATE TABLE IF NOT EXISTS history_events (
    id TEXT PRIMARY KEY,
    execution_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    month_day TEXT NOT NULL,
    event_year INTEGER,
    title TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    coverage TEXT NOT NULL DEFAULT 'exact',
    url TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(execution_id, event_year, title),
    FOREIGN KEY (execution_id) REFERENCES executions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_history_month_day ON history_events(month_day, event_year);
CREATE INDEX IF NOT EXISTS idx_history_task ON history_events(task_id, month_day);

CREATE TABLE IF NOT EXISTS processed_messages (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    source_message_id TEXT NOT NULL,
    processed_at TEXT NOT NULL,
    UNIQUE(task_id, source_message_id)
);

-- 每日待办提醒：技能采集到的待办事项与用户勾选状态（跨执行保留完成状态）
CREATE TABLE IF NOT EXISTS todo_items (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    execution_id TEXT NOT NULL,
    source_key TEXT NOT NULL,
    app TEXT NOT NULL DEFAULT '',
    app_label TEXT NOT NULL DEFAULT '',
    account TEXT NOT NULL DEFAULT '',
    scope TEXT NOT NULL DEFAULT '',
    sender TEXT NOT NULL DEFAULT '',
    message_timestamp TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'todo',
    content TEXT NOT NULL DEFAULT '',
    due TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(task_id, source_key)
);
CREATE INDEX IF NOT EXISTS idx_todo_items_task ON todo_items(task_id, status);

CREATE TABLE IF NOT EXISTS error_logs (
    id TEXT PRIMARY KEY,
    execution_id TEXT,
    task_id TEXT,
    level TEXT NOT NULL DEFAULT 'ERROR',
    message TEXT NOT NULL,
    traceback TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS run_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    message TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_runlogs_kind ON run_logs(kind, created_at);

CREATE TABLE IF NOT EXISTS task_progress (
    task_id TEXT PRIMARY KEY,
    last_processed_at TEXT NOT NULL DEFAULT '',
    cursor TEXT NOT NULL DEFAULT '',
    stats_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);

-- ===== 执行记录子系统 v1：事实表 + 标签字典 + 标注历史 + 检索视图 =====
-- 设计原则：execution_records 与 executions 一对一；人工标注与机器事实分列存储；
-- JSON 列承载半结构化输入/输出，extra_json + schema_version 预留后续演进。
CREATE TABLE IF NOT EXISTS execution_records (
    id TEXT PRIMARY KEY,
    execution_id TEXT NOT NULL UNIQUE,
    task_id TEXT NOT NULL,
    task_name TEXT NOT NULL DEFAULT '',
    task_type TEXT NOT NULL DEFAULT '',
    scheduled_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    duration_ms INTEGER,
    status TEXT NOT NULL DEFAULT 'queued',
    attempt INTEGER NOT NULL DEFAULT 1,
    trigger_source TEXT NOT NULL DEFAULT 'schedule',
    conversation_id TEXT,
    input_json TEXT NOT NULL DEFAULT '{}',
    input_text TEXT NOT NULL DEFAULT '',
    output_json TEXT NOT NULL DEFAULT '{}',
    output_text TEXT NOT NULL DEFAULT '',
    error_type TEXT NOT NULL DEFAULT '',
    error_message TEXT NOT NULL DEFAULT '',
    error_traceback TEXT NOT NULL DEFAULT '',
    engine TEXT NOT NULL DEFAULT '',
    source_count INTEGER NOT NULL DEFAULT 0,
    result_count INTEGER NOT NULL DEFAULT 0,
    learning_count INTEGER NOT NULL DEFAULT 0,
    auto_summary TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    summary_source TEXT NOT NULL DEFAULT 'auto',
    notes TEXT NOT NULL DEFAULT '',
    search_text TEXT NOT NULL DEFAULT '',
    schema_version INTEGER NOT NULL DEFAULT 1,
    extra_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    annotated_at TEXT,
    annotated_by TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (execution_id) REFERENCES executions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_rec_status_time ON execution_records(status, scheduled_at);
CREATE INDEX IF NOT EXISTS idx_rec_task_time ON execution_records(task_id, scheduled_at);
CREATE INDEX IF NOT EXISTS idx_rec_finished ON execution_records(finished_at);
CREATE INDEX IF NOT EXISTS idx_rec_type ON execution_records(task_type, scheduled_at);
CREATE INDEX IF NOT EXISTS idx_rec_annotation ON execution_records(summary_source, annotated_at);

CREATE TABLE IF NOT EXISTS record_tags (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    color TEXT NOT NULL DEFAULT '#3b6cf6',
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_record_tags_name ON record_tags(name);

CREATE TABLE IF NOT EXISTS execution_record_tags (
    record_id TEXT NOT NULL,
    tag_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (record_id, tag_id),
    FOREIGN KEY (record_id) REFERENCES execution_records(id) ON DELETE CASCADE,
    FOREIGN KEY (tag_id) REFERENCES record_tags(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_rec_tags_tag ON execution_record_tags(tag_id, record_id);

CREATE TABLE IF NOT EXISTS record_annotation_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    record_id TEXT NOT NULL,
    field TEXT NOT NULL,
    old_value TEXT NOT NULL DEFAULT '',
    new_value TEXT NOT NULL DEFAULT '',
    operator TEXT NOT NULL DEFAULT 'user',
    created_at TEXT NOT NULL,
    FOREIGN KEY (record_id) REFERENCES execution_records(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_rec_history ON record_annotation_history(record_id, id);

CREATE VIEW IF NOT EXISTS v_execution_record_detail AS
SELECT r.*,
       (SELECT COUNT(*) FROM execution_record_tags rt WHERE rt.record_id = r.id) AS tag_count,
       (SELECT GROUP_CONCAT(t.name, ',') FROM execution_record_tags rt
          JOIN record_tags t ON t.id = rt.tag_id WHERE rt.record_id = r.id) AS tag_names
FROM execution_records r;
"""


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class Database:
    """轻量线程安全 SQLite 封装。"""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn: Optional[sqlite3.Connection] = None
        self._tx_depth = 0
        self.fts_enabled = False

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=30)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.execute("PRAGMA busy_timeout=30000")
        return self._conn

    def init_schema(self) -> None:
        with self._lock:
            self.conn.executescript(SCHEMA_SQL)
            self.conn.commit()
            self._init_fts()

    def _init_fts(self) -> None:
        """可选全文索引：优先 trigram（中文子串友好），不支持则退化，再失败则完全禁用。

        无论是否创建成功，关键词检索都由 search_text LIKE 兜底，保证功能不依赖 FTS5。
        """
        for tokenizer in ("tokenize='trigram'", ""):
            ddl = (
                "CREATE VIRTUAL TABLE IF NOT EXISTS execution_record_fts "
                "USING fts5(record_id UNINDEXED, content"
                + (", " + tokenizer if tokenizer else "")
                + ")"
            )
            try:
                self.conn.execute(ddl)
                self.conn.commit()
                self.fts_enabled = True
                return
            except sqlite3.OperationalError:
                self.conn.rollback()
        self.fts_enabled = False

    def query(self, sql: str, params: Iterable[Any] = ()) -> List[dict]:
        with self._lock:
            rows = self.conn.execute(sql, tuple(params)).fetchall()
            return [dict(r) for r in rows]

    def one(self, sql: str, params: Iterable[Any] = ()) -> Optional[dict]:
        with self._lock:
            row = self.conn.execute(sql, tuple(params)).fetchone()
            return dict(row) if row else None

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self.conn.execute(sql, tuple(params))
            if self._tx_depth == 0:
                self.conn.commit()
            return cur

    def executemany(self, sql: str, seq: Iterable[Iterable[Any]]) -> sqlite3.Cursor:
        with self._lock:
            cur = self.conn.executemany(sql, [tuple(p) for p in seq])
            if self._tx_depth == 0:
                self.conn.commit()
            return cur

    @contextmanager
    def transaction(self):
        with self._lock:
            self._tx_depth += 1
            if self._tx_depth == 1:
                self.conn.execute("BEGIN")
            try:
                yield self
            except Exception:
                if self._tx_depth == 1:
                    self.conn.rollback()
                raise
            else:
                if self._tx_depth == 1:
                    self.conn.commit()
            finally:
                self._tx_depth -= 1

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.commit()
                finally:
                    self._conn.close()
                    self._conn = None

    def log(self, kind: str, message: str = "", payload: Optional[dict] = None, created_at: str = "") -> None:
        import json

        if not created_at:
            from .timeutil import fmt as _fmt, now as _now
            created_at = _fmt(_now())

        self.execute(
            "INSERT INTO run_logs(kind,message,payload_json,created_at) VALUES(?,?,?,?)",
            (kind, message, json.dumps(payload or {}, ensure_ascii=False), created_at),
        )


_DB: Optional[Database] = None


def get_db() -> Database:
    global _DB
    if _DB is None:
        _DB = Database(resolve_path(CONFIG["db_path"]))
        _DB.init_schema()
    return _DB


def set_db_path(path: Path | str, init: bool = True) -> Database:
    global _DB
    _DB = Database(path)
    if init:
        _DB.init_schema()
    return _DB
