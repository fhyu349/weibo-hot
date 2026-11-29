# 微博热搜 · 采集

每 10 分钟由 GitHub Actions 抓一次微博热搜主榜，
**数据直接写进 Supabase**（不落仓库）。仓库只存代码。

## 数据源

```
GET https://weibo.com/ajax/side/hotSearch
```

免 key，带普通浏览器 UA + Referer 即可。只取 `data.realtime`（主榜，约 50 条），
不取置顶要闻与文娱子榜，广告位跳过。

## 目录

```
scripts/01_抓取_微博热搜.py        抓取 + 写 Supabase + 清理 30 天前数据
.github/workflows/hourly.yml      每 10 分钟的定时任务
```

## 数据存在哪

Supabase 表 `weibo_snapshots`，一次快照一行：

| 列 | 含义 |
| --- | --- |
| `t` | 抓取时间（timestamptz） |
| `items` | `{"f": [列名...], "rows": [[...], ...]}`，字段与接口一一对应 |

列顺序：`rank, word, note, word_scheme, url, heat_raw, heat_text, label, flag, is_topic`。

只保留最近 **30 天**，脚本每次跑完自动删除更早的快照。

## 运行时需要的密钥

仓库 Settings → Secrets：`SUPABASE_URL`、`SUPABASE_SERVICE_KEY`。

## 本地运行

```bash
SUPABASE_URL=... SUPABASE_SERVICE_KEY=... python scripts/01_抓取_微博热搜.py
python scripts/01_抓取_微博热搜.py --dry-run
```

零依赖，只用标准库。

本机由 `61129 数据集中心` 从 Supabase 接续，并把快照折算成"上榜段"再入库。
