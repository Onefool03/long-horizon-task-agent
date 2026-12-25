# real_group_messages.json 填写说明

这份文件是群聊只读总结（`todo` 每日待办提醒与 `homework` 作业检查的 `dsbridge` 来源）的真实数据源。
当系统通过 `tools/dsh_chat_review_bridge.py` 读取微信/钉钉/QQ 待办时，默认会先找这个文件；
原「每日待办总结」曾改为「每日五大联赛赛事速览」（保留），现有独立任务「每日待办提醒」
使用 `todo` 适配器 + 交互清单界面，与 `sports`、`homework` 互不影响。

**时效规则（重要）**：Python 定时进程不会直接控制桌面或调用 DSH skill，它只读取 DSH 中运行
`wechat-conversation-review` skill 后导出的结果。`reviewed_at` 是导出时刻；当它距任务执行时刻
超过 `max_export_age_seconds`（每日待办任务默认 86400 秒＝24 小时）时，三端会标记为
`stale（导出已过期）`，绝不把历史消息当作今日待办。重新在 DSH 中运行 skill 并更新本文件后，
点击任务卡片「待办清单」→「立即采集」或点击「立即执行」即可生成最新可勾选清单。
任务界面支持来源筛选、勾选完成/恢复，状态存入 `todo_items`，同一源消息下次再采集不会丢失完成标记。

> 参考模板：`data/real_group_messages.example.json`（含三端分通道完整示例）。
> 使用方式：把它复制为 `data/real_group_messages.json`，再按下面说明改成你自己的真实内容。

## 顶层结构

支持两种写法（二选一）：

### 写法一：分通道（推荐）

```json
{
  "channels": [
    { "app": "wechat", "account": "...", "scope": "...", "messages": [...] },
    { "app": "dingtalk", "account": "...", "scope": "...", "messages": [...] },
    { "app": "qq", "account": "...", "scope": "...", "messages": [...] }
  ]
}
```

- 只填你**已经登录、能读到**的那几端即可；没写的端会被系统标注为「未登录/未接入，本次跳过」。
- 想只总结微信、暂时不看钉钉和 QQ？只放 `wechat` 一个通道就行。

### 写法二：单通道

```json
{
  "app": "wechat",
  "account": "...",
  "scope": "...",
  "messages": [...]
}
```

这种写法只表示「一个端」的数据，系统会把其余端视为未登录。

## 字段说明

### 通道字段（channel）

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `app` | 是 | 取值 `wechat` / `dingtalk` / `qq` |
| `account` | 否 | 该端登录账号的显示名；留空会显示「未核实」 |
| `scope` | 否 | 读取范围说明（群名 + 时间区间），用于结果溯源 |
| `messages` | 是 | 消息数组，见下 |

### 消息字段（message）

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `id` | 是 | 唯一 ID，用于去重（同一条消息不会重复提醒）。建议 `应用前缀_序号`，如 `wx_001` |
| `sender` | 是 | 发送者显示名 |
| `timestamp` | 是 | 消息时间，ISO8601 格式，如 `2026-12-20T15:00:00+08:00` |
| `kind` | 否 | 待办类型：`homework`(作业) / `deadline`(截止) / `todo`(待办) / `notice`(通知) / `other`(其他)。**留空时系统会自动按内容推断**，但建议手动填准 |
| `content` | 是 | 消息正文（原始内容） |
| `due` | 否 | 截止时间文本，如 `12月22日23:59`；没有就留空字符串 `""` |

### kind 自动推断规则（供参考）

如果你不填 `kind`，系统会这样归类：
- 内容含「截止 / 之前 / deadline / ddl」→ `deadline`
- 内容含「今晚 / 今天 / 完成 / 提交 / 记得 / 别忘 / 待办」→ `todo`
- 都不是 → `other`

## 如何从 DSH 导出

1. 在 DeepSeek Harness 中运行 `wechat-conversation-review` skill，让它对微信/钉钉/QQ 群做只读总结。
2. 把总结出来的「与我相关的待办、截止时间、作业通知」逐条填进 `messages`，`kind` 按上面表格标好。
3. 只填「与我有关」的内容——别人单独聊的、与我无关的不要放进来。

## 重要提醒（诚实边界）

- 这份文件是**你人工在 DSH 中运行 skill 后导出**的结果，系统只负责读它并总结。
- 系统**不会自动登录你的微信/钉钉/QQ**，也不会自动扫码/填密码/过验证码——这些必须由你本人在软件里完成。
- 要真正「启动即自动读三端」，需要在 `tools/dsh_chat_review_bridge.py` 的三个
  `_collect_wechat / _collect_dingtalk / _collect_qq` 函数里接入你自己的 DSH 触发方式
  （CLI / 脚本 / 稳定 HTTP 端点）。在此之前，读这份导出文件是稳定可用的兜底方案。
