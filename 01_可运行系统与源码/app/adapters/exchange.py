"""人民币汇率速览适配器：固定 CNY 为基准，通过 Frankfurter 真实接口查询所选目标币种。"""
from __future__ import annotations

import json
from typing import Any, Dict, List

from ..models import AdapterResult, SourceItem
from ..timeutil import fmt, now
from .base import BaseAdapter, ExecutionContext, registry
from .online import fetch_json

BASE_CURRENCY = "CNY"
BASE_NAME = "人民币"
DEFAULT_SOURCE = "https://api.frankfurter.dev/v1/latest"
DEFAULT_SYMBOLS = ["USD", "EUR", "JPY", "GBP", "HKD"]
CURRENCY_NAMES = {
    "USD": "美元",
    "EUR": "欧元",
    "JPY": "日元",
    "GBP": "英镑",
    "HKD": "港元",
    "AUD": "澳元",
    "CAD": "加元",
    "CHF": "瑞士法郎",
    "SGD": "新加坡元",
    "KRW": "韩元",
    "NZD": "新西兰元",
    "SEK": "瑞典克朗",
    "NOK": "挪威克朗",
    "DKK": "丹麦克朗",
    "PLN": "波兰兹罗提",
    "CZK": "捷克克朗",
    "HUF": "匈牙利福林",
    "TRY": "土耳其里拉",
    "BRL": "巴西雷亚尔",
    "MXN": "墨西哥比索",
    "ZAR": "南非兰特",
    "INR": "印度卢比",
    "IDR": "印度尼西亚盾",
    "MYR": "马来西亚林吉特",
    "PHP": "菲律宾比索",
    "THB": "泰铢",
    "ILS": "以色列新谢克尔",
    "ISK": "冰岛克朗",
    "RON": "罗马尼亚列伊",
}


class ExchangeAdapter(BaseAdapter):
    """固定基准货币 CNY，仅允许切换目标币种，不生成模拟汇率。"""

    type_name = "exchange"

    def fetch(self, task: dict, context: ExecutionContext) -> AdapterResult:
        cfg: Dict[str, Any] = json.loads(task.get("source_config") or "{}")
        source = str(cfg.get("source") or DEFAULT_SOURCE).strip()
        timeout = int(cfg.get("timeout_seconds") or 15)
        requested = cfg.get("symbols") or DEFAULT_SYMBOLS
        if isinstance(requested, str):
            requested = [s.strip().upper() for s in requested.replace("，", ",").split(",") if s.strip()]
        symbols: List[str] = []
        for sym in requested:
            code = str(sym).strip().upper()
            if code == BASE_CURRENCY or code in ("CNY", "RMB"):
                continue
            if code not in CURRENCY_NAMES:
                raise ValueError(f"不支持的目标币种: {code}")
            if code not in symbols:
                symbols.append(code)
        if not symbols:
            raise ValueError("至少选择一个目标币种（人民币 CNY 固定为基准，不可作为目标）")

        url = f"{source}?base={BASE_CURRENCY}&symbols={','.join(symbols)}"
        payload = fetch_json(url, timeout)
        rates = payload.get("rates") or {}
        if not isinstance(rates, dict) or not rates:
            raise RuntimeError(f"汇率接口未返回有效数据（{url}）")
        date_str = str(payload.get("date") or "")
        if not date_str:
            raise RuntimeError(f"汇率接口未返回参考日期（{url}）")

        items: List[Dict[str, Any]] = []
        missing: List[str] = []
        for code in symbols:
            if code not in rates or rates[code] is None:
                missing.append(code)
                continue
            rate = round(float(rates[code]), 6)
            items.append({
                "code": code,
                "name": CURRENCY_NAMES.get(code, code),
                "rate": rate,
                "display": f"1 {BASE_CURRENCY} = {rate} {code}",
            })
        if not items:
            raise RuntimeError(f"汇率接口未返回所选币种的汇率（{url}）")

        data = {
            "base": BASE_CURRENCY,
            "base_name": BASE_NAME,
            "base_locked": True,
            "date": date_str,
            "items": items,
            "symbols": [it["code"] for it in items],
            "source_mode": "frankfurter",
            "api_url": url,
            "updated_at": fmt(now()),
        }
        source_item = SourceItem(
            kind="exchange",
            title=f"人民币对 {', '.join(it['code'] for it in items)} 参考汇率（{date_str}）",
            url=url,
            published_at=date_str,
            raw=payload,
        )
        return AdapterResult(
            title=f"每日人民币汇率速览（{date_str}）",
            data=data,
            sources=[source_item],
            missing_fields=missing,
            metadata={
                "source_mode": "frankfurter",
                "api_url": url,
                "base": BASE_CURRENCY,
                "base_locked": True,
                "symbols": data["symbols"],
                "data_note": "Frankfurter 真实参考汇率（欧洲央行数据），基准货币固定为人民币 CNY",
            },
        )


registry.register(ExchangeAdapter())
