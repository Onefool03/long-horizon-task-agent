"""天气查询适配器：按城市与日期生成可核对的天气数据及来源标记。"""
from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from pathlib import Path
from typing import Any, Dict

from ..config import resolve_path
from ..models import AdapterResult, SourceItem
from ..timeutil import fmt
from .base import BaseAdapter, ExecutionContext, registry


class WeatherAdapter(BaseAdapter):
    type_name = "weather"

    def fetch(self, task: dict, context: ExecutionContext) -> AdapterResult:
        cfg: Dict[str, Any] = json.loads(task.get("source_config") or "{}")
        source = cfg.get("source", "mock")
        city = cfg.get("city", "北京")
        date_mode = cfg.get("date_mode", "today")
        target_date = context.scheduled_at.date()
        if date_mode == "tomorrow":
            target_date += timedelta(days=1)

        if source != "mock":
            raise RuntimeError("当前演示环境仅启用 mock 天气源，实际部署可替换为授权天气接口。")

        fixture_path = resolve_path(cfg.get("fixture_file", "data/weather_fixture.json"))
        payload = json.loads(Path(fixture_path).read_text(encoding="utf-8"))
        conditions = payload.get("conditions", ["晴", "多云"])
        seed = int(hashlib.md5(f"{city}|{target_date.isoformat()}".encode()).hexdigest()[:8], 16)
        # 城市基准温度 + 季节偏移：让冬季与夏季的体感温度落在合理区间，避免出现反季节数据
        profile = (payload.get("city_profiles") or {}).get(city, {})
        season_offset = (payload.get("season_temp_offset") or {}).get(str(target_date.month), 0)
        base_temp = int(profile.get("min_temp_base", 16)) + int(season_offset)
        span = int(profile.get("min_temp_span", 9))
        min_temp = base_temp + seed % span
        max_temp = min_temp + 5 + seed % 6
        precipitation = [0, 0, 0, 2, 8, 15][seed % 6]
        condition = conditions[seed % len(conditions)]
        humidity = 40 + seed % 35
        wind = ["东北风2级", "东南风3级", "西北风2级", "南风3级"][seed % 4]
        update_time = fmt(context.scheduled_at - timedelta(minutes=10))
        day_str = target_date.isoformat()
        url = f"https://weather.example.edu.cn/{city}/{day_str}"

        data = {
            "city": city,
            "date": day_str,
            "condition": condition,
            "temp_min": min_temp,
            "temp_max": max_temp,
            "precipitation_mm": precipitation,
            "humidity": humidity,
            "wind": wind,
            "update_time": update_time,
            "source_mode": source,
        }
        source_item = SourceItem(
            kind="weather",
            title=f"{city}{day_str}天气数据",
            url=url,
            published_at=update_time,
            raw=data,
        )
        return AdapterResult(
            title=f"{city}天气查询",
            data=data,
            sources=[source_item],
            missing_fields=[],
            metadata={"source_mode": source, "data_note": "mock 数据，用于功能验证；可作为真实接口替换点"},
        )


registry.register(WeatherAdapter())
