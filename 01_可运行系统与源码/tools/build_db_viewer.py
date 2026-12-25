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
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>__TITLE__</title>
<style>
  :root {
    --font: "Noto Sans SC", "Source Han Sans SC", sans-serif;
    --ink: #111a2c; --ink-2: #44526a; --ink-3: #748199;
    --line: rgba(17, 26, 44, 0.08); --line-strong: rgba(17, 26, 44, 0.15);
    --accent: #3468e0; --accent-ink: #1d47ae; --accent-soft: rgba(52, 104, 224, 0.1);
    --glass: linear-gradient(156deg, rgba(255, 255, 255, 0.78) 0%, rgba(255, 255, 255, 0.42) 48%, rgba(255, 255, 255, 0.58) 100%);
    --glass-strong: rgba(255, 255, 255, 0.84);
    --stroke: rgba(255, 255, 255, 0.85); --stroke-soft: rgba(255, 255, 255, 0.55);
    --specular: inset 0 1.5px 0 rgba(255, 255, 255, 0.95);
    --caustic: 0 24px 50px -30px rgba(60, 120, 255, 0.46), 0 10px 24px -18px rgba(12, 22, 40, 0.26);
    --r-26: 26px; --r-22: 22px; --r-16: 16px; --r-13: 13px; --r-12: 12px;
    --ease: cubic-bezier(0.22, 1, 0.36, 1);
  }
  * { box-sizing: border-box; }
  html { height: 100%; font-family: var(--font); -webkit-text-size-adjust: 100%; }
  body {
    margin: 0; min-height: 100dvh; color: var(--ink); font-family: var(--font);
    font-size: 14px; line-height: 1.6; font-variant-numeric: tabular-nums;
    -webkit-font-smoothing: antialiased; -webkit-tap-highlight-color: transparent;
    touch-action: manipulation; user-select: none; overscroll-behavior: contain;
    background:
      radial-gradient(80% 60% at 6% 0%, rgba(120, 172, 255, 0.55), transparent 62%),
      radial-gradient(62% 55% at 100% 0%, rgba(255, 198, 146, 0.48), transparent 60%),
      radial-gradient(72% 60% at 50% 112%, rgba(126, 220, 186, 0.45), transparent 62%),
      linear-gradient(165deg, #e4ebf6 0%, #ebe8ea 46%, #e1eaef 100%);
    background-attachment: fixed;
  }
  header {
    display: grid; grid-template-columns: auto minmax(0, 1fr); align-items: center;
    column-gap: 14px; row-gap: 2px; position: sticky; top: 0; z-index: 20;
    margin: 18px 20px 0; padding: 16px 24px; border-radius: var(--r-26);
    background: var(--glass); border: 1px solid var(--stroke);
    -webkit-backdrop-filter: blur(26px) saturate(165%); backdrop-filter: blur(26px) saturate(165%);
    box-shadow: var(--specular), var(--caustic);
  }
  header::before {
    content: ""; grid-row: 1 / 3; width: 38px; height: 38px; border-radius: 12px; flex: none;
    background:
      radial-gradient(120% 120% at 24% 18%, rgba(255, 255, 255, 0.95) 0%, rgba(255, 255, 255, 0) 42%),
      conic-gradient(from 215deg at 50% 50%, #5d8ef5, #67c9b4, #f3c285, #a99bea, #5d8ef5);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.9), inset 0 -2px 4px rgba(20, 40, 90, 0.18), 0 14px 24px -12px rgba(52, 104, 224, 0.65);
  }
  header h1 { grid-column: 2; margin: 0; font-size: 20px; font-weight: 680; letter-spacing: 0.3px; line-height: 1.35; }
  header .meta { grid-column: 2; margin-top: 2px; color: var(--ink-3); font-size: 12px; letter-spacing: 0.2px; word-break: break-all; }
  .layout {
    display: grid; grid-template-columns: 250px minmax(0, 1fr); gap: 18px; align-items: start;
    padding: 18px 20px max(22px, env(safe-area-inset-bottom));
  }
  nav {
    display: flex; flex-direction: column; gap: 4px; position: sticky; top: 112px;
    max-height: calc(100dvh - 134px); overflow: auto; overscroll-behavior: contain;
    padding: 12px; border-radius: var(--r-26); background: var(--glass);
    border: 1px solid var(--stroke); box-shadow: var(--specular), var(--caustic);
    -webkit-backdrop-filter: blur(26px) saturate(165%); backdrop-filter: blur(26px) saturate(165%);
  }
  nav::before { content: "数据表"; padding: 6px 12px 8px; font-size: 10.5px; letter-spacing: 2.4px; color: var(--ink-3); opacity: 0.9; }
  nav button {
    display: flex; align-items: center; justify-content: space-between; width: 100%; gap: 10px;
    padding: 10px 12px; border: 1px solid transparent; border-radius: var(--r-12);
    background: transparent; cursor: pointer; font: inherit; font-size: 13px; color: var(--ink-2);
    text-align: left; letter-spacing: 0.2px;
    transition: background 0.18s var(--ease), color 0.18s var(--ease), transform 0.16s var(--ease), box-shadow 0.18s var(--ease);
  }
  nav button:hover { background: rgba(255, 255, 255, 0.42); color: var(--ink); }
  nav button:active { transform: scale(0.97); }
  nav button.active {
    color: var(--accent-ink); font-weight: 620;
    background: linear-gradient(180deg, rgba(255, 255, 255, 0.94), rgba(255, 255, 255, 0.56));
    border-color: var(--stroke);
    box-shadow: inset 0 1.5px 0 rgba(255, 255, 255, 0.98), 0 12px 26px -18px rgba(52, 104, 224, 0.55);
  }
  nav .count {
    min-width: 26px; padding: 1px 7px; text-align: center; border-radius: 99px;
    font-size: 11px; color: var(--ink-3); background: rgba(255, 255, 255, 0.42);
    border: 1px solid var(--line); font-variant-numeric: tabular-nums;
  }
  nav button.active .count { color: var(--accent-ink); background: var(--accent-soft); border-color: rgba(52, 104, 224, 0.18); }
  main {
    min-width: 0; padding: 18px; border-radius: var(--r-26); background: var(--glass);
    border: 1px solid var(--stroke); box-shadow: var(--specular), var(--caustic);
    -webkit-backdrop-filter: blur(26px) saturate(165%); backdrop-filter: blur(26px) saturate(165%);
  }
  .toolbar { display: flex; gap: 12px; align-items: center; margin-bottom: 12px; flex-wrap: wrap; }
  .toolbar input {
    flex: 1; min-width: 220px; height: 42px; padding: 0 16px 0 40px; font: inherit; font-size: 16px;
    color: var(--ink); background-color: rgba(255, 255, 255, 0.52);
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='%23748199' stroke-width='1.8' stroke-linecap='round'%3E%3Ccircle cx='11' cy='11' r='6.2'/%3E%3Cpath d='M15.6 15.6 20 20'/%3E%3C/svg%3E");
    background-repeat: no-repeat; background-position: 14px center;
    border: 1px solid var(--stroke-soft); border-radius: var(--r-13); box-shadow: var(--specular); outline: none;
    transition: border-color 0.18s var(--ease), box-shadow 0.18s var(--ease);
  }
  .toolbar input::placeholder { color: var(--ink-3); }
  .toolbar input:hover { border-color: var(--line-strong); }
  .toolbar input:focus { border-color: rgba(52, 104, 224, 0.45); box-shadow: var(--specular), 0 0 0 4px var(--accent-soft); }
  .toolbar .hint { color: var(--ink-3); font-size: 12px; letter-spacing: 0.3px; white-space: nowrap; font-variant-numeric: tabular-nums; }
  .wrap {
    overflow: auto; overscroll-behavior: contain; max-height: calc(100dvh - 268px);
    border: 1px solid var(--line); border-radius: var(--r-16); background: rgba(255, 255, 255, 0.24);
  }
  table { border-collapse: separate; border-spacing: 0; width: max-content; min-width: 100%; font-size: 12.5px; }
  th, td { padding: 10px 13px; text-align: left; vertical-align: top; border-bottom: 1px solid var(--line); }
  th {
    position: sticky; top: 0; z-index: 2; white-space: nowrap; font-size: 11.5px; font-weight: 600;
    letter-spacing: 0.5px; color: var(--ink-3); background: rgba(244, 248, 255, 0.94);
    -webkit-backdrop-filter: blur(18px); backdrop-filter: blur(18px);
  }
  td { max-width: 420px; word-break: break-word; color: var(--ink-2); line-height: 1.55; user-select: text; }
  td.num { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
  tbody tr:last-child td { border-bottom: 0; }
  tbody tr:hover td { background: rgba(255, 255, 255, 0.5); }
  td.null { color: var(--ink-3); opacity: 0.55; font-style: italic; }
  .empty { padding: 44px; text-align: center; color: var(--ink-3); }
  .wrap::-webkit-scrollbar, nav::-webkit-scrollbar { width: 10px; height: 10px; }
  .wrap::-webkit-scrollbar-thumb, nav::-webkit-scrollbar-thumb { border-radius: 99px; border: 3px solid transparent; background-clip: content-box; background-color: var(--line-strong); }
  nav::-webkit-scrollbar-thumb { background-color: rgba(255, 255, 255, 0.6); }
  :focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  ::selection { background: rgba(52, 104, 224, 0.22); }
  @media (max-width: 860px) {
    header { margin: 10px 10px 0; padding: 13px 16px; border-radius: 22px; }
    header h1 { font-size: 17px; }
    .layout { grid-template-columns: minmax(0, 1fr); gap: 12px; padding: 12px 10px max(18px, env(safe-area-inset-bottom)); }
    nav { position: static; max-height: 224px; padding: 10px; border-radius: 22px; }
    main { padding: 14px; border-radius: 22px; }
    .wrap { max-height: none; }
    th, td { padding: 9px 11px; }
    .toolbar input { min-width: 140px; }
  }
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { animation-duration: 0.001s !important; transition-duration: 0.001s !important; scroll-behavior: auto !important; }
  }
</style>
</head>
<body class="desktop-workbench">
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
