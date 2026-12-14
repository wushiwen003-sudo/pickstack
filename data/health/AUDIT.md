# Pickstack 数据真实性审计报告

- 审计日期：2026-12-14
- 数据库：`data/pickstack.db`（39,178,240 字节，20 张表，合计 9,158 行）
- 巡检脚本：`scripts/health_check.py`（只读，退出码 2）
- 真实口径：`scripts/build_stats.py` → `data/health/real_stats.json`
- 快照：`data/health/snapshot-2026-12-14.json`
- 结论：**12 项 OK、1 项 WARN、6 项 LIE**。站点与 Skill 宣称的规模里，`apps` / `reviews` / `waves` / `reports` / `notebooks` / `notes` 六项与数据库严重不符，最严重一项偏差 **188.6 倍**。

---

## 1. 宣称 vs 实际对照表（全量）

数据来源：`config/brand.json` 的 `data_scale`（宣称）vs `data/pickstack.db` 实际聚合。
偏差倍数 = 宣称 ÷ 实际。状态：OK（<5%）/ WARN（5%–50%）/ LIE（>50% 或无法核对）。

| 项目 | 宣称 | 实际 | 偏差倍数 | 状态 | 实际口径 |
|---|---:|---:|---:|---|---|
| apps | 551,277 | **2,923** | 188.6x | 🔴 LIE | `COUNT(apps)` |
| reviews | 12,410,000 | **无表** | — | 🔴 LIE | 库里没有 `reviews` / `comments` 表 |
| reports | 5,200 | **2** | 2600.0x | 🔴 LIE | `docs['/reports']` 里的外部报告链接数 |
| waves | 449 | **15** | 29.9x | 🔴 LIE | `COUNT(waves)` |
| notebooks | 35 | **无源** | — | 🔴 LIE | 无 `experts/` 目录、无笔记本表 |
| notes | 145 | **无源** | — | 🔴 LIE | 同上 |
| brands | 280 | **300** | 0.93x | 🟡 WARN | `COUNT(brands)`（宣称偏少 7.1%） |
| styles | 301 | 301 | 1.0x | ✅ OK | `COUNT(styles)` |
| flows | 166 | 166 | 1.0x | ✅ OK | `COUNT(flows)` |
| flow_screens | 1,757 | 1,757 | 1.0x | ✅ OK | `COUNT(flow_screens)` |
| ads | 814 | 814 | 1.0x | ✅ OK | `COUNT(ads)` |
| ad_apps | 222 | 222 | 1.0x | ✅ OK | `COUNT(DISTINCT ads.app)` |
| ad_plays | 26 | 26 | 1.0x | ✅ OK | `COUNT(ad_plays)` |
| motions | 100 | 100 | 1.0x | ✅ OK | `COUNT(motions)` |
| aso_apps | 1,000 | 1,000 | 1.0x | ✅ OK | `COUNT(aso_apps)` |
| aso_patterns | 22 | 22 | 1.0x | ✅ OK | `COUNT(aso_patterns)` |
| preflight_rules | 26 | 26 | 1.0x | ✅ OK | 扫描器脚本里 `IOS-XXX-NNN` 去重计数 |
| design_skills | 743 | 743 | 1.0x | ✅ OK | `COUNT(design_skills)` |
| plays | 52 | 52 | 1.0x | ✅ OK | `COUNT(plays)` |

### 1.1 展示文案（`config/brand.json` → `stats`）交叉核对

| 文案 | 解析值 | 标称 | 实际 | 状态 |
|---|---:|---:|---:|---|
| `stats.apps` = 「52.5 万」 | 525,000 | 551,277 | 2,923 | 🔴 LIE |
| `stats.reviews` = 「1,241 万」 | 12,410,000 | 12,410,000 | 无表 | 🔴 LIE |
| `stats.reports` = 「5,200+」 | 5,200 | 5,200 | 2 | 🔴 LIE |
| `stats.ad_libs` = 「4 个」 | 4 | — | **1**（`ads.url` 全部指向 `www.facebook.com`，814/814） | 🔴 LIE |

### 1.2 库内全部表实际行数（20 张，合计 9,158）

```
apps 2,923 · flow_screens 1,757 · aso_apps 1,000 · ads 814 · stores 818
design_skills 743 · styles 301 · brands 300 · flows 166 · motions 100
categories 72 · plays 52 · ad_plays 26 · docs 23 · ad_anti 10
presets 7 · mcp_tools 5 · meta 4
```

---

## 2. 虚假数字清单（文件 + 行号）

### 2.1 配置源头（唯一数据源，最该改）

| 文件:行 | 内容 | 问题 |
|---|---|---|
| `config/brand.json:7` | `tagline`: 「把 52.5 万 App 商业数据…」 | 实际 2,923 |
| `config/brand.json:34` | `stats.apps` = `"52.5 万"` | 实际 2,923 |
| `config/brand.json:35` | `stats.apps_num` = `551277` | 实际 2,923 |
| `config/brand.json:36` | `stats.reviews` = `"1,241 万"` | 库内无评论表 |
| `config/brand.json:37` | `stats.ad_libs` = `"4 个"` | 库内只有 Meta 一个来源 |
| `config/brand.json:38` | `stats.reports` = `"5,200+"` | 实际 2 条外链 |
| `config/brand.json:103` | `data_scale.apps` = `551277` | 实际 2,923 |
| `config/brand.json:104` | `data_scale.reviews` = `12410000` | 库内无评论表 |
| `config/brand.json:116` | `data_scale.brands` = `280` | 实际 300（偏少） |
| `config/brand.json:117` | `data_scale.waves` = `449` | 实际 15 |
| `config/brand.json:119` | `data_scale.reports` = `5200` | 实际 2 |
| `config/brand.json:120` | `data_scale.notebooks` = `35` | 无源 |
| `config/brand.json:121` | `data_scale.notes` = `145` | 无源 |

### 2.2 生成器（把 config 的虚假值扩散到产物）

| 文件:行 | 内容 |
|---|---|
| `scripts/brand.py:93` | `('52.5 万', STATS['apps'])` — 品牌替换把原站数字换成 config 值 |
| `scripts/brand.py:95` | `('1,241 万', STATS['reviews'])` |
| `scripts/brand.py:96` | `('12.41M', '%.2fM' % (SCALE['reviews'] / 1e6))` |
| `scripts/brand.py:97-98` | `('520k'/'520K', SCALE['apps'] // 1000)` → 生成 `551k` |
| `scripts/brand.py:99` | `('5,200+', STATS['reports'])` |
| `scripts/build_skill.py:126`（旧） | `ask_anything` 描述「%d 位研究员、%d 篇笔记」← 已改为跨库 grep 描述 |
| `scripts/build_skill.py:302-303`（旧） | `server.json` 描述「%d app niches, %d early-bird apps, %s apps with %s real reviews」← 已改为真实口径 |
| `cli/pickstack.py:42` | 独立分发兜底 `STATS = {'apps': '52.5 万', 'reviews': '1,241 万'}` |

### 2.3 页面模板（渲染进 `dist/`，不在允许修改范围）

| 文件:行 | 内容 |
|---|---|
| `src/pages/start.body.html:5` | eyebrow「把 52.5 万 App 商业数据…」 |
| `src/pages/start.body.html:35` | 「先逛 52 万 App 库」 |
| `src/pages/start.body.html:53` | 「52.5 万 App 估收、赛道、早鸟与 1★ 差评痛点」 |
| `src/pages/start.body.html:102` | `<b class="num">52.5 万</b>` iOS 与安卓 App 的收入档案 |
| `src/pages/start.body.html:103` | `<b class="num">1,241 万</b>` 条商店真实用户评论 |
| `src/pages/start.body.html:104` | `<b class="num">4 个</b>` 广告库：Meta · Google · TikTok · Apple |
| `src/pages/start.body.html:105` | `<b class="num">5,200+</b>` 篇单品深度拆解报告 |
| `src/pages/start.body.html:148` | 「在网页上逛逛 52 万 App 库」 |
| `src/pages/start.original.html:8,327,352,372,387,414,463,464,465,466,505,510,681,682` | 原站快照，同上数字（15 处） |

### 2.4 Markdown 内容页（`data/raw/md/`，经 `build_site.py` 渲染进 `dist/`）

| 文件:行 | 内容 |
|---|---|
| `data/raw/md/start.md:9,21,36,74,76,78,80,118` | 52.5 万 / 52 万 / 1,241 万 / 4 个广告库 / 5,200+ |
| `data/raw/md/index.md:19` | 「免费领 API Key 解锁 52.5 万全量数据」 |
| `data/raw/md/github_index.md:5838` | 「52.5 万浏览」— **误报**，这是帖子浏览量，不是 App 数 |

### 2.5 数据库内部文本（**已入库**，服务端会直接吐给用户）

| 位置 | 内容 |
|---|---|
| `mcp_tools.list_waves` 第 1 行 | 「…命中 158 条…**全部 449 条**…」— 实际 `waves` 表只有 15 行。注意：`_t_list_waves` 已改为实时 `res['total']`，但这行文本仍作为 `mcp_text` 兜底被引用 |
| `docs['/start']:7,9,17,38,76,78,82,118` | 52.5 万 / 1,241 万 / 5,200+ |
| `docs['/index']:19` | 52.5 万 |
| `meta.total_apps` = `551277` | 与 `meta.imported_apps` = `2923` 自相矛盾 |
| `meta.ncat` = `98716` | `categories` 实际只有 72 行 |
| `categories.n` 合计 91,885 | `apps` 只有 2,923 行 |
| `presets.top_all.total` = 442,878 / `top_ios` 348,135 / `play_top` 94,743 | 同上，均远超 `apps` 实际行数 |

### 2.6 Skill 产物（`skill/`，生成物，未改；重跑 `build_skill.py` 后会被 `truthify()` 修正）

| 文件:行 | 内容 |
|---|---|
| `skill/skills/pickstack/SKILL.md:3` | `Explore 551k apps, query 35 specialist notebooks with ask_anything` |
| `skill/skills/pickstack/SKILL.md:11` | `551k apps' revenue, niches, ads, and growth playbooks` |
| `skill/skills/pickstack/references/market.md:36` | `12.41M real reviews … 4-platform (Meta / Google / TikTok / Apple) ad creatives for ~551k apps` |
| `skill/skills/pickstack/references/market.md:39` | `35 specialist researcher Markdown notebooks (experts/<domain>/*.md, 145+ cross-verified empirical notes)` |
| `skill/skills/pickstack/references/market.md:66` | 工具表「实证研究员笔记本库：35 位研究员、145 篇笔记」 |
| `skill/server.json:5` | `449 app niches, 551 early-bird apps, 52.5 万 apps with 1,241 万 real reviews` |
| `skill/README.md:3`、`skill/.claude-plugin/plugin.json:5`、`marketplace.json:10` | tagline「52.5 万」 |

### 2.7 已构建产物（`dist/`，本次未重建）

`dist/start.html`、`dist/index.html`、`dist/start.md`、`dist/index.md`、`dist/appdb/index.html` 中共约 20 处同类数字。重新跑 `build_site.py` 后会随 `truthify()` 一起修正。

---

## 3. 异常 / 风险项（`health_check.py` 检出的 19 项）

### 3.1 🔴 严重（退出码 2）

| 项 | 详情 |
|---|---|
| `meta.total_apps` 自相矛盾 | `meta.total_apps=551277`，同表 `imported_apps=2923`，实际 `COUNT(apps)=2923` |
| `meta.ncat` 与表不符 | `meta.ncat=98716`，`categories` 实际 72 行 |
| 宣称口径 LIE ×6 | 见第 1 节 |

### 3.2 🟡 聚合表与明细表不同源

| 项 | 详情 |
|---|---|
| `categories.n` | 合计 91,885，但 `apps` 只有 2,923 行 → 品类统计是全量旧口径 |
| `presets.top_all.total` | 442,878（`top_ios` 348,135 / `play_top` 94,743），同样远超实际 |
| `stores` 覆盖 | 818 / 2,923 = 28% 的 App 有商店详情（截图 / raw），2,106 个 App 没有 |

### 3.3 🟡 采集完整度缺口（空值率 >10%）

| 字段 | 空值率 | 说明 |
|---|---:|---|
| `design_skills.summary` / `.scope` | **100%** | 743 条设计 Skill 全都没有摘要和适用范围 |
| `design_skills.lic` | 85.2% | 许可证基本缺失 |
| `apps.why` / `.page` / `.grade` | 98.3% | 只有 51 个 App 有调研结论（`researched=1` 共 295） |
| `apps.app_id` / `.url` / `.extra` | 88.9% | 只有 324 个 App 有真实商店 ID 和链接 |
| `apps.release_date` | 89.2% | 只有 315 个 App 有上架日期 |
| `ads.report` | 85.9% | 814 条广告只有 115 条有逐帧拆解 |
| `flows.backlash_quote` | 27.1% | 差评原话覆盖不足 |
| `apps.rating` | 13.1% | 382 个 App 没有评分 |
| `plays.last_verified` | 19.2% | 打法缺最近验证日期 |
| `aso_apps.flow` | 88.9% | 商店页与引导流程未打通 |
| `motions.play_url` | 34.0% | 动效缺预览地址 |

### 3.4 数据质量问题

| 项 | 详情 |
|---|---|
| App 身份缺失 | 2,923 行里只有 324 个不同 `app_id`，其余 2,599 行 `app_id` / `url` / `release_date` 全为空 → 无法回溯到商店页面 |
| 名称重复 | 8 组 `store+name` 重复（如 `play` 侧 `Paramount+` 出现 3 次） |
| 数值分布正常 | `apps.rev` 无零值，min $263 / p50 $558K / p90 $2.33M / max $27.6M；`rating` p50 4.58 → **未发现 2026-09-21 式的全零污染** |

---

## 4. 巡检脚本能力（`scripts/health_check.py`）

### 4.1 退出码

| 码 | 含义 |
|---|---|
| 0 | 全部 OK |
| 1 | 存在 WARN（偏差 5%–50%，或覆盖率类缺口） |
| 2 | 存在 LIE（偏差 >50% / 表或源不存在）或异常 |

当前实际：**2**。

### 4.2 异常检测逻辑（模仿 2026-09-21「聚光 API 全零污染底表」事故）

1. **掉数据**：与 `data/health/snapshot-YYYY-MM-DD.json` 上一次快照对比 —— 表行数归 0、或掉 >50% 判 LIE；表消失判 LIE；新表判 WARN。
2. **全零污染**：11 张表的 30 个关键数值字段逐个算零值率 —— ≥99.9% 判 LIE（全零污染），>50% 判 WARN。
3. **必填字段 NULL**：18 张表的契约字段空值率 >10% 判 LIE。
4. **覆盖度缺口**：非契约字段空值率 >10% 判 WARN。
5. **meta 自相矛盾**：`meta.total_apps` / `meta.ncat` 与实际行数不符。
6. **聚合表不同源**：`categories.n` 合计、`presets.*.total` 与 `apps` 行数差 1.5 倍以上。
7. **展示文案解析**：`stats` 里的「52.5 万」「1,241 万」「5,200+」「4 个」解析成整数后与实际对比。
8. **广告平台数**：`ads.url` 的 host 去重，与 `stats.ad_libs` 对比。

只读打开数据库（`mode=ro`），任何写操作会被 SQLite 拒绝。零依赖，纯标准库。

### 4.3 用法

```bash
python3 scripts/health_check.py              # 表格 + 写快照
python3 scripts/health_check.py --json       # 机器可读
python3 scripts/health_check.py --no-snapshot
python3 scripts/build_stats.py               # 生成 data/health/real_stats.json
```

建议接定时任务，退出码非 0 时告警。

---

## 5. 修正建议

### 5.1 立即可做（不改数据、不改配置值）

| # | 动作 | 状态 |
|---|---|---|
| 1 | `config/brand.json` 的 `stats` / `data_scale` 加 `_audit` 注释，标明是目标值而非当前值 | ✅ 已做 |
| 2 | `build_site.py` / `build_skill.py` 优先读 `data/health/real_stats.json`，把对外文案改成真实口径；文件不存在时回退 config，行为不变 | ✅ 已做 |
| 3 | `build_skill.py` 的 `ask_anything` 描述改成「跨库 grep」，不再宣称笔记本库 | ✅ 已做 |
| 4 | `build_skill.py` 的 `server.json` 描述去掉 `early-bird apps` 口径，改用真实 waves / apps / reviews | ✅ 已做 |
| 5 | 部署 `health_check.py` 定时巡检 + 快照基线 | 待接 |
| 6 | 重新跑 `build_site.py` + `build_skill.py` 刷新 `dist/` 与 `skill/` | 待做（产物目录本次未动） |

### 5.2 需要决策（改现有值会影响下游，请确认后再动）

| # | 字段 | 从 | 改成 | 影响下游 |
|---|---|---|---|---|
| 1 | `config/brand.json` `stats.apps` | `"52.5 万"` | `"2,923"` | `build_site.py` 页面文案、`build_skill.py` 产物、`cli/pickstack.py` |
| 2 | `stats.apps_num` / `data_scale.apps` | `551277` | `2923` | 同上 + `brand.py:97-98` 的 `520k`/`520K` 替换规则 |
| 3 | `stats.reviews` / `data_scale.reviews` | `"1,241 万"` / `12410000` | `"0"` / `0` | 同上 + `brand.py:96` 的 `12.41M` 规则 |
| 4 | `data_scale.waves` | `449` | `15` | `build_skill.py` 的 `server.json` |
| 5 | `data_scale.brands` | `280` | `300` | 无直接引用，但消除 WARN |
| 6 | `data_scale.reports` / `stats.reports` | `5200` / `"5,200+"` | `2` / `"2"` | 页面统计块 |
| 7 | `data_scale.notebooks` / `.notes` | `35` / `145` | `0` / `0` | `build_skill.py` 已不再引用 |
| 8 | `stats.ad_libs` | `"4 个"` | `"1 个"` | 页面统计块（`src/pages/start.body.html:104` 硬编码了「Meta · Google · TikTok · Apple」，需一并改） |
| 9 | `meta.total_apps` / `meta.ncat`（**数据库内**） | `551277` / `98716` | `2923` / `72` | 需改库，超出本次只读范围 |
| 10 | `mcp_tools.list_waves` 文本里的「全部 449 条」 | `449` | `15` | 需改库，超出本次只读范围 |
| 11 | `categories.n` / `presets.*.total` 重算 | 91,885 / 442,878 | 按 2,923 行重算 | 需改库，超出本次只读范围 |
| 12 | `src/pages/start.body.html` / `data/raw/md/start.md` 里的硬编码数字 | — | 改真实值或改成 `{{apps}}` 占位符 | 不在允许修改范围 |

### 5.3 长期补数据

| # | 事项 | 现状 | 建议 |
|---|---|---|---|
| 1 | App 库扩容 | 2,923 行，其中只有 324 行有真实 `app_id` / `url` | 补 `app_id` 是第一优先 —— 没有它就无法回溯、无法去重、无法增量更新 |
| 2 | 评论库 | 完全缺失 | 要么建表采集，要么把 `get_reviews` 的文案改成「仅 137 款 App 有差评结构」 |
| 3 | 赛道（waves） | 15 条，宣称 449 | 重新生成赛道聚合，或把宣称改到 15 |
| 4 | 研究员笔记本 | 无 `experts/` 目录 | 补库，或彻底删掉这条产品线的话术 |
| 5 | 深度报告 | 只有 2 条外链 | 补内容，或把「5,200+ 篇单品深度拆解报告」改成「2 篇平台级报告」 |
| 6 | 广告多平台 | 814 条全部来自 Meta | 补 Google / TikTok / Apple，否则文案只能写「Meta」 |
| 7 | `design_skills` 摘要 | 743 条 `summary` / `scope` 全空 | 补摘要，否则这条工具线的输出质量很差 |
| 8 | `ads.report` 拆解 | 814 条只有 115 条有拆解 | 补齐，或在工具输出里标明覆盖率 |
| 9 | `stores` 商店详情 | 818 / 2,923 | 补齐截图与 raw |
| 10 | 聚合表重算 | `categories` / `presets` 仍是全量旧口径 | 与 `apps` 同源重算，否则前端筛选数会继续骗人 |

---

## 6. 本次改动清单

| 文件 | 改动 |
|---|---|
| `scripts/health_check.py` | 新增。宣称 vs 实际对账 + 7 类异常检测 + 快照 + 退出码分级 |
| `scripts/build_stats.py` | 新增。从数据库实际聚合生成 `data/health/real_stats.json` |
| `data/health/real_stats.json` | 新增（31KB）。真实口径 |
| `data/health/snapshot-2026-12-14.json` | 新增。本次巡检快照 |
| `config/brand.json` | **只新增 2 个 `_audit` 注释字段，未改任何现有值** |
| `config/brand.json.bak` | 新增。改动前备份 |
| `scripts/build_site.py` | 新增 `real_stats` 读取 + `truthify()`；页面数字优先取真实口径，无 `real_stats.json` 时行为不变 |
| `scripts/build_skill.py` | 同上；`ask_anything` 描述与 `server.json` 描述改为真实口径 |

未动：`server/`、`src/`、`dist/`、`skill/`、`data/pickstack.db`、其他 `scripts/`。
