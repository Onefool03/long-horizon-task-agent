# API 接口说明

Base URL：`http://127.0.0.1:8000`。所有响应为 JSON（导出接口除外）。完整交互式文档由 FastAPI 自动提供：<http://127.0.0.1:8000/docs>。

## 1. 系统

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查、当前时间、数据库路径、已注册适配器 |
| GET | `/api/meta` | 任务模板与适配器列表 |
| GET | `/api/stats` | 任务数、调度数、成功率、归档完整率等 |
| GET | `/api/logs?kind=&limit=` | 运行日志（心跳/调度/重试/失败/过期等） |

## 2. 任务管理

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/tasks?include_deleted=` | 任务列表 |
| POST | `/api/tasks` | 新建任务（JSON body） |
| GET | `/api/tasks/{id}` | 任务详情 |
| PUT | `/api/tasks/{id}` | 编辑任务 |
| POST | `/api/tasks/{id}/status?status=enabled\|disabled\|ended` | 启停/结束 |
| DELETE | `/api/tasks/{id}` | 删除（保留历史） |
| POST | `/api/tasks/{id}/run?scheduled_at=` | 手动触发一次执行 |

任务字段示例：

```json
{
  "name": "每天背50个考研英语单词",
  "type": "english",
  "instruction": "# 角色\n你是考研英语每日词汇教练……（完整提示词见 tools/demo_tasks.py 的 WORDS_PROMPT）",
  "source_config": {"source": "word_bank", "source_file": "data/word_bank.json", "word_count": 50, "quiz": true},
  "time_of_day": "21:00",
  "repeat_type": "daily",
  "start_date": "2026-12-07",
  "end_date": "2099-12-31",
  "timezone": "Asia/Shanghai",
  "conversation_mode": "fixed",
  "conversation_id": "conv_words_daily",
  "timeout_seconds": 30,
  "max_retries": 2,
  "misfire_policy": "merge",
  "delivery": "conversation"
}
```

## 3. 对话与消息

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/conversations` | 对话列表（含消息数） |
| POST | `/api/conversations` | 新建手动对话 |
| GET | `/api/conversations/{id}/messages?limit=` | 对话消息列表 |
| POST | `/api/conversations/{id}/messages` | 追加用户消息 |

## 4. 执行与归档

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/executions?task_id=&status=&date_from=&date_to=&limit=` | 执行实例查询 |
| POST | `/api/executions/{id}/retry` | 重试 failed/manual 实例 |
| GET | `/api/results?task_id=&date_from=&date_to=&limit=` | 结构化结果查询 |
| GET | `/api/archive/export?format=csv\|json&task_id=&status=` | 归档导出 |
| GET | `/api/learning?task_id=&limit=` | 学习记录查询 |
| POST | `/api/learning/{id}/feedback` | 提交英语复习反馈：`{"status":"correct","feedback":"已掌握"}` |

## 5. 执行记录（完整设计见 `执行记录数据库设计.md`）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/records` | 记录列表：支持 `q`、`task_id`、`task_type`、`status`（可逗号分隔多值）、`execution_id`、`tags`、`tag_mode=any\|all`、`date_from`、`date_to`、`date_field`、`has_summary`、`has_notes`、`summary_source=auto\|manual`、`sort`、`order`、`limit`、`offset` |
| GET | `/api/records/{id}` | 记录详情：输入快照、结构化输出、错误信息、自动/人工总结、备注、标签、标注编辑历史 |
| PATCH | `/api/records/{id}` | 编辑标注：`{"summary":"…","notes":"…","tags":["重要","待复核"],"operator":"…"}`；也支持 `add_tags` / `remove_tags` 增量修改 |
| GET | `/api/records/by-execution/{execution_id}` | 按执行实例 ID 取记录 |
| GET | `/api/records/facets` | 状态 / 类型 / 触发方式 / 标签聚合与标注统计 |
| GET | `/api/records/tags` | 标签字典及使用次数 |
| POST | `/api/records/tags` | 新建标签 `{"name":"…","color":"#…","description":"…"}` |
| GET | `/api/records/stats` | 记录覆盖率、输入/输出采集数、失败记录错误采集率、FTS 状态 |
| POST | `/api/records/sync` | 全量回填历史执行记录（不覆盖已有人工标注） |
| GET | `/api/records/export?format=csv\|json` | 导出记录（含总结 / 备注 / 标签），支持与列表相同的筛选参数 |

检索示例：

```bash
curl "http://127.0.0.1:8000/api/records?q=北京%20天气&status=success&tags=重要,待复核&tag_mode=all&date_from=2026-12-01&date_to=2026-12-31"
curl -X PATCH http://127.0.0.1:8000/api/records/<记录ID> \
  -H "Content-Type: application/json" \
  -d "{\"summary\":\"重点：来源缺失需补采\",\"notes\":\"已电话确认\",\"tags\":[\"重要\",\"待复核\"]}"
```

界面入口：顶部「执行记录」页签，可筛选、分页、查看输入/输出/错误详情、编辑总结/备注/标签、查看编辑历史、导出与回填。

## 6. 错误约定

- `400`：参数校验失败（日期格式、重复类型、任务已结束等）。
- `404`：资源不存在。
- 适配器失败不会使 HTTP 接口失败，而是记录为执行实例的 `failed` 状态与 `error_logs`，符合“如实提示”的要求。
