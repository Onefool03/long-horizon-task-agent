-- 可选：执行记录全文索引（需要 SQLite 编译时启用 FTS5）
-- 由 app/db.py::Database._init_fts 在应用启动时自动尝试创建，一般无需手工执行。
-- 若 trigram 分词不可用，运行时会自动回退到默认 unicode61 分词或完全禁用；
-- 无论是否创建成功，/api/records 的关键词检索都由 search_text LIKE 保证可用。

CREATE VIRTUAL TABLE IF NOT EXISTS execution_record_fts USING fts5(
    record_id UNINDEXED,
    content,
    tokenize='trigram'
);

-- 若 trigram 不可用，改用：
-- CREATE VIRTUAL TABLE IF NOT EXISTS execution_record_fts USING fts5(record_id UNINDEXED, content);
