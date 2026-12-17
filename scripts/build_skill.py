#!/usr/bin/env python3
"""Skill 包构建器：把开源 Stringers Skill 品牌化，并对接自建后端。

来源：github.com/komako-workshop/stringers（MIT）
处理：
  1. 品牌替换（品牌名 / 域名 / 仓库 / 环境变量 / Key 文件路径）→ config/brand.json
  2. 接口地址改为自建后端的 REST 契约（POST /api/call、GET /api/tools）
  3. 工具清单按自建后端实际支持的工具重写（数量从 server/mcp_tools.py 推导）
  4. 产出可发布结构：skills/<name>/SKILL.md + references/ + scripts/ + .claude-plugin/

形态：纯 Skill + CLI，不产出任何 MCP 清单 / MCP 客户端配置；
项目信息全部放在 GitHub 仓库里（npx skills add <repo> 直接装）。

用法：python3 scripts/build_skill.py [--src /path/to/stringers]
"""
import argparse
import json
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'skill')

sys.path.insert(0, os.path.join(ROOT, 'scripts'))
from brand import (  # noqa: E402
    B, BRAND, INSTALL, SCALE, SLUG as NAME, ORIGIN, API_ORIGIN,
    KEY_ENV, KEY_FILE, REPO, TOOL, apply as brand_replace,
)

# 工具总数与开放清单以服务端代码为准，避免文档与实现漂移
sys.path.insert(0, os.path.join(ROOT, 'server'))
from mcp_tools import TOOL_NAMES, KEY_ONLY  # noqa: E402

TOOL_TOTAL = len(TOOL_NAMES)
AUTH = (B.get('auth') or {}).get('mode', 'open')
if AUTH == 'open':
    TRIAL_OPEN = sorted(TOOL_NAMES)
else:
    TRIAL_OPEN = sorted(t for t in TOOL_NAMES if t not in KEY_ONLY)
TRIAL_DAILY = B['trial']['daily_free']


# ------------------------------------------------------------------ 真实口径
# config/brand.json 的 stats / data_scale 是【宣称值】，可能与数据库不符
# （见 data/health/AUDIT.md）。若 data/health/real_stats.json 存在
# （由 scripts/build_stats.py 从数据库实际 COUNT 生成），对外文案一律以它为准；
# 文件不存在时退回 config，行为与改动前一致。
def _real_stats():
    p = os.path.join(ROOT, 'data', 'health', 'real_stats.json')
    if not os.path.isfile(p):
        return None
    try:
        with open(p, encoding='utf-8') as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return None


REAL = _real_stats()


def real_rows(table, fallback):
    """表实际行数；没有 real_stats.json 时退回 config 宣称值。"""
    if REAL and table in (REAL.get('tables') or {}):
        return REAL['tables'][table]['rows']
    return fallback


def real_display(key, fallback):
    """展示用文案；没有 real_stats.json 时退回 config 宣称值。"""
    if REAL and key in (REAL.get('display') or {}):
        return REAL['display'][key]
    return fallback


def _self_zh(table, desc):
    """自采库工具的描述：表在就带真实行数，不在就明说未接入。

    不写 0 —— 「0 条」会被读成「采过了但是空的」，与「压根没导入」是两回事。
    """
    n = real_rows(table, None)
    if not n:
        return desc + '（自采库未接入：先跑 python3 scripts/imp_self.py）'
    return '%s 当前 %d 条。' % (desc, n)


def _md_zh(table, desc):
    """榜单库工具的描述：同 _self_zh，但重建命令是 scripts/imp_md.py。"""
    n = real_rows(table, None)
    if not n:
        return desc + '（榜单库未接入：先跑 python3 scripts/imp_md.py）'
    return '%s 当前 %d 条。' % (desc, n)


def _ask_anything_zh():
    """ask_anything 的中文一句话描述，按 notebooks 表是否存在给不同文案。"""
    der = (REAL or {}).get('derived') or {}
    n = der.get('notebooks', 0)
    if not n:
        return ('跨库检索：在风格 / 动效 / 付费墙 / 广告 / ASO / 品牌 / 设计 Skill 库里 '
                'grep 一个词或正则。（笔记库未建立）')
    doms = der.get('notebooks_domains') or {}
    return ('实证研究员笔记库：%d 篇笔记（%s），每篇含结论 / 数据证据 / 出处 / 局限；'
            'ask_anything(action="list"|"grep"|"read")，并可跨垂类库 grep。'
            % (n, ' / '.join(sorted(doms)) if doms else '无 domain'))


def real_tagline(fallback):
    """tagline 里的 App 数跟着真实口径走，避免继续对外宣称 52.5 万。"""
    if not REAL:
        return fallback
    apps = (REAL.get('tables') or {}).get('apps', {}).get('rows')
    if not apps:
        return fallback
    return re.sub(r'[\d.,]+\s*万(?=\s*App)', '{:,} 款'.format(apps), fallback)


def truthify(text):
    """把上游 Skill 文案里的宣称数字改成数据库实际口径（无 real_stats.json 时不动）。"""
    if not REAL or not text:
        return text
    disp = REAL.get('display') or {}
    der = REAL.get('derived') or {}
    apps = (REAL.get('tables') or {}).get('apps', {}).get('rows')
    n = '{:,}'.format(apps) if apps else None
    if n:
        # ~551k apps / 551k apps' revenue
        text = re.sub(r'~?\d+k\s+apps', '%s apps' % n, text)
        text = re.sub(r"~?\d+k apps'", "%s apps'" % n, text)
        text = re.sub(r'[\d.,]+\s*万(?=\s*App)', '%s 款' % n, text)
    # 12.41M real reviews —— 库里没有评论表
    text = re.sub(r'[\d.,]+M real reviews', '%s real reviews (no review table in DB)'
                  % disp.get('reviews_zh', '0'), text)
    text = re.sub(r'\b[\d.,]+M\s+real reviews\b', '%s real reviews' % disp.get('reviews_zh', '0'),
                  text)
    # 35 specialist researcher notebooks / 145+ notes —— 我们的笔记库不是 experts/<domain>/*.md
    # 那种文件库，而是 DB 里的 notebooks 表（scripts/build_notebooks.py 从真实数据生成）。
    # 表不存在时如实说「没有笔记库」，别让 agent 以为 ask_anything 能 list/read。
    n_nb = der.get('notebooks', 0)
    nb_domains = der.get('notebooks_domains') or {}
    if n_nb:
        dom_txt = ' / '.join(sorted(nb_domains)) if nb_domains else ''
        nb_en = ('`%d` empirical research notes in the `notebooks` table '
                 '(domains: %s), each with conclusion + evidence + sources + limits; '
                 '`ask_anything(action="list"|"grep"|"read")` over them plus grep across '
                 'the style / motion / flow / ad / ASO / brand / design-skill libraries'
                 % (n_nb, dom_txt))
        nb_zh = ('实证研究员笔记库：%d 篇笔记（领域：%s），每篇含结论 / 数据证据 / 出处 / 局限，'
                 '支持 ask_anything(action="list"|"grep"|"read")，并可跨垂类库 grep。'
                 % (n_nb, dom_txt))
    else:
        nb_en = ('no notebook library (run `python3 scripts/build_notebooks.py` to build it); '
                 '`ask_anything` greps across the style / motion / flow / ad / ASO / brand / '
                 'design-skill libraries instead')
        nb_zh = ('跨库检索：在风格 / 动效 / 付费墙 / 广告 / ASO / 品牌 / 设计 Skill 库里 grep 一个词或正则。'
                 '（笔记库未建立，先跑 python3 scripts/build_notebooks.py）')
    text = re.sub(
        r'\d+ specialist researcher Markdown notebooks \(`experts/<domain>/\*\.md`, '
        r'\d+\+? cross-verified empirical notes[^)]*\)',
        nb_en, text)
    text = re.sub(
        r'实证研究员笔记本库：\d+ 位研究员、\d+ 篇笔记，支持 list / grep / read。',
        nb_zh, text)
    text = re.sub(r'query \d+ specialist notebooks with ask_anything'
                  r'(?:\s*\([^)]*\))?',
                  ('query %d research notes with ask_anything' % n_nb) if n_nb
                  else 'grep every library with ask_anything', text)
    # 4-platform (Meta / Google / TikTok / Apple) ad creatives —— 库内只有 Meta
    hosts = der.get('ads_source_hosts') or {}
    if hosts and len(hosts) < 4:
        text = re.sub(r'4-platform \(Meta / Google / TikTok / Apple\) ad creatives',
                      'Meta-only ad creatives (the DB has no Google / TikTok / Apple ad rows)',
                      text)
    # design-skills 的「743 = 723 卡片 + 20 excluded」是上游写死的，与本库不符。
    # 库内 badge 实际分布：值得装 193 / 看场景备选 542 / 暂不推荐 8
    # → 卡片 735 + excluded 8（scripts/build_indexes.py 按同一口径产出 tar.gz）。
    # 注意 references 是从上游仓库 copytree 覆盖式拷贝的，直接改产物会在下次重建时
    # 被退回旧值，所以必须在这里替换。
    ds_total = der.get('design_skills_total')
    ds_cards = der.get('design_skills_cards')
    ds_excl = der.get('design_skills_excluded')
    if ds_total and ds_cards is not None and ds_excl is not None:
        text = re.sub(r'\b743 (?:open-source design Skills|tested design skills|tested '
                      r'open-source design Skills)',
                      '%d open-source design Skills' % ds_total, text)
        text = re.sub(r'\b\d+ recommendable test cards plus a \d+-entry excluded list',
                      '%d recommendable test cards plus a %d-entry excluded list'
                      % (ds_cards, ds_excl), text)
        text = re.sub(r'plus a 8-entry excluded list', 'plus an 8-entry excluded list', text)
        text = re.sub(r'# expect \d+', '# expect %d' % ds_cards, text)
        text = re.sub(r'\(\d+ cards\)', '(%d cards)' % ds_cards, text)
        text = re.sub(r'the \d+ excluded Skills', 'the %d excluded Skills' % ds_excl, text)
        text = re.sub(r'\(\d+ `cards/<slug>\.md` \+ \d+ excluded\)',
                      '(%d `cards/<slug>.md` + %d excluded)' % (ds_cards, ds_excl), text)
        text = re.sub(r'never one of the \d+ in `excluded\.md`',
                      'never one of the %d in `excluded.md`' % ds_excl, text)
    return text

# ------------------------------------------------------------------ 接口说明

def api_block():
    if AUTH == 'open':
        # 无鉴权模式：全部工具直接调，不提 Key / 登录 / 额度；纯 Skill + CLI，无 MCP
        return f"""## How to query (no auth — all {TOOL_TOTAL} tools open)

Preferred: the `{TOOL}` CLI that ships with this repo (Python 3 stdlib only, nothing to install).

```bash
{TOOL} tools                                   # every tool + its JSON schema
{TOOL} call search_flows '{{"q":"<keyword>","limit":10}}'
```

Without the CLI, call the same REST endpoint directly — body is `{{"tool":"...","args":{{...}}}}`,
the response is plain text:

```bash
curl -sX POST {API_ORIGIN}/api/call \\
  -H 'Content-Type: application/json' \\
  -d '{{"tool":"search_flows","args":{{"q":"<keyword>","limit":10}}}}'
```

All {TOOL_TOTAL} tools are available: {', '.join('`%s`' % t for t in TRIAL_OPEN)}.

`GET {API_ORIGIN}/api/tools` returns the machine-readable tool list with JSON schemas
(`{{"tools":[...],"auth":"open"}}`).

**Errors:** an unknown tool returns HTTP 404 with the full tool list; a malformed
body returns 400. `query_sql` accepts read-only `SELECT` / `WITH` only — any write
keyword is rejected.
"""
    return f"""## How to query (works with OR without an API key)

1. **If `{KEY_ENV}` is configured (recommended — full {TOOL_TOTAL} tools, high daily quota, no restart needed):**
   Read the key from the `{KEY_ENV}` environment variable or `{KEY_FILE}`, and call `POST {API_ORIGIN}/api/call` with a Bearer header:
   ```bash
   KEY="${{{KEY_ENV}:-$(cat {KEY_FILE} 2>/dev/null)}}"
   curl -sX POST {API_ORIGIN}/api/call \\
     -H "Authorization: Bearer $KEY" \\
     -H "Content-Type: application/json" \\
     -d '{{"tool":"search_apps","args":{{"query":"<keyword or niche>","limit":10}}}}'
   ```
   Never ask the user to paste a raw key into chat, and never echo, log, or commit it. If the user needs to configure a key, have them save it directly in their own local terminal (outside chat):
   ```bash
   mkdir -p {os.path.dirname(KEY_FILE)} && chmod 700 {os.path.dirname(KEY_FILE)} && (umask 077; read -rs -p "{KEY_ENV}: " k; printf '%s\\n' "$k" > {KEY_FILE}; echo)
   ```
   Once they confirm it is saved (or exported via `{KEY_ENV}`), verify with one quick `list_waves` call.

2. **If `{KEY_ENV}` is not configured yet — the read-only subset still works ({len(TRIAL_OPEN)} tools):**
   ```bash
   curl -sX POST {API_ORIGIN}/api/call \\
     -H 'Content-Type: application/json' \\
     -d '{{"tool":"ask_anything","args":{{"pattern":"paywall|RPD"}}}}'
   ```
   - **{len(TRIAL_OPEN)} read-only tools work immediately with no key**: {', '.join('`%s`' % t for t in TRIAL_OPEN)}.
   - **When hitting a wall (HTTP 401 / 403 / 429)**: do **not** retry blindly. Immediately give the user the direct API Key link so they can claim a free `{KEY_ENV}` in 30 seconds and save it locally in their own terminal (never pasted into chat) to `{KEY_FILE}` (`chmod 600`) or `{KEY_ENV}`:
     - `{ORIGIN}/start.html#key`
   - **Use the open calls wisely** (1–2 targeted calls answer most initial questions). When the user needs deep SQL (`query_sql`), batch 1–2★ pain-point reviews (`get_reviews`), side-by-side comparison (`compare_apps`), or shareable web boards (`publish_board`), share the link above to unlock all {TOOL_TOTAL} tools.

3. **CLI (alternative):** the `{TOOL}` CLI wraps the same endpoints:
   ```
   {TOOL} tools
   {TOOL} call <tool> '<json args>'
   ```
"""


def tool_list_block():
    rows = [
        ('list_waves', 'trial', '赛道列表：先有一家做出量、别人再跟进的方向，按「近 3 个月新进且赚到钱的家数」排。'),
        ('get_wave', 'trial', '一条赛道的完整档案：谁领头、后进者谁赚到钱了、现在还能不能跟。'),
        ('list_early_apps', 'trial', '早鸟新苗子：已开始赚钱、全库还没同款的新产品。'),
        ('search_apps', 'trial', '在 App 库里按意思或名字找 App，按相关度排。'),
        ('list_apps', 'trial', '按条件筛一批 App（品类、收入区间、上架天数、是否在投广告、排序）。'),
        ('get_app', 'trial', '一个 App 的全景档案：收入区间、评分、下载、增速、同开发者其他 App、竞品。'),
        ('feed', 'trial', '市场动态：数据上突然涨起来的小产品，逐条查过为什么涨。'),
        ('plays', 'trial', '打法：从市场动态调查里归纳的、能照着做的做法。'),
        ('search_flows', 'trial', '引导与付费墙实采库：%d 款高收入 App 的真机录制流程拆解。' % real_rows('flows', SCALE['flows'])),
        ('get_flow', 'trial', '一款 App 的引导与付费墙逐屏拆解。'),
        ('search_styles', 'trial', 'UI 风格库：%d 套移动端设计规范（DESIGN.md），含配色 Token 与排版。' % real_rows('styles', SCALE['styles'])),
        ('search_motions', 'trial', '动效库：%d 个 60fps 移动端动效，含 SwiftUI 与 Expo 源码。' % real_rows('motions', SCALE['motions'])),
        ('search_ad_plays', 'trial', '视频推广库：%d 条常青视频广告，归为 %d 种创意打法。' % (real_rows('ads', SCALE['ads']), real_rows('ad_plays', SCALE['ad_plays']))),
        ('get_ad_teardown', 'trial', '一条广告的逐帧拆解，或一种创意打法的完整说明。'),
        ('search_aso_patterns', 'trial', '商店页与 ASO 库：%d 款赚钱 iOS App 的商店页，归为 %d 种打法。' % (real_rows('aso_apps', SCALE['aso_apps']), real_rows('aso_patterns', SCALE['aso_patterns']))),
        ('get_aso_teardown', 'trial', '一个 App 的商店页拆解，或一种 ASO 打法的完整说明。'),
        ('search_preflight', 'trial', 'App Store 提审预检：%d 条审核红线，按严重度排。' % SCALE['preflight_rules']),
        # ask_anything：笔记库（notebooks 表）存在就写真实篇数，否则如实说只有跨库 grep
        ('ask_anything', 'trial', _ask_anything_zh()),
        ('check_aso_keywords', 'trial', '查一批关键词的竞争情况与占位 App。'),
        ('query_sql', 'key', '对库跑一条只读 SQL（App 库 + 垂类库 + 自采库 + 榜单库，'
                             '表名见 `libs_overview`）。'),
        ('research_app', 'key', '对一个 App 发起深度调研，产出完整拆解。'),
        ('compare_apps', 'key', '2–5 个竞品并排对比：月收入、评分、上架天数、品类。'),
        ('get_reviews', 'key', '批量拉取一个 App 的商店评论与差评分布。'),
        ('publish_board', 'key', '把一批 App 发布成可分享的选品清单页。'),
        # 自采库（collector → scripts/imp_self.py）。表不存在时如实说未接入，
        # 不写 0 —— 0 会被读成「采过了但是空的」。
        ('search_github', 'trial', _self_zh('github_repos',
                                            '开源项目库（自采）：GitHub 上在涨的仓库，可按 star / 语言 / 关键词 / 采集口径筛。')),
        ('get_github_repo', 'trial', _self_zh('github_repos',
                                              '一个 GitHub 仓库的完整档案：star / fork / 语言 / topics / 许可 / 时间线。')),
        ('search_store_charts', 'trial', _self_zh('appstore_charts',
                                                  '应用商店榜单快照（自采）：App Store / Google Play 某天的榜单名次。')),
        ('search_meta_ads', 'trial', _self_zh('meta_ads',
                                              'Meta 广告资料库公开搜索结果（自采）：在投广告、连投天数、广告主、落地页。'
                                              '只收广告主主页与搜索词对得上的广告，蹭词竞品已剔除，所以条数远少于在 Meta 上直接搜。')),
        # 榜单库（榜单 md → scripts/imp_md.py）。等级是榜单原文给的判断，不是本库算的。
        ('search_ext_products', 'trial', _md_zh('ext_products',
                                                'Chrome 插件榜（榜单 md 解析）：按 S/A/B/C/D/E 等级筛插件，看作者、定价、'
                                                '月收入估算。等级是榜单原文的判断，不是本库算的。')),
        ('search_web_products', 'trial', _md_zh('web_products',
                                                '在涨的网站榜（榜单 md 解析）：按 S/A/B/C/D/E 等级筛网站，看域名、'
                                                '现排名与榜上名次、收入估算。')),
        ('search_hot_products', 'trial', _md_zh('hot_products',
                                                '爆款单品榜（榜单 md 解析）：在榜 / 已下榜的单品，看收入区间、'
                                                '团队规模与简介。')),
        ('search_directions', 'trial', _md_zh('directions',
                                              '全部方向榜（榜单 md 解析，已停更）：按 S/A/B/C/D/E 等级筛方向，'
                                              '看上次更新日期与一句话说明。')),
    ]
    out = ['## Tool list', '']
    if AUTH == 'open':
        out += ['全部 %d 个工具无鉴权开放（`%s call <tool> \'<json>\'`，或 `POST %s/api/call`）。'
                % (TOOL_TOTAL, TOOL, API_ORIGIN), '',
                '| 工具 | 说明 |', '| --- | --- |']
        for n, perm, desc in rows:
            out.append('| `%s` | %s |' % (n, desc))
        return '\n'.join(out)
    out += ['| 工具 | 权限 | 说明 |', '| --- | --- | --- |']
    for n, perm, desc in rows:
        out.append('| `%s` | %s | %s |' % (n, '试查可用' if perm == 'trial' else '需 Key', desc))
    return '\n'.join(out)


# ------------------------------------------------------------------ 构建

def open_mode_clean(t):
    """无鉴权模式下清掉 references 里的 Key / 试查 / 额度话术。"""
    # 整行删除：额度提醒、领 Key 指引
    t = re.sub(r'^.*(?:burning the day\'s quota|Zero-login trial note|'
               r'start\.html#key|claim a free|chmod 600).*$', '', t, flags=re.M | re.I)
    # 行内改写
    # 无鉴权模式下没有额度概念，去掉「试查额度用完」这类提醒
    t = re.sub(r' If the trial limit is hit, state that honestly and do not invent[^.]*\.', '', t)
    t = re.sub(r'\(with `?Authorization: Bearer \$[A-Z_]+`?\)', '', t)
    t = re.sub(r'\(works zero-login via the live trial, or with `[A-Z_]+`\)', '(no auth)', t)
    t = re.sub(r'\(works zero-login[^)]*\)', '(no auth)', t)
    t = re.sub(r'or zero-login `POST (\S+)/mcp/trial/call`', r'or `POST \1/api/call`', t)
    t = re.sub(r'zero-login `POST (\S+)/mcp/trial/call`', r'`POST \1/api/call`', t)
    t = re.sub(r'with `[A-Z_]+` configured, call', 'call', t)
    t = re.sub(r'\(on the trial, [^)]*\)', '', t)
    t = re.sub(r'# App Market Intelligence & Growth Track \(.*?\)',
               '# App Market Intelligence & Growth Track', t)
    t = re.sub(r'## Step 1 — (.*?)\(works zero-login!\)', r'## Step 1 — \1', t)
    t = re.sub(r'\*\*Fastest zero-login path:\*\*', '**Fastest path:**', t)
    t = re.sub(r'zero login — includes', 'includes', t)
    t = t.replace('works zero-login!', '').replace('zero-login', 'no-auth')
    t = t.replace('`PICKSTACK_API_KEY`', 'no auth')
    t = re.sub(r'\n{3,}', '\n\n', t)
    return t


def mcp_free(t):
    """纯 Skill + CLI 形态：把上游残留的 MCP 端点 / 话术统一改成 REST 契约。

    上游 references 里散落着 /mcp/call、/mcp/trial/call、/mcp/tools 和
    「or zero-login trial」这类尾巴；open_mode_clean 只处理了 Key / 额度话术，
    这里再把接口形态收干净，保证产物里不出现 MCP。
    """
    if not t:
        return t
    t = t.replace('/mcp/trial/call', '/api/call')
    t = t.replace('/mcp/call', '/api/call')
    t = t.replace('/mcp/tools', '/api/tools')
    # 「A or A」重复（open_mode_clean 把 trial 路径归一后留下的）
    t = re.sub(r'`POST (\S+?)/api/call`\s+or\s+`POST \1/api/call`', r'`POST \1/api/call`', t)
    # 没有试查概念了，去掉这类并列尾巴
    t = re.sub(r'\s*or (?:no-auth|zero-login) trial', '', t)
    t = re.sub(r'\s*or (?:no-auth|zero-login) `?POST [^`\s]+/api/call`?', '', t)
    # 整段 MCP transport / mcpServers 配置直接删掉
    t = re.sub(r'\n\*\*MCP transport:\*\*.*?(?=\n\*\*|\n## |\Z)', '\n', t, flags=re.S)
    t = re.sub(r'^.*mcpServers.*$', '', t, flags=re.M)
    t = re.sub(r'\n{3,}', '\n\n', t)
    return t


def zh_override(rel):
    """自研中文提示词覆盖层。

    上游仓库（/tmp/stringers_repo/skills/stringers/）的 SKILL.md 与 references 全是英文，
    而我们对外只发中文版。直接把产物改成中文会在下次重建时被 copytree 覆盖回去，
    所以中文内容单独放在 data/skill_zh/<rel>，构建时若存在就整份替换上游原文。

    覆盖文件仍然是「源」而不是「产物」：照样过一遍 brand_replace / mcp_free /
    truthify / open_mode_clean，这样域名、仓库、真实口径变了中文版会跟着变。
    """
    p = os.path.join(ROOT, 'data', 'skill_zh', rel)
    if not os.path.isfile(p):
        return None
    with open(p, encoding='utf-8') as f:
        return f.read()


def build(src):
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)

    src_skill = os.path.join(src, 'skills', 'stringers')
    dst_skill = os.path.join(OUT, 'skills', NAME)
    os.makedirs(dst_skill)

    # --- SKILL.md
    zh_skill = zh_override(os.path.join(NAME, 'SKILL.md'))
    if zh_skill is not None:
        # 中文覆盖层已按无鉴权 / 中文站点写好，跳过下面那批只对英文原文生效的改写
        skill = brand_replace(zh_skill)
    else:
        with open(os.path.join(src_skill, 'SKILL.md'), encoding='utf-8') as f:
            skill = f.read()
        skill = brand_replace(skill)
        # 上游 SKILL.md 的工具数是旧值（24 / 18），按自建后端实际数量改写
        skill = re.sub(r'plus \d+ live DB tools', 'plus %d live DB tools' % len(TRIAL_OPEN), skill)
        skill = re.sub(r'unlocks all \d+ tools', 'unlocks all %d tools' % TOOL_TOTAL, skill)
        if AUTH == 'open':
            # 无鉴权模式：去掉「领 Key / 试查额度 / 别把 Key 贴进对话」这类指引
            skill = re.sub(r'\n- \*\*API Key setup on trial wall.*?(?=\n- \*\*|\n## |\Z)',
                           '\n- **All %d tools are open — no API key, no login, no quota, no setup.** '
                           'Run `%s tools` to list every tool with its JSON schema, then '
                           '`%s call <tool> \'<json args>\'` (or `POST %s/api/call` with '
                           '`{"tool":"...","args":{...}}`; `GET %s/api/tools` returns the tool list).'
                           % (TOOL_TOTAL, TOOL, TOOL, API_ORIGIN, API_ORIGIN),
                           skill, flags=re.S)
            # 路由表里「Works zero-login: …」的说法在无鉴权下是废话，去掉前缀
            skill = skill.replace('Works zero-login and offline:', 'Works offline:')
            skill = re.sub(r'Works zero-login:', 'Data:', skill)
            skill = re.sub(r'Works immediately via zero-login live trial \([^)]*\); '
                           r'free `[^`]+` \(`[^`]+` → `POST /mcp/call` Bearer\) '
                           r'unlocks all \d+ tools and high daily quota\.',
                           'All %d tools open — run `%s tools` / `%s call <tool> \'<json>\'` '
                           '(or `POST /api/call`), no auth.' % (TOOL_TOTAL, TOOL, TOOL), skill)
            skill = skill.replace('All eight tracks support zero-login use.',
                                  'All eight tracks work with no login.')
    # frontmatter name/description 里的品牌已替换；补上版本与主页
    skill = truthify(skill)   # 宣称数字改数据库实际口径
    skill = mcp_free(skill)   # 纯 Skill + CLI：清掉上游残留的 MCP 端点 / 话术
    skill = skill.rstrip('\n') + '\n'   # 段落替换可能吃掉结尾换行，补回来
    skill = re.sub(r'^version:.*$', 'version: 1.0.0', skill, flags=re.M)
    skill = re.sub(r'^homepage:.*$', 'homepage: %s' % ORIGIN, skill, flags=re.M)
    with open(os.path.join(dst_skill, 'SKILL.md'), 'w', encoding='utf-8') as f:
        f.write(skill)

    # --- references：品牌化 + 注入自建接口说明
    ref_src = os.path.join(src_skill, 'references')
    ref_dst = os.path.join(dst_skill, 'references')
    shutil.copytree(ref_src, ref_dst)
    # 中文覆盖层里可能有上游没有的文件（不会），也可能有上游有但我们删掉的（英文专有页）。
    # 先按上游目录遍历处理，再把覆盖层整个盖上去。
    for fn in sorted(os.listdir(ref_dst)):
        p = os.path.join(ref_dst, fn)
        with open(p, encoding='utf-8') as f:
            t = f.read()
        # 顺序要紧：mcp_free 会把 /mcp/trial/call 改写成 /api/call，而
        # brand_replace 的 API 分域规则只认 stringers.io/api/。先跑
        # brand_replace 的话，域名已经变成站点域名，API 规则就再也命中不了，
        # 产物里会留下指向静态站的 /api/* 死链。所以先 mcp_free 再换品牌。
        t = mcp_free(t)
        t = brand_replace(t)
        if fn == 'market.md':
            # 替换接口章节与工具表
            t = re.sub(r'## How to query.*?(?=\n## )', api_block() + '\n', t, flags=re.S)
            t = re.sub(r'## Tool list.*?(?=\n## )', tool_list_block() + '\n\n', t, flags=re.S)
        t = truthify(t)   # 宣称数字改数据库实际口径
        if AUTH == 'open':
            t = open_mode_clean(t)
        if not t.endswith('\n'):
            t += '\n'
        with open(p, 'w', encoding='utf-8') as f:
            f.write(t)

    # 中文覆盖层：同名整份替换，仍过一遍品牌 / 口径 / 无鉴权清洗，
    # 这样域名、仓库、库内数字变了中文版会跟着变，不会漂成两份事实。
    zh_ref = os.path.join(ROOT, 'data', 'skill_zh', NAME, 'references')
    if os.path.isdir(zh_ref):
        for fn in sorted(os.listdir(zh_ref)):
            if not fn.endswith('.md'):
                continue
            with open(os.path.join(zh_ref, fn), encoding='utf-8') as f:
                t = f.read()
            t = mcp_free(brand_replace(t))
            t = truthify(t)
            if AUTH == 'open':
                t = open_mode_clean(t)
            if not t.endswith('\n'):
                t += '\n'
            with open(os.path.join(ref_dst, fn), 'w', encoding='utf-8') as f:
                f.write(t)

    # --- scripts：内容过品牌替换，文件名里的品牌串换成 slug
    sc_src = os.path.join(src_skill, 'scripts')
    if os.path.isdir(sc_src):
        sc_dst = os.path.join(dst_skill, 'scripts')
        os.makedirs(sc_dst)
        for fn in sorted(os.listdir(sc_src)):
            src_p = os.path.join(sc_src, fn)
            if os.path.isdir(src_p):
                continue
            new_fn = brand_replace(fn)
            dst_p = os.path.join(sc_dst, new_fn)
            try:
                with open(src_p, encoding='utf-8') as f:
                    content = brand_replace(f.read())
            except UnicodeDecodeError:
                shutil.copy2(src_p, dst_p)
                continue
            with open(dst_p, 'w', encoding='utf-8') as f:
                f.write(content)
            st = os.stat(dst_p)
            os.chmod(dst_p, st.st_mode | 0o111)  # 保持可执行

    # --- 不再产出 .mcp.json / server.json：纯 Skill + CLI 形态，项目信息放 GitHub

    # --- .claude-plugin
    plug = os.path.join(OUT, '.claude-plugin')
    os.makedirs(plug)
    with open(os.path.join(plug, 'plugin.json'), 'w', encoding='utf-8') as f:
        json.dump({
            'name': NAME,
            'displayName': BRAND['name'],
            'version': '1.0.0',
            'description': '%s：%s' % (BRAND['name'], real_tagline(BRAND['tagline'])),
            'author': {'name': BRAND['name']},
            'homepage': ORIGIN,
            'repository': 'https://github.com/%s' % REPO,
            'license': 'MIT',
            'keywords': ['indie', 'mobile-ui', 'ios-design', 'design-md', 'paywall',
                         'onboarding', 'promo-videos', 'ad-creatives', 'aso',
                         'app-store', 'market-intelligence', 'cli'],
            # 纯 Skill + CLI：没有任何 MCP server，也不向用户索要 token
            'userConfig': {} if AUTH == 'open' else {
                '%s_key' % NAME: {
                    'type': 'string',
                    'title': '%s API Key' % BRAND['name'],
                    'description': '在 %s/start.html 领取的 API Key（%s 开头）。'
                                   % (ORIGIN, INSTALL['key_prefix']),
                    'sensitive': True,
                    'required': True,
                }
            },
        }, f, ensure_ascii=False, indent=2)
    with open(os.path.join(plug, 'marketplace.json'), 'w', encoding='utf-8') as f:
        json.dump({
            'name': NAME,
            'owner': {'name': BRAND['name']},
            'plugins': [{'name': NAME, 'source': './', 'description': real_tagline(BRAND['tagline'])}],
        }, f, ensure_ascii=False, indent=2)

    # --- README：从 GitHub 装 Skill + 用 CLI 调工具，不提 MCP
    cli_path = 'cli/%s.py' % TOOL
    if AUTH == 'open':
        usage = f"""## 装好之后

不需要任何配置：不用登录、不用 API Key、不用改客户端配置。
全部 {TOOL_TOTAL} 个工具无鉴权开放、不限次数。

AI 有两种调法，二选一：

**1. 用 CLI（推荐）** —— 仓库里自带一个零依赖的 Python 3 CLI：

```bash
git clone https://github.com/{REPO}
python3 {REPO.split('/')[-1]}/{cli_path} tools                       # 看有哪些工具 + JSON schema
python3 {REPO.split('/')[-1]}/{cli_path} call list_waves '{{}}'       # 调一个工具
```

**2. 直接打 REST 接口** —— 同一个后端，body 是 `{{"tool":"...","args":{{...}}}}`，响应是纯文本：

```bash
curl -sX POST {API_ORIGIN}/api/call \\\n  -H 'Content-Type: application/json' \\\n  -d '{{"tool":"list_waves","args":{{}}}}'

curl -s {API_ORIGIN}/api/tools      # 机器可读的工具清单
```
"""
    else:
        usage = f"""## 免登录即用

装好后不用任何配置即可使用 8 条工具线（UI 风格、动效、付费墙、广告、ASO、过审预检…），
外加每天 {TRIAL_DAILY} 次 App 库试查。

调工具用 CLI（`python3 {cli_path} tools` / `python3 {cli_path} call <tool> '<json>'`）
或直接 `POST {API_ORIGIN}/api/call`（body `{{"tool":"...","args":{{...}}}}`）。

## 解锁全量数据

在 {ORIGIN}/start.html#key 登录领取免费 `{KEY_ENV}`，再点一次「发给 AI 一键配好」，
或手动保存：

```bash
mkdir -p {os.path.dirname(KEY_FILE)} && chmod 700 {os.path.dirname(KEY_FILE)}
printf '%s\n' 'wt_你的key' > {KEY_FILE} && chmod 600 {KEY_FILE}
```
"""
    with open(os.path.join(OUT, 'README.md'), 'w', encoding='utf-8') as f:
        f.write(f"""# {BRAND['name']}（{BRAND['name_zh']}）

{real_tagline(BRAND['tagline'])}

纯 **Skill + CLI** 形态：项目信息全部在这个 GitHub 仓库里，装 Skill、调工具都不需要任何额外配置。

## 从 GitHub 安装 Skill

```bash
{INSTALL['install_cmd']}
```

或把下面这句直接发给你的 AI（Claude Code / Cursor / Codex / Trae / Windsurf / Cline）：

```
{prompt_free()}
```

{usage}
## 目录

```
skills/{NAME}/
  SKILL.md              入口：意图路由 + 8 条工具线
  references/           各工具线的详细提示词
  scripts/              过审预检扫描器等脚本
.claude-plugin/         Claude Code 插件清单（纯 Skill，不含任何 server 配置）
```

## 许可

MIT。原始 Skill 结构来自开源项目，版权归各自作者。
""")

    # --- 把 scripts/ 回填进中文覆盖层，让两份 SKILL.md 目录等价
    # `npx skills add` 会全仓扫 SKILL.md 挑一份装。实测它选中的是
    # data/skill_zh/pickstack（lock 文件里 skillPath 就是它），而这份原本只有
    # md、没有 scripts —— 装完 preflight.md 说的「随包附带的扫描器」就不存在，
    # agent 按文档找 scripts/pickstack-preflight 会直接失败。
    # 覆盖层是手工维护的，不能靠 build 时单向往里拷（会把上游原文带进去）；
    # 这里反向把已过品牌替换的产物同步过去，两份保持一致。
    zh_skill = os.path.join(ROOT, 'data', 'skill_zh', NAME)
    zh_sc = os.path.join(zh_skill, 'scripts')
    out_sc = os.path.join(OUT, 'skills', NAME, 'scripts')
    if os.path.isdir(out_sc) and os.path.isdir(zh_skill):
        if os.path.isdir(zh_sc):
            shutil.rmtree(zh_sc)
        shutil.copytree(out_sc, zh_sc)
        for fn in os.listdir(zh_sc):
            p = os.path.join(zh_sc, fn)
            if os.path.isfile(p):
                os.chmod(p, os.stat(p).st_mode | 0o111)

    n = sum(len(fs) for _, _, fs in os.walk(OUT))
    print('Skill 包已生成 → %s（%d 个文件）' % (OUT, n))
    return OUT


def prompt_free():
    return '请帮我运行 %s 安装 %s，装好后告诉我现在能帮我做哪些事。' % (INSTALL['install_cmd'], BRAND['name'])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', default='/tmp/stringers_repo')
    args = ap.parse_args()
    if not os.path.isdir(args.src):
        raise SystemExit('找不到源仓库：%s（先 git clone https://github.com/komako-workshop/stringers）' % args.src)
    build(args.src)


if __name__ == '__main__':
    main()
