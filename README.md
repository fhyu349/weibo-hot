# 微博热搜十分钟快照

每 10 分钟由 GitHub Actions 抓一次微博热搜主榜，
按天追加，滚动保留最近 **30 天**。跟你的电脑开不开机无关。

## 数据源

```
GET https://weibo.com/ajax/side/hotSearch
```

免 key，带普通浏览器 UA + Referer 即可。只取 `data.realtime`（主榜，约 50 条），
不取 `hotgov` / `hotgovs`（置顶要闻）与文娱等子榜，广告位不进历史。

## 目录

```
data/snapshots/YYYY-MM-DD.jsonl  当天快照，一行一个（追加写）
data/latest.json                 最新一次快照
data/index.json                  窗口内有哪些天
scripts/01_抓取_微博热搜.py        抓取脚本，本地也能跑
.github/workflows/hourly.yml     每 10 分钟定时任务
```

一天一个 JSONL，一行一个快照；追加写让 git 只存增量。
同一 10 分钟桶内重复跑会覆盖该行，不会重复累积。
每行只存 6 个必要字段，搜索链接和备注都能从词推出来。

## 快照行结构

`data/snapshots/YYYY-MM-DD.jsonl` 每行：

```jsonc
{
  "t": "2026-11-29T15:07:26Z",        // 抓取时间（UTC）
  "b": "2026-11-29T15:00",            // 10 分钟桶，同桶重复运行会覆盖
  "f": ["rank","word","note","word_scheme","url",
        "heat_raw","heat_text","label","flag","is_topic"],
  "items": [
    [1, "热搜词", "", "#热搜词#", "https://s.weibo.com/weibo?q=...",
     1151077, "115.1万", "热", 0, 1]
  ]
}
```

`f` 是列名清单，`items` 里每行按它的顺序排。字段与微博接口一一对应，
不做裁剪，后续折算上榜段时信息齐全。

## 本地运行

```bash
python scripts/01_抓取_微博热搜.py --repo-dir .
python scripts/01_抓取_微博热搜.py --repo-dir . --dry-run
```

零依赖，只用标准库。

## 读取方式

```
# 境外 / 有代理
https://raw.githubusercontent.com/fhyu349/weibo-hot/main/data/latest.json
https://raw.githubusercontent.com/fhyu349/weibo-hot/main/data/index.json

# 国内直连（raw 会被 reset，用镜像）
https://gh-proxy.com/https://raw.githubusercontent.com/fhyu349/weibo-hot/main/data/latest.json
https://gh-proxy.com/https://raw.githubusercontent.com/fhyu349/weibo-hot/main/data/index.json
```

这个仓库是 `61129 数据集中心` 的数据源之一，由其中的「从 GitHub 接续」按钮按需回补。
