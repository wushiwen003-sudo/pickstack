# 贡献指南

感谢参与。这个仓库是「App 商业数据站 + Skill + CLI」，改动前请先看清边界。

## 0. 最重要的三条

1. **不要提交数据库与原始数据。** `data/*.db`、`data/raw/`、`data/keys.json`、
   `data/codes.json`、`dist/`、`collector/node_modules/` 都在 `.gitignore` 里。
   如果你 `git status` 里看到它们，说明 ignore 规则被改坏了。
2. **不要在文档里写宣称值。** 所有数字必须来自 `sqlite3` 查询或
   `python3 scripts/build_stats.py` 的输出，并在 PR 里说明来源。
   历史教训：`config/brand.json` 曾宣称 551,277 个 App，实际 2,923（差 188.6 倍）。
3. **不要 push。** 远程仓库由维护者控制，PR 请走 fork。

## 1. 环境

- Python 3（**仅标准库，零 pip 依赖**）。开发环境 3.13.12；建议 ≥ 3.10，未在更早版本实测
- Node ≥ 20 + 本机 Chrome —— 只有改 `collector/` 才需要
- SQLite 3（用 `sqlite3` CLI 查库）

```bash
git clone <你的 fork>
cd pickstack
python3 server/app.py --port 8787
```

> `data/pickstack.db` 不在版本库里（39MB）。本地跑服务前需要自备数据库，
> 或从 `data/raw/` 用 `scripts/build_db.py` + `build_libs.py` 重建。

## 2. 提交前自检

```bash
# 语法
python3 -m py_compile server/*.py scripts/*.py cli/*.py
node --check collector/collect.mjs
node --check collector/lib/*.mjs collector/sources/*.mjs

# 数据健康（只读；退出码 0=OK / 1=WARN / 2=LIE）
python3 scripts/health_check.py --no-snapshot

# 换品牌没被改坏（会临时换品牌 → 重建 → 扫描残留 → 还原）
python3 scripts/rebrand_test.py
```

改了数据或口径之后，还要重建产物：

```bash
python3 scripts/build_stats.py    # → data/health/real_stats.json（真实口径）
python3 scripts/build_site.py     # → dist/（不入库）
python3 scripts/build_skill.py --src /path/to/stringers   # → skill/（入库）
```

`skill/` 必须提交，`dist/` 不要提交。

## 3. 目录改动边界

| 目录 | 谁能改 | 说明 |
|---|---|---|
| `server/` `cli/` | 工具 / 接口改动 | 改了工具数或 schema，`skill/` 要同步重建 |
| `scripts/` | 构建 / 抓取 / 巡检 | 抓取脚本只许抓公开免登录源 |
| `collector/` | 采集管线 | 遵守礼貌抓取原则，见 `collector/README.md` |
| `config/brand.json` | 品牌 / 口径 | 全站唯一品牌来源，改完必须跑 `rebrand_test.py` |
| `src/` `dist/` | 站点 | `dist/` 是产物，不入库 |
| `skill/` | 交付物 | 由 `build_skill.py` 生成；手改会被下次重建覆盖 |
| `data/` | 数据 | 数据库与 raw 不入库；`data/health/*.md` / `real_stats.json` 可入库 |

## 4. 数据相关 PR 的要求

- **来源必须写清**：自研算法 / 抓取自哪个公开源 / 第三方采购。抓取来的数据版权归原权利人，
  不要在 PR 里声称是本项目原创
- **缺口如实标注**：新字段如果覆盖度不满，请在 `docs/DATA_PROVENANCE.md` 和
  `data/health/AUDIT.md` 里补上空值率，不要靠文案掩盖
- **只读优先**：巡检类脚本一律 `mode=ro` 打开数据库
- **抓取守规矩**：不登录、不提交表单、不修改远端状态；有请求间隔、指数退避、熔断；
  不做分布式或高频爬取。使用方需自行确认各数据源 ToS

## 5. 提交信息

用中文或英文均可，一句话说清「改了什么 + 为什么」。例如：

```
fix(health): 把 apps.app_id 空值率从 88.9% 降到 40%（补 iTunes lookup 回填）
docs: 更正 README 里 tools 表的行数，来源 sqlite3 count(*)
```

## 6. 报告问题

用 `.github/ISSUE_TEMPLATE/` 里的模板。数据不对请附上可复查的 SQL：

```sql
select count(*) from apps where app_id is null or app_id = '';
```
