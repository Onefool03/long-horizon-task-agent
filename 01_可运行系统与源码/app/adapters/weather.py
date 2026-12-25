"""天气查询适配器：支持 Open-Meteo 真实天气接口，按城市与日期生成可核对的天气数据。"""
from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from pathlib import Path
from typing import Any, Dict, List

from ..config import resolve_path
from ..models import AdapterResult, SourceItem
from ..timeutil import fmt, parse
from .base import BaseAdapter, ExecutionContext, registry
from .online import fetch_json

WMO_CODES = {
    0: "晴", 1: "大部晴朗", 2: "局部多云", 3: "阴",
    45: "雾", 48: "冻雾",
    51: "小毛毛雨", 53: "毛毛雨", 55: "大毛毛雨",
    56: "冻毛毛雨", 57: "强冻毛毛雨",
    61: "小雨", 63: "中雨", 65: "大雨",
    66: "冻雨", 67: "强冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "米雪",
    80: "小阵雨", 81: "阵雨", 82: "强阵雨",
    85: "小阵雪", 86: "强阵雪",
    95: "雷阵雨", 96: "雷暴伴小冰雹", 99: "雷暴伴大冰雹",
}

DEFAULT_CITIES = {
    "合肥": (31.8206, 117.2272),
    "北京": (39.9042, 116.4074),
    "上海": (31.2304, 121.4737),
    "广州": (23.1291, 113.2644),
    "深圳": (22.5431, 114.0579),
}

# WMO 天气码分组：用于判断「今天是否有雨 / 有雪」
RAIN_CODES = {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99}
SNOW_CODES = {71, 73, 75, 77, 85, 86}


def rain_label(daily_code: int | None, daily_precip: float | None) -> str:
    """把当日天气码与降水量归纳成一句「是否有雨」的结论。"""
    if daily_code in RAIN_CODES:
        return f"有雨（{WMO_CODES.get(daily_code, '降雨')}）"
    if daily_code in SNOW_CODES:
        return f"有雪（{WMO_CODES.get(daily_code, '降雪')}）"
    if daily_precip is not None and float(daily_precip) > 0:
        return f"有降水（{round(float(daily_precip), 1)} mm）"
    if daily_code is None and daily_precip is None:
        return "暂缺"
    return "无雨"


def _wind_level(kmh: float) -> int:
    """按蒲福风级把 km/h 换算为近似级数（不推断风向）。"""
    limits = (1, 6, 12, 20, 29, 39, 50, 62, 75, 89, 103, 118)
    for idx, limit in enumerate(limits):
        if kmh < limit:
            return idx
    return 12


class WeatherAdapter(BaseAdapter):
    type_name = "weather"

    def _fetch_open_meteo(self, cfg: Dict[str, Any], city: str, day_str: str) -> Dict[str, Any]:
        lat = float(cfg.get("latitude") or DEFAULT_CITIES.get(city, (31.8206, 117.2272))[0])
        lon = float(cfg.get("longitude") or DEFAULT_CITIES.get(city, (31.8206, 117.2272))[1])
        base = str(cfg.get("source") or "https://api.open-meteo.com/v1/forecast").strip()
        mode = str(cfg.get("mode", "forecast")).strip().lower()
        realtime = mode in {"realtime", "current", "hourly"}
        if realtime:
            # 实时天气以 current 为观测值；同时带出当日 daily（最高/最低温、降水、
            # 天气码），用于给出「今日最高~最低温 + 是否有雨」的当日结论。
            params = (
                "current=temperature_2m,relative_humidity_2m,apparent_temperature,"
                "precipitation,weather_code,wind_speed_10m"
                "&daily=temperature_2m_max,temperature_2m_min,precipitation_sum,"
                "precipitation_probability_max,weather_code"
                "&timezone=Asia%2FShanghai&forecast_days=1"
            )
        else:
            params = (
                "current=temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m"
                "&daily=temperature_2m_max,temperature_2m_min,precipitation_sum,weather_code"
                "&timezone=Asia%2FShanghai&forecast_days=2"
            )
        url = f"{base}?latitude={lat}&longitude={lon}&{params}"
        payload = fetch_json(url, int(cfg.get("timeout_seconds", 15)))
        current = payload.get("current") or {}
        if not current:
            raise RuntimeError(f"Open-Meteo 未返回可用天气数据（{url}）")
        raw_time = str(current.get("time") or "").replace("Z", "+00:00")
        speed = float(current.get("wind_speed_10m") or 0)
        wind = f"风速 {round(speed, 1)} km/h（约 {_wind_level(speed)} 级）"
        if realtime:
            if not raw_time:
                raise RuntimeError(f"Open-Meteo 实时天气未返回观测时间（{url}）")
            temp_raw = current.get("temperature_2m")
            if temp_raw is None:
                raise RuntimeError(f"Open-Meteo 实时天气未返回当前气温（{url}）")
            apparent_raw = current.get("apparent_temperature")
            code = int(current.get("weather_code") or 0)
            # 当日 daily：预报窗口 forecast_days=1，优先取与 day_str 匹配的那天，否则取首项
            day_daily = payload.get("daily") or {}
            d_times = [str(t) for t in (day_daily.get("time") or [])]
            d_idx = d_times.index(day_str) if day_str in d_times else (0 if d_times else -1)

            def _day_val(key: str):
                arr = day_daily.get(key) or []
                return arr[d_idx] if 0 <= d_idx < len(arr) else None

            vmax, vmin = _day_val("temperature_2m_max"), _day_val("temperature_2m_min")
            temp_max = round(float(vmax), 1) if vmax not in (None, "") else None
            temp_min = round(float(vmin), 1) if vmin not in (None, "") else None
            vpre = _day_val("precipitation_sum")
            day_precip = round(float(vpre), 1) if vpre not in (None, "") else None
            vcode = _day_val("weather_code")
            day_code = int(vcode) if vcode not in (None, "") else None
            vprob = _day_val("precipitation_probability_max")
            rain_prob = int(round(float(vprob))) if vprob not in (None, "") else None
            cur_precip = round(float(current.get("precipitation") or 0), 1)
            # 今日累计降水：优先 daily，缺失时回退为当前观测值
            precip_total = day_precip if day_precip is not None else cur_precip
            # 是否有雨：以当日天气码为准，其次看降水量；当日码缺失时退回当前天气码
            eff_code = day_code if day_code is not None else code
            rain_text = rain_label(eff_code, precip_total)
            return {
                "city": city,
                "date": day_str,
                "condition": WMO_CODES.get(code, f"WMO {code}"),
                "daily_condition": WMO_CODES.get(eff_code, f"WMO {eff_code}"),
                "temperature": round(float(temp_raw), 1),
                "apparent_temperature": (
                    round(float(apparent_raw), 1) if apparent_raw not in (None, "") else None
                ),
                "temp_max": temp_max,
                "temp_min": temp_min,
                "precipitation_mm": precip_total,
                "current_precipitation_mm": cur_precip,
                "precipitation_probability_max": rain_prob,
                "has_rain": not rain_text.startswith("无"),
                "rain_text": rain_text,
                "humidity": int(current.get("relative_humidity_2m") or 0),
                "wind": wind,
                "wind_speed_kmh": round(speed, 1),
                "update_time": fmt(parse(raw_time)),
                "source_mode": "open_meteo",
                "mode": "realtime",
                "api_url": url,
            }
        daily = payload.get("daily") or {}
        times = daily.get("time") or []
        if not times:
            raise RuntimeError(f"Open-Meteo 未返回可用天气预报数据（{url}）")
        # 取与计划日期匹配的一天；若计划日期超出预报窗口则如实报错，不编造
        if day_str in times:
            idx = times.index(day_str)
        else:
            raise RuntimeError(f"Open-Meteo 预报窗口不包含 {day_str}，未生成虚构天气数据。")
        code = int((daily.get("weather_code") or [current.get("weather_code") or 0])[idx])
        update_time = fmt(parse(raw_time)) if raw_time else fmt(parse(f"{day_str}T09:00:00+08:00"))
        day_precip = round(float(daily["precipitation_sum"][idx]), 1)
        rain_text = rain_label(code, day_precip)
        data = {
            "city": city,
            "date": day_str,
            "condition": WMO_CODES.get(code, f"WMO {code}"),
            "temp_min": round(float(daily["temperature_2m_min"][idx]), 1),
            "temp_max": round(float(daily["temperature_2m_max"][idx]), 1),
            "precipitation_mm": day_precip,
            "has_rain": not rain_text.startswith("无"),
            "rain_text": rain_text,
            "humidity": int(current.get("relative_humidity_2m") or 0),
            "wind": wind,
            "update_time": update_time,
            "source_mode": "open_meteo",
            "api_url": url,
        }
        return data

    def fetch(self, task: dict, context: ExecutionContext) -> AdapterResult:
        cfg: Dict[str, Any] = json.loads(task.get("source_config") or "{}")
        source = cfg.get("source", "mock")
        city = cfg.get("city", "北京")
        date_mode = cfg.get("date_mode", "today")
        mode = str(cfg.get("mode", "forecast"))
        realtime = mode in {"realtime", "current", "hourly"}
        target_date = context.scheduled_at.date()
        if date_mode == "tomorrow":
            target_date += timedelta(days=1)
        day_str = target_date.isoformat()

        if str(source).startswith(("http://", "https://")):
            data = self._fetch_open_meteo(cfg, city, day_str)
            source_item = SourceItem(
                kind="weather",
                title=(
                    f"{city}{data['update_time']}实时天气（Open-Meteo）"
                    if realtime
                    else f"{city}{day_str}实况与预报（Open-Meteo）"
                ),
                url=data["api_url"],
                published_at=data["update_time"],
                raw=data,
            )
            sources = [source_item]
            metadata: Dict[str, Any] = {
                "source_mode": "open_meteo",
                "api_url": data["api_url"],
                "data_note": (
                    "Open-Meteo 实时天气接口（current；观测时间见 update_time；无模拟数据）"
                    if realtime
                    else "Open-Meteo 真实天气接口（无模拟数据）"
                ),
            }
            if realtime:
                stamp = str(data.get("update_time") or "")
                short_stamp = stamp[5:16].replace("T", " ") if len(stamp) >= 16 else stamp
                title = f"{city}实时天气（{short_stamp}）"
            elif mode == "daily_summary":
                data["summary"] = (
                    f"{city}{day_str}天气总结：{data['condition']}，"
                    f"最高 {data['temp_max']}℃ ~ 最低 {data['temp_min']}℃，"
                    f"{data.get('rain_text', '')}，日降水量 {data['precipitation_mm']} mm，"
                    f"湿度 {data['humidity']}%，{data['wind']}"
                    f"（数据更新时间 {data['update_time']}，来源 Open-Meteo）。"
                )
                title = f"{city}每日天气总结（{day_str}）"
            else:
                title = f"{city}天气查询（{day_str}）"
            return AdapterResult(
                title=title,
                data=data,
                sources=sources,
                missing_fields=[],
                metadata=metadata,
            )

        if source != "mock":
            raise RuntimeError(f"不支持的天气来源: {source}")

        fixture_path = resolve_path(cfg.get("fixture_file", "data/weather_fixture.json"))
        payload = json.loads(Path(fixture_path).read_text(encoding="utf-8"))
        conditions = payload.get("conditions", ["晴", "多云"])
        seed = int(hashlib.md5(f"{city}|{day_str}".encode()).hexdigest()[:8], 16)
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
