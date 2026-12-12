# 可运行系统与源码

技术栈：FastAPI + APScheduler 3.x + SQLite + 原生 HTML/CSS/JavaScript。

## 启动

```bash
start.bat                 # Windows：建虚拟环境、装依赖、启动服务（有窗口，可看日志）
start_silent.bat          # 无窗口静默启动，写日志到 data/service.log
stop_service.bat          # 停止静默启动的服务
```

访问 <http://127.0.0.1:8000>。接口文档：<http://127.0.0.1:8000/docs>。

依赖里已包含 `pyodbc`（Access 归档库自动同步用）；若运行环境缺这个包，`start.bat` 与
`app/access_sync.py` 都会自动安装，失败时仅跳过同步、不影响主功能。

## 目录

```
app/
  main.py          应用入口，启动调度器
  api.py           REST 接口
  service.py       任务增删改查、启停删除、手动触发
  scheduler.py     APScheduler 扫描、错过策略、重启恢复
  executor.py      执行、重试、超时、对话投递、归档
  records.py       执行记录采集、人工标注、多维检索、回填
  llm.py           本地模板 / 可选大模型接口
  templates.py     可配置任务模板
  timeutil.py      时区与重复计划计算
  db.py            SQLite 结构与访问层
  wordstudy.py     艾宾浩斯复习节点计算
  adapters/        news / weather / english / history / homework 适配器
  static/          对话、任务、归档、执行记录、统计界面
data/              fixture 数据源与 SQLite 数据库
tools/             演示、验收、24h 实测、执行记录回填与 schema 导出脚本
tests/             单元/冒烟测试（含执行记录子系统 7 项测试）
```

## 常用命令

```bash
.venv_runtime\python.exe tools\seed_demo.py         # 补建缺失的演示任务（不清数据）
.venv_runtime\python.exe tools\reset_data.py        # 清空执行历史，只保留 4 个演示任务（不可撤销）
.venv_runtime\python.exe tools\expand_word_bank.py  # 扩充考研词库（幂等）
.venv_runtime\python.exe tools\verify_acceptance.py # 生成全部验收证据
.venv_runtime\python.exe tools\run_24h.py --hours 24 # 真实连续运行
.venv_runtime\python.exe tools\export_schema.py     # 导出 schema.sql / fts_optional.sql
.venv_runtime\python.exe tools\backfill_records.py  # 为既有 executions 回填执行记录
```

## 测试

```bash
.venv_runtime\python.exe -m unittest discover -s tests -v
```

冒烟测试共 11 项（调度/对话 4 项 + 执行记录 7 项），不依赖外网与密钥，也可用 `python -m pytest tests -q` 运行（需自行安装 pytest）。执行记录相关设计见 `../05_设计文档/执行记录数据库设计.md`。
