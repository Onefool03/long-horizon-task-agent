"""可配置任务模板：新增任务类型只需在此登记并实现适配器。"""
from __future__ import annotations

from typing import Any, Dict

TASK_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "news": {
        "label": "新闻跟踪",
        "description": "按时获取新闻、去重并生成带来源、发布时间和原文链接的简报。",
        "default_instruction": "获取今日新闻，去重后生成简报，并注明来源、发布时间和原文链接。",
        "default_source_config": {
            "source": "mock",
            "topic": "校园科技",
            "max_items": 4,
            "lookback_days": 7,
        },
        "default_time": "07:30",
    },
    "weather": {
        "label": "天气查询",
        "description": "按指定城市和日期查询天气，展示温度、降水、更新时间并生成出行提示。",
        "default_instruction": "查询指定城市当日天气，给出温度、降水、更新时间和出行提示。",
        "default_source_config": {
            "source": "mock",
            "city": "北京",
            "date_mode": "today",
        },
        "default_time": "08:00",
    },
    "english": {
        "label": "英语单词",
        "description": "每日新学固定数量单词，并按艾宾浩斯记忆曲线（1/2/4/7/15/30 天）自动安排复习。",
        "default_instruction": "按艾宾浩斯记忆曲线推送今日新学单词与到期复习单词，附释义、例句与测验。",
        "default_source_config": {
            "source": "word_bank",
            "source_file": "data/word_bank.json",
            "mode": "ebbinghaus",
            "new_word_count": 10,
            "review_limit": 120,
            "intervals": [1, 2, 4, 7, 15, 30],
            "quiz": True,
        },
        "default_time": "21:00",
    },
    "history": {
        "label": "历史上的今天",
        "description": "取当天月日对应的历史事件，含年份、事件与简述，未收录日期按策略回退并如实标注。",
        "default_instruction": "查询今天的历史事件，列出来源与年份，并给出简要背景说明。",
        "default_source_config": {
            "source": "fixture",
            "fixture_file": "data/history_fixture.json",
            "max_items": 3,
            "fallback": "nearest",
        },
        "default_time": "07:00",
    },
    "homework": {
        "label": "群内作业检查",
        "description": "检查新增教师消息，提取课程、作业内容和截止时间并保留原消息关联。",
        "default_instruction": "检查群内新增教师消息，提取作业清单并标注缺失字段。",
        "default_source_config": {
            "source": "import",
            "source_file": "data/group_messages.json",
            "teacher_names": ["王老师", "李老师", "张老师"],
        },
        "default_time": "19:30",
    },
}


def template_for(task_type: str) -> Dict[str, Any]:
    if task_type not in TASK_TEMPLATES:
        raise ValueError(f"未知任务类型: {task_type}")
    return TASK_TEMPLATES[task_type]
