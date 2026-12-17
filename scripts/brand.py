#!/usr/bin/env python3
"""品牌层：全站唯一的品牌替换规则来源。

config/brand.json 决定「品牌长什么样」；本模块决定「怎么把原站文案换成新品牌」。
站点构建（build_site.py）、Skill 构建（build_skill.py）、服务端（server/app.py）
都从这里取规则，保证改一处、全站一致。

设计要点：
  * 替换按「长串优先」排序，避免 'stringers' 抢先替换掉 'komako-workshop/stringers'。
  * 同时覆盖大小写、驼峰、路径、环境变量、域名、社交账号等所有出现形态。
  * 数字口径（App 数 / 评论数 / 报告数）也走配置，换品牌时可顺手改。
"""
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load():
    with open(os.path.join(ROOT, 'config', 'brand.json'), encoding='utf-8') as f:
        return json.load(f)


B = load()
BRAND = B['brand']
SITE = B['site']
INSTALL = B['install']
STATS = B['stats']
SCALE = B['data_scale']

NAME = BRAND['name']
SLUG = BRAND.get('slug') or re.sub(r'[^a-z0-9]+', '-', NAME.lower()).strip('-')
# 命令行工具名（stringer-preflight）。默认取 slug 去掉尾 s；但英文单复数不规则
# （Lens → Len 显然不对），所以建议在 brand.json 里用 install.tool_name 显式指定。
TOOL = INSTALL.get('tool_name') or (SLUG[:-1] if SLUG.endswith('s') and len(SLUG) > 3 else SLUG)
ORIGIN = SITE['origin'].rstrip('/')
DOMAIN = SITE['domain']
# API 服务地址：空 = 与静态站同域。分域部署（Cloudflare 上就是）时填
# Worker 的 origin，否则页面里所有 /api/* 链接都会指向静态站并 404。
API_ORIGIN = ((B.get('api') or {}).get('origin') or ORIGIN).rstrip('/')
KEY_ENV = INSTALL['key_env']
KEY_FILE = INSTALL['key_file']
KEY_DIR = os.path.dirname(KEY_FILE)
REPO = INSTALL['skill_repo']
REPO_OWNER = REPO.split('/')[0]
# 安装命令：默认由仓库地址推导，改仓库即自动跟着变
INSTALL['install_cmd'] = INSTALL.get('install_cmd') or 'npx skills add %s' % REPO

# 原站品牌标识（用于残留校验）
LEGACY_TOKENS = [
    'komako-workshop', 'stringers.io', 'stringershq', 'stringers_cn',
    'STRINGERS_API_KEY', 'STRINGER_KEY', 'StringersApp',
    'Stringers', 'Stringer', 'stringers', 'stringer', '什么值得做',
]


def _rules():
    """返回按「原串长度降序」排好的替换对。"""
    rules = [
        # --- 仓库 / 包名 / 路径（最长最先）
        ('github.com/komako-workshop/stringers', 'github.com/' + REPO),
        # 历史上源文件里写死过虚拟仓库 pickstack/pickstack（账号下并不存在）。
        # 留这条兜底：任何残留都会被改成 config 里的真实仓库。
        ('github.com/pickstack/pickstack', 'github.com/' + REPO),
        ('pickstack/pickstack', REPO),
        # 历史上源文件里写死过虚拟仓库 pickstack/pickstack（账号下并不存在）。
        # 留这条兜底：任何残留都会被改成 config 里的真实仓库。
        ('github.com/pickstack/pickstack', 'github.com/' + REPO),
        ('pickstack/pickstack', REPO),
        ('komako-workshop/stringers', REPO),
        ('io.github.komako-workshop/stringers', 'io.github.%s/%s' % (REPO_OWNER, SLUG)),
        ('~/.config/stringers/key', KEY_FILE),
        ('~/.config/stringer/key', KEY_FILE),
        ('~/.config/stringers', KEY_DIR),
        ('~/.config/stringer', KEY_DIR),
        ('/logos/brand.svg', BRAND['logo']),
        # --- 环境变量
        ('STRINGERS_API_KEY', KEY_ENV),
        ('STRINGER_KEY', KEY_ENV),
        # 兜底：其它 STRINGER* 变量（如 STRINGER_PREFLIGHT_OK）跟着工具名走
        ('STRINGERS_', SLUG.upper() + '_'),
        ('STRINGER_', TOOL.upper() + '_'),
        # --- 域名
        ('https://stringers.io/en/start.html', ORIGIN + '/start.html'),
        # 站点只发中文版，没有 /en/* 英文版页面。上游的 /en/ 链接必须在这里一并拍平，
        # 否则数据行 / md 正文里的 /en/xxx 会变成静态站上 404 的死链（实测 11 个 404 里
        # 有 5 个是 /en/*）。必须排在下面通用的 'https://stringers.io' 之前（长串优先）。
        ('https://stringers.io/en/', ORIGIN + '/'),
        ('http://stringers.io/en/', ORIGIN + '/'),
        # API 分域部署时，/api/* 要指向 API 服务而不是静态站。必须排在
        # 下面通用的 'https://stringers.io' 之前（长串优先），否则会被它
        # 先吃掉，agent 拿到一个静态站上 404 的地址。
        ('https://stringers.io/api/', API_ORIGIN + '/api/'),
        ('http://stringers.io/api/', API_ORIGIN + '/api/'),
        ('https://stringers.io', ORIGIN),
        ('http://stringers.io', ORIGIN),
        ('stringers.io', DOMAIN),
        # --- 社交账号
        ('stringershq', BRAND['twitter_en'].lstrip('@')),
        ('stringers_cn', BRAND['twitter'].lstrip('@')),
        # --- 品牌名（大小写 / 驼峰 / 中文）
        # 工具名先换（stringer-preflight），再换复数品牌名，避免 'stringers' 先命中。
        ('StringersApp', NAME + 'App'),
        ('stringer-preflight', TOOL + '-preflight'),
        ('stringers-preflight', SLUG + '-preflight'),
        ('stringers-aso', SLUG + '-aso'),
        ('Stringers', NAME),
        ('Stringer', NAME),
        ('stringers', SLUG),
        ('stringer', TOOL),
        ('什么值得做', BRAND['name_zh']),
        # --- 数据口径
        ('52.5 万', STATS['apps']),
        ('52 万', STATS['apps']),
        ('1,241 万', STATS['reviews']),
        ('12.41M', '%.2fM' % (SCALE['reviews'] / 1e6)),
        ('520k', '%dk' % (SCALE['apps'] // 1000)),
        ('520K', '%dK' % (SCALE['apps'] // 1000)),
        ('5,200+', STATS['reports']),
    ]
    # 长串优先，避免子串抢先替换
    rules.sort(key=lambda kv: -len(kv[0]))
    return rules


RULES = _rules()

# 单趟替换：把所有原串拼成一条 alternation（长串优先），一次 re.sub 扫完。
# 不能逐条串行 replace —— 否则 'stringers' 替换完后再被 'stringer' 规则二次命中，
# 会产生 'Stringerss' 这类叠字。
_RULE_MAP = {}
for _a, _b in RULES:
    _RULE_MAP.setdefault(_a, _b)
_PATTERN = re.compile('|'.join(re.escape(a) for a, _ in RULES))

# --- 两层规则 ----------------------------------------------------------------
# 站点自有标识（域名 / 环境变量）出现在任何位置都该换，包括数据行里的内链 ——
# 否则换域名后链接全断。
# 品牌名、slug 与仓库名则可能撞上库里收录的第三方条目（例：GitHub 榜第 291 名就是
# 「komako-workshop/stringers」这个真实的 1,017 star 项目，详情页文件名也叫
# gh_komako-workshop__stringers.md），数据行里这类位置必须原样保留。
ROW_RULES = [kv for kv in RULES if kv[0] in (
    'https://stringers.io/en/start.html', 'https://stringers.io',
    'http://stringers.io', 'stringers.io',
)]
_ROW_MAP = {}
for _a, _b in ROW_RULES:
    _ROW_MAP.setdefault(_a, _b)
_ROW_PATTERN = re.compile('|'.join(re.escape(a) for a, _ in ROW_RULES))

DATA_KEEP = B.get('data_keep', [])

# 榜单数据行：「291. **B** [条目名](链接)」+ 后续缩进续行。
_DATA_ROW = re.compile(r'^\s*\d+\.\s')
_SENTINEL = '\x00ROW%d\x00'


def _split_data_rows(text):
    """把 Markdown 榜单的数据行整行摘成哨兵。返回 (带哨兵的文本, 还原函数或 None)。

    注意：Skill references 里的「1. 」「2. 」是文档编号而非数据行，
    所以调用方要显式传 protect_rows=True 才启用（仅用于 Markdown 内容页）。
    """
    lines = text.split('\n')
    kept = []
    out = []
    in_row = False
    for ln in lines:
        if _DATA_ROW.match(ln):
            in_row = True
        elif in_row and not (ln.startswith(' ') or ln.startswith('\t') or not ln.strip()):
            in_row = False
        if in_row:
            idx = len(kept)
            kept.append(ln)
            out.append(_SENTINEL % idx)
        else:
            out.append(ln)
    if not kept:
        return text, None

    def restore(s):
        # 还原时只换域名：条目名、详情页文件名里的品牌串属于被收录的第三方对象
        for i, ln in enumerate(kept):
            s = s.replace(_SENTINEL % i,
                          _ROW_PATTERN.sub(lambda m: _ROW_MAP[m.group(0)], ln))
        return s
    return '\n'.join(out), restore


def apply(text, protect_rows=False):
    """把原站文案里的品牌标识全部换成当前品牌（单趟，长串优先）。

    protect_rows=True 时（仅 Markdown 内容页）保护榜单数据行：
      * 条目名与详情页文件名里的品牌串原样保留（那是库里收录的第三方对象）
      * 同行内链的域名照常替换（否则换域名后链接全断）
    另可通过 config/brand.json 的 data_keep 追加任意需要原样保留的串。
    """
    restore_rows = None
    if protect_rows and B.get('protect_data_rows', True):
        text, restore_rows = _split_data_rows(text)

    kept = []
    for i, tok in enumerate(DATA_KEEP):
        if tok in text:
            text = text.replace(tok, _SENTINEL % (10000 + i))
            kept.append((i, tok))

    out = _PATTERN.sub(lambda m: _RULE_MAP[m.group(0)], text)

    for i, tok in kept:
        out = out.replace(_SENTINEL % (10000 + i), tok)
    if restore_rows:
        out = restore_rows(out)
    return out


def residual(text, ignore=(), md=False):
    """返回文本里残留的原站品牌标识（用于发布前校验），[(标识, 次数)]。

    md=True 时按 Markdown 榜单语义逐行判定：数据行里的品牌名 / slug / 仓库
    属被收录的第三方条目（合理保留），只校验域名与环境变量这类站点自有标识。
    """
    hits = {}
    if not md:
        for tok in LEGACY_TOKENS:
            if tok in ignore:
                continue
            n = text.count(tok)
            if n:
                hits[tok] = n
        return list(hits.items())

    site_tokens = ['stringers.io', 'STRINGERS_API_KEY', 'STRINGER_KEY']
    in_row = False
    for ln in text.split('\n'):
        if _DATA_ROW.match(ln):
            in_row = True
        elif in_row and not (ln.startswith(' ') or ln.startswith('\t') or not ln.strip()):
            in_row = False
        toks = site_tokens if in_row else LEGACY_TOKENS
        for tok in toks:
            if tok in ignore:
                continue
            n = ln.count(tok)
            if n:
                hits[tok] = hits.get(tok, 0) + n
    return list(hits.items())


if __name__ == '__main__':
    print('品牌：%s（%s）' % (NAME, BRAND['name_zh']))
    print('slug：%s   域名：%s   仓库：%s' % (SLUG, DOMAIN, REPO))
    print('Key：%s / %s' % (KEY_ENV, KEY_FILE))
    print('替换规则 %d 条' % len(RULES))
