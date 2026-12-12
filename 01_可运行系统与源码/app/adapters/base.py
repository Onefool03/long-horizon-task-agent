"""数据适配器统一接口。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from ..db import Database
    from ..models import AdapterResult


@dataclass
class ExecutionContext:
    execution_id: str
    task_id: str
    scheduled_at: datetime
    db: "Database"


class BaseAdapter(ABC):
    type_name: str = "base"

    @abstractmethod
    def fetch(self, task: dict, context: ExecutionContext) -> "AdapterResult":
        """只返回已取得的数据与来源；不足字段放入 missing_fields。"""


class AdapterRegistry:
    def __init__(self) -> None:
        self._items: dict[str, BaseAdapter] = {}

    def register(self, adapter: BaseAdapter) -> None:
        self._items[adapter.type_name] = adapter

    def get(self, task_type: str) -> BaseAdapter:
        if task_type not in self._items:
            raise ValueError(f"未注册的任务类型适配器: {task_type}")
        return self._items[task_type]

    def types(self) -> list[str]:
        return sorted(self._items)


registry = AdapterRegistry()
