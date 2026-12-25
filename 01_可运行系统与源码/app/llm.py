"""内容处理层：本地模板（默认）或 OpenAI 兼容大模型接口。

设计原则：只根据适配器已经取得的数据生成文本；字段缺失时如实提示，不编造。
"""
from __future__ import annotations

import json
import os
import threading
from typing import Any, Dict, List

import httpx

from .config import CONFIG
from .models import AdapterResult, EnhancedResult
from .templates import TASK_TEMPLATES
from .timeutil import fmt


_RUNTIME_LLM_LOCK = threading.Lock()
_RUNTIME_LLM: Dict[str, str] = {}


def set_runtime_llm(api_base: str, api_key: str, model: str = "") -> None:
    """登记由 DSH 插件在运行时下发的本机模型桥接配置（只存在内存，不落盘）。"""
    with _RUNTIME_LLM_LOCK:
        _RUNTIME_LLM.clear()
        _RUNTIME_LLM.update(
            {
                "api_base": str(api_base or "").rstrip("/"),
                "api_key": str(api_key or ""),
                "model": str(model or ""),
            }
        )


def clear_runtime_llm() -> None:
    with _RUNTIME_LLM_LOCK:
        _RUNTIME_LLM.clear()


def _runtime_llm_snapshot() -> Dict[str, str]:
    with _RUNTIME_LLM_LOCK:
        return dict(_RUNTIME_LLM)


class LLMProcessor:
    def __init__(self) -> None:
        cfg = CONFIG.get("llm", {})
        self.mode = cfg.get("mode", "local")
        self.api_base = cfg.get("api_base", "https://api.deepseek.com/v1")
        self.model = cfg.get("model", "deepseek-chat")
        self.timeout = float(cfg.get("timeout_seconds", 20))

    def runtime_info(self) -> Dict[str, Any]:
        """脱敏后的当前生效配置，用于状态页确认后端是否真的在使用 DSH 桥接。"""
        runtime = _runtime_llm_snapshot()
        if runtime.get("api_base") and runtime.get("api_key"):
            return {
                "mode": "api",
                "source": "dsh_bridge",
                "api_base": runtime["api_base"],
                "model": runtime.get("model") or self.model,
                "has_api_key": True,
            }
        return {
            "mode": self.mode,
            "source": "config",
            "api_base": self.api_base,
            "model": self.model,
            "has_api_key": bool(os.getenv("LLM_API_KEY")),
        }

    def enhance(self, result: AdapterResult, task: dict, scheduled_at: Any) -> EnhancedResult:
        warnings: List[str] = []
        runtime = _runtime_llm_snapshot()
        mode = "api" if runtime.get("api_base") and runtime.get("api_key") else self.mode
        api_base = runtime.get("api_base") or self.api_base
        api_key = runtime.get("api_key") or os.getenv("LLM_API_KEY")
        model = runtime.get("model") or self.model
        if task.get("type") == "todo" and not (result.data.get("items") or []):
            # 没有真实待办时不调用模型，避免仅凭通道错误/过期状态补写不存在的待办。
            warnings.append("本次没有可用待办数据，跳过模型生成，直接展示真实采集状态。")
        elif mode == "api" and api_key:
            try:
                return self._call_api(
                    result,
                    task,
                    scheduled_at,
                    api_base=api_base,
                    api_key=api_key,
                    model=model,
                )
            except Exception as exc:  # 真实接口失败时降级，不伪造数据
                warnings.append(f"大模型接口调用失败，已降级为本地模板：{type(exc).__name__}")
        elif mode == "api" and not api_key:
            warnings.append("LLM_MODE=api 但未设置 LLM_API_KEY，已使用本地模板。")

        markdown = self._local_markdown(result, task, scheduled_at)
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
        stamp = fmt(scheduled_at).replace("T", " ").split("+")[0]
        task_name = task.get("name", "")
        type_label = TASK_TEMPLATES.get(task_type, {}).get("label", task_type)
        task_display = task_name if task_name == type_label else f"{task_name}（{type_label}）"
        lines = [
            f"## {result.title}",
            "",
            f"- 任务：{task_display}",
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
            if d.get("temperature") is not None:
                rain = d.get("rain_text") or "—"
                lines += [
                    "| 项目 | 结果 |",
                    "| --- | --- |",
                    f"| 观测时间 | {d.get('update_time', '')} |",
                    f"| 城市 | {d.get('city', '')} |",
                    f"| 天气 | {d.get('condition', '')} |",
                ]
                if d.get("temp_max") is not None and d.get("temp_min") is not None:
                    lines += [
                        f"| 今日最高 | {d.get('temp_max')} ℃ |",
                        f"| 今日最低 | {d.get('temp_min')} ℃ |",
                    ]
                lines += [
                    f"| 当前气温 | {d.get('temperature', '')} ℃ |",
                    f"| 体感温度 | {d.get('apparent_temperature') if d.get('apparent_temperature') is not None else '—'} ℃ |",
                    f"| 是否有雨 | {rain} |",
                ]
                if d.get("precipitation_probability_max") is not None:
                    lines.append(f"| 降水概率 | {d.get('precipitation_probability_max')}% |")
                lines += [
                    f"| 今日降水量 | {d.get('precipitation_mm', '')} mm |",
                    f"| 湿度 | {d.get('humidity', '')}% |",
                    f"| 风力 | {d.get('wind', '')} |",
                    "",
                ]
            else:
                lines += [
                    "| 项目 | 结果 |",
                    "| --- | --- |",
                    f"| 城市 | {d.get('city', '')} |",
                    f"| 日期 | {d.get('date', '')} |",
                    f"| 天气 | {d.get('condition', '')} |",
                    f"| 今日最高 | {d.get('temp_max', '')} ℃ |",
                    f"| 今日最低 | {d.get('temp_min', '')} ℃ |",
                    f"| 是否有雨 | {d.get('rain_text', '—')} |",
                    f"| 降水量 | {d.get('precipitation_mm', '')} mm |",
                    f"| 湿度 | {d.get('humidity', '')}% |",
                    f"| 风力 | {d.get('wind', '')} |",
                    f"| 数据更新时间 | {d.get('update_time', '')} |",
                    "",
                ]
            if d.get("summary"):
                lines += ["### 今日天气总结", "", d["summary"], ""]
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
        elif task_type == "todo":
            d = result.data
            items = d.get("items", [])
            lines += [
                f"提醒日期：{d.get('reminder_date') or stamp[:10]}",
                f"采集方式：DSH `wechat-conversation-review` 只读技能导出（不发送、不确认、不下载）",
                "",
                "### 三端读取状态",
                "",
            ]
            status_label = {"ok": "已读取", "blocked": "未接入/未授权/未登录", "stale": "导出已过期", "error": "读取失败"}
            channels = d.get("channels") or []
            if not channels:
                lines += ["- 尚无可用通道状态。", ""]
            for ch in channels:
                label = ch.get("label") or {"wechat": "微信", "dingtalk": "钉钉", "qq": "QQ"}.get(ch.get("app"), ch.get("app", "未知"))
                st = ch.get("status", "blocked")
                detail = ch.get("reason") or ch.get("scope") or ""
                if st == "ok":
                    detail = f"{ch.get('scope') or '可见会话'} · {ch.get('count', 0)} 条待办"
                lines.append(f"- **{label}**：{status_label.get(st, st)}" + (f"（{detail}）" if detail else ""))
            lines += ["", f"### 待办清单（{len(items)} 条）", ""]
            if not items:
                lines += ["本次没有采集到可用于提醒的待办；原因见上方通道状态与下方数据不足说明。", ""]
            for idx, item in enumerate(items, 1):
                due = item.get("deadline") or item.get("due") or "未提供截止时间"
                lines += [
                    f"**{idx}. {item.get('content', '')}**",
                    "",
                    f"- 来源：{item.get('app_label') or item.get('app', '')}" + (f" · {item.get('scope')}" if item.get("scope") else ""),
                    f"- 发送者：{item.get('sender') or '未提供'} · {item.get('timestamp') or '时间未提供'}",
                    f"- 截止：{due}",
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
        elif task_type == "science":
            d = result.data
            items = d.get("items", [])
            for item in items:
                lines += [
                    f"### {item.get('title', '')}",
                    "",
                    f"- 类别：{item.get('category') or '未分类'}",
                    f"- 讲解：{item.get('detail', '')}",
                    "",
                ]
        elif task_type == "trivia":
            d = result.data
            items = d.get("items", [])
            for item in items:
                lines += [
                    f"### {item.get('title', '')}",
                    "",
                    f"- 类别：{item.get('category') or '未分类'}",
                    f"- 冷知识：{item.get('detail', '')}",
                    "",
                ]
        elif task_type == "exchange":
            d = result.data
            lines += [
                f"基准货币：**{d.get('base_name', '人民币')}（{d.get('base', 'CNY')}，固定不可变）**",
                f"参考日期：{d.get('date', '')}",
                "",
                "| 目标币种 | 1 CNY 兑换 |",
                "| --- | --- |",
            ]
            for it in d.get("items", []):
                lines.append(f"| {it.get('name', '')}（{it.get('code', '')}） | {it.get('rate', '')} |")
            lines += [
                "",
                "> 数据来源：Frankfurter（欧洲央行参考汇率）；实际成交以银行牌价为准。",
                "",
            ]
        elif task_type == "sports":
            d = result.data
            lines += [
                f"赛事日期：{d.get('date', '')}（北京时间 UTC+8）",
                f"共 {d.get('total_matches', 0)} 场赛事，来源：ESPN 公开 Scoreboard",
                "",
            ]
            for g in d.get("groups", []):
                lines += [f"### {g.get('name', '')}（{g.get('date', '')}）", ""]
                if not g.get("matches"):
                    lines += ["所选时间窗口内暂无赛程。", ""]
                    continue
                lines += ["| 对阵 | 比分 | 状态 | 开赛时间 |", "| --- | --- | --- | --- |"]
                for m in g["matches"]:
                    lines.append(
                        f"| {m.get('display', '')} | {m.get('score') or '—'} | "
                        f"{m.get('status', '')} | {m.get('start_time', '')} |"
                    )
                lines.append("")
            lines += ["> 数据来源：ESPN 公开赛程接口；比赛时间与比分以其返回为准。", ""]
        else:
            lines.append("```json")
            lines.append(json.dumps(result.data, ensure_ascii=False, indent=2))
            lines.append("```")

        if result.missing_fields:
            lines += ["### 数据不足说明", ""] + [f"- {m}" for m in result.missing_fields] + [""]
        lines += [
            "---",
            "",
            f"*数据来源：{len(result.sources)} 条，结果可核对*",
        ]
        return "\n".join(lines)

    def _local_summary(self, result: AdapterResult, task: dict) -> str:
        task_type = task.get("type", "")
        if task_type == "news":
            return f"取得 {len(result.data.get('items', []))} 条新增新闻简报"
        if task_type == "weather":
            d = result.data
            if d.get("temperature") is not None:
                stamp = str(d.get("update_time") or "")
                short_stamp = stamp[5:16].replace("T", " ") if len(stamp) >= 16 else stamp
                rain = d.get("rain_text") or ("有雨" if float(d.get("precipitation_mm") or 0) > 0 else "无雨")
                if d.get("temp_max") is not None and d.get("temp_min") is not None:
                    # 统一口径：今日最高温 ~ 最低温 + 是否有雨
                    return (
                        f"{d.get('city', '')} {short_stamp} 最高 {d.get('temp_max')}℃ ~ "
                        f"最低 {d.get('temp_min')}℃ {rain}"
                    )
                # 兼容旧数据（未带日最高/最低温）：退回原实时天气表述
                apparent = d.get("apparent_temperature")
                extra = f"（体感 {apparent}℃）" if apparent is not None else ""
                return f"{d.get('city', '')} {short_stamp} {d.get('condition', '')} {d.get('temperature', '')}℃{extra}"
            rain = d.get("rain_text") or ("有雨" if float(d.get("precipitation_mm") or 0) > 0 else "无雨")
            return (
                f"{d.get('city', '')}{d.get('date', '')} {d.get('condition', '')} "
                f"最高 {d.get('temp_max', '')}℃ ~ 最低 {d.get('temp_min', '')}℃ {rain}"
            )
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
        if task_type == "todo":
            d = result.data
            items = d.get("items", [])
            if not items:
                return "每日待办提醒：本次没有采集到可用待办"
            head = str(items[0].get("content", ""))[:24]
            return f"每日待办提醒：{len(items)} 条待办" + (f"，首要：{head}" if head else "")
        if task_type == "homework":
            return f"发现 {len(result.data.get('items', []))} 条新增作业消息"
        if task_type == "science":
            items = result.data.get("items", [])
            head = items[0]["title"] if items else "暂无收录"
            return f"{result.data.get('date', '')} 每日科普：{head}"
        if task_type == "trivia":
            items = result.data.get("items", [])
            head = items[0]["title"] if items else "暂无收录"
            return f"{result.data.get('date', '')} 每日冷知识：{head}"
        if task_type == "exchange":
            items = result.data.get("items", [])
            parts = [f"{it['code']} {it['rate']}" for it in items[:4]]
            return f"{result.data.get('date', '')} 人民币汇率：" + " / ".join(parts)
        if task_type == "sports":
            groups = result.data.get("groups", [])
            parts = [f"{g['name']} {len(g.get('matches', []))} 场" for g in groups]
            return f"{result.data.get('date', '')} 赛事速览：" + " / ".join(parts)
        return result.title

    def _local_tips(self, result: AdapterResult, task: dict) -> List[str]:
        if task.get("type") != "weather":
            return []
        d = result.data
        tips: List[str] = []
        if d.get("temperature") is not None:
            precip = float(d.get("precipitation_mm", 0) or 0)
            rain_text = str(d.get("rain_text") or "")
            if precip >= 10 or any(k in rain_text for k in ("中雨", "大雨", "强阵雨", "雷")):
                tips.append("今日有较明显降雨，建议携带雨具并预留通勤时间。")
            elif precip > 0 or rain_text.startswith(("有雨", "有雪", "有降水")):
                tips.append(f"今日{rain_text or '有降水'}，出门记得带伞。")
            else:
                tips.append("今日无雨，适合正常出行。")
            temp = float(d.get("temperature"))
            if temp <= 5:
                tips.append("当前气温较低，外出注意保暖。")
            elif temp >= 30:
                tips.append("当前气温较高，注意防晒补水。")
            tmax, tmin = d.get("temp_max"), d.get("temp_min")
            if tmax is not None and tmin is not None and float(tmax) - float(tmin) >= 9:
                tips.append(f"今日最高 {tmax}℃、最低 {tmin}℃，昼夜温差较大，注意早晚增减衣物。")
            apparent = d.get("apparent_temperature")
            if apparent is not None and abs(float(apparent) - temp) >= 3:
                tips.append(f"体感温度 {apparent}℃，与气温差别较大，注意增减衣物。")
            return tips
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

    def _call_api(
        self,
        result: AdapterResult,
        task: dict,
        scheduled_at: Any,
        *,
        api_base: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
    ) -> EnhancedResult:
        # 任务指令（instruction）即提示词：作为 system prompt 驱动内容生成。
        # 未配置提示词时回退到通用整理器，保证旧任务行为不变。
        api_base = api_base or self.api_base
        api_key = api_key or os.getenv("LLM_API_KEY", "")
        model = model or self.model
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
            "model": model,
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
            f"{api_base.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json=payload,
            timeout=self.timeout,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        return EnhancedResult(
            markdown=f"## {result.title}\n\n{content}\n\n---\n\n- 内容生成引擎：{model}\n",
            summary=self._local_summary(result, task),
            tips=self._local_tips(result, task),
            engine=model,
            warnings=[],
        )


llm = LLMProcessor()
