"""系统内部通用数据结构。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class SourceItem:
    kind: str
    title: str = ""
    url: str = ""
    published_at: str = ""
    raw: Dict[str, Any] = field(default_factory=dict)


@dataclass
class AdapterResult:
    """适配器统一返回结构：只承载已取得的事实，不负责编造。"""

    title: str
    data: Dict[str, Any]
    sources: List[SourceItem] = field(default_factory=list)
    missing_fields: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class EnhancedResult:
    markdown: str
    summary: str
    tips: List[str] = field(default_factory=list)
    engine: str = "local_template"
    warnings: List[str] = field(default_factory=list)
