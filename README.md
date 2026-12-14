# Pickstack（值得做）

> App 商业数据站：把赛道、竞品收入、付费墙拆解、广告、ASO、UI 风格与动效装进你的 AI。
> **纯 Skill + CLI 形态，不提供 MCP。** 项目信息全部在本仓库里。

[![License: MIT](https://img.shields.io/badge/License-MIT-374151.svg)](LICENSE)
[![Python 3 stdlib only](https://img.shields.io/badge/python-3.x%20stdlib%20only-2563eb.svg)](#快速开始)

---

## 1. 这是什么 / 现在的真实规模

一个自托管的 App 商业情报站 + 工具集：SQLite 库里装数据，Python 标准库起服务，
一份 Skill 教 AI 怎么调工具。所有数字都是 **2026-12-14 从 `data/pickstack.db` 实测出来的**，
不是宣称值（历史宣称值与实际差最多 188.6 倍，见 `data/health/AUDIT.md`）。

| 库 | 表数 | 总行数 | 库文件 |
|---|---:|---:|---|
| `data/pickstack.db` | 31 | 12,808 | 44,216,320 字节（42.2 MiB） |

| 表 | 行数 | 来源 | 表 | 行数 | 来源 |
|---|---:|---|---|---:|---|
| `apps` | 2,923 | 抓取 | `flows` | 166 | 抓取 |
| `stores` | 818 | 抓取 | `flow_screens` | 1,757 | 抓取 |
| `categories` | 74 | 抓取 | `ads` | 814 | 抓取 |
| `aso_apps` | 1,000 | 抓取 | `ad_plays` | 26 | 抓取 |
| `design_skills` | 743 | 抓取 | `ad_anti` | 10 | 抓取 |
| `brands` | 300 | 抓取 | `styles` | 301 | 抓取 |
| `motions` | 100 | 抓取 | `plays` | 52 | 抓取 |
| `aso_patterns` | 22 | 抓取 | `docs` | 23 | 抓取 |
| `waves` | **229** | **自研** | `notebooks` | **59** | **自研** |
| `github_repos` | **228** | **自采** | `appstore_apps` | **581** | **自采** |
| `appstore_charts` | **299** | **自采** | `play_apps` | **250** | **自采** |
| `play_charts` | **1,063** | **自采** | `meta_ads` | **97** | **自采** |
| `ext_products` | **589** | **榜单 md** | `web_products` | **162** | **榜单 md** |
| `hot_products` | **14** | **榜单 md** | `directions` | **90** | **榜单 md** |

**工具数：40**（`server/tools.py` 的 `TOOL_NAMES`，`len()` 实测 40，`TOOLS` 同样 40 条）。

> ⚠️ **域名 `pickstack.dev` 尚未验证可用**。`config/brand.json` 与 `skill/` 里写的是
> 期望中的线上地址，**本仓库从未部署过**，沙箱内 DNS 解析结果不可信。
> 本地自建请用 `http://127.0.0.1:8787`（见下）。要对外发布，请先注册域名并改 `config/brand.json`。

---

## 2. 快速开始

**依赖：Python 3（仅标准库，零 pip 依赖）。** 开发/验证环境是 Python 3.13.12；
代码未使用 3.10+ 专有语法，但未在更早版本上实测，建议 3.10 及以上。
采集管线另需 Node ≥ 20（`collector/package.json` 的 `engines`）与本机 Chrome。

```bash
# 1. clone
git clone https://github.com/wushiwen003-sudo/pickstack.git
cd pickstack

# 2. 数据库不在 git 里（41.5MB 二进制）。你需要自备 data/pickstack.db，
#    或从 data/raw/ 重建（需要先把抓取底料放到 data/raw/，见 docs/DATA_PROVENANCE.md）
ls data/pickstack.db

# 3. 起服务（静态站 + REST API + 工具层，一个进程）
python3 server/app.py --port 8787
#    → http://127.0.0.1:8787
#    缺库 / 库不完整时会直接给重建指引并以退出码 2 结束，不会起一个空服务。

# 4. 用 CLI（零依赖，直接跑脚本即可）
python3 cli/pickstack.py --origin http://127.0.0.1:8787 tools
python3 cli/pickstack.py --origin http://127.0.0.1:8787 call list_waves '{}'
python3 cli/pickstack.py --origin http://127.0.0.1:8787 doctor   # 自检

# 5. 装 Skill（发给 AI，或自己跑）
npx skills add pickstack/pickstack
```

也可以直接打 REST：

```bash
curl -s http://127.0.0.1:8787/api/tools                       # 工具清单 + JSON schema
curl -sX POST http://127.0.0.1:8787/api/call \
  -H 'Content-Type: application/json' \
  -d '{"tool":"list_waves","args":{}}'                       # 响应 text/plain
curl -s http://127.0.0.1:8787/api/appdb2/home                # App 库数据接口
```

### 接口契约

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/tools` | `{"tools":[{name, description, inputSchema}], "auth":"open"}` |
| `POST` | `/api/call` | body `{"tool":"...","args":{...}}`，响应 `text/plain` 纯文本；未知工具 404，body 非法 400 |
| `GET` | `/api/appdb2/*` | App 库数据（home / list / app / store / suggest / board / icon） |
| `GET` | `/` | 静态站（`dist/`） |

**没有 MCP。** `query_sql` 只接受只读 `SELECT` / `WITH`，写关键字会被拒绝。

### 鉴权

`config/brand.json` → `auth.mode`：

| 模式 | 行为 |
|---|---|
| `open`（默认） | 40 个工具全部开放，无登录、无配额、无 API Key |
| `key` | 需自行签发 `data/keys.json`（该文件已在 `.gitignore` 里） |
| `phone` | 手机号验证码登录签发 Key（`/api/key/*`） |

### CLI 子命令

`tools` · `call` · `query` · `install` · `serve` · `doctor`
（`login` / `key` / `whoami` 仅在 `auth.mode != open` 时注册）

---

## 3. 架构

```
                 ┌──────────────────────────────────────────┐
   AI / 用户 ───▶│  Skill (skill/)      CLI (cli/pickstack.py)│
                 │  教 AI 怎么调工具     零依赖 Python 3      │
                 └───────────────┬──────────────────────────┘
                                 │  HTTP
                                 ▼
        ┌────────────────────────────────────────────────┐
        │  server/app.py  (标准库 ThreadingHTTPServer)   │
        │  GET  /            静态站 dist/                │
        │  GET  /api/tools   工具清单 + JSON schema      │
        │  POST /api/call    调工具 → text/plain         │
        │  GET  /api/appdb2/* App 库数据                 │
        └───────┬───────────────────────────┬────────────┘
                │                           │
                ▼                           ▼
   ┌─────────────────────────┐   ┌──────────────────────────┐
   │ 工具层 server/tools.py   │   │ 数据层 server/data_layer.py│
   │ 40 个工具 + 格式化输出    │   │ libs_layer.py（垂类库）   │
   └───────────┬─────────────┘   └────────────┬─────────────┘
               └──────────────┬───────────────┘
                              ▼
                ┌───────────────────────────┐
                │  data/pickstack.db  (SQLite)│
                │  31 张表 / 12,808 行       │
                └─────────────▲─────────────┘
                              │ 入库
        ┌─────────────────────┴──────────────────────────┐
        │ 构建 / 抓取脚本 scripts/（16 个 .py）             │
        │  fetch_*   抓公开源 → data/raw/                  │
        │  build_db / build_libs / build_waves /           │
        │  build_notebooks / build_stats → SQLite          │
        │  build_site → dist/   build_skill → skill/       │
        │  health_check（只读巡检） rebrand_test（换品牌）   │
        └─────────────────────▲──────────────────────────┘
                              │
        ┌─────────────────────┴──────────────────────────┐
        │ 采集管线 collector/（Node，自研，只读公开源）     │
        │  App Store · Google Play · Meta 广告库 · GitHub  │
        │  → data/raw/self/*.jsonl（未入库，仅落盘）        │
        └────────────────────────────────────────────────┘
```

---

## 4. 数据来源与真实性（必读）

**这个库里有相当一部分数据是抓取自第三方站点的，不是本项目原创。** 明细见
[`docs/DATA_PROVENANCE.md`](docs/DATA_PROVENANCE.md)，这里只给结论。

### 4.1 自研产出（本项目自己算 / 自己采）

| 内容 | 规模 | 怎么来的 |
|---|---|---|
| **赛道 `waves`** | 229 条 | `scripts/build_waves.py`，从 `apps` 全量 2,923 行自己算：左右邻接熵 + PMI 挖中文短语词表 → 概念层次聚类（Jaccard）→ tidset Apriori 挖闭合频繁项集做种子 → 贪心分配 + 画像余弦合并 → 孤立 App 归簇。赛道名由簇内高频词生成 |
| **研究员笔记 `notebooks`** | 59 篇 / 9 个 domain（paywall 9、ui 8、growth 8、pricing 7、onboarding 7、aso 7、ads 7、motion 4、preflight 2） | `scripts/build_notebooks.py` 从库内真实数据生成，每篇 = 结论 + 数据证据 + 出处 + 局限，可被 SQL 复查 |
| **采集管线 `collector/`** | 一次实测落盘 2,518 行 JSONL | App Store（iTunes Search API + RSS 榜单）、Google Play、Meta 广告资料库、GitHub 公开 Search API 四个源 |

> 采集管线的落盘（`data/raw/self/`）由 `scripts/imp_self.py` 导入 SQLite（6 张表 / 2,518 行），
> 工具层通过 `search_github` / `get_github_repo` / `search_store_charts` / `search_meta_ads` 查询。
> 榜单 md（`data/raw/md/`）由 `scripts/imp_md.py` 解析入库（4 张表 / 855 行），
> 工具层通过 `search_ext_products` / `search_web_products` / `search_hot_products` / `search_directions` 查询。
> `search_meta_ads` 的条数远少于在 Meta 上直接搜：采集时按广告主主页剔掉了蹭词竞品广告
> （Meta 搜索是关键词乱序匹配，不剔的话一半以上是别家广告），口径见 `docs/DATA_PROVENANCE.md`。
> `data/raw/` 整段被 gitignore，clone 后没有底料，需要自己跑 `collector/` 重新采。

### 4.2 抓取自原站 stringers.io（`scripts/fetch_*.py`）

只抓了公开、免登录的接口与静态页。入库规模：
apps 2,923（iOS 1,379 / Google Play 1,544）、styles 301、flows 166 / flow_screens 1,757、
ads 814 / ad_plays 26、motions 100、aso_apps 1,000 / aso_patterns 22、
design_skills 743、brands 300、plays 52、categories 74、stores 818、docs 23、ad_anti 10。

**814 条广告 100% 来自 Meta**（`ads.url` 全部是 `facebook.com` 域名）——库里没有
Google / TikTok / Apple 广告数据。

### 4.3 三种无法自研、只能采购或长期投入的数据

1. **App 收入估算**：`apps.rev` 是估算区间的**中值**，不是真实流水（`server/formatters.py`
   明写「估算月收入」，`rev_lo`–`rev_hi` 跨度可以极大）。来源是第三方数据商，
   无法用公开源复现。`downloads_basis` 两类：`real_installs` 1,544 个（Play 真实安装量）、
   `model` 1,379 个（iOS，模型估算）。
2. **1,241 万条评论**：库里**根本没有评论表**。`config/brand.json` 里的历史宣称值是
   12,410,000，`health_check` 判为「宣称 0 且确实无源」。`get_reviews` 只能读 `flows`
   里的差评结构。要真做需要代理池长期采集。
3. **人工逐帧拆解**：814 条广告的逐帧拆解（只有 115 条有 `ads.report`，覆盖率 14.1%）、
   1,757 张付费墙截图的逐屏 OCR 文字、300 家品牌的 DESIGN.md —— 都是原站人工产出的内容，
   本项目只做了抓取与入库。

### 4.4 已知覆盖度缺口（如实）

`python3 scripts/health_check.py` 当前**总评 WARN，退出码 1**，14 项 WARN：

| 项 | 缺口 |
|---|---|
| `apps.app_id` / `apps.url` / `apps.extra` | 空值率 88.9%（2,599 / 2,923），只有 **324 个不同 app_id** — 无法回溯商店页 |
| `apps.release_date` | 空值率 89.2%（2,608） |
| `apps.why` / `apps.page` | 空值率 98.3%（各 2,872），只有 51 个 App 有调研结论（`researched=1` 共 295） |
| `apps.rating` | 空值率 13.1%（382） |
| `design_skills.summary` | 空值率 **100%**（743 条全空）—— 这条工具线输出质量很差 |
| `design_skills.lic` | 空值率 85.2%（633） |
| `ads.report` | 空值率 85.9%（699）—— 814 条只有 115 条有逐帧拆解 |
| `flows.backlash_quote` | 空值率 27.1%（45） |
| `categories.d90` | 零/空占比 66.2%（49） |
| `stores` | 只有 818 行 / apps 2,923 行 —— **72% 的 App 没有商店详情**（截图 / 原始数据） |
| 无历史快照基线 | 首次运行只有绝对值检查，没有掉数据对比 |

此外 `meta` 表的 `total_apps` / `ncat` 曾是抓取带进来的旧全量口径（551277 / 98716），
已按库内实际改成 `2923` / `74`，原值保留在同表 `total_apps_claimed` / `ncat_claimed`；
`categories.n` 合计（2,923）与 `presets.*.total` 也已按各自 filters 的真实语义重算，
`presets` 另加 `total_claimed` 列存原值。这些在 `data/health/AUDIT.md` 第 3 节有完整记录。

---

## 5. 目录结构

```
pickstack/
├── server/            后端：HTTP 服务 + 数据层 + 工具层（纯标准库）
│   ├── app.py           路由：静态站 / /api/tools / /api/call / /api/appdb2/*
│   ├── tools.py         40 个工具的实现 + JSON schema + 分发
│   ├── mcp_tools.py     兼容 shim（历史名，工具已迁到 tools.py）
│   ├── data_layer.py    App 库查询
│   ├── libs_layer.py    垂类库（赛道 / 风格 / 动效 / 流程 / 广告 / ASO / 品牌）查询
│   └── formatters.py    输出格式化
├── cli/pickstack.py   零依赖 CLI（tools / call / query / serve / doctor / install）
├── skill/             ★ 对外发布的 Skill 包（必须入库，见下）
│   ├── README.md
│   ├── .claude-plugin/  Claude Code 插件清单（纯 Skill，无 server 配置）
│   └── skills/pickstack/{SKILL.md, references/*.md, scripts/*}
├── scripts/           16 个构建 / 抓取 / 巡检脚本（见架构图）
├── collector/         自研采集管线（Node，四个公开源）
│   ├── collect.mjs      入口
│   ├── lib/common.mjs   礼貌抓取：UA / 超时 / 指数退避 / 限速 / 熔断 / 断点续跑
│   ├── sources/         appstore · play · meta · github
│   ├── launchd/         macOS 定时任务（plist 已写好，**未加载**）
│   └── README.md        完整说明（字段、实测结果、反爬限制、合规）
├── config/brand.json  ★ 全站唯一品牌来源
├── src/               站点模板与静态资源（build_site.py 的输入）
├── data/              数据库与原始数据（**除 health/ 外全部被 gitignore**）
│   ├── pickstack.db     42MB，不入库
│   ├── raw/             抓取底料，43MB，不入库
│   └── health/          巡检产物：AUDIT.md · real_stats.json（入库）· snapshot-*.json（忽略）
├── dist/              站点构建产物（gitignore，可重建）
├── docs/              数据来源、接口等补充文档
└── .github/workflows/ CI
```

**为什么 `skill/` 入库而 `dist/` 忽略：**
`dist/` 是 `build_site.py` 的纯产物，脚本会先 `rmtree` 再从 `src/` + `config/brand.json`
完整重建，忽略它没有信息损失。而 `skill/` 虽然也由 `build_skill.py` 生成，但它是
**用户 `npx skills add` 要装的交付物本身** —— 忽略它，用户装到的就是一个空仓库。
而且重建 `skill/` 需要先 clone 上游源仓库（`--src`），发布者之外的人拿不到。
所以：`skill/` 必须入库，`dist/` 忽略。

---

## 5.5 从零重建数据库

`data/pickstack.db`（42MB）与 `data/raw/`（43MB）都不在版本库里，clone 下来
只有一个空的 `data/health/`。重建用一条命令：

```bash
python3 scripts/rebuild_all.py --check   # 只检查底料齐不齐，不动库
python3 scripts/rebuild_all.py           # 重建（⚠️ 会先删掉现有库）
```

它按固定顺序跑 10 个脚本（`fix_md_agent_note` → `build_db` → `build_libs` →
`imp_plays` → `build_waves` → `imp_self` → `imp_md` → `build_notebooks` →
`rebrand_data --apply` → `build_stats`）。顺序不能乱：`build_waves` 要从 `apps`
全量重算并覆盖 `build_libs` 写的 15 条、`build_notebooks` 要取全库证据、
`rebrand_data` 必须在所有入库之后。

**实测可复现**：在干净目录里跑完，31 张表 / 12,808 行与项目库逐行一致，
只剩 8 行差异 —— 7 个 App 的 icon 在 raw 里是 null（项目库的 icon 来自
`data/icon_cache/`，已 gitignore）。完整差异清单写在 `scripts/rebuild_all.py` 头部。

`data/raw/` 同样不在版本库里，所以 clone 之后要先补底料：

```bash
node collector/collect.mjs --source all     # 自采库 6 张表
python3 scripts/fetch_data.py               # App 库
python3 scripts/fetch_libs.py               # 垂类库
python3 scripts/fetch_plays.py              # 打法
```

---

## 6. 换品牌

全站品牌只有一个来源：`config/brand.json`（品牌名、域名、Skill 仓库、Key 环境变量、
数据口径、鉴权模式）。

```bash
# 1. 改 config/brand.json（brand.name / name_zh / site.domain / origin / install.skill_repo …）
# 2. 重建
python3 scripts/build_site.py     # → dist/
python3 scripts/build_skill.py --src /path/to/stringers   # → skill/
# 3. 发布前自检：自动换一套品牌 → 重建 → 扫描残留 → 还原
python3 scripts/rebrand_test.py
#    可选：python3 scripts/rebrand_test.py --name Foo --zh 某某 --domain foo.dev --repo me/foo
```

注意：`scripts/rebrand_data.py` **不会无脑替换数据库里的域名** —— 库里引用了
10,969 个原站 URL，其中约 2,400 个是我们没有的媒体（989 个 mp4、1,348 个 jpg、
100 份 swift、97 份 tsx），换域名等于造出几千条死链。策略说明见该脚本头部注释。

补数据 / 改口径后：先 `python3 scripts/build_stats.py` 生成真实口径，再重建站点与 Skill。

---

## 7. 采集管线

自研，只采公开免登录源，**不抓 stringers.io 的任何接口或页面**（与 `scripts/fetch_*.py`
完全独立）。完整文档见 [`collector/README.md`](collector/README.md)。

```bash
cd collector && npm install && cd ..        # 仅依赖 puppeteer-core，复用本机 Chrome

node collector/collect.mjs --smoke                       # 四个源各抓少量真实数据
node collector/collect.mjs --source appstore             # appstore | play | meta | github | all
node collector/collect.mjs --source all --limit 30
```

落盘 `data/raw/self/*.jsonl`（增量去重，中断可续跑）+ `*_summary.json` +
`run_report_*.json` + `logs/collect-YYYY-MM-DD.log`。退出码：0 全成功 / 2 有源失败 / 1 参数错误。
Chrome 路径可用 `CHROME_PATH` 覆盖。

**礼貌抓取原则**（`collector/lib/common.mjs` 实现）：

- 只抓**公开、免登录**数据源；不登录任何账号、不提交表单、不修改远端状态（严格只读）
- 统一 UA；`AbortController` 超时默认 30s
- 指数退避 2s → 4s → 8s → 16s（上限 60s），最多 4 次；429/403/503 优先读 `Retry-After`
- 同源请求间隔 ≥1.1s（Play 详情 2.5s、Meta 4s、GitHub search 6.5s）
- 熔断：连续失败达阈值即停止该源（Play 8 / Meta 3 / GitHub 3 / App Store 5 批），不死循环
- 低频小批量（设计为每日一次），不做分布式或高频爬取；落盘只含公开可见的商店展示信息

**定时任务**：`collector/launchd/com.pickstack.collector.plist` 已写好并通过
`plutil -lint`（每天 03:00，`RunAtLoad=false`），但**尚未加载**。启用：
`launchctl load -w "$PLIST"`。注意 plist 里是**绝对路径**，项目挪位置后要同步改。

**已知反爬限制**（如实记录，详见 `collector/README.md` §6）：Google Play 详情页拿不到
上架日期、安装量只有量级；Meta 首屏可能 403 challenge、只抓首屏不翻页、素材 URL 带
时效签名会过期；GitHub 无真实 trending 接口；App Store RSS 榜单 `limit=200` 实测最多 100 条。
现存 `play_apps.jsonl` 的 `description` / `descriptionFull` 为 null（选择器是后修的）。

---

## 8. 已知限制 / TODO

- [ ] **域名未验证**：`pickstack.dev` 从未注册/部署，文档与 `skill/` 里的线上地址是占位
- [ ] **数据库不在仓库里**：41.5MB 二进制被 gitignore，clone 后必须自备或从 `data/raw/` 重建
- [ ] 14 项 WARN（见 §4.4）。第一优先是补 `apps.app_id`（2,599 行为空）—— 没有它无法回溯、去重、增量更新
- [ ] `design_skills.summary` 100% 为空，这条工具线输出质量差
- [ ] 814 条广告只有 115 条有逐帧拆解；广告数据 100% 只有 Meta
- [ ] 72% 的 App 没有商店详情（`stores` 818 / 2,923）
- [ ] 无评论表（历史宣称 1,241 万条）
- [ ] `meta` / `categories.n` / `presets.*.total` 仍是旧全量口径，与 `apps` 不同源（需改库）
- [ ] `collector/` 采集结果尚未导入 SQLite
- [ ] `health_check.py` 尚无历史快照基线；未接定时巡检
- [ ] `collector` 定时任务未加载
- [ ] CI 环境没有数据库，`health_check.py` 无法在 CI 跑（见 `.github/workflows/ci.yml` 的处理方式）
- [ ] 尚未 `git commit` / 从未 push —— 远程仓库 `pickstack/pickstack` 不存在

---

## 9. 许可证

**代码与文档：MIT**（见 [LICENSE](LICENSE)）。

**数据不在本许可范围内。** `data/pickstack.db` 及其重建产物中来自第三方公开站点
（stringers.io 等）的内容归原权利人所有；App 名称、图标、截图、广告素材、UI 拆解文字
归对应开发者 / 品牌所有。本项目不主张这些数据的任何权利。详见
[`docs/DATA_PROVENANCE.md`](docs/DATA_PROVENANCE.md)。

`skill/` 目录的 Skill 结构源自开源项目 [komako-workshop/stringers](https://github.com/komako-workshop/stringers)（MIT），
版权归其原作者；本仓库做了品牌化与接口适配（`scripts/build_skill.py`）。

---

## 10. 贡献

见 [CONTRIBUTING.md](CONTRIBUTING.md)。
