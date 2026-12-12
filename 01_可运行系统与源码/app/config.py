"""全局配置加载：支持 config.json 与环境变量覆盖。"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config.json"
EXAMPLE_CONFIG_PATH = BASE_DIR / "config.example.json"

DEFAULT_CONFIG: Dict[str, Any] = {
    "db_path": "data/app.db",
    "timezone": "Asia/Shanghai",
    "scan_interval_seconds": 10,
    "process_interval_seconds": 2,
    "heartbeat_interval_seconds": 60,
    "misfire_grace_seconds": 600,
    "max_workers": 4,
    "conversation_context_limit": 12,
    "data_dir": "data",
    "access_sync_enabled": False,
    "access_sync_path": "",
    "llm": {
        "mode": "local",
        "api_base": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "timeout_seconds": 20,
    },
}


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def load_config(path: Path | None = None) -> Dict[str, Any]:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    source = path or (CONFIG_PATH if CONFIG_PATH.exists() else EXAMPLE_CONFIG_PATH)
    if source.exists():
        cfg = _deep_merge(cfg, json.loads(source.read_text(encoding="utf-8")))

    env_map = {
        "GRAD_DB_PATH": "db_path",
        "GRAD_TIMEZONE": "timezone",
        "GRAD_SCAN_INTERVAL": "scan_interval_seconds",
        "GRAD_PROCESS_INTERVAL": "process_interval_seconds",
        "GRAD_HEARTBEAT_INTERVAL": "heartbeat_interval_seconds",
        "GRAD_MAX_WORKERS": "max_workers",
        "GRAD_CONTEXT_LIMIT": "conversation_context_limit",
        "GRAD_ACCESS_SYNC": "access_sync_enabled",
        "GRAD_ACCESS_DB": "access_sync_path",
    }
    for env_key, cfg_key in env_map.items():
        if os.getenv(env_key):
            raw = os.environ[env_key]
            if cfg_key in {"scan_interval_seconds", "process_interval_seconds", "heartbeat_interval_seconds", "max_workers", "conversation_context_limit"}:
                cfg[cfg_key] = int(raw)
            elif cfg_key == "access_sync_enabled":
                cfg[cfg_key] = raw.strip().lower() in {"1", "true", "yes", "on"}
            else:
                cfg[cfg_key] = raw

    if os.getenv("LLM_MODE"):
        cfg["llm"]["mode"] = os.environ["LLM_MODE"]
    if os.getenv("LLM_API_BASE"):
        cfg["llm"]["api_base"] = os.environ["LLM_API_BASE"]
    if os.getenv("LLM_MODEL"):
        cfg["llm"]["model"] = os.environ["LLM_MODEL"]

    cfg["_base_dir"] = str(BASE_DIR)
    cfg["_config_path"] = str(source)
    return cfg


CONFIG = load_config()


def resolve_path(value: str) -> Path:
    """把配置中的相对路径解析到项目根目录。"""
    p = Path(value)
    return p if p.is_absolute() else BASE_DIR / p
