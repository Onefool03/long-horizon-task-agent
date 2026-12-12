"""内容处理层：本地模板（默认）或 OpenAI 兼容大模型接口。

设计原则：只根据适配器已经取得的数据生成文本；字段缺失时如实提示，不编造。
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List

import httpx

from .config import CONFIG
from .models import AdapterResult, EnhancedResult
from .templates import TASK_TEMPLATES
from .timeutil import fmt


class LLMProcessor:
    def __init__(self) -> None:
        cfg = CONFIG.get("llm", {})
        self.mode = cfg.get("mode", "local")
        self.api_base = cfg.get("api_base", "https://api.deepseek.com/v1")
        self.model = cfg.get("model", "deepseek-chat")
        self.timeout = float(cfg.get("timeout_seconds", 20))

    def enhance(self, result: AdapterResult, task: dict, scheduled_at: Any) -> EnhancedResult:
        warnings: List[str] = []
        if self.mode == "api" and os.getenv("LLM_API_KEY"):
            try:
                return self._call_api(result, task, scheduled_at)
            except Exception as exc:  # 真实接口失败时降级，不伪造数据
                warnings.append(f"大模型接口调用失败，已降级为本地模板：{type(exc).__name__}")
        elif self.mode == "api" and not os.getenv("LLM_API_KEY"):
            warnings.append("LLM_MODE=api 但未设置 LLM_API_KEY，已使用本地模板。")

        markdown = self._local_markdown(result, task, scheduled_at)
        if (task.get("instruction") or "").strip():
            markdown += "\n\n> 提示词已记录于任务的 instruction 字段；当前为本地模板引擎，未调用大模型执行该提示词。设置 LLM_MODE=api 并提供 LLM_API_KEY 后将按提示词生成。\n"
        summary = self._local_summary(result, task)
        tips = self._local_tips(result, task)
        return EnhancedResult(
            markdown=markdown,
            summary=summary,
            tips=tips,
            engine="local_template",
            warnings=warnings,
        )

    def _local_markdown(self, result: AdapterResult, task: dict, scheduled_at: Any) -> str:
        task_type = task.get("type", "")
        stamp = fmt(scheduled_at)
        lines = [
            f"## {result.title}",
            "",
            f"- 任务：{task.get('name', '')}（{TASK_TEMPLATES.get(task_type, {}).get('label', task_type)}）",
            f"- 计划时刻：{stamp}",
            "",
        ]

        if task_type == "news":
            items = result.data.get("items", [])
            lines.append(f"本次共取得 {len(items)} 条新增新闻。")
            lines.append("")
            for idx, item in enumerate(items, 1):
                lines += [
                    f"### {idx}. {item['title']}",
                    "",
                    f"- 来源：{item['publisher']}",
                    f"- 发布时间：{item['published_at']}",
                    f"- 原文链接：{item['url']}",
                    "",
                ]
        elif task_type == "weather":
            d = result.data
            lines += [
                "| 项目 | 结果 |",
                "| --- | --- |",
                f"| 城市 | {d.get('city', '')} |",
                f"| 日期 | {d.get('date', '')} |",
                f"| 天气 | {d.get('condition', '')} |",
                f"| 气温 | {d.get('temp_min', '')} ~ {d.get('temp_max', '')} ℃ |",
                f"| 降水量 | {d.get('precipitation_mm', '')} mm |",
                f"| 湿度 | {d.get('humidity', '')}% |",
                f"| 风力 | {d.get('wind', '')} |",
                f"| 数据更新时间 | {d.get('update_time', '')} |",
                "",
            ]
        elif task_type == "english":
            d = result.data
            if "new_words" in d or "review_words" in d:
                new_words = d.get("new_words", [])
                reviews = d.get("review_words", [])
                intervals = d.get("intervals") or []
                lines += [
                    f"今日新学 **{len(new_words)}** 词 ｜ 今日复习 **{len(reviews)}** 词（艾宾浩斯记忆曲线）",
                    "",
                    f"- 复习间隔（天）：{' / '.join(str(i) for i in intervals) if intervals else '1/2/4/7/15/30'}",
                    f"- 词库进度：已进入计划 {d.get('learned_total', 0)} / {d.get('bank_total', 0)} 词",
                    "",
                    "### 一、今日新学",
                    "",
                ]
                if not new_words:
                    lines += ["- 词库中已无未学单词，今日只做复习。", ""]
                for idx, w in enumerate(new_words, 1):
                    lines += [
                        f"**{idx}. {w['word']}**",
                        "",
                        f"- 释义：{w['meaning']}",
                        f"- 例句：{w['example']}",
                    ]
                    quiz = w.get("quiz") or {}
                    if quiz:
                        lines.append("- 小测：" + quiz.get("question", ""))
                        for opt in quiz.get("options", []):
                            lines.append(f"  - {opt}")
                    if w.get("next_review_on"):
                        lines.append(f"- 下次复习：{w['next_review_on']}（第 1 次复习）")
                    lines.append("")
                lines += ["### 二、今日复习（艾宾浩斯）", ""]
                if not reviews:
                    lines += ["- 今日无到期复习词。", ""]
                for idx, w in enumerate(reviews, 1):
                    stage_txt = w.get("stage_label") or "复习"
                    late = int(w.get("late_days") or 0)
                    late_txt = f"，逾期 {late} 天" if late > 0 else ""
                    lines += [
                        f"**{idx}. {w['word']}**（{stage_txt}，首学 {w.get('first_learned_on') or '-'}{late_txt}）",
                        "",
                        f"- 释义：{w['meaning']}",
                        f"- 例句：{w.get('example') or '-'}",
                        f"- 下次复习：{w.get('next_review_on') or '已完成全部复习'}",
                        "",
                    ]
                if d.get("backlog"):
                    lines += [f"> 另有 {d['backlog']} 个到期复习词超出单日上限，将在后续日期继续推送。", ""]
            else:
                words = result.data.get("words", [])
                lines.append(f"本次复习 {len(words)} 个单词：")
                lines.append("")
                for idx, w in enumerate(words, 1):
                    lines += [
                        f"### {idx}. {w['word']}",
                        "",
                        f"- 释义：{w['meaning']}",
                        f"- 例句：{w['example']}",
                    ]
                    quiz = w.get("quiz") or {}
                    if quiz:
                        lines.append("- 小测验：" + quiz.get("question", ""))
                        for opt in quiz.get("options", []):
                            lines.append(f"  - {opt}")
                        lines.append("- 答题反馈可通过归档页提交，供后续选词使用。")
                    lines.append("")
        elif task_type == "history":
            d = result.data
            items = d.get("items", [])
            lines += [f"{d.get('month_day', '')} 共取得 {len(items)} 条历史事件。", ""]
            if d.get("coverage") == "nearest":
                lines += [
                    f"> 注意：本地样例库未收录 {d.get('month_day')}，以下为最接近的 {d.get('matched_month_day')} 事件。",
                    "",
                ]
            for item in items:
                lines += [
                    f"### {item.get('year')} 年 · {item.get('title')}",
                    "",
                    f"- 类别：{item.get('category') or '未分类'}",
                    f"- 简述：{item.get('detail')}",
                    "",
                ]
        elif task_type == "homework":
            items = result.data.get("items", [])
            lines += [f"本次发现 {len(items)} 条新增教师消息。", ""]
            for item in items:
                lines += [
                    f"### {item['course']}（消息 {item['message_id']}）",
                    "",
                    f"- 教师：{item['sender']}",
                    f"- 消息时间：{item['timestamp']}",
                    f"- 作业内容：{item['content']}",
                    f"- 截止时间：{item['deadline']}",
                    f"- 原消息：{item['original_message']}",
                    "",
                ]
        else:
            lines.append("```json")
            lines.append(json.dumps(result.data, ensure_ascii=False, indent=2))
            lines.append("```")

        if result.missing_fields:
            lines += ["### 数据不足说明", ""] + [f"- {m}" for m in result.missing_fields] + [""]
        lines += [
            "---",
            "",
            "- 内容生成引擎：本地模板（仅整理已取得数据）",
            f"- 来源数量：{len(result.sources)}",
        ]
        return "\n".join(lines)

    def _local_summary(self, result: AdapterResult, task: dict) -> str:
        task_type = task.get("type", "")
        if task_type == "news":
            return f"取得 {len(result.data.get('items', []))} 条新增新闻简报"
        if task_type == "weather":
            d = result.data
            return f"{d.get('city', '')}{d.get('date', '')} {d.get('condition', '')} {d.get('temp_min', '')}~{d.get('temp_max', '')}℃"
        if task_type == "english":
            d = result.data
            if "new_words" in d or "review_words" in d:
                return f"新学 {len(d.get('new_words', []))} 词 / 复习 {len(d.get('review_words', []))} 词"
            words = [w["word"] for w in result.data.get("words", [])]
            return "复习单词：" + "、".join(words) if words else "词库无可用单词"
        if task_type == "history":
            d = result.data
            items = d.get("items", [])
            head = items[0]["title"] if items else "无收录事件"
            return f"{d.get('month_day', '')} {len(items)} 条历史事件：{head}"
        if task_type == "homework":
            return f"发现 {len(result.data.get('items', []))} 条新增作业消息"
        return result.title

    def _local_tips(self, result: AdapterResult, task: dict) -> List[str]:
        if task.get("type") != "weather":
            return []
        d = result.data
        tips: List[str] = []
        precip = int(d.get("precipitation_mm", 0) or 0)
        if precip >= 10:
            tips.append("降水较明显，建议携带雨具并预留通勤时间。")
        elif precip > 0:
            tips.append("有少量降水，建议随身带伞。")
        else:
            tips.append("无明显降水，适合正常出行。")
        low = int(d.get("temp_min", 20) or 20)
        high = int(d.get("temp_max", 30) or 30)
        tips.append("早晚温差较大，建议备一件外套。" if high - low >= 9 else "气温较为平稳。")
        return tips

    def _call_api(self, result: AdapterResult, task: dict, scheduled_at: Any) -> EnhancedResult:
        # 任务指令（instruction）即提示词：作为 system prompt 驱动内容生成。
        # 未配置提示词时回退到通用整理器，保证旧任务行为不变。
        task_prompt = (task.get("instruction") or "").strip()
        system_prompt = (
            task_prompt
            if task_prompt
            else "你是任务结果整理器。只能使用给定事实，缺失字段如实标注，禁止编造来源或数据。"
        )
        user_payload = {
            "task": task.get("name", ""),
            "type": task.get("type", ""),
            "scheduled_at": fmt(scheduled_at),
            "data": result.data,
            "sources": [s.__dict__ for s in result.sources],
            "missing_fields": result.missing_fields,
        }
        # 把提示词要求的日期与去重/复习上下文显式注入，便于模型按规则执行。
        prompt_data = result.data if isinstance(result.data, dict) else {}
        if "date" not in user_payload:
            user_payload["date"] = str(getattr(scheduled_at, "date", lambda: scheduled_at)())
        for key in ("pushed_ledger", "review_words", "history_words", "word_count", "dedupe_key"):
            if key in prompt_data:
                user_payload[key] = prompt_data[key]
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": json.dumps(user_payload, ensure_ascii=False),
                },
            ],
            "temperature": 0.2,
        }
        resp = httpx.post(
            f"{self.api_base.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {os.environ['LLM_API_KEY']}"},
            json=payload,
            timeout=self.timeout,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        return EnhancedResult(
            markdown=f"## {result.title}\n\n{content}\n\n---\n\n- 内容生成引擎：{self.model}\n",
            summary=self._local_summary(result, task),
            tips=self._local_tips(result, task),
            engine=self.model,
            warnings=[],
        )


llm = LLMProcessor()
