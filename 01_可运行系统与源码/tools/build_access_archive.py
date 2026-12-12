# -*- coding: utf-8 -*-
"""把验收库 acceptance.db 的七类关联数据导出为 Microsoft Access 数据库。

- 关联保存：任务 / 执行实例 / 对话 / 对话消息 / 处理结果 / 信息来源 / 学习记录 / 错误日志 / 执行归档
- 建立外键关系（参照完整性）
- 建立常用查询（按任务、按日期、按状态、关联链、单词掌握）
- 另建「说明」表记录口径与查询示例
"""
import json
import os
import shutil
import sqlite3

import pyodbc

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.getenv("GRAD_DB_PATH") or os.path.join(BASE, "data", "app.db")
OUT_DIR = os.path.join(os.path.dirname(BASE), "02_数据库与配置", "Access版")
OUT = os.path.join(OUT_DIR, "考研英语单词任务_归档数据库.accdb")
TEMPLATE = r"C:/Program Files/Microsoft Office/root/Office16/ACCWIZ/UTILITY.ACCDA"
DRV = r"DRIVER={Microsoft Access Driver (*.mdb, *.accdb)};DBQ=" + OUT + ";"

os.makedirs(OUT_DIR, exist_ok=True)

# ---------------------------------------------------------------- 表定义
# (字段名, 类型) 类型: I=整数, T:n=短文本, M=备注(长文本)
SCHEMA = {
    "任务": [
        ("id", "T:64"), ("name", "T:120"), ("type", "T:20"), ("instruction", "M"),
        ("source_config", "M"), ("time_of_day", "T:10"), ("repeat_type", "T:20"),
        ("weekdays", "T:30"), ("month_day", "I"), ("start_date", "T:20"), ("end_date", "T:20"),
        ("timezone", "T:40"), ("conversation_mode", "T:20"), ("conversation_id", "T:64"),
        ("delivery", "T:30"), ("timeout_seconds", "I"), ("max_retries", "I"),
        ("misfire_policy", "T:20"), ("status", "T:20"), ("next_run_at", "T:40"),
        ("last_status", "T:20"), ("last_run_at", "T:40"), ("created_at", "T:40"), ("updated_at", "T:40"),
    ],
    "对话": [
        ("id", "T:64"), ("title", "T:200"), ("mode", "T:20"), ("summary", "M"), ("created_at", "T:40"),
    ],
    "执行实例": [
        ("id", "T:64"), ("task_id", "T:64"), ("scheduled_at", "T:40"), ("status", "T:20"),
        ("attempt", "I"), ("conversation_id", "T:64"), ("started_at", "T:40"), ("finished_at", "T:40"),
        ("duration_ms", "I"), ("error", "M"), ("result_json", "M"), ("message_json", "M"),
        ("sources_json", "M"), ("metadata_json", "M"), ("created_at", "T:40"), ("updated_at", "T:40"),
    ],
    "对话消息": [
        ("id", "T:64"), ("conversation_id", "T:64"), ("execution_id", "T:64"), ("task_id", "T:64"),
        ("role", "T:20"), ("content", "M"), ("metadata_json", "M"), ("created_at", "T:40"),
    ],
    "处理结果": [
        ("id", "T:64"), ("execution_id", "T:64"), ("task_id", "T:64"), ("result_type", "T:30"),
        ("记录条数", "I"), ("payload_json", "M"), ("created_at", "T:40"),
    ],
    "信息来源": [
        ("id", "T:64"), ("execution_id", "T:64"), ("kind", "T:30"), ("title", "T:255"),
        ("url", "T:255"), ("published_at", "T:40"), ("raw_json", "M"),
    ],
    "学习记录": [
        ("id", "T:64"), ("execution_id", "T:64"), ("task_id", "T:64"), ("word", "T:80"),
        ("meaning", "T:255"), ("example", "M"), ("quiz_json", "M"), ("status", "T:20"),
        ("feedback", "M"), ("created_at", "T:40"), ("updated_at", "T:40"),
    ],
    "错误日志": [
        ("id", "T:64"), ("execution_id", "T:64"), ("task_id", "T:64"), ("level", "T:20"),
        ("message", "M"), ("traceback", "M"), ("created_at", "T:40"),
    ],
    "执行归档": [
        ("id", "T:64"), ("execution_id", "T:64"), ("task_id", "T:64"), ("task_name", "T:120"),
        ("task_type", "T:20"), ("scheduled_at", "T:40"), ("started_at", "T:40"), ("finished_at", "T:40"),
        ("duration_ms", "I"), ("status", "T:20"), ("attempt", "I"), ("trigger_source", "T:30"),
        ("conversation_id", "T:64"), ("engine", "T:30"), ("source_count", "I"),
        ("result_count", "I"), ("learning_count", "I"), ("summary", "M"), ("notes", "M"),
        ("error_type", "T:60"), ("error_message", "M"), ("annotated_by", "T:60"),
        ("created_at", "T:40"), ("updated_at", "T:40"),
    ],
    "天气日数据": [
        ("id", "T:64"), ("execution_id", "T:64"), ("task_id", "T:64"), ("city", "T:60"),
        ("target_date", "T:20"), ("condition", "T:40"), ("temp_min", "I"), ("temp_max", "I"),
        ("precipitation_mm", "I"), ("humidity", "I"), ("wind", "T:60"), ("update_time", "T:40"),
        ("source_mode", "T:20"), ("created_at", "T:40"),
    ],
    "新闻条目": [
        ("id", "T:64"), ("execution_id", "T:64"), ("task_id", "T:64"), ("topic", "T:60"),
        ("item_index", "I"), ("title", "T:255"), ("publisher", "T:80"), ("published_at", "T:40"),
        ("url", "T:255"), ("created_at", "T:40"),
    ],
    "历史事件": [
        ("id", "T:64"), ("execution_id", "T:64"), ("task_id", "T:64"), ("month_day", "T:10"),
        ("event_year", "I"), ("title", "T:255"), ("detail", "M"), ("category", "T:40"),
        ("coverage", "T:20"), ("url", "T:255"), ("created_at", "T:40"),
    ],
    "复习计划": [
        ("id", "T:64"), ("task_id", "T:64"), ("word", "T:80"), ("first_learned_on", "T:20"),
        ("stage", "I"), ("last_reviewed_on", "T:20"), ("next_review_on", "T:20"),
        ("status", "T:20"), ("created_at", "T:40"), ("updated_at", "T:40"),
    ],
    "说明": [
        ("序号", "I"), ("项目", "T:80"), ("内容", "M"),
    ],
}

# 外键关系: (子表, 子字段, 父表, 父字段, 关系名)
RELS = [
    ("执行实例", "task_id", "任务", "id", "rel_执行_任务"),
    ("执行实例", "conversation_id", "对话", "id", "rel_执行_对话"),
    ("对话消息", "conversation_id", "对话", "id", "rel_消息_对话"),
    ("对话消息", "execution_id", "执行实例", "id", "rel_消息_执行"),
    ("处理结果", "execution_id", "执行实例", "id", "rel_结果_执行"),
    ("信息来源", "execution_id", "执行实例", "id", "rel_来源_执行"),
    ("学习记录", "execution_id", "执行实例", "id", "rel_学习_执行"),
    ("错误日志", "execution_id", "执行实例", "id", "rel_错误_执行"),
    ("执行归档", "execution_id", "执行实例", "id", "rel_归档_执行"),
    ("天气日数据", "execution_id", "执行实例", "id", "rel_天气_执行"),
    ("新闻条目", "execution_id", "执行实例", "id", "rel_新闻_执行"),
    ("历史事件", "execution_id", "执行实例", "id", "rel_历史_执行"),
]

INDEXES = [
    ("idx_执行_task", "执行实例", "task_id"),
    ("idx_执行_conv", "执行实例", "conversation_id"),
    ("idx_执行_time", "执行实例", "scheduled_at"),
    ("idx_执行_status", "执行实例", "status"),
    ("idx_消息_conv", "对话消息", "conversation_id"),
    ("idx_消息_exec", "对话消息", "execution_id"),
    ("idx_结果_exec", "处理结果", "execution_id"),
    ("idx_来源_exec", "信息来源", "execution_id"),
    ("idx_学习_exec", "学习记录", "execution_id"),
    ("idx_学习_word", "学习记录", "word"),
    ("idx_归档_exec", "执行归档", "execution_id"),
]


def ddl_type(t):
    if t == "I":
        return "INTEGER"
    if t.startswith("T:"):
        return "TEXT(%s)" % t.split(":")[1]
    return "MEMO"


def cell(value, typ):
    """按目标字段类型清洗值：去 None、截断超长短文本。"""
    if value is None:
        return None
    if typ == "I":
        try:
            return int(value)
        except Exception:
            return None
    if typ.startswith("T:"):
        n = int(typ.split(":")[1])
        return str(value)[:n]
    return str(value)


NOTES = [
    ("数据来源", "由交付系统运行库 app.db 导出，当前任务为 4 个每日任务：历史上的今天 07:00、每日央视新闻 07:30、合肥每日天气 08:00、考研英语每日10词（艾宾浩斯复习）21:00。"),
    ("表关系", "任务 1—N 执行实例；对话 1—N 对话消息；执行实例 1—N 对话消息/处理结果/信息来源/学习记录/错误日志/执行归档/天气日数据/新闻条目/历史事件。"),
    ("执行实例", "一次调度对应一条执行实例，status 取 success / failed / skipped；attempt 为重试次数。"),
    ("处理结果", "payload_json 为该次执行的结构化结果原文；「记录条数」按单词数组长度统计。"),
    ("学习记录", "每个单词一行，含释义、例句、测验 JSON、掌握状态（status）与反馈。"),
    ("固定对话上下文", "执行时按 conversation_context_limit 只取最近 N 条消息并生成摘要，随执行快照保存于「执行实例.metadata_json」的 context_* 字段。"),
    ("内容依据", "生成内容仅使用适配器已取得的数据（词库、来源），缺失字段如实标注，不编造来源。"),
    ("导出方式", "Access 外部数据 → Excel；或 数据库工具 → 导出；也可用查询 q_执行总览 先筛选再导出。"),
    ("查询示例-任务", "q_按任务统计：任务 × 状态 的执行次数与平均耗时。"),
    ("查询示例-日期", "q_按日期统计：按天汇总执行次数；q_按日期区间查询 支持输入起止日期。"),
    ("查询示例-状态", "q_按状态查询：输入 success / failed / skipped 过滤。"),
    ("查询示例-关联链", "q_执行关联链：一次执行对应的消息、结果、来源、学习记录条数。"),
    ("查询示例-单词", "q_单词掌握情况：按单词汇总出现次数与掌握状态。"),
    ("自动同步", "系统每次任务执行完成后，会把新增/变更的数据自动增量写入本库（任务、执行实例、消息、结果、来源、学习记录、错误日志、执行归档、天气日数据、新闻条目、历史事件、复习计划）。同步失败不影响任务执行，可在运行日志中查看。"),
    ("业务专表", "天气日数据：每次执行的合肥天气结构化投影；新闻条目：每条新闻一行；历史事件：每条历史事件一行；复习计划：艾宾浩斯复习计划（每词一行）。上述四表与执行实例 1—N 关联。"),
    ("同步方式", "以主键 id 比对：库中不存在则新增，存在且 updated_at 变新则更新；只增不删。手动全量重建可运行 tools/sync_access.py --rebuild。"),
    ("验收数据集", "同目录「考研英语单词任务_验收数据集.accdb」保存验收运行的 31 次执行记录，为静态证据，不参与自动同步。"),
]


def main():
    import win32com.client  # 延迟导入：仅真正重建时需要 pywin32，便于复用本文件的表结构定义

    if os.path.exists(OUT):
        os.remove(OUT)
    # 用 DAO 新建空白库：不含任何模板窗体/模块残留
    dao0 = win32com.client.Dispatch("DAO.DBEngine.120")
    fresh = dao0.CreateDatabase(OUT, ";LANGID=0x0409;CP=1252;COUNTRY=0")
    fresh.Close()
    del fresh, dao0

    src = sqlite3.connect(SRC)
    src.row_factory = sqlite3.Row
    cn = pyodbc.connect(DRV, autocommit=False)
    cur = cn.cursor()

    # 清理模板自带的表
    for t in ["USysRegInfo", "ExpParams", "ExpOperators", "ExpFunctions"]:
        try:
            cur.execute("DROP TABLE [%s]" % t)
        except Exception:
            pass

    # 建表 + 主键
    for table, cols in SCHEMA.items():
        body = ", ".join("[%s] %s" % (c, ddl_type(t)) for c, t in cols)
        cur.execute("CREATE TABLE [%s] (%s)" % (table, body))
        cur.execute("CREATE UNIQUE INDEX [pk_%s] ON [%s] ([%s]) WITH PRIMARY" % (table, table, cols[0][0]))
        cn.commit()
    for name, table, col in INDEXES:
        cur.execute("CREATE INDEX [%s] ON [%s] ([%s])" % (name, table, col))
    cn.commit()

    # ------------------------------------------------------------ 导数据
    def insert(table, sqlite_sql, mapping):
        rows = src.execute(sqlite_sql).fetchall()
        cols = [c for c, _ in SCHEMA[table]]
        types = dict(SCHEMA[table])
        placeholders = ",".join("?" * len(cols))
        sql = "INSERT INTO [%s] (%s) VALUES (%s)" % (
            table, ",".join("[%s]" % c for c in cols), placeholders)
        data = []
        for r in rows:
            data.append(tuple(cell(mapping(r, c), types[c]) for c in cols))
        for i in range(0, len(data), 100):
            cur.executemany(sql, data[i:i + 100])
            cn.commit()
        return len(data)

    counts = {}
    counts["任务"] = insert("任务", "SELECT * FROM tasks", lambda r, c: r[c])
    counts["对话"] = insert("对话", "SELECT * FROM conversations", lambda r, c: r[c])
    counts["执行实例"] = insert("执行实例", "SELECT * FROM executions", lambda r, c: r[c])
    counts["对话消息"] = insert("对话消息", "SELECT * FROM messages", lambda r, c: r[c])
    def result_map(r, c):
        if c != "记录条数":
            return r[c]
        try:
            return len(json.loads(r["payload_json"] or "{}").get("data", {}).get("words", []))
        except Exception:
            return 0

    counts["处理结果"] = insert("处理结果", "SELECT * FROM results", result_map)
    counts["信息来源"] = insert("信息来源", "SELECT * FROM sources", lambda r, c: r[c])
    counts["学习记录"] = insert("学习记录", "SELECT * FROM learning_records", lambda r, c: r[c])
    counts["错误日志"] = insert("错误日志", "SELECT * FROM error_logs", lambda r, c: r[c])
    counts["执行归档"] = insert(
        "执行归档",
        """SELECT id,execution_id,task_id,task_name,task_type,scheduled_at,started_at,finished_at,
                  duration_ms,status,attempt,trigger_source,conversation_id,engine,source_count,
                  result_count,learning_count,summary,notes,error_type,error_message,
                  annotated_by,created_at,updated_at FROM execution_records""",
        lambda r, c: r[c])
    counts["天气日数据"] = insert("天气日数据", "SELECT * FROM weather_daily", lambda r, c: r[c])
    counts["新闻条目"] = insert("新闻条目", "SELECT * FROM news_items", lambda r, c: r[c])
    counts["历史事件"] = insert("历史事件", "SELECT * FROM history_events", lambda r, c: r[c])
    counts["复习计划"] = insert("复习计划", "SELECT * FROM word_review_schedule", lambda r, c: r[c])

    # ------------------------------------------------------------ 说明表
    notes = NOTES
    nsql = "INSERT INTO [说明] ([序号],[项目],[内容]) VALUES (?,?,?)"
    for i, (k, v) in enumerate(notes, 1):
        cur.execute(nsql, (i, k, v))
    cn.commit()
    cur.close()
    cn.close()
    print("数据导入完成:", counts)

    # ------------------------------------------------------------ 关系与查询（DAO）
    dao = win32com.client.Dispatch("DAO.DBEngine.120")
    db = dao.OpenDatabase(OUT)
    made, failed = [], []
    for child, cfield, parent, pfield, name in RELS:
        try:
            # 注意：本机 DAO 自动化中 CreateRelation(名称, 主表, 子表)，
            # 且 Fields 的 Name 对应主表字段、ForeignName 对应子表字段。
            rel = db.CreateRelation(name, parent, child)
            f = rel.CreateField(pfield)
            f.ForeignName = cfield
            rel.Fields.Append(f)
            db.Relations.Append(rel)
            made.append(name)
        except Exception as e:
            failed.append((name, str(e)[:90]))
    print("关系建立:", len(made), "失败:", failed)

    queries = {
        "q_执行总览": """
            SELECT e.id AS 执行ID, t.name AS 任务名称, e.scheduled_at AS 计划时间,
                   e.status AS 状态, e.attempt AS 尝试次数, e.duration_ms AS 耗时毫秒,
                   e.conversation_id AS 对话ID
            FROM 执行实例 AS e LEFT JOIN 任务 AS t ON t.id = e.task_id
            ORDER BY e.scheduled_at
        """,
        "q_按任务统计": """
            SELECT t.name AS 任务名称, e.status AS 状态, COUNT(*) AS 执行次数,
                   ROUND(AVG(e.duration_ms), 0) AS 平均耗时毫秒
            FROM 任务 AS t INNER JOIN 执行实例 AS e ON e.task_id = t.id
            GROUP BY t.name, e.status
            ORDER BY t.name, e.status
        """,
        "q_按日期统计": """
            SELECT Left(e.scheduled_at, 10) AS 日期, e.status AS 状态, COUNT(*) AS 执行次数
            FROM 执行实例 AS e
            GROUP BY Left(e.scheduled_at, 10), e.status
            ORDER BY Left(e.scheduled_at, 10), e.status
        """,
        "q_按日期区间查询": """
            PARAMETERS [起始日期] Text ( 10 ), [结束日期] Text ( 10 );
            SELECT e.id AS 执行ID, e.scheduled_at AS 计划时间, e.status AS 状态,
                   e.duration_ms AS 耗时毫秒, e.error AS 错误信息
            FROM 执行实例 AS e
            WHERE e.scheduled_at BETWEEN [起始日期] AND [结束日期]
            ORDER BY e.scheduled_at
        """,
        "q_按状态查询": """
            PARAMETERS [状态] Text ( 20 );
            SELECT e.id AS 执行ID, e.scheduled_at AS 计划时间, e.status AS 状态,
                   e.attempt AS 尝试次数, e.error AS 错误信息
            FROM 执行实例 AS e
            WHERE e.status = [状态]
            ORDER BY e.scheduled_at
        """,
        # 注意：关联子查询在 Access 中遇到 TOP/外部排序会返回 0，故改用分组子表连接
        "q_执行关联链": """
            SELECT e.id AS 执行ID, e.scheduled_at AS 计划时间, e.status AS 状态,
                   IIf(m.c Is Null, 0, m.c) AS 消息数,
                   IIf(r.c Is Null, 0, r.c) AS 结果数,
                   IIf(s.c Is Null, 0, s.c) AS 来源数,
                   IIf(l.c Is Null, 0, l.c) AS 学习记录数,
                   IIf(g.c Is Null, 0, g.c) AS 错误日志数
            FROM ((((执行实例 AS e
                LEFT JOIN (SELECT execution_id, COUNT(*) AS c FROM 对话消息 GROUP BY execution_id) AS m ON m.execution_id = e.id)
                LEFT JOIN (SELECT execution_id, COUNT(*) AS c FROM 处理结果 GROUP BY execution_id) AS r ON r.execution_id = e.id)
                LEFT JOIN (SELECT execution_id, COUNT(*) AS c FROM 信息来源 GROUP BY execution_id) AS s ON s.execution_id = e.id)
                LEFT JOIN (SELECT execution_id, COUNT(*) AS c FROM 学习记录 GROUP BY execution_id) AS l ON l.execution_id = e.id)
                LEFT JOIN (SELECT execution_id, COUNT(*) AS c FROM 错误日志 GROUP BY execution_id) AS g ON g.execution_id = e.id
            ORDER BY e.scheduled_at
        """,
        "q_单词掌握情况": """
            SELECT l.word AS 单词, l.meaning AS 释义, COUNT(*) AS 出现次数,
                   SUM(IIf(l.status = 'correct', 1, 0)) AS 答对次数,
                   SUM(IIf(l.status = 'wrong', 1, 0)) AS 答错次数
            FROM 学习记录 AS l
            GROUP BY l.word, l.meaning
            ORDER BY COUNT(*) DESC, l.word
        """,
        "q_失败与重试": """
            SELECT e.id AS 执行ID, t.name AS 任务名称, e.scheduled_at AS 计划时间,
                   e.status AS 状态, e.attempt AS 尝试次数, e.error AS 错误信息
            FROM 执行实例 AS e LEFT JOIN 任务 AS t ON t.id = e.task_id
            WHERE e.status <> 'success'
            ORDER BY e.scheduled_at
        """,
    }
    q_fail = []
    for name, sql in queries.items():
        try:
            try:
                db.QueryDefs.Delete(name)
            except Exception:
                pass
            db.CreateQueryDef(name, sql)
        except Exception as e:
            q_fail.append((name, str(e)[:120]))

    # 数据库标题（窗口标题栏显示，不再是 "Access Utilities"）
    for prop in ("AppTitle", "Title"):
        try:
            db.Properties(prop).Value = "考研英语单词任务 归档数据库"
        except Exception:
            db.Properties.Append(db.CreateProperty(prop, 10, "考研英语单词任务 归档数据库"))

    db.Close()
    print("查询建立:", len(queries) - len(q_fail), "失败:", q_fail)
    print("文件大小: %.2f MB" % (os.path.getsize(OUT) / 1024 / 1024))
    src.close()


if __name__ == "__main__":
    main()
