# Pickstack 自研数据采集管线（collector）

自研的公开数据采集管线。**只采公开、免登录、无鉴权的数据源**，不登录、不提交表单、不修改任何远端状态。
与 `scripts/fetch_*.py`（抓原站 stringers.io）完全独立，**本管线不触碰 stringers.io 的任何接口或页面**。

---

## 1. 架构

```
collector/
├── collect.mjs              # 入口：--source appstore|play|meta|github|all [--limit N] [--smoke]
├── lib/common.mjs           # 礼貌抓取（UA/超时/指数退避/限速）、JSONL 增量落盘、日志、浏览器封装
├── sources/
│   ├── appstore.mjs         # App Store：iTunes Search API + RSS 榜单
│   ├── play.mjs             # Google Play：无头 Chrome 渲染榜单页 + 详情页
│   ├── meta.mjs             # Meta 广告资料库：无头 Chrome 渲染公开搜索页
│   └── github.mjs           # GitHub：公开 Search API（遵守 rate limit）
├── launchd/
│   ├── com.pickstack.collector.plist   # macOS 定时任务（每天 03:00）
│   └── run.sh                          # launchd 包装脚本（自动探测 node）
├── package.json            # 仅依赖 puppeteer-core（复用本机 Chrome，不下载 Chromium）
└── node_modules/           # 项目内安装，未污染全局

data/raw/self/               # 唯一落盘目录
├── appstore_charts.jsonl    # 榜单快照（按 chart+日期+appId 去重）
├── appstore_apps.jsonl      # App 全量元数据
├── play_charts.jsonl
├── play_apps.jsonl
├── meta_ads.jsonl
├── github_repos.jsonl
├── *_summary.json           # 每个源本次运行的统计
├── run_report_*.json        # 每次入口运行的汇总报告
└── logs/collect-YYYY-MM-DD.log   # 结构化 JSON 日志（按天）
```

### 公共能力（`lib/common.mjs`）

| 能力 | 实现 |
|---|---|
| User-Agent | 统一 Chrome 159 UA |
| 超时 | `AbortController`，默认 30s |
| 重试 | 指数退避（2s → 4s → 8s → 16s，上限 60s），最多 4 次 |
| 429/403/503 | 优先读 `Retry-After`，否则指数退避，**并写 warn 日志** |
| 4xx（非限流） | 不重试，直接失败 |
| 请求间隔 | 同源 ≥1.1s（Play 详情 2.5s，Meta 4s，GitHub search 6.5s） |
| 熔断 | 连续失败达阈值即停止该源（Play 8 次 / Meta 3 次 / GitHub 3 次 / App Store 5 批），不死循环 |
| 断点续跑 | `JsonlStore` 启动时读入已有 key，重复 key 跳过；中途 kill 重跑不丢不重 |
| 无头浏览器 | puppeteer-core 复用 `/Applications/Google Chrome.app`，`--headless=new`，抹掉 `navigator.webdriver` |

---

## 2. 各数据源：抓什么、怎么抓、字段清单

### 2.1 App Store（`--source appstore`）

- **怎么抓**：
  - 榜单：`https://itunes.apple.com/us/rss/{topfreeapplications|toppaidapplications|topgrossingapplications}/limit=200/json`（官方 RSS JSON）
  - 补量：`https://itunes.apple.com/search?term=...&entity=software&limit=25`（15 个种子词）
  - 详情：`https://itunes.apple.com/lookup?id=<id1,id2,...>&entity=software`（批量 50 个/次）
- **纯 HTTP，无需浏览器**。
- **字段（`appstore_apps.jsonl`，34 个）**：
  `appId, bundleId, name, developer, developerId, sellerName, category, categoryId, genres, rating, ratingCount, ratingCurrentVersion, ratingCountCurrentVersion, price, currency, formattedPrice, releaseDate, currentVersionReleaseDate, version, minimumOsVersion, fileSizeBytes, contentRating, icon, storeUrl, description, releaseNotes, screenshots, ipadScreenshots, languages, features, advisories, source, fetchedAt`
- **榜单字段（`appstore_charts.jsonl`）**：`chart, country, rank, date, appId, bundleId, name, developer, developerUrl, category, categoryId, releaseDate, price, currency, icon, storeUrl, fetchedAt`

### 2.2 Google Play（`--source play`）

- **怎么抓**：无头 Chrome 渲染（页面是 JS 渲染，curl 拿不到结构化内容）
  - 榜单页 5 个：`/store/apps/top`、`/store/apps/category/{EDUCATION|PRODUCTIVITY|GAME|FINANCE}`（`?hl=en&gl=us`）
  - 详情页：`/store/apps/details?id=<pkg>&hl=en&gl=us`，DOM 只读提取（`itemprop` 与类名选择器）
- **字段（`play_apps.jsonl`）**：
  `appId, name, developer, developerUrl, category, categorySlug, rating, ratingLabel, ratingCountText, installsText, contentRating, updatedOn, releasedOn, icon, description, descriptionFull, screenshots[], storeUrl, source, fetchedAt`
  > 注：`description` / `descriptionFull` 的选择器是在抓完这 250 条**之后**才修好的，
  > 所以现存 `play_apps.jsonl` 里这两个字段为 `null`（已验证修复有效，见 §6）。
  > 想补齐：`rm data/raw/self/play_apps.jsonl && node collector/collect.mjs --source play`（约 55 分钟）。
  > 任务要求的字段（名称/开发者/品类/评分/评分数/安装量级/更新日期/图标/截图）全部齐全。
- **字段（`play_charts.jsonl`）**：`chart, country, rank, date, appId, name, storeUrl, fetchedAt`

### 2.3 Meta 广告资料库（`--source meta`）

- **怎么抓**：无头 Chrome 打开公开搜索页
  `https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country=US&q=<品牌>&locale=en_US`
  （**不登录**，仅公开透明库搜索结果）。等待 DOM 渲染出 `Library ID:` 卡片后提取。
- **落地页还原**：Meta 用 `l.facebook.com/l.php?u=<urlencoded>` 跳转，采集器解码还原真实落地页。
- **⚠️ 口径：只收广告主主页与搜索词对得上的广告。** Meta 的搜索是
  `search_type=keyword_unordered`，也就是**关键词乱序匹配** —— 搜 `Duolingo` 会把
  文案里提到 Duolingo 的竞品广告（Loora、Kodree、FlyCowboys）一起捞出来。
  试过 `search_type=page` 和 `view_all_page_id` 做精确过滤，Meta 会把 URL **静默
  重定向回关键词模式**，也拿不到 page_id。所以改用卡片上的广告主主页链接判定：

  | 主页 | 判定 | 例子 |
  |---|---|---|
  | vanity 名（`facebook.com/duolingo/`） | slug 与广告主名**都**以搜索词开头 | `Dropbox with lizabanks11` → slug=Dropbox、名字以 Dropbox 开头 → 收（合作广告，投放主体仍是 Dropbox） |
  | 数字 ID / `profile.php`（看不出是谁） | 广告主名归一化后**完全相等** | `HEADSPA'ce` → headspace → 收；`Zoomera: Super Camera HD` → 丢（蹭词） |

  只看名字会放进蹭词广告主（`Jesus Canvas` / `Zoomera`），只看 slug 会放进合作广告，
  所以有 slug 时两个都要过。判定逻辑与踩坑过程见 `sources/meta.mjs` 的注释。
  **代价**：漏掉品牌名在中间的真广告主。宁可漏，不可把竞品说成它。
- **剔除留档**：`data/raw/self/meta_rejected.json` 记下每条被剔的广告与原因，
  口径可以事后逐条核验，不是「跑完就算」。
- **字段（`meta_ads.jsonl`）**：
  `adId, status, startedRunningOn, runningDays, advertiser, pageUrl, adCopy[], landingPages[], detailUrl, mediaType(image|image_multi|video), mediaCount, mediaSample, query, matched, country, source, fetchedAt`

### 2.4 GitHub（`--source github`）

- **怎么抓**：公开 Search API `https://api.github.com/search/repositories?sort=stars&order=desc&per_page=100&q=...`
  - trending 近似：`created:>YYYY-MM-DD stars:>N`（近 30 天 / 近 7 天新建高星仓库）
  - 另加 topic / language 维度共 12 组查询
- **限速**：未鉴权 search 10 次/分钟 → 每次间隔 6.5s；core 60 次/小时，运行前后各查一次 `/rate_limit` 并写入 summary。
- **字段（`github_repos.jsonl`，24 个）**：
  `repoId, fullName, name, owner, ownerType, description, stars, forks, watchers, openIssues, language, topics, license, homepage, isFork, isArchived, createdAt, updatedAt, pushedAt, size, htmlUrl, query, queryText, fetchedAt`

---

## 3. 怎么手动跑

```bash
cd <项目根>

# 首次：安装依赖（项目内，不污染全局）
cd collector && npm install && cd ..

# smoke test：所有源各抓少量真实数据并打印样例
node collector/collect.mjs --smoke

# 单个源
node collector/collect.mjs --source appstore
node collector/collect.mjs --source play
node collector/collect.mjs --source meta
node collector/collect.mjs --source github

# 全量
node collector/collect.mjs --source all

# 限量（调试用）
node collector/collect.mjs --source play --limit 20
```

退出码：`0` 全部成功；`2` 有源失败；`1` 参数错误。
Chrome 路径可用环境变量 `CHROME_PATH` 覆盖。

### 日志

- `data/raw/self/logs/collect-YYYY-MM-DD.log`：每行一条 JSON `{ts, level, source, msg, extra}`，
  失败（含 URL、HTTP 状态、第几次重试）都能定位。
- `data/raw/self/run_report_<时间戳>.json`：每次运行每个源是否成功、耗时、落盘统计。
- launchd 的 stdout/stderr 追加到 `logs/launchd.out.log` / `launchd.err.log`。

---

## 4. 怎么装定时任务（launchd）

一条命令装好（生成 plist → 校验 → 加载），**当前未加载**，由你决定何时启用：

```bash
# 1) 先手动验证包装脚本能跑通（建议先做这步）
bash collector/launchd/run.sh

# 2) 只生成并校验，不加载（想先看一眼产物时用）
bash collector/launchd/install.sh --check

# 3) 生成 + 加载（每天 03:00 自动跑）
bash collector/launchd/install.sh

# 4) 立即触发一次（测试用）
launchctl start com.pickstack.collector

# 5) 查看状态 / 卸载
launchctl list | grep pickstack
bash collector/launchd/install.sh --unload
```

说明：
- `RunAtLoad=false`，加载时不会立刻跑。
- launchd 环境没有用户 PATH，所以由 `launchd/run.sh` 自动探测 node（也可用 `NODE_BIN` 环境变量指定）。
- 改时间：编辑 `com.pickstack.collector.plist` 里的 `StartCalendarInterval`（Hour/Minute），再跑一次 `install.sh`。
- **plist 里的路径必须是绝对路径**：launchd 不认环境变量、不认 `~` 和相对路径。所以仓库里那份是带 `__PROJECT__` 占位符的**模板**，由 `install.sh` 换成本仓库的真实路径后落到 `~/Library/LaunchAgents/`。别直接 `launchctl load` 仓库里那份 —— 路径没展开，任务会失败。项目挪位置后重跑 `install.sh` 即可。

---

## 5. 实测结果（2026-12-14，macOS + Chrome 159 headless + Node 22.23.4）

`node collector/collect.mjs --smoke` 四个源全部跑通，实测落盘：

| 源 | 落盘文件 | 条数 | 耗时 | 结果 |
|---|---|---|---|---|
| App Store 榜单 | `appstore_charts.jsonl` | **299** | 46s | ✅ |
| App Store 元数据 | `appstore_apps.jsonl` | **581** | 80s | ✅ |
| Google Play 榜单 | `play_charts.jsonl` | **777**（740 个不重复 App） | — | ✅ |
| Google Play 元数据 | `play_apps.jsonl` | **250** | 1131s | ✅ |
| Meta 广告库 | `meta_ads.jsonl` | **97**（另剔除 176 条蹭词广告） | 139s | ✅ |
| GitHub | `github_repos.jsonl` | **228** | 96s | ✅ |

Play 详情 250 条字段完整度：`name / developer / category / rating / ratingCountText / installsText / updatedOn / icon / screenshots / contentRating` 缺失数均为 **0**。

### 样例数据

**App Store**（字段完整度：name/developer/category/rating/ratingCount/releaseDate/icon/storeUrl/screenshots 缺失数均为 0）

| appId | name | developer | category | rating | ratingCount | releaseDate | screenshots |
|---|---|---|---|---|---|---|---|
| 1212616790 | Microsoft To Do | Microsoft Corporation | Productivity | 4.72 | 271,697 | 2017-04-19 | 7 |
| 572688855 | Todoist: To Do List & Calendar | Todoist Inc. | Productivity | 4.80 | 131,613 | 2012-11-18 | 7 |
| 1353634006 | Google Tasks | Google | Productivity | 4.80 | 108,907 | 2018-04-27 | 5 |

品类分布 Top：Games 110、Productivity 87、Health & Fitness 52、Photo & Video 51、Entertainment 46。

**Google Play**

| appId | name | developer | category | rating | 评分数 | 安装量 | 更新日期 |
|---|---|---|---|---|---|---|---|
| com.duolingo | Duolingo: Learn Languages | Duolingo | Education | 4.8 | 52.7M | 1B+ | Dec 7, 2026 |
| com.google.android.youtube | YouTube | Google LLC | Video Players & Editors | 3.8 | 173M | 10B+ | Dec 11, 2026 |
| com.iqiyi.i18n | iQIYI - Drama, Anime, Show | iQIYI | Entertainment | 4.7 | 1.52M | 100M+ | Nov 25, 2026 |

**Meta 广告库**（10 个品牌关键词各 5 条；50 条中 49 条拿到真实落地页，50 条都有文案；投放天数 5–1148 天）

| adId | 关键词 | 广告主 | 状态 | 开始投放 | 已投天数 | 素材 | 落地页 |
|---|---|---|---|---|---|---|---|
| 1655895716170496 | Duolingo | Loora: AI English Tutor | active | Sep 14, 2026 | 92 | image_multi | get.loora.com/lp/v4?... |
| 1750173499580650 | Duolingo | Duolingo | active | Oct 14, 2026 | 62 | image_multi | play.google.com/store/apps/details?id=... |
| 1083809927989386 | Duolingo | Duolingo | active | Oct 21, 2026 | 55 | video | play.google.com/store/apps/details?id=... |

**GitHub**（12 组查询；语言分布 Python 49 / TypeScript 30 / Swift 24 / Rust 21 / Kotlin 21；star 844–504,755）

| fullName | stars | forks | language | createdAt | 查询 |
|---|---|---|---|---|---|
| wrong-nebula/sculta | 25,100 | 1,952 | Rust | 2026-12-02 | new_trending_30d |
| larpcity/larp | 16,851 | 2,667 | HLSL | 2026-12-05 | new_trending_30d |
| microsoft/FreeHand | 11,596 | 914 | Python | 2026-11-17 | new_trending_30d |

---

## 6. 已知限制与合规说明

### 合规

- **全部为公开、免登录数据**，不登录任何账号、不提交表单、不修改远端状态（严格只读）。
- **不抓取 stringers.io 的任何接口或页面**（`/api/appdb2/*`、`/mcp/*`、`.md` 页面均未触碰）。
- 礼貌抓取：统一 UA、超时、指数退避、同源请求间隔 ≥1s、熔断不硬刚。
- 落盘只含公开可见的商店/App 展示信息，不含任何个人隐私数据。
- 使用方需自行确认各数据源 ToS（Apple / Google / Meta / GitHub）与其 robots 政策对商用分析场景的适用性；
  本管线按低频（每日一次）、小批量设计，不做分布式或高频爬取。

### 反爬与限制（如实记录）

| 源 | 情况 |
|---|---|
| App Store | 无反爬。RSS 榜单 `limit=200` 实测最多返回 **100 条**（top_paid 99 条），已按实际返回处理。`rss.applemarketingtools.com` 返回 301，未采用。 |
| Google Play | `/store/apps/top` 会 302 到 `/store/apps`（仍可用）。类名是混淆的（`ClM7O`/`g1rdde`/`lXlx5`），**Google 改版会失效**。**拿不到上架日期（Released on）**——详情页只暴露 "Updated on"。安装量只有量级（`1B+`/`500M+`），无精确值。评分数只有缩写（`52.7M`）。简介字段 `description`/`descriptionFull` 选择器是后修的，现存数据为 null（见 §2.2）。 |
| Meta 广告库 | **首个请求常返回 HTTP 403（challenge）**，但 DOM 仍会渲染出结果，所以代码里 403 不中断、改为轮询等待 `Library ID:` 出现（最长 60s）。首屏可能因挑战失败超时（实测出现过 1 次 45s 超时，重跑即成功）。**只抓首屏可见卡片（约 5–10 条/关键词），不翻页**——翻页需要滚动/点击，触发风控风险高。**拿不到**：投放结束日期、预算/花费、受众定向、EU 透明度明细、精确平台分布（图标是 SVG）。素材只存 1 张缩略图 URL，URL 带时效签名（`oh=`/`oe=`），**会过期**。 |
| GitHub | 未鉴权：search 10 次/分钟、core 60 次/小时。**无真实 trending 接口**，`created:>日期 + stars 排序`只是近似。API 不返回 star 增长曲线、contributor 数。 |

### 其他

- `data/raw/self/` 每次运行只增不改（榜单按 `chart|date|appId` 去重），数据量增长见 `du -sh data/raw/self`。
- 详情类抓取（Play）较慢：约 4.5s/个，150 个 ≈ 11 分钟。全量跑完四个源约 15–20 分钟。
- `run_report_*.json` 与 `logs/` 会随每日运行累积，可定期清理。
