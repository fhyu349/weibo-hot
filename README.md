# 微博热搜主榜 · 采集

目标：**每 10 分钟**抓一次微博热搜主榜（`data.realtime`），把“上过的词”记成
**一词一行**的档案，不重复、尽量不缺。

## 架构

| 层 | 角色 |
| --- | --- |
| **Supabase pg_cron + pg_net**（主） | `supabase/01_weibo_cron.sql`，每 10 分钟抓一次，原始 API 响应写进 `weibo_snapshots` |
| **GitHub Actions**（兜底） | 每 10 分钟一轮，pg_cron 没部署/抓不到时补；pg_cron 稳定后可只留 `workflow_dispatch` |
| **本机 61129 数据集中心** | 读 `weibo_snapshots`，折成 `weibo-hot-words`：一词一行，长期保存 |

原始快照是折叠原料，只保留 **15 天**；最终交付物是本机的词条档案，不存逐快照
50 条切片。

## 数据源

```
GET https://weibo.com/ajax/side/hotSearch
```

免 key，带普通浏览器 UA + Referer 即可。只取 `data.realtime`（主榜，约 50 条），
不取置顶要闻与文娱子榜，广告位跳过。

## Supabase 常开采样（推荐先做）

在 Supabase Dashboard → SQL Editor 执行：

```
supabase/01_weibo_cron.sql
```

它会：

- 建 `weibo_fetch_log`（抓取台账）；
- 建 `weibo_fetch()` / `weibo_ingest()` / `weibo_cleanup()`；
- 每 10 分钟抓一次，原始响应整段写进 `weibo_snapshots.items`；
- 每天清理 15 天前的快照。

执行后手动验证一次：

```sql
select public.weibo_fetch();
-- 等 10 秒
select id, status_code, left(content, 200)
from net._http_response order by id desc limit 1;
```

`status_code=200` 且内容是 `{"ok":1,...}` 才算通。如果是 HTML/403，说明 Supabase
出网被微博挡了，改用 GitHub 兜底或国内 VPS，不要继续用 pg_net。

## GitHub Actions 兜底

`.github/workflows/hourly.yml` 每 10 分钟跑一次，写入同一张 `weibo_snapshots`。
本机接续会按 10 分钟桶去重，双跑不会重复计数。pg_cron 稳定后，建议把
`schedule` 删掉，只留 `workflow_dispatch` 手动补采。

## 快照的两种形状

`weibo_snapshots.items` 兼容两种，本机接续都能解析：

1. GitHub 抓取端：`{"f": [列名...], "rows": [[...], ...]}`
2. Supabase pg_net：完整 API 响应 `{"ok":1,"data":{"realtime":[...]}}`

## 本机词条档案

数据集中心 slug `weibo-hot-words`，表 `ds_weibo_hot_words`，主键 `word`：

- `first_seen` / `last_seen`
- `first_rank` / `last_rank` / `best_rank` / `worst_rank`
- `peak_heat` / `peak_heat_text`
- `appearances`（被采样到的次数）
- `run_count`（上榜了几段，回榜 +1）
- `active`（当前是否在榜）
- `last_snapshot` / `updated_at`
- 最新 `note` / `url` / `label` / `flag` / `is_topic`

回榜不新建行，只把 `run_count` +1；同一个词永远只有一行。

## 本地运行

```bash
SUPABASE_URL=... SUPABASE_SERVICE_KEY=... python scripts/01_抓取_微博热搜.py
python scripts/01_抓取_微博热搜.py --dry-run
```

零依赖，只用标准库。

## 已知边界

- 采样再密也只能看到采样时刻的榜；两格之间出现又消失的词，接口不会补。
- 采样缺口超过 20 分钟时，本机接续会在结果里点名“段边界不可靠”。
- 历史不能回补；要做完整档案只能从现在起稳定采样。
