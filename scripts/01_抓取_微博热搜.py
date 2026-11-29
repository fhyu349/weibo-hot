#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓取微博热搜主榜，按天归档，滚动保留 30 天。

数据源：微博站内接口 https://weibo.com/ajax/side/hotSearch
  免 key，带普通浏览器 UA + Referer 即可；只取 data.realtime（主榜，约 50 条），
  不取 hotgov/hotgovs（置顶要闻）与文娱等子榜，广告位跳过。

落盘：
  data/daily/YYYY-MM-DD.json   当天所有整点快照（同一小时重复跑会覆盖，不重复累积）
  data/latest.json             最新一次快照，方便一次请求拿当前榜
  data/index.json              窗口内有哪些天

用法：
  python scripts/01_抓取_微博热搜.py --repo-dir .
  python scripts/01_抓取_微博热搜.py --repo-dir . --dry-run
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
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
WINDOW_DAYS = 30


def fetch(retries: int = 4, timeout: int = 20) -> list[dict]:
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


def parse(payload: dict) -> list[dict]:
    body = payload.get("data") or {}
    rows: list[dict] = []
    seen: set[str] = set()
    rank = 0
    for item in body.get("realtime") or []:
        if not isinstance(item, dict):
            continue
        if item.get("is_ad") or item.get("ad_type"):
            continue                      # 广告位不进口径
        word = (item.get("word") or item.get("note") or "").strip().strip("#").strip()
        if not word or word in seen:
            continue
        try:
            heat = int(item.get("num") or item.get("raw_hot") or 0)
        except (TypeError, ValueError):
            heat = 0
        scheme = (item.get("word_scheme") or item.get("note") or word).strip()
        rank += 1
        rows.append({
            "rank": rank,
            "word": word,
            "word_scheme": scheme,
            "note": (item.get("note") or "").strip(),
            "url": "https://s.weibo.com/weibo?q=" + quote(scheme or word, safe=""),
            "heat_raw": heat,
            "heat_text": heat_text(heat),
            "label": (item.get("label_name") or item.get("icon_desc") or "").strip(),
            "flag": int(item.get("flag") or 0),
            "is_topic": 1 if (str(scheme).startswith("#") or item.get("topic_flag")) else 0,
        })
        seen.add(word)
    if not rows:
        raise RuntimeError("接口返回空榜单")
    return rows


def heat_text(n: int) -> str:
    if n >= 100_000_000:
        return f"{n / 100_000_000:.1f}亿"
    if n >= 10_000:
        return f"{n / 10_000:.1f}万"
    return str(n)


def prune(daily_dir: Path, keep: int = WINDOW_DAYS) -> list[str]:
    files = sorted(daily_dir.glob("*.json"))
    removed = []
    for old in files[:-keep] if len(files) > keep else []:
        old.unlink()
        removed.append(old.stem)
    return removed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-dir", default=".")
    ap.add_argument("--window", type=int, default=WINDOW_DAYS)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    repo = Path(args.repo_dir).resolve()
    daily_dir = repo / "data" / "daily"
    now = datetime.now(timezone.utc)
    captured_at = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    hour = captured_at[:13]                # 2026-11-29T14
    day = captured_at[:10]

    rows = fetch()
    print(f"抓取微博热搜 @ {captured_at}：{len(rows)} 条")
    print("Top5：" + "，".join(f"{r['rank']}.{r['word']}({r['heat_text']})" for r in rows[:5]))

    snapshot = {"hour": hour, "captured_at": captured_at, "count": len(rows), "items": rows}
    if args.dry_run:
        print("dry-run，不写文件")
        return 0

    daily_dir.mkdir(parents=True, exist_ok=True)
    target = daily_dir / f"{day}.json"
    if target.exists():
        doc = json.loads(target.read_text(encoding="utf-8"))
        snaps = [s for s in (doc.get("snapshots") or []) if s.get("hour") != hour]
    else:
        doc = {"date": day, "source": {"api": API, "page": "https://s.weibo.com/top/summary"}}
        snaps = []
    snaps.append(snapshot)
    snaps.sort(key=lambda s: s.get("hour") or "")
    doc["snapshots"] = snaps
    doc["updated_at"] = captured_at
    target.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")),
                      encoding="utf-8", newline="\n")
    print(f"写入 data/daily/{day}.json（当天第 {len(snaps)} 个整点快照）")

    removed = prune(daily_dir, args.window)
    if removed:
        print("滚出窗口，删除：" + ", ".join(removed))

    latest = {"date": day, **snapshot}
    (repo / "data" / "latest.json").write_text(
        json.dumps(latest, ensure_ascii=False, separators=(",", ":")), encoding="utf-8", newline="\n")

    dates = sorted(p.stem for p in daily_dir.glob("*.json"))
    index = {"updated_at": captured_at, "window_days": args.window,
             "latest": dates[-1] if dates else None, "count": len(dates), "dates": dates}
    (repo / "data" / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    print(f"窗口内 {len(dates)} 天：{dates[0]} → {dates[-1]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
