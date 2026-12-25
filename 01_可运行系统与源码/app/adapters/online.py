"""在线数据源公共工具：真实 RSS / JSON 接口读取，失败时如实抛出错误。"""
from __future__ import annotations

import gzip
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from html import unescape
from typing import Any, Dict, List, Tuple

from ..timeutil import fmt

USER_AGENT = "Mozilla/5.0 (compatible; GradTaskAgent/1.0)"


def _get(url: str, timeout: int) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            if raw[:2] == b"\x1f\x8b" or "gzip" in (resp.headers.get("Content-Encoding") or "").lower():
                raw = gzip.decompress(raw)
            return raw
    except Exception as exc:
        raise RuntimeError(f"在线数据源获取失败（{url}）：{exc}") from exc


def fetch_json(url: str, timeout: int = 15) -> Any:
    raw = _get(url, timeout)
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"在线数据源不是有效的 JSON（{url}）：{exc}") from exc


def clean_text(value: str) -> str:
    """去掉 RSS 描述中的 HTML 标签与实体，保留原始文本，不改写含义。"""
    text = re.sub(r"<[^>]+>", " ", value or "")
    return re.sub(r"\s+", " ", unescape(text)).strip()


def parse_pub_date(value: str) -> str:
    if not value:
        return ""
    try:
        return fmt(parsedate_to_datetime(value))
    except (TypeError, ValueError):
        return ""


def fetch_rss(url: str, timeout: int = 15) -> Tuple[List[Dict[str, str]], str]:
    """返回 (条目列表, 频道标题)；每条含 title/link/published_at/description/publisher。"""
    raw = _get(url, timeout)
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise RuntimeError(f"在线数据源不是有效的 RSS/XML（{url}）：{exc}") from exc
    channel = root.find("channel")
    if channel is None:
        raise RuntimeError(f"在线数据源缺少 RSS channel（{url}）")
    publisher = (channel.findtext("title") or "").strip()
    rows: List[Dict[str, str]] = []
    for node in channel.findall("item"):
        title = clean_text(node.findtext("title") or "")
        link = (node.findtext("link") or "").strip()
        if not title or not link:
            continue
        rows.append(
            {
                "title": title,
                "link": link,
                "published_at": parse_pub_date(node.findtext("pubDate") or ""),
                "description": clean_text(node.findtext("description") or ""),
                "publisher": publisher,
            }
        )
    if not rows:
        raise RuntimeError(f"在线数据源未返回可用条目（{url}）")
    return rows, publisher
