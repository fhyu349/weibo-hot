# 微博热搜每小时快照

每小时第 5 分钟由 GitHub Actions 抓一次微博热搜主榜，
按天归档，滚动保留最近 **30 天**。跟你的电脑开不开机无关。

## 数据源

```
GET https://weibo.com/ajax/side/hotSearch
```

免 key，带普通浏览器 UA + Referer 即可。只取 `data.realtime`（主榜，约 50 条），
不取 `hotgov` / `hotgovs`（置顶要闻）与文娱等子榜，广告位不进历史。

## 目录

```
data/daily/YYYY-MM-DD.json   当天所有整点快照
data/latest.json             最新一次快照
data/index.json              窗口内有哪些天
scripts/01_抓取_微博热搜.py    抓取脚本，本地也能跑
.github/workflows/hourly.yml 每小时定时任务
```

一天一个文件，里面放 24 个整点快照，避免 hourly 目录攒出几百个碎文件。
同一小时重复跑会覆盖该小时，不会重复累积。

## 单日文件结构

```jsonc
{
  "date": "2026-11-29",
  "updated_at": "2026-11-29T14:05:12Z",
  "snapshots": [
    {
      "hour": "2026-11-29T14",
      "captured_at": "2026-11-29T14:05:12Z",
      "count": 50,
      "items": [
        {
          "rank": 1,                 // 主榜名次，从 1 开始
          "word": "热搜词",           // 去掉首尾 # 的词
          "word_scheme": "#热搜词#",   // 原始话题形式
          "note": "",
          "url": "https://s.weibo.com/weibo?q=...",
          "heat_raw": 1234567,       // 热度原始值
          "heat_text": "123.5万",     // 展示用
          "label": "热",              // 标签：热/新/沸…
          "flag": 0,
          "is_topic": 1              // 是否话题
        }
      ]
    }
  ]
}
```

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
