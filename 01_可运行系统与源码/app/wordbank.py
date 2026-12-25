"""英语单词词库：读取本地 Access 六表词库（英语单词词库.accdb）。

词库文件位于「项目根目录/02_数据库与配置/Access版/英语单词词库.accdb」，
一个 Access 库包含 6 张表：高考英语词库、专升本英语词库、四级词库、
六级词库、考研词库、词汇总表。所有表字段一致，统一映射为前端与适配器
使用的标准词条结构。

为减少重复打开 Access 的开销，按 (文件路径, 修改时间, 表名) 缓存词条；
修改词库文件后缓存自动失效。
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import BASE_DIR, CONFIG

DRIVER = "Microsoft Access Driver (*.mdb, *.accdb)"
DEFAULT_FILENAME = "英语单词词库.accdb"

BANK_DEFS: List[Dict[str, Any]] = [
    {
        "table": "高考英语词库",
        "label": "高考英语词库",
        "short": "高考",
        "description": "教育部课标 3500 词表，配音标与中文释义，适合高中与基础巩固。",
        "source": "pluto0x0/word3500 (MIT)",
        "accent": "blue",
    },
    {
        "table": "专升本英语词库",
        "label": "专升本英语词库",
        "short": "专升本",
        "description": "成人高考专升本英语大纲词汇，含词性、释义与考点备注。",
        "source": "kk0067/wordstep",
        "accent": "teal",
    },
    {
        "table": "四级词库",
        "label": "四级词库",
        "short": "CET-4",
        "description": "大学英语四级大纲词汇（2016），含真题例句与词频。",
        "source": "exam-data/CETVocabulary",
        "accent": "green",
    },
    {
        "table": "六级词库",
        "label": "六级词库",
        "short": "CET-6",
        "description": "大学英语六级大纲词汇（2016），含真题例句与词频。",
        "source": "exam-data/CETVocabulary",
        "accent": "amber",
    },
    {
        "table": "考研词库",
        "label": "考研词库",
        "short": "考研",
        "description": "全国硕士研究生招生考试英语大纲词汇，含真题例句与词频。",
        "source": "exam-data/NETEMVocabulary",
        "accent": "purple",
    },
    {
        "table": "词汇总表",
        "label": "词汇总表",
        "short": "总表",
        "description": "以上五库去重合并的总词库，标注每个词覆盖的考试类别。",
        "source": "五库去重合并",
        "accent": "rose",
    },
]

BANK_BY_TABLE: Dict[str, Dict[str, Any]] = {b["table"]: b for b in BANK_DEFS}

_COLUMNS = ["序号", "单词", "音标", "词性", "释义", "例句", "例句翻译", "词频", "所属词库", "备注", "数据来源"]
_CACHE: Dict[Any, List[Dict[str, Any]]] = {}
_LOCK = threading.RLock()


def wordbank_path() -> Path:
    """返回本地 Access 词库文件路径，支持配置覆盖。"""
    override = str(CONFIG.get("wordbank_access_path") or "").strip()
    if override:
        p = Path(override)
        return p if p.is_absolute() else BASE_DIR / p
    return BASE_DIR.parent / "02_数据库与配置/Access版" / DEFAULT_FILENAME


def is_valid_table(table: str) -> bool:
    return table in BANK_BY_TABLE


def _cache_key(path: Path, mtime: float, table: str):
    return (str(path), mtime, table)


def _normalize(row: tuple) -> Optional[Dict[str, Any]]:
    (
        seq, word, phonetic, pos, meaning, example, example_translation,
        frequency, bank, note, source,
    ) = row
    word = str(word or "").strip()
    if not word:
        return None
    try:
        freq = int(frequency) if frequency is not None and str(frequency).strip() != "" else None
    except (TypeError, ValueError):
        freq = None
    return {
        "seq": seq,
        "word": word,
        "phonetic": str(phonetic or "").strip(),
        "pos": str(pos or "").strip(),
        "meaning": str(meaning or "").strip(),
        "example": str(example or "").strip(),
        "example_translation": str(example_translation or "").strip(),
        "frequency": freq,
        "bank": str(bank or "").strip(),
        "note": str(note or "").strip(),
        "source": str(source or "").strip(),
    }


def read_bank(table: str, refresh: bool = False) -> List[Dict[str, Any]]:
    """读取指定词库表全部词条（按单词去重，保留首次出现）。"""
    if not is_valid_table(table):
        raise ValueError(f"未知词库表：{table}")
    path = wordbank_path()
    if not path.exists():
        raise FileNotFoundError(f"本地词库文件不存在：{path}")
    try:
        mtime = path.stat().st_mtime
    except OSError as exc:
        raise FileNotFoundError(f"无法读取词库文件：{path}") from exc
    key = _cache_key(path, mtime, table)
    with _LOCK:
        if not refresh and key in _CACHE:
            return _CACHE[key]
        try:
            import pyodbc
        except ImportError as exc:
            raise RuntimeError("缺少 Access 读取组件 pyodbc，请使用项目自带运行环境启动服务") from exc
        cn = pyodbc.connect(f"DRIVER={{{DRIVER}}};DBQ={path};", timeout=15)
        try:
            cur = cn.cursor()
            cols = ",".join(f"[{c}]" for c in _COLUMNS)
            rows = cur.execute(f"SELECT {cols} FROM [{table}]").fetchall()
        finally:
            cn.close()
        items: List[Dict[str, Any]] = []
        seen = set()
        for row in rows:
            it = _normalize(row)
            if it and it["word"] not in seen:
                seen.add(it["word"])
                items.append(it)
        # key 已包含文件修改时间，文件变化后旧缓存自然失效
        if len(_CACHE) > 32:
            _CACHE.clear()
        _CACHE[key] = items
        return items


def get_bank_map(table: str) -> Dict[str, Dict[str, Any]]:
    """返回 {单词: 词条} 映射，便于复习词快速补全音标/释义/例句。"""
    return {it["word"]: it for it in read_bank(table)}


def list_banks() -> List[Dict[str, Any]]:
    """列出 6 张词库表及其词数、来源与可用性。"""
    path = wordbank_path()
    exists = path.exists()
    result: List[Dict[str, Any]] = []
    for meta in BANK_DEFS:
        item = dict(meta)
        item["path"] = str(path)
        item["file_exists"] = exists
        item["count"] = 0
        item["available"] = False
        item["error"] = ""
        if exists:
            try:
                item["count"] = len(read_bank(meta["table"]))
                item["available"] = item["count"] > 0
            except Exception as exc:
                item["error"] = f"{type(exc).__name__}: {exc}"
        result.append(item)
    return result


def bank_meta(table: str) -> Dict[str, Any]:
    return dict(BANK_BY_TABLE.get(table, {
        "table": table, "label": table, "short": table,
        "description": "", "source": "", "accent": "blue",
    }))
