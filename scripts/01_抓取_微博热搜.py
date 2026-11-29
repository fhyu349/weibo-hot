#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓取微博热搜主榜，直接写入 Supabase（仓库只存代码，不存数据）。

数据源：https://weibo.com/ajax/side/hotSearch（免 key，带 UA + Referer 即可）
一次快照一行：t = 抓取时间，items = {"f": 列名, "rows": [[...], ...]}，
字段与接口一一对应，不做裁剪。只保留最近 15 天，旧数据每次跑完就删。

环境变量：
    SUPABASE_URL / SUPABASE_SERVICE_KEY

用法：
    python scripts/01_抓取_微博热搜.py
    python scripts/01_抓取_微博热搜.py --dry-run
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

API = "https://weibo.com/ajax/side/hotSearch"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/126.0.0.0 Safari/537.36"),
    "Referer": "https://weibo.com/",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
FIELDS = ["rank", "word", "note", "word_scheme", "url",
          "heat_raw", "heat_text", "label", "flag", "is_topic"]

TABLE = "weibo_snapshots"
RETENTION_DAYS = 15

SB_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SB_KEY = os.environ.get("SUPABASE_SERVICE_KEY", "")


def heat_text(n: int) -> str:
    if n >= 100_000_000:
        return f"{n / 100_000_000:.1f}亿"
    if n >= 10_000:
        return f"{n / 10_000:.1f}万"
    return str(n)


def fetch(retries: int = 4, timeout: int = 20) -> list[list]:
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(API, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            if not isinstance(payload, dict) or payload.get("ok") != 1:
                raise RuntimeError(f"接口返回异常：{str(payload)[:120]}")
            return parse(payload)
        except Exception as exc:  # noqa: BLE001
            last = exc
            wait = 3 * (attempt + 1)
            print(f"  ! 第 {attempt + 1} 次失败：{exc}，{wait}s 后重试", file=sys.stderr)
            time.sleep(wait)
    raise SystemExit(f"抓取失败：{last}")


def parse(payload: dict) -> list[list]:
    """按 FIELDS 顺序：名次、词、备注、话题形式、链接、热度原值/展示、标签、flag、是否话题。"""
    body = payload.get("data") or {}
    rows: list[list] = []
    seen: set[str] = set()
    rank = 0
    for item in body.get("realtime") or []:
        if not isinstance(item, dict):
            continue
        if item.get("is_ad") or item.get("ad_type"):
            continue
        word = (item.get("word") or item.get("note") or "").strip().strip("#").strip()
        if not word or word in seen:
            continue
        try:
            heat = int(item.get("num") or item.get("raw_hot") or 0)
        except (TypeError, ValueError):
            heat = 0
        scheme = (item.get("word_scheme") or item.get("note") or word).strip()
        rank += 1
        rows.append([
            rank, word, (item.get("note") or "").strip(), scheme,
            "https://s.weibo.com/weibo?q=" + quote(scheme or word, safe=""),
            heat, heat_text(heat),
            (item.get("label_name") or item.get("icon_desc") or "").strip(),
            int(item.get("flag") or 0),
            1 if (str(scheme).startswith("#") or item.get("topic_flag")) else 0,
        ])
        seen.add(word)
    if not rows:
        raise RuntimeError("接口返回空榜单")
    return rows


def sb(path: str, method: str = "GET", payload=None, extra: dict | None = None):
    url = f"{SB_URL}/rest/v1/{path}"
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"apikey": SB_KEY, "Authorization": f"Bearer {SB_KEY}",
               "Content-Type": "application/json"}
    headers.update(extra or {})
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = resp.read().decode()
        return resp.status, (json.loads(body) if body.strip() else None)



def canon_hash(rows) -> str:
    """与接续端一致的规范化哈希：时间字段不参与（数据库会改写其文本形式）。"""
    import hashlib
    parts = []
    for r in rows:
        d = {k: v for k, v in dict(r).items() if k not in ("captured_at", "t")}
        parts.append(json.dumps(d, ensure_ascii=False, sort_keys=True,
                                separators=(",", ":")))
    parts.sort()
    return hashlib.sha256(("[" + ",".join(parts) + "]").encode("utf-8")).hexdigest()


def save_checksum(source: str, batch: str, rows: list) -> None:
    """把这一批的校验和记到云端，供本机接续时核对是否被篡改。

    批次键统一截到秒（去掉 Z / +00:00），否则数据库返回的时区写法对不上，
    本机查不到校验和就会静默跳过比对。
    """
    batch = str(batch)[:19]
    try:
        sb("ingest_checksums?on_conflict=source,batch", "POST",
           [{"source": source, "batch": batch, "rows": len(rows),
             "sha256": canon_hash(rows)}],
           {"Prefer": "resolution=merge-duplicates,return=minimal"})
        print(f"  校验和已记：{source}/{batch}（{len(rows)} 行）")
    except Exception as exc:  # noqa: BLE001
        print(f"  ! 记校验和失败：{exc}", file=sys.stderr)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    now = datetime.now(timezone.utc)
    captured = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    items = fetch()
    print(f"抓取 @ {captured}：{len(items)} 条")
    print("Top5：" + "，".join(f"{r[0]}.{r[1]}({r[6]})" for r in items[:5]))

    if args.dry_run:
        print("dry-run，不写库")
        return 0
    if not SB_URL or not SB_KEY:
        raise SystemExit("缺少 SUPABASE_URL / SUPABASE_SERVICE_KEY")

    row = {"t": captured, "items": {"f": FIELDS, "rows": items}}
    st, _ = sb(f"{TABLE}?on_conflict=t", "POST", [row],
               {"Prefer": "resolution=merge-duplicates,return=minimal"})
    print(f"写入 Supabase：HTTP {st}")
    save_checksum("weibo", captured, [row])

    cutoff = (now - timedelta(days=RETENTION_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    st2, _ = sb(f"{TABLE}?t=lt.{cutoff}", "DELETE", None, {"Prefer": "return=minimal"})
    print(f"清理 {cutoff} 之前的数据：HTTP {st2}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
