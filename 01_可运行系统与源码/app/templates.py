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
    "science": {
        "label": "每日科普",
        "description": "按当天月内日号取一条科普常识，含标题、类别与简要讲解，未收录日号如实标注。",
        "default_instruction": "取今日科普常识一条，给出标题、类别与简要讲解，并注明数据来源。",
        "default_source_config": {
            "source": "fixture",
            "fixture_file": "data/science_fixture.json",
        },
        "default_time": "08:00",
    },
    "trivia": {
        "label": "每日冷知识",
        "description": "按当天月内日号取一条趣味冷知识，风格偏趣味/反差/冷门，未收录日号如实标注。",
        "default_instruction": "取今日冷知识一条，给出标题、类别与简要讲解，并注明数据来源。",
        "default_source_config": {
            "source": "fixture",
            "fixture_file": "data/trivia_fixture.json",
        },
        "default_time": "08:00",
    },
    "exchange": {
        "label": "人民币汇率速览",
        "description": "以人民币（CNY）为固定基准，查询可切换的目标币种参考汇率，注明参考日期与来源。",
        "default_instruction": "以人民币（CNY）为固定基准获取所选目标币种的最新参考汇率，注明日期与数据来源。",
        "default_source_config": {
            "source": "https://api.frankfurter.dev/v1/latest",
            "base": "CNY",
            "symbols": ["USD", "EUR", "JPY", "GBP", "HKD"],
            "timeout_seconds": 15,
        },
        "default_time": "08:30",
    },
    "sports": {
        "label": "五大联赛赛事速览",
        "description": "通过 ESPN 公开接口查询英超、西甲、NBA、中超等所选联赛的赛程、比分与比赛状态。",
        "default_instruction": "获取所选联赛的当日赛程与比分，注明比赛时间、状态与数据来源。",
        "default_source_config": {
            "source": "https://site.api.espn.com/apis/site/v2/sports",
            "leagues": ["eng.1", "esp.1", "nba", "chn.1"],
            "max_items_per_league": 5,
            "timeout_seconds": 15,
        },
        "default_time": "08:30",
    },
    "todo": {
        "label": "每日待办提醒",
        "description": "通过 DSH『查看QQ、微信、钉钉』只读技能采集聊天中的待办、截止时间与作业通知，生成可勾选完成的每日待办清单。",
        "default_instruction": "只读查看当前电脑可见的 QQ、微信、钉钉 会话，提取与当前登录账号有关的待办、截止时间和作业提交要求，按来源标注并给出可交互的待办清单。",
        "default_source_config": {
            "source": "dsbridge",
            "dsh_bridge": "tools/dsh_chat_review_bridge.py",
            "bridge_timeout_seconds": 45,
            "include_kinds": ["todo", "deadline", "homework"],
        },
        "default_time": "20:00",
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
