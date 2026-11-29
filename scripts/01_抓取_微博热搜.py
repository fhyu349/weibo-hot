#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓取微博热搜主榜，每 10 分钟一次，按天追加，滚动保留 30 天。

数据源：微博站内接口 https://weibo.com/ajax/side/hotSearch
  免 key，带普通浏览器 UA + Referer 即可；只取 data.realtime（主榜，约 50 条），
  不取 hotgov/hotgovs（置顶要闻）与文娱等子榜，广告位跳过。

落盘（追加写，git 只存增量）：
  data/snapshots/YYYY-MM-DD.jsonl  一行一个快照
  data/latest.json                 最新一次（页面/程序快速取当前榜）
  data/index.json                  窗口内有哪些天

每行只存 6 个必要字段，其余（搜索链接、备注）都能从词推出来：
  t                            快照时间（UTC，ISO）
  items[[rank, word, word_scheme, heat_raw, label, is_topic], ...]

同一 10 分钟桶内重复运行会覆盖该行，不会重复追加。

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
from datetime import datetime, timezone
from pathlib import Path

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
    """归一化成紧凑数组：[名次, 词, 话题形式, 热度, 标签, 是否话题]。"""
    body = payload.get("data") or {}
    rows: list[list] = []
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
        rows.append([
            rank,
            word,
            scheme,
            heat,
            (item.get("label_name") or item.get("icon_desc") or "").strip(),
            1 if (str(scheme).startswith("#") or item.get("topic_flag")) else 0,
        ])
        seen.add(word)
    if not rows:
        raise RuntimeError("接口返回空榜单")
    return rows


def bucket_of(ts: datetime) -> str:
    """10 分钟桶，用于同一桶内重复运行去重。"""
    return ts.strftime("%Y-%m-%dT%H:") + f"{ts.minute // 10}0"


def prune(snap_dir: Path, keep: int = WINDOW_DAYS) -> list[str]:
    files = sorted(snap_dir.glob("*.jsonl"))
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
    snap_dir = repo / "data" / "snapshots"
    now = datetime.now(timezone.utc)
    captured_at = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    bucket = bucket_of(now)
    day = captured_at[:10]

    items = fetch()
    print(f"抓取微博热搜 @ {captured_at}：{len(items)} 条")
    print("Top5：" + "，".join(f"{r[0]}.{r[1]}({r[3]:,})" for r in items[:5]))

    if args.dry_run:
        print("dry-run，不写文件")
        return 0

    snap_dir.mkdir(parents=True, exist_ok=True)
    target = snap_dir / f"{day}.jsonl"
    line = json.dumps({"t": captured_at, "b": bucket, "items": items},
                      ensure_ascii=False, separators=(",", ":"))

    kept: list[str] = []
    if target.exists():
        for raw in target.read_text(encoding="utf-8").splitlines():
            if not raw.strip():
                continue
            try:
                if json.loads(raw).get("b") == bucket:
                    continue          # 同一 10 分钟桶，覆盖
            except Exception:  # noqa: BLE001
                pass
            kept.append(raw)
    kept.append(line)
    target.write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")
    print(f"追加 data/snapshots/{day}.jsonl（当天第 {len(kept)} 个快照）")

    removed = prune(snap_dir, args.window)
    if removed:
        print("滚出窗口，删除：" + ", ".join(removed))

    (repo / "data" / "latest.json").write_text(
        json.dumps({"date": day, "captured_at": captured_at, "bucket": bucket,
                    "count": len(items), "items": items},
                   ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8", newline="\n")

    dates = sorted(p.stem for p in snap_dir.glob("*.jsonl"))
    (repo / "data" / "index.json").write_text(
        json.dumps({"updated_at": captured_at, "window_days": args.window,
                    "latest": dates[-1] if dates else None,
                    "count": len(dates), "dates": dates},
                   ensure_ascii=False, indent=2),
        encoding="utf-8", newline="\n")
    print(f"窗口内 {len(dates)} 天：{dates[0]} → {dates[-1]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
