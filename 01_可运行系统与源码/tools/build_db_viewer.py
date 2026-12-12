# -*- coding: utf-8 -*-
"""生成单文件网页版数据库查看器。

- SQLite 源：读取 data/app.db 的全部业务表（自动排除 FTS 影子表）
- Access 源：经 pyodbc 读取归档库表
- 输出为单个自包含 HTML：内嵌数据，可离线双击打开，无需服务器与网络

用法：
    python tools/build_db_viewer.py --source sqlite --db data/app.db \
        --out ..\\数据库查看器.html --title "毕业设计数据库查看器"
    python tools/build_db_viewer.py --source accdb \
        --accdb "..\\02_数据库与配置\\Access版\\考研英语单词任务_归档数据库.accdb" \
        --out ..\\归档数据库.html --title "归档数据库"
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SKIP_PREFIX = ("sqlite_", "execution_record_fts")


def _cell(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, (bytes, bytearray)):
        return "<binary %d bytes>" % len(value)
    text = str(value)
    return text if len(text) <= 20000 else text[:20000] + "…"


def load_sqlite(db_path: Path) -> List[Dict[str, Any]]:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    names = [
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
        if not r[0].startswith(SKIP_PREFIX) and "_fts_" not in r[0]
    ]
    tables = []
    for name in names:
        cur = conn.execute('SELECT * FROM "%s"' % name)
        columns = [d[0] for d in cur.description]
        rows = [[_cell(v) for v in row] for row in cur.fetchall()]
        tables.append({"name": name, "columns": columns, "rows": rows})
    conn.close()
    return tables


def load_accdb(accdb_path: Path) -> List[Dict[str, Any]]:
    import pyodbc

    from app.access_sync import DRIVER, TABLES

    conn = pyodbc.connect("DRIVER=%s;DBQ=%s;" % (DRIVER, str(accdb_path)), timeout=10)
    cur = conn.cursor()
    order = list(TABLES.keys()) + ["说明"]
    tables = []
    for name in order:
        try:
            cur.execute("SELECT * FROM [%s]" % name)
        except Exception:
            continue
        columns = [d[0] for d in cur.description]
        rows = [[_cell(v) for v in row] for row in cur.fetchall()]
        tables.append({"name": name, "columns": columns, "rows": rows})
    conn.close()
    return tables


TEMPLATE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root { --bg:#f5f7fb; --panel:#fff; --line:#e3e8f0; --ink:#1f2937; --muted:#6b7280; --accent:#2f6fed; }
  * { box-sizing:border-box; }
  body { margin:0; font:14px/1.6 "Microsoft YaHei","Segoe UI",system-ui,sans-serif; color:var(--ink); background:var(--bg); }
  header { padding:18px 24px; background:#fff; border-bottom:1px solid var(--line); position:sticky; top:0; z-index:10; }
  header h1 { margin:0 0 4px; font-size:18px; }
  header .meta { color:var(--muted); font-size:12px; }
  .layout { display:flex; align-items:flex-start; gap:16px; padding:16px; }
  nav { width:230px; flex:0 0 230px; background:var(--panel); border:1px solid var(--line); border-radius:10px; padding:8px; position:sticky; top:86px; max-height:calc(100vh - 110px); overflow:auto; }
  nav button { display:flex; justify-content:space-between; width:100%; gap:8px; padding:8px 10px; border:0; background:transparent; border-radius:8px; cursor:pointer; font:inherit; color:var(--ink); text-align:left; }
  nav button:hover { background:#eef3ff; }
  nav button.active { background:#e4edff; color:var(--accent); font-weight:600; }
  nav .count { color:var(--muted); font-size:12px; }
  main { flex:1; min-width:0; background:var(--panel); border:1px solid var(--line); border-radius:10px; padding:14px 16px 20px; }
  .toolbar { display:flex; gap:10px; align-items:center; margin-bottom:10px; flex-wrap:wrap; }
  .toolbar input { flex:1; min-width:200px; padding:7px 10px; border:1px solid var(--line); border-radius:8px; font:inherit; }
  .toolbar .hint { color:var(--muted); font-size:12px; }
  .wrap { overflow:auto; max-height:calc(100vh - 210px); border:1px solid var(--line); border-radius:8px; }
  table { border-collapse:collapse; width:100%; font-size:12.5px; }
  th, td { border-bottom:1px solid var(--line); padding:6px 9px; text-align:left; vertical-align:top; }
  th { background:#f0f4fb; position:sticky; top:0; white-space:nowrap; font-weight:600; }
  td { max-width:420px; word-break:break-all; }
  td.num { text-align:right; white-space:nowrap; }
  tr:hover td { background:#f7faff; }
  td.null { color:#b6bcc8; }
  .empty { padding:40px; text-align:center; color:var(--muted); }
</style>
</head>
<body>
<header>
  <h1>__TITLE__</h1>
  <div class="meta">数据源：__SOURCE__ ｜ 生成时间：__GENERATED__ ｜ 共 __TABLECOUNT__ 张表</div>
</header>
<div class="layout">
  <nav id="nav"></nav>
  <main>
    <div class="toolbar">
      <input id="q" placeholder="在当前表中搜索…" autocomplete="off">
      <span class="hint" id="hint"></span>
    </div>
    <div class="wrap"><table id="grid"></table></div>
  </main>
</div>
<script id="payload" type="application/json">__DATA__</script>
<script>
const DATA = JSON.parse(document.getElementById('payload').textContent);
const nav = document.getElementById('nav');
const grid = document.getElementById('grid');
const q = document.getElementById('q');
const hint = document.getElementById('hint');
let current = 0;

function renderNav() {
  nav.innerHTML = '';
  DATA.tables.forEach((t, i) => {
    const b = document.createElement('button');
    b.innerHTML = `<span>${t.name}</span><span class="count">${t.rows.length}</span>`;
    if (i === current) b.className = 'active';
    b.onclick = () => { current = i; q.value = ''; renderNav(); renderTable(); };
    nav.appendChild(b);
  });
}

function renderTable() {
  const t = DATA.tables[current];
  const keyword = q.value.trim().toLowerCase();
  const rows = keyword
    ? t.rows.filter(r => r.some(c => c !== null && String(c).toLowerCase().includes(keyword)))
    : t.rows;
  const head = '<thead><tr>' + t.columns.map(c => `<th>${c}</th>`).join('') + '</tr></thead>';
  const body = rows.map(r => '<tr>' + r.map((c, i) => {
    if (c === null) return '<td class="null">NULL</td>';
    const numeric = typeof c === 'number' || String(c).trim() !== '' && !isNaN(Number(c)) && String(c).trim().length < 12;
    const text = String(c).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
    return `<td class="${numeric ? 'num' : ''}">${text}</td>`;
  }).join('') + '</tr>').join('');
  grid.innerHTML = head + '<tbody>' + body + '</tbody>';
  hint.textContent = `${rows.length} / ${t.rows.length} 行 ｜ ${t.columns.length} 列`;
}
q.addEventListener('input', renderTable);
renderNav(); renderTable();
</script>
</body>
</html>
"""


def build(source: str, path: Path, out: Path, title: str) -> None:
    tables = load_sqlite(path) if source == "sqlite" else load_accdb(path)
    payload = json.dumps(
        {"title": title, "source": str(path), "tables": tables}, ensure_ascii=False
    ).replace("</", "<\\/")
    html = (
        TEMPLATE.replace("__TITLE__", title)
        .replace("__SOURCE__", str(path))
        .replace("__GENERATED__", datetime.now().strftime("%Y-%m-%d %H:%M"))
        .replace("__TABLECOUNT__", str(len(tables)))
        .replace("__DATA__", payload)
    )
    out.write_text(html, encoding="utf-8")
    total = sum(len(t["rows"]) for t in tables)
    print(f"{out}  ({len(tables)} 表 / {total} 行 / {out.stat().st_size/1024:.0f} KB)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["sqlite", "accdb"], default="sqlite")
    ap.add_argument("--db", default=str(ROOT / "data" / "app.db"))
    ap.add_argument("--accdb", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--title", default="数据库查看器")
    args = ap.parse_args()

    if args.source == "sqlite":
        build("sqlite", Path(args.db), Path(args.out), args.title)
    else:
        if not args.accdb:
            raise SystemExit("--source accdb 时必须提供 --accdb")
        build("accdb", Path(args.accdb), Path(args.out), args.title)


if __name__ == "__main__":
    main()
