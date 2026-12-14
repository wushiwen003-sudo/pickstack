# 数据来源与版权说明（DATA PROVENANCE）

本文档说明 `data/pickstack.db` 里每一块数据从哪来、谁拥有它、能不能自研复现。
**结论先行：这个库里有相当一部分数据是抓取自第三方站点的，不属于本项目版权。**

- 统计日期：2026-12-14
- 数据库：`data/pickstack.db`，43,511,808 字节，27 张表，合计 11,906 行
- 核验方式：`sqlite3 data/pickstack.db "select count(*) from <表>"`、
  `python3 scripts/health_check.py`、`python3 scripts/build_stats.py`

---

## 1. 三类数据

### A. 自研产出 —— 本项目自己算出来的

| 内容 | 规模 | 生成方式 | 版权 |
|---|---:|---|---|
| 赛道 `waves` | 229 条 | `scripts/build_waves.py` 从 `apps` 全量 2,923 行计算 | 本项目 |
| 研究员笔记 `notebooks` | 59 篇 / 9 个 domain | `scripts/build_notebooks.py` 从库内真实数据生成 | 本项目 |
| 自采库 6 张表（`github_repos` / `appstore_apps` / `appstore_charts` / `play_apps` / `play_charts` / `meta_ads`） | 2,471 行 | `collector/`（Node）采公开源 → `data/raw/self/*.jsonl` → `scripts/imp_self.py` 导入 | 本项目采集，原始内容归各平台 |

**赛道算法**（`scripts/build_waves.py`，纯标准库）：

1. **挖词表**：标准库没有中文分词器，先从全部 `apps.what` 的 2~6 字 n-gram 里，
   用「左右邻接熵」（过滤固定片段）+ PMI（过滤硬拼词）挖出真正的短语词表
2. **概念聚类**：中文词 + App 名里的英文词，按「出现 App 集合的 Jaccard」做平均连接
   层次聚类，并成概念；同时算品类熵，熵高的是泛词（ai / video），熵低的才是「一件具体的事」
3. **挖种子**：只在低熵概念上做 tidset 版 Apriori，挖 size 2~3 的**闭合**频繁项集
4. **定簇 + 合并**：按覆盖 App 数贪心分配（一个 App 只进一条赛道），再用概念画像余弦合并近义簇
5. **收尾**：未覆盖的 App 按画像余弦归入最像的赛道；归不进去的不成赛道（至少 3 个 App）

排序口径：「近 3 个月（`age_days <= 90`）新进且月入 ≥ $1K 的家数」降序。
注意下游 `server/libs_layer.list_waves()` 会按 `n_earning DESC, n_apps DESC` 重排。

**笔记**（`scripts/build_notebooks.py`）：每篇 = 结论 → 数据证据 → 出处 → 局限，
只用库内真实数据，可被 SQL 复查。幂等，重跑整表重建。
9 个 domain 实测分布：paywall 9、ui 8、growth 8、pricing 7、onboarding 7、
aso 7、ads 7、motion 4、preflight 2。

**采集管线**（`collector/`，详见 `collector/README.md`）：

| 源 | 抓法 | 落盘文件 | 行数 |
|---|---|---|---:|
| App Store | iTunes Search API + RSS 榜单（纯 HTTP） | `appstore_apps.jsonl` / `appstore_charts.jsonl` | 581 / 299 |
| Google Play | 无头 Chrome 渲染榜单页 + 详情页 | `play_apps.jsonl` / `play_charts.jsonl` | 250 / 1,063 |
| Meta 广告资料库 | 无头 Chrome 渲染公开搜索页（不登录） | `meta_ads.jsonl` | 50 |
| GitHub | 公开 Search API（遵守 rate limit） | `github_repos.jsonl` | 228 |

> ✅ **已导入 SQLite**：`python3 scripts/imp_self.py`（幂等，先 DROP 再重建）建 6 张表 / 2,471 行。
> 工具层入口：`search_github` / `get_github_repo` / `search_store_charts` / `search_meta_ads`，
> `query_sql` 也可直接查这 6 张表。表不存在时 `libs_overview` 会如实说「自采库未接入」，不报 0。
>
> ⚠️ **`data/raw/` 整段被 gitignore** —— clone 后没有底料，`imp_self.py` 无数据可导。
> 要复现需先跑 `collector/`（`node collector/collect.mjs --source all`）重新采集。

### B. 抓取自第三方站点 —— 版权归原权利人

`scripts/fetch_data.py` / `fetch_libs.py` / `fetch_plays.py` 从原站
**stringers.io** 的公开、免登录接口与静态页抓取底料到 `data/raw/`，
再由 `scripts/build_db.py` / `build_libs.py` / `imp_plays.py` 导入 SQLite。

| 表 | 行数 | 表 | 行数 |
|---|---:|---|---:|
| `apps` | 2,923（iOS 1,379 / Play 1,544） | `flows` | 166 |
| `stores` | 818 | `flow_screens` | 1,757 |
| `categories` | 74 | `ads` | 814 |
| `aso_apps` | 1,000 | `ad_plays` | 26 |
| `aso_patterns` | 22 | `ad_anti` | 10 |
| `design_skills` | 743 | `styles` | 301 |
| `brands` | 300 | `motions` | 100 |
| `plays` | 52 | `docs` | 23 |
| `presets` | 7 | `mcp_tools` | 5 |
| `meta` | 6 | | |

**版权归属**：这些内容（含 App 名称、图标、截图、广告素材、逐帧拆解文字、
品牌 DESIGN.md、UI 风格规格、动效源码）归原站与对应的开发者 / 品牌所有。
**本项目不主张任何权利**，仅做了抓取、结构化与检索。

**为什么 `rebrand_data.py` 不替换域名**：库里引用了 10,969 个原站 URL，其中约 2,400 个
是我们完全没有的媒体（989 个 mp4、1,348 个 jpg、100 份 swift、97 份 tsx），
`dist/` 下每个目录只有一个索引页。换掉域名等于造出几千条死链。

### C. 无法自研、只能采购或长期投入的三类数据

| # | 数据 | 现状 | 为什么不能自研 |
|---|---|---|---|
| 1 | **App 收入估算** | `apps.rev` 全部 2,923 行有值，min $263 / max $27,607,934；但它是**估算区间的中值**，不是真实流水（`rev_lo`–`rev_hi` 跨度可极大）。`downloads_basis`：`real_installs` 1,544 个（Play 真实安装量）/ `model` 1,379 个（iOS 模型估算）。另有 `rev_is_floor=1` 的 6 个是下限值 | 收入数据来自第三方数据商，公开源拿不到 |
| 2 | **评论** | 库里**没有 `reviews` / `comments` 表**。历史宣称值 12,410,000 条，`health_check` 判为「宣称 0 且确实无源」。`get_reviews` 只能读 `flows` 里的差评结构 | 需要代理池长期采集 |
| 3 | **人工逐帧拆解** | 814 条广告只有 115 条有 `ads.report`（覆盖率 14.1%）；1,757 张付费墙截图的逐屏 OCR 文字；300 家品牌的 DESIGN.md | 都是原站人工产出的内容，本项目只做了抓取与入库 |

---

## 2. 覆盖度缺口（`health_check.py` 实测，2026-12-14）

`python3 scripts/health_check.py` 当前**总评 WARN，退出码 1**，14 项 WARN：

| 项 | 类型 | 空值数 | 空值率 |
|---|---|---:|---:|
| 无历史快照基线 | `no_baseline` | — | — |
| `categories.d90` | `mostly_zero` | 49 / 74 | 66.2% |
| `ads.report` | `coverage_gap` | 699 / 814 | 85.9% |
| `apps.rating` | `coverage_gap` | 382 / 2,923 | 13.1% |
| `apps.app_id` | `coverage_gap` | 2,599 / 2,923 | 88.9% |
| `apps.url` | `coverage_gap` | 2,599 / 2,923 | 88.9% |
| `apps.extra` | `coverage_gap` | 2,599 / 2,923 | 88.9% |
| `apps.release_date` | `coverage_gap` | 2,608 / 2,923 | 89.2% |
| `apps.why` | `coverage_gap` | 2,872 / 2,923 | 98.3% |
| `apps.page` | `coverage_gap` | 2,872 / 2,923 | 98.3% |
| `design_skills.summary` | `coverage_gap` | 743 / 743 | **100%** |
| `design_skills.lic` | `coverage_gap` | 633 / 743 | 85.2% |
| `flows.backlash_quote` | `coverage_gap` | 45 / 166 | 27.1% |
| `stores` 覆盖 | `coverage_gap` | 818 行 vs `apps` 2,923 行 | 2,105 个 App（72%）无商店详情 |

**最要紧的一条**：2,923 行里只有 **324 个不同的 `app_id`**。没有它就无法回溯商店页、
无法去重、无法增量更新 —— 补 `app_id` 是第一优先。

其他要点：

- `apps.why` 只有 51 个 App 有调研结论；`researched=1` 的共 295 个
- 814 条广告 **100% 来自 Meta**（`ads.url` host 全是 `facebook.com`），库里没有
  Google / TikTok / Apple 广告数据
- `meta` 表的 `total_apps` / `ncat` 曾是旧全量口径（551277 / 98716），已按库内实际改成
  `2923` / `74`，原值保留在同表 `total_apps_claimed` / `ncat_claimed`
- `categories.n` 合计（2,923）、`presets.*.total` 已按各自 filters 的真实语义重算，
  `presets` 另加 `total_claimed` 列存原值

完整审计见 [`data/health/AUDIT.md`](../data/health/AUDIT.md)（含历史宣称值与实际的
逐项对照，最大偏差 188.6 倍）。

---

## 3. 合规与使用建议

- 采集管线只抓**公开、免登录**数据源；不登录、不提交表单、不修改远端状态（严格只读）；
  有请求间隔、指数退避与熔断，低频小批量（设计为每日一次）
- **使用方需自行确认各数据源 ToS**（Apple / Google / Meta / GitHub / stringers.io）
  与其 robots 政策对商用分析场景的适用性
- 落盘只含公开可见的商店 / App 展示信息，不含个人隐私数据
- `data/keys.json`（含 API Key 与手机号）与 `data/codes.json`（验证码）已在
  `.gitignore` 中，**绝不入库**
- `src/pages/acct.original.js` 是原站的账号脚本（含原站代码与手机号登录逻辑），
  同样已从版本库排除；open 模式不产出它，切回 key / phone 模式需自行补一份
- `collector/launchd/com.pickstack.collector.plist` 里的路径是本机绝对路径
  （`/Users/pico/...`），换机器要改；`collector/README.md` 第 140 行的示例同理

---

## 4. 核验方式

```bash
sqlite3 data/pickstack.db "select name from sqlite_master where type='table'"
python3 scripts/health_check.py              # 表格 + 写快照，退出码 0/1/2
python3 scripts/health_check.py --json       # 机器可读
python3 scripts/build_stats.py               # 从库内聚合真实口径 → data/health/real_stats.json
```

退出码：`0` 全部 OK / `1` 存在 WARN / `2` 存在 LIE（偏差 >50% 或表/源不存在）。
巡检脚本以 `mode=ro` 只读打开数据库，任何写操作会被 SQLite 拒绝。
