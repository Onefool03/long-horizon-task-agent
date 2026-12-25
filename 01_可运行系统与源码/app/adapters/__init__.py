"""适配器包：导入即完成注册。"""
from .base import ExecutionContext, registry  # noqa: F401
from . import english, exchange, history, homework, news, science, sports, todo, trivia, weather  # noqa: F401

__all__ = ["registry", "ExecutionContext"]
