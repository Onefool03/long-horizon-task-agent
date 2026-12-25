"""演示与验收共用的任务定义：历史上的今天、国内要闻、合肥天气、考研英语每日 10 词。

前三个在线任务均使用真实公开接口（api.brtl.cn 中文历史 / 中国新闻网 RSS / Open-Meteo），
接口失败时如实报错，不编造内容；英语任务保持本地词库 + 艾宾浩斯复习。
"""
from __future__ import annotations

from datetime import date
from typing import Dict, List

from app.db import Database
from app.service import create_task, list_tasks
from app.timeutil import fmt, now

# 英语任务的提示词：作为 instruction 存入任务，API 模式下由内容引擎作为 system prompt 执行。
WORDS_PROMPT = """# 角色
你是「考研英语每日词汇教练」，熟悉考研英语大纲词汇（约 5500 词）与近 20 年真题高频词。

# 任务
为 {date} 生成当日学习材料：新学 10 个单词，并完成当日到期的艾宾浩斯复习。

# 每日数量
- 新学：严格 10 个
- 复习：当日到期词全部复习（单日上限 40 个，超出的顺延并在结果中说明）

# 艾宾浩斯复习节点
- 新词当天记为新学，之后在第 1、2、4、7、15、30 天各复习一次，共 6 次
- 每次复习完成后，下一次复习日 = 本次复习日 + 对应间隔
- 完成 6 次复习即视为已掌握，不再进入复习队列

# 输入数据（由系统注入，均来自真实记录）
- date：当天日期
- new_words：今日新词，含 word / meaning / example / quiz
- review_words：今日到期复习词，含 stage（第几次复习）、first_learned_on、due_on、late_days
- intervals：复习间隔天数
- 字段缺失时按空处理并如实注明，不得虚构

# 输出要求
1. 新词逐条给出：拼写、音标（不确定写「音标待核」）、词性、考研义项、常见搭配、例句及译文、不超过 30 字的记忆提示
2. 复习词逐条给出：拼写、首学日期、当前是第几次复习、词义自测提示，答案统一放在「复习答案」区
3. 不推送任何已学单词；新词与复习词不得重复
4. 只输出今日内容，不写前言与总结"""


def _daily(name: str, task_type: str, hhmm: str, source_config: Dict, instruction: str) -> Dict:
    return {
        "name": name,
        "type": task_type,
        "instruction": instruction,
        "time_of_day": hhmm,
        "repeat_type": "daily",
        "start_date": date.today().isoformat(),
        "end_date": "2099-12-31",
        "conversation_mode": "fixed",
        "delivery": "conversation",
        "misfire_policy": "merge",
        "max_retries": 2,
        "timeout_seconds": 30,
        "source_config": source_config,
    }


DEMO_TASKS: List[Dict] = [
    {
        "key": "history_today",
        "note": "每天 07:00 调用 api.brtl.cn 真实中文历史接口，取当天的历史事件并保留接口来源",
        "payload": _daily(
            "历史上的今天",
            "history",
            "07:00",
            {
                "source": "https://api.brtl.cn/api/history",
                "max_items": 3,
                "timeout_seconds": 15,
            },
            "调用 api.brtl.cn 真实中文历史接口获取当天历史事件，保留年份、事件原文与来源链接；接口失败时如实提示，不编造。",
        ),
    },
    {
        "key": "cctv_news_daily",
        "note": "每天 07:30 从中国新闻网即时新闻 RSS 获取真实国内要闻，带来源与原文链接",
        "payload": _daily(
            "每日国内要闻",
            "news",
            "07:30",
            {
                "source": "https://www.chinanews.com.cn/rss/scroll-news.xml",
                "topic": "国内要闻",
                "max_items": 5,
                "lookback_days": 0,
                "timeout_seconds": 15,
            },
            "从中国新闻网即时新闻 RSS 获取真实国内要闻，保留标题、来源、发布时间与原文链接；接口失败时如实提示，不编造。",
        ),
    },
    {
        "key": "hefei_weather_daily",
        "note": "每天 08:00 调用 Open-Meteo 真实天气接口查询合肥当日天气并生成出行提示",
        "payload": _daily(
            "合肥每日天气",
            "weather",
            "08:00",
            {
                "source": "https://api.open-meteo.com/v1/forecast",
                "city": "合肥",
                "latitude": 31.8206,
                "longitude": 117.2272,
                "timezone": "Asia/Shanghai",
                "mode": "forecast",
                "timeout_seconds": 15,
            },
            "调用 Open-Meteo 真实天气接口获取合肥当日温度、降水、湿度、风力与实况更新时间，并生成出行提示；接口失败时如实提示，不编造。",
        ),
    },
    {
        "key": "english_daily_words",
        "note": "每天 21:00 新学 10 个考研单词，并按艾宾浩斯曲线复习到期单词",
        "payload": _daily(
            "英语单词",
            "english",
            "21:00",
            {
                "source": "word_bank",
                "source_file": "data/word_bank.json",
                "mode": "ebbinghaus",
                "new_word_count": 10,
                "review_limit": 120,
                "intervals": [1, 2, 4, 7, 15, 30],
                "quiz": True,
            },
            WORDS_PROMPT,
        ),
    },
]


def create_demo_tasks(db: Database) -> Dict[str, dict]:
    created = {}
    existing = {t["name"] for t in list_tasks(db)}
    for item in DEMO_TASKS:
        name = item["payload"]["name"]
        if name in existing:
            continue
        created[item["key"]] = create_task(db, item["payload"])
    return created
