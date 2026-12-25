"""DSH 三端群聊待办采集桥接脚本（契约 + 可插拔实现）。

这是毕设系统与 DeepSeek Harness(DSH) 的 wechat-conversation-review skill 之间的
契约点。homework 适配器在 source_config.source = "dsbridge" 时调用本脚本，
期待 stdout 输出一段 JSON：

    {
      "status": "ok" | "partial" | "blocked" | "error",
      "reviewed_at": "ISO8601 总结时刻",
      "channels": [
        {
          "app": "wechat|dingtalk|qq",
          "status": "ok" | "blocked" | "error",
          "account": "当前登录账号显示名或'未核实'",
          "scope": "读取范围说明（群名 / 时间区间）",
          "reason": "status 非 ok 时的原因说明（可选）",
          "messages": [
            {
              "id": "唯一消息ID（用于去重）",
              "sender": "发送者显示名",
              "timestamp": "ISO8601 消息时间",
              "kind": "todo | deadline | notice | homework | other",
              "content": "消息正文",
              "due": "截止时间文本（可选）"
            }
          ]
        }
      ],
      "reason": "整体状态非 ok 时的说明"
    }

整体 status 判定：
  - 至少一端 ok 且无端 error → ok
  - 部分端 ok、其余端 blocked → partial
  - 全部端 blocked → blocked
  - 任一端 error 且无 ok → error

设计意图：
  本脚本不、也不应该硬编码 DSH 未文档化的内部端口/协议。DSH 的 skill 由 DSH
  agent 进程驱动其 Computer Use Agent（dsh-cua-windows.exe）完成桌面只读，
  没有官方文档化的、可供外部进程直接调用的稳定 REST 接口。因此这里提供三个
  可插拔扩展点：`_collect_wechat()` / `_collect_dingtalk()` / `_collect_qq()`。

  默认实现：若存在 data/real_group_messages.json（由部署方在 DSH 中人工运行
  skill 后导出的结构化结果），则读取它并按 app 分通道返回；未提供的端返回
  blocked。部署方按自己的 DSH 触发方式替换任一 _collect_* 函数，即可让对应端
  自动读取部署者本人的群聊。

安全边界（与 SKILL.md 一致）：
  只读、不发送/转发/删除/下载、不点业务按钮、不读取或填写密码/验证码。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

# 项目根目录（本脚本位于 <root>/tools/ 下）
ROOT = Path(__file__).resolve().parent.parent
REAL_EXPORT = ROOT / "data" / "real_group_messages.json"

APPS = ("wechat", "dingtalk", "qq")

# 待办语义关键词：用于在没有结构化 kind 时做轻量归类（不替代真实字段）
_TODO_WORDS = ("今晚", "今天", "完成", "提交", "交", "截止", "记得", "别忘", "待办", "ddl", "deadline")
_DEADLINE_WORDS = ("截止", "之前", "前完成", "前提交", "deadline", "ddl", "日期", "前")


def _load_exported() -> Dict[str, Any]:
    """读取部署方在 DSH 中人工运行 skill 后导出的真实群聊结果。

    data/real_group_messages.json 的约定结构（支持按 app 分通道或单通道）：
        {
          "account": "登录账号显示名",
          "app": "wechat|dingtalk|qq",            # 单通道写法
          "scope": "群名与时间区间说明",
          "reviewed_at": "ISO8601",
          "messages": [ { id, sender, timestamp, kind, content, due }, ... ]
        }
    或
        {
          "channels": [ { app, account, scope, messages:[...] }, ... ]
        }
    """
    if not REAL_EXPORT.exists():
        return {}
    try:
        data = json.loads(REAL_EXPORT.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        return {"error": f"real_group_messages.json 解析失败: {exc}"}
    if not isinstance(data, dict):
        return {"error": "real_group_messages.json 顶层应为对象"}
    return data


def _classify(msg: Dict[str, Any]) -> Dict[str, Any]:
    """规整单条消息：补齐 kind / due 字段（缺失时轻量推断，不编造）。"""
    content = msg.get("content", "")
    kind = msg.get("kind") or "other"
    due = msg.get("due") or ""
    if kind == "other":
        low = content.lower()
        if any(w in content for w in _DEADLINE_WORDS):
            kind = "deadline"
        elif any(w in content for w in _TODO_WORDS):
            kind = "todo"
    return {
        "id": str(msg.get("id", "")),
        "sender": msg.get("sender", ""),
        "timestamp": msg.get("timestamp", ""),
        "kind": kind,
        "content": content,
        "due": due,
    }


def _normalize_exported(exported: Dict[str, Any]) -> List[Dict[str, Any]]:
    """把导出文件规整为 channels 列表。"""
    if exported.get("error"):
        return []
    if "channels" in exported:
        return list(exported.get("channels", []))
    if "messages" in exported or "app" in exported:
        return [{
            "app": exported.get("app", "wechat"),
            "status": "ok",
            "account": exported.get("account", "未核实"),
            "scope": exported.get("scope", ""),
            "messages": [_classify(m) for m in exported.get("messages", [])],
        }]
    return []


# --------------------------------------------------------------------------- #
# 三个可插拔采集函数：部署方按自己的 DSH 触发方式替换实现。
# 返回值约定：{"status": "ok"|"blocked"|"error", "account", "scope", "reason",
#              "messages": [ {...} ]}
# --------------------------------------------------------------------------- #
def _collect_wechat(scheduled_at: str, task_id: str) -> Dict[str, Any]:
    """读取微信。默认：从导出文件取微信通道。"""
    exported = _load_exported()
    for ch in _normalize_exported(exported):
        if ch.get("app") == "wechat":
            if ch.get("status") not in (None, "ok"):
                return ch
            ch["status"] = "ok"
            return ch
    return {"status": "blocked", "account": "未核实", "scope": "",
            "reason": "微信未登录或未接入自动读取", "messages": []}


def _collect_dingtalk(scheduled_at: str, task_id: str) -> Dict[str, Any]:
    """读取钉钉。默认：从导出文件取钉钉通道。"""
    exported = _load_exported()
    for ch in _normalize_exported(exported):
        if ch.get("app") == "dingtalk":
            if ch.get("status") not in (None, "ok"):
                return ch
            ch["status"] = "ok"
            return ch
    return {"status": "blocked", "account": "未核实", "scope": "",
            "reason": "钉钉未登录或未接入自动读取", "messages": []}


def _collect_qq(scheduled_at: str, task_id: str) -> Dict[str, Any]:
    """读取 QQ。默认：从导出文件取 QQ 通道。"""
    exported = _load_exported()
    for ch in _normalize_exported(exported):
        if ch.get("app") == "qq":
            if ch.get("status") not in (None, "ok"):
                return ch
            ch["status"] = "ok"
            return ch
    return {"status": "blocked", "account": "未核实", "scope": "",
            "reason": "QQ 未登录或未接入自动读取", "messages": []}


_COLLECTORS = {
    "wechat": _collect_wechat,
    "dingtalk": _collect_dingtalk,
    "qq": _collect_qq,
}


def _iso(value: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _collect_all(scheduled_at: str, task_id: str, max_age_seconds: int = 86400) -> Dict[str, Any]:
    """循环三端并校验技能导出时效。

    Python 定时进程无法直接调用 DSH 的 Computer Use / skill；它消费的是 skill
    产出的结构化导出。只有导出时间距本次执行不超过 max_age_seconds 才标记 ok；
    过期导出标记 stale 且不参与待办提醒，防止把历史消息当作今天的待办。
    """
    exported = _load_exported()
    exported_at = str(exported.get("reviewed_at") or "")
    run_dt, export_dt = _iso(scheduled_at), _iso(exported_at)
    age_seconds = int((run_dt - export_dt).total_seconds()) if run_dt and export_dt else None
    channels: List[Dict[str, Any]] = []
    for app in APPS:
        collector = _COLLECTORS[app]
        try:
            ch = collector(scheduled_at, task_id)
        except Exception as exc:  # 单端异常不拖垮整体，标记 error 继续
            ch = {"app": app, "status": "error",
                  "reason": f"{type(exc).__name__}: {exc}", "messages": []}
        ch.setdefault("app", app)
        ch.setdefault("status", "blocked")
        ch.setdefault("account", "未核实")
        ch.setdefault("scope", "")
        ch.setdefault("reason", "")
        # 规整消息字段
        ch["messages"] = [_classify(m) for m in ch.get("messages", [])]
        ch["exported_at"] = exported_at
        ch["data_age_seconds"] = age_seconds
        if ch.get("status") == "ok":
            if age_seconds is None:
                ch["status"] = "stale"
                ch["reason"] = "DSH skill 导出缺少 reviewed_at，无法核实数据时效，本次不用于提醒"
            elif age_seconds < -300:
                ch["status"] = "error"
                ch["reason"] = f"技能导出时间 {exported_at} 晚于本次执行时刻超过 5 分钟，拒绝使用"
            elif age_seconds > max_age_seconds:
                hours = age_seconds / 3600.0
                limit_h = max_age_seconds / 3600.0
                ch["status"] = "stale"
                ch["reason"] = (
                    f"最近一次技能导出为 {exported_at}，距本次执行约 {hours:.1f} 小时，"
                    f"已超过 {limit_h:g} 小时有效期限；请重新运行『查看QQ、微信、钉钉』技能"
                )
        channels.append(ch)

    statuses = [c["status"] for c in channels]
    ok_n, err_n, stale_n = statuses.count("ok"), statuses.count("error"), statuses.count("stale")

    if ok_n == 0 and stale_n > 0 and err_n == 0:
        overall = "blocked"
        reason = "仅有已过期的技能导出，未使用历史数据；请重新运行『查看QQ、微信、钉钉』只读技能。"
    elif ok_n == 0 and err_n > 0:
        overall = "error"
        reason = "三端均读取失败。"
    elif ok_n == 0:
        overall = "blocked"
        reason = "微信、钉钉、QQ 均未登录、未授权或未接入自动读取。"
    elif ok_n == len(APPS):
        overall = "ok"
        reason = ""
    else:
        overall = "partial"
        missing = [c for c in channels if c.get("status") != "ok"]
        reason = f"已读取 {ok_n}/{len(APPS)} 端，其余端不可用：{len(missing)} 端。"

    return {
        "status": overall,
        "reviewed_at": exported_at,
        "data_origin": "dsh_skill_export",
        "data_age_seconds": age_seconds,
        "stale_after_seconds": max_age_seconds,
        "skill": "wechat-conversation-review",
        "channels": channels,
        "reason": reason,
    }


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description="DSH 三端群聊待办采集桥接")
    parser.add_argument("--scheduled-at", required=True, help="本次调度时刻 ISO8601")
    parser.add_argument("--task-id", required=True, help="任务ID")
    parser.add_argument("--max-age-seconds", type=int, default=86400, help="技能导出结果的最长可用时效（秒）")
    args = parser.parse_args(argv)

    try:
        result = _collect_all(args.scheduled_at, args.task_id, max(60, int(args.max_age_seconds)))
    except Exception as exc:  # 桥接内部异常 → error
        result = {"status": "error", "reason": f"{type(exc).__name__}: {exc}", "channels": []}

    sys.stdout.write(json.dumps(result, ensure_ascii=False))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
