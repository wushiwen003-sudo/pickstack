#!/usr/bin/env python3
"""工具层：40 个工具，纯函数实现（REST API / CLI / Skill 共用）。

open 模式下全部开放；key / phone 模式下 KEY_ONLY 里的工具需要 Key。
每个工具返回一段给 AI 读的纯文本（Markdown），与原站一致：
工具返回的是「可以直接喂给模型的结构化事实」，不是 JSON。

数据来源：
  data  (DataLayer)   App 库：apps / categories / stores / presets / docs
  libs  (LibsLayer)   垂类库：styles / motions / flows / ads / aso / brands / skills / waves
                      自采库：github_repos / appstore_apps / appstore_charts /
                              play_apps / play_charts / meta_ads（scripts/imp_self.py 导入）
                      榜单库：ext_products / web_products / hot_products / directions
                              （scripts/imp_md.py 从榜单 md 解析）
"""
import json
import re

from formatters import (fmt_app, fmt_app_line, fmt_money, fmt_num, fmt_pct)

# ------------------------------------------------------------------ 工具定义

TOOLS = [
    {'name': 'list_waves', 'description': '赛道列表：一件具体的事，先有一家做出量、别人再跟进。按「近 3 个月新进且赚到钱的家数」排。',
     'inputSchema': {'type': 'object', 'properties': {'q': {'type': 'string'}, 'limit': {'type': 'integer'}, 'offset': {'type': 'integer'}}}},
    {'name': 'get_wave', 'description': '一条赛道的完整档案：谁领头、后进者谁赚到钱了、现在还能不能跟。',
     'inputSchema': {'type': 'object', 'properties': {'key': {'type': 'string'}}, 'required': ['key']}},
    {'name': 'list_early_apps', 'description': '早鸟新苗子：已开始赚钱、全库还没见到同款的新产品。',
     'inputSchema': {'type': 'object', 'properties': {'q': {'type': 'string'}, 'limit': {'type': 'integer'}, 'offset': {'type': 'integer'}}}},
    {'name': 'search_apps', 'description': '在 App 库里按意思或名字找 App，按相关度排。',
     'inputSchema': {'type': 'object', 'properties': {'query': {'type': 'string'}, 'rev_min': {'type': 'integer'}, 'age_max_days': {'type': 'integer'}, 'store': {'type': 'string'}, 'limit': {'type': 'integer'}}, 'required': ['query']}},
    {'name': 'list_apps', 'description': '按条件筛一批 App（品类、收入区间、上架天数、是否在投广告）。',
     'inputSchema': {'type': 'object', 'properties': {'category': {'type': 'string'}, 'store': {'type': 'string'}, 'rev_min': {'type': 'integer'}, 'age_max_days': {'type': 'integer'}, 'ads': {'type': 'string'}, 'sort': {'type': 'string'}, 'limit': {'type': 'integer'}, 'offset': {'type': 'integer'}}}},
    {'name': 'get_app', 'description': '一个 App 的全景档案：收入区间、评分、赛道、同开发者其他 App、竞品。',
     'inputSchema': {'type': 'object', 'properties': {'key': {'type': 'string'}}, 'required': ['key']}},
    {'name': 'feed', 'description': '市场动态：数据上突然涨起来的小产品，逐条查过为什么涨。',
     'inputSchema': {'type': 'object', 'properties': {'q': {'type': 'string'}, 'limit': {'type': 'integer'}}}},
    {'name': 'plays', 'description': '打法：从市场动态的调查里归纳的、能照着做的做法。不传参数列全部；传 q 全文搜；传 slug（如 p08）看单篇完整打法（步骤 + 验证案例 + 局限）。',
     'inputSchema': {'type': 'object', 'properties': {'q': {'type': 'string'}, 'slug': {'type': 'string'}}}},
    {'name': 'search_flows', 'description': '引导与付费墙实采库：166 款高收入 App 的真机录制流程拆解。可按付费墙特征筛（free_trial / exit_offer / multi_plan / discount / trial_timeline / early_rating / perm / zero_ads）。',
     'inputSchema': {'type': 'object', 'properties': {'q': {'type': 'string'}, 'category': {'type': 'string'}, 'flag': {'type': 'string'}, 'sort': {'type': 'string', 'enum': ['rev', 'screens', 'newest', 'backlash']}, 'limit': {'type': 'integer'}, 'offset': {'type': 'integer'}}}},
    {'name': 'get_flow', 'description': '一款 App 的引导与付费墙逐屏拆解：每屏的阶段、标题、按钮、定价、差评反噬原话。',
     'inputSchema': {'type': 'object', 'properties': {'slug': {'type': 'string'}}, 'required': ['slug']}},
    {'name': 'flow_stats', 'description': '引导与付费墙大盘：各阶段屏幕数分布、付费墙特征覆盖率、真实定价样本。做付费墙前先看这个。',
     'inputSchema': {'type': 'object', 'properties': {}}},
    {'name': 'search_styles', 'description': 'UI 风格库：301 套移动端设计规范（DESIGN.md），含配色 Token 与排版。',
     'inputSchema': {'type': 'object', 'properties': {'q': {'type': 'string'}, 'limit': {'type': 'integer'}, 'offset': {'type': 'integer'}}}},
    {'name': 'get_style', 'description': '一套 UI 风格的完整 DESIGN.md：配色 Token、排版、圆角、组件写法，可直接喂给 AI 照着做。',
     'inputSchema': {'type': 'object', 'properties': {'slug': {'type': 'string'}}, 'required': ['slug']}},
    {'name': 'search_motions', 'description': '动效库：100 个 60fps 移动端动效，含 SwiftUI 与 Expo 源码。',
     'inputSchema': {'type': 'object', 'properties': {'q': {'type': 'string'}, 'category': {'type': 'string'}, 'limit': {'type': 'integer'}, 'offset': {'type': 'integer'}}}},
    {'name': 'get_motion', 'description': '一条动效的完整源码（SwiftUI / Expo），可直接落进项目。',
     'inputSchema': {'type': 'object', 'properties': {'slug': {'type': 'string'}, 'stack': {'type': 'string', 'enum': ['swiftui', 'expo', 'both']}}, 'required': ['slug']}},
    {'name': 'search_ad_plays', 'description': '视频推广库：814 条常青视频广告，归为 26 种创意打法。可按打法 / 品类 / 连投天数筛。',
     'inputSchema': {'type': 'object', 'properties': {'q': {'type': 'string'}, 'category': {'type': 'string'}, 'play': {'type': 'string'}, 'days_min': {'type': 'integer'}, 'sort': {'type': 'string', 'enum': ['days', 'rev', 'dur']}, 'limit': {'type': 'integer'}, 'offset': {'type': 'integer'}}}},
    {'name': 'get_ad_teardown', 'description': '一条广告的逐帧拆解，或一种创意打法的完整说明（底层心理 / 执行要领 / 避坑红线 / 样本广告）。',
     'inputSchema': {'type': 'object', 'properties': {'ad_id': {'type': 'string'}, 'play_id': {'type': 'string'}}}},
    {'name': 'ad_anti_patterns', 'description': '广告反面清单：照抄必翻车的做法与原因。投放前先看。',
     'inputSchema': {'type': 'object', 'properties': {}}},
    {'name': 'search_aso_patterns', 'description': '商店页与 ASO 库：1000 款赚钱 iOS App 的商店页，归为 22 种打法。可按打法 / 品类 / 色调筛。',
     'inputSchema': {'type': 'object', 'properties': {'q': {'type': 'string'}, 'category': {'type': 'string'}, 'pattern': {'type': 'string'}, 'tone': {'type': 'string'}, 'sort': {'type': 'string', 'enum': ['rev', 'rating', 'ratings', 'newest']}, 'limit': {'type': 'integer'}, 'offset': {'type': 'integer'}}}},
    {'name': 'get_aso_teardown', 'description': '一个 App 的商店页拆解（标题 / 副标题 / 截图），或一种 ASO 打法的完整说明与样本。',
     'inputSchema': {'type': 'object', 'properties': {'app_id': {'type': 'string'}, 'pattern_id': {'type': 'string'}}}},
    {'name': 'search_preflight', 'description': 'App Store 提审预检：26 条审核红线，按严重度排。',
     'inputSchema': {'type': 'object', 'properties': {'q': {'type': 'string'}}}},
    {'name': 'search_brands', 'description': '品牌设计库：300 家知名品牌的 DESIGN.md（设计语言 / 角色色板 / 设计法则）。',
     'inputSchema': {'type': 'object', 'properties': {'q': {'type': 'string'}, 'category': {'type': 'string'}, 'mode': {'type': 'string', 'enum': ['light', 'dark']}, 'limit': {'type': 'integer'}, 'offset': {'type': 'integer'}}}},
    {'name': 'get_brand', 'description': '一家品牌的完整 DESIGN.md，可直接喂给 AI 照着做。',
     'inputSchema': {'type': 'object', 'properties': {'slug': {'type': 'string'}}, 'required': ['slug']}},
    {'name': 'search_design_skills', 'description': '设计 Skill 库：743 个开源设计 Skill 的实测记录，按需求挑一个装。',
     'inputSchema': {'type': 'object', 'properties': {'q': {'type': 'string'}, 'category': {'type': 'string'}, 'limit': {'type': 'integer'}, 'offset': {'type': 'integer'}}}},
    {'name': 'ask_anything', 'description': '实证研究员笔记本库（list / grep / read）+ 跨垂类库检索。'
     '笔记是跨源核对的实证结论（付费墙 / 引导 / 定价 / ASO / 广告 / UI / 动效 / 增长 / 提审），每篇都带可复查的 SQL 出处。'
     'action=list 列出全部笔记（可带 domain 过滤），action=read 按 id 读全文，'
     'action=grep 按词或正则搜（scope=notebooks 只搜笔记 / libs 只搜垂类库 / all 都搜，默认 all）。',
     'inputSchema': {'type': 'object', 'properties': {
         'action': {'type': 'string', 'enum': ['list', 'grep', 'read'],
                    'description': 'list 列出笔记 / grep 检索 / read 读全文；不传时按参数自动判断'},
         'id': {'type': 'string', 'description': 'read 用：笔记 id（如 paywall/trial-length-dist）'},
         'domain': {'type': 'string', 'enum': ['paywall', 'onboarding', 'pricing', 'aso', 'ads', 'ui', 'motion', 'growth', 'preflight'],
                    'description': 'list 用：只列某个领域的笔记'},
         'pattern': {'type': 'string', 'description': 'grep 用：关键词或正则'},
         'scope': {'type': 'string', 'enum': ['notebooks', 'libs', 'all'],
                   'description': 'grep 用：notebooks 笔记库 / libs 垂类库 / all 两者（默认）'},
         'limit': {'type': 'integer'}}}},
    {'name': 'check_aso_keywords', 'description': '查一批关键词的竞争情况与占位 App。',
     'inputSchema': {'type': 'object', 'properties': {'terms': {'type': 'array', 'items': {'type': 'string'}}}, 'required': ['terms']}},
    {'name': 'libs_overview', 'description': '各库规模总览：每个库有多少条数据、快照日期。',
     'inputSchema': {'type': 'object', 'properties': {}}},
    {'name': 'search_github', 'description': '开源项目库（自采）：GitHub 上在涨的仓库，按 star / 语言 / 关键词 / 采集口径筛。star 是采集当时的快照值。',
     'inputSchema': {'type': 'object', 'properties': {'q': {'type': 'string', 'description': '关键词或正则，搜仓库名 / 描述 / topics'},
                                                   'language': {'type': 'string', 'description': '编程语言，如 Rust / Swift / Python'},
                                                   'query': {'type': 'string', 'description': '采集口径：new_trending_30d / new_hot_7d / topic_ai / topic_llm / topic_mobile / topic_ios / topic_android / topic_saas / topic_opensource / lang_swift / lang_kotlin / lang_python'},
                                                   'sort': {'type': 'string', 'enum': ['stars', 'newest', 'forks']},
                                                   'limit': {'type': 'integer'}, 'offset': {'type': 'integer'}}}},
    {'name': 'get_github_repo', 'description': '一个 GitHub 仓库的完整档案：star / fork / 语言 / topics / 许可 / 创建与最后推送时间 / 简介。',
     'inputSchema': {'type': 'object', 'properties': {'full_name': {'type': 'string', 'description': 'owner/repo，如 wrong-nebula/sculta'}}, 'required': ['full_name']}},
    {'name': 'search_store_charts', 'description': '应用商店榜单快照（自采）：App Store / Google Play 某天的榜单名次。可按 chart（top_free / top_paid / top_overall 等）、store、日期筛。',
     'inputSchema': {'type': 'object', 'properties': {'store': {'type': 'string', 'enum': ['ios', 'play'], 'description': 'ios = App Store，play = Google Play；不传两个都查'},
                                                   'chart': {'type': 'string', 'description': '如 top_free / top_paid / top_overall / games / education'},
                                                   'date': {'type': 'string', 'description': 'YYYY-MM-DD；不传取最新一天'},
                                                   'app_id': {'type': 'string', 'description': '查某个 App 在各榜单的名次'},
                                                   'limit': {'type': 'integer'}}}},
    {'name': 'search_meta_ads', 'description': 'Meta 广告资料库公开搜索结果（自采）：正在投的广告、投放天数、广告主、落地页。可按广告主 / 关键词 / 最短连投天数筛。注意口径：只收广告主主页与搜索词对得上的广告，蹭词竞品已在采集时剔除，所以条数远少于在 Meta 上直接搜。',
     'inputSchema': {'type': 'object', 'properties': {'q': {'type': 'string', 'description': '搜广告文案 / 广告主 / 落地页'},
                                                   'advertiser': {'type': 'string'},
                                                   'days_min': {'type': 'integer', 'description': '最短连投天数'},
                                                   'limit': {'type': 'integer'}}}},
    {'name': 'search_ext_products', 'description': 'Chrome 插件榜单：589 个在涨的插件，每条带原站的跟进评级（S 现在就动手 → E 别碰）、可见度（多少人知道）、打法标签、为什么涨、怎么跟。可按评级 / 标签 / 关键词 / 最低用户数筛。',
     'inputSchema': {'type': 'object', 'properties': {'q': {'type': 'string', 'description': '搜插件名 / 为什么涨 / 怎么跟（正则）'},
                                                   'grade': {'type': 'string', 'enum': ['S', 'A', 'B', 'C', 'D', 'E'], 'description': '跟进评级'},
                                                   'tag': {'type': 'string', 'description': '打法标签：分发打法 / 产品本身 / 时机或平台事件 / 靠资源 / 没跑出来'},
                                                   'users_min': {'type': 'integer', 'description': '最低用户数'},
                                                   'sort': {'type': 'string', 'enum': ['rank', 'users', 'rating'], 'description': '默认 rank（原站顺序）'},
                                                   'limit': {'type': 'integer'}, 'offset': {'type': 'integer'}}}},
    {'name': 'search_web_products', 'description': '在涨的网站榜单：162 个全球排名在爬升的网站，每条带跟进评级、可见度、域名、当前与 90 天前的 Tranco 全球排名、为什么涨、怎么跟。可按评级 / 标签 / 关键词筛。',
     'inputSchema': {'type': 'object', 'properties': {'q': {'type': 'string', 'description': '搜站名 / 域名 / 为什么涨 / 怎么跟（正则）'},
                                                   'grade': {'type': 'string', 'enum': ['S', 'A', 'B', 'C', 'D', 'E']},
                                                   'tag': {'type': 'string'},
                                                   'sort': {'type': 'string', 'enum': ['rank', 'rank_now', 'climb'], 'description': 'climb = 90 天内爬升幅度最大'},
                                                   'limit': {'type': 'integer'}, 'offset': {'type': 'integer'}}}},
    {'name': 'search_hot_products', 'description': '爆款单品榜：眼下数据正在爆、对小团队有机会的单个产品，每条带月收入与口径（实收 = 支付平台校验，估 = 第三方推算，两者不可混排）、为什么能赚。可按是否下过榜 / 口径 / 关键词筛。',
     'inputSchema': {'type': 'object', 'properties': {'q': {'type': 'string', 'description': '搜产品名 / 简介 / 原因（正则）'},
                                                   'rev_basis': {'type': 'string', 'enum': ['实收', '估'], 'description': '只事实收或只事估算'},
                                                   'include_off_chart': {'type': 'boolean', 'description': '是否包含「下过榜的」（已凉了的），默认不含'},
                                                   'limit': {'type': 'integer'}}}},
    {'name': 'search_directions', 'description': '全部方向榜：90 个「给谁做什么」的立项方向，按原站评级分段（S 正在爆发 → E 不太靠谱），每条带月收入或 GitHub star 数与口径。这批已停止更新，数字停在 2026-11-12。',
     'inputSchema': {'type': 'object', 'properties': {'q': {'type': 'string', 'description': '搜方向标题（正则）'},
                                                   'grade': {'type': 'string', 'enum': ['S', 'A', 'B', 'C', 'D', 'E']},
                                                   'rev_basis': {'type': 'string', 'enum': ['实收', '估', '粗估']},
                                                   'rev_min': {'type': 'integer', 'description': '最低月收入（美元）'},
                                                   'sort': {'type': 'string', 'enum': ['grade', 'rev'], 'description': '默认 grade（原站分段顺序）'},
                                                   'limit': {'type': 'integer'}, 'offset': {'type': 'integer'}}}},
    {'name': 'query_sql', 'description': '对全部库跑一条只读 SQL（需 Key）。表：apps / plays / styles / motions / flows / flow_screens / ads / ad_plays / aso_apps / brands / design_skills / waves / github_repos / appstore_apps / appstore_charts / play_apps / play_charts / meta_ads / ext_products / web_products / hot_products / directions。',
     'inputSchema': {'type': 'object', 'properties': {'sql': {'type': 'string'}}, 'required': ['sql']}},
    {'name': 'research_app', 'description': '对一个 App 发起深度调研：档案 + 竞品 + 引导拆解 + 商店页 + 广告打法，产出完整拆解（需 Key）。',
     'inputSchema': {'type': 'object', 'properties': {'key': {'type': 'string'}}, 'required': ['key']}},
    {'name': 'compare_apps', 'description': '2–5 个竞品并排对比：月收入、评分、上架天数、品类、付费墙定价（需 Key）。',
     'inputSchema': {'type': 'object', 'properties': {'keys': {'type': 'array', 'items': {'type': 'string'}}}, 'required': ['keys']}},
    {'name': 'get_reviews', 'description': '一个 App 的差评结构：总评论数、差评数、付费相关差评数、反噬比例与原话（需 Key）。',
     'inputSchema': {'type': 'object', 'properties': {'key': {'type': 'string'}}, 'required': ['key']}},
    {'name': 'publish_board', 'description': '把一批 App 发布成可分享的选品清单页（需 Key）。',
     'inputSchema': {'type': 'object', 'properties': {'title': {'type': 'string'}, 'keys': {'type': 'array', 'items': {'type': 'string'}}}, 'required': ['keys']}},
]

TOOL_NAMES = [t['name'] for t in TOOLS]

# 需要 Key 的工具（与 config/brand.json 的 key_only_tools 对应）
KEY_ONLY = {'query_sql', 'research_app', 'compare_apps', 'get_reviews', 'publish_board'}

# 工具描述里残留的鉴权标注。open 模式下 KEY_ONLY 不生效，这句会直接通过
# /api/tools 和 `cli tools` 喂给 AI，让它以为这几个工具要 Key 而不敢调。
# 这里按模式收口，而不是逐条手改 TOOLS —— 切回 key 模式时原文自动恢复。
_KEY_HINTS = ('（需 Key）', '(需 Key)', '（需 key）')


def public_tools(auth='open'):
    """按鉴权模式返回对外暴露的工具定义。

    open 模式去掉描述里的「（需 Key）」，其余原样返回（不改 schema、不改名字）。
    """
    if auth == 'open':
        out = []
        for t in TOOLS:
            desc = t.get('description', '')
            for h in _KEY_HINTS:
                desc = desc.replace(h, '')
            out.append(dict(t, description=desc))
        return out
    return list(TOOLS)


# ------------------------------------------------------------------ 分发

def call_tool(name, args, data, brand, libs=None):
    args = args or {}
    origin = brand['site']['origin']
    fn = _DISPATCH.get(name)
    if fn is None:
        return '未知工具：%s。可用工具：%s' % (name, '、'.join(TOOL_NAMES))
    try:
        return fn(args, data, brand, origin, libs)
    except Exception as e:  # noqa: BLE001
        return '调用失败：%s: %s' % (type(e).__name__, e)


def _no_libs(libs):
    return '垂类库未接入（数据库缺 styles / flows 等表）。先跑 python3 scripts/build_libs.py。'


def _page(res, offset, limit):
    return '第 %d–%d 条，下一页 offset=%d' % (
        offset + 1, offset + len(res.get('items') or []), offset + limit)


# ------------------------------------------------------------------ 赛道

def _t_list_waves(a, data, brand, origin, libs):
    if libs is None:
        return _no_libs(libs)
    limit = int(a.get('limit') or 10)
    offset = int(a.get('offset') or 0)
    res = libs.list_waves(a.get('q'), limit, offset)
    if not res['items']:
        return '没有匹配的赛道。'
    lines = ['赛道（已有人做出量、别人持续跟进的方向；「赚到钱」= 月入 ≥ $1K）· 共 %d 条 · %s'
             % (res['total'], _page(res, offset, limit)), '']
    for i, w in enumerate(res['items'], offset + 1):
        lines.append('%d. %s' % (i, w['name']))
        lines.append('   %d 款在库 · %d 款月入 ≥ $1K · 领头 %s（%s/月）· 中位上架 %s 天'
                     % (w['n_apps'], w['n_earning'], w['top_app'], fmt_money(w['top_rev']),
                        w['median_age'] or '–'))
        if w['apps']:
            lines.append('   样本：' + '、'.join(x['name'] for x in w['apps'][:4]))
    return '\n'.join(lines)


def _t_get_wave(a, data, brand, origin, libs):
    if libs is None:
        return _no_libs(libs)
    key = a.get('key')
    if not key:
        return '缺参数：key（赛道名，用 list_waves 查）。'
    w = libs.get_wave(key)
    if not w:
        return '没找到赛道「%s」。用 list_waves() 看有哪些。' % key
    out = ['# 赛道：%s' % w['name'], '',
           '%d 款在库 · %d 款月入 ≥ $1K · 领头 %s（%s/月）· 中位上架 %s 天'
           % (w['n_apps'], w['n_earning'], w['top_app'], fmt_money(w['top_rev']),
              w['median_age'] or '–'), '',
           '## 赛道内 App（按收入）', '']
    for i, x in enumerate(w['apps'], 1):
        out.append('%d. %s — %s/月 · key=%s' % (i, x['name'], fmt_money(x['rev']), x['key']))
    if w.get('flows'):
        out += ['', '## 已有真机引导拆解的 App', '']
        for f in w['flows']:
            out.append('- %s：%d 屏 · 定价 %s' % (f['name'], f['screen_count'],
                                                f['pricing'] or '未标注'))
    out += ['', '## 切入建议',
            '这个赛道已有 %d 款在赚 $1K+，头部月入 %s。' % (w['n_earning'], fmt_money(w['top_rev'])),
            '差异化优先从差评反噬最集中的痛点切入（用 get_reviews 看），不要做第 N 个同款。']
    return '\n'.join(out)


def _t_list_early_apps(a, data, brand, origin, libs):
    limit = int(a.get('limit') or 10)
    offset = int(a.get('offset') or 0)
    q = (a.get('q') or '').strip()
    where = ['rev>=1000', 'age_days<=180', '(dev_apps IS NULL OR dev_apps<=3)']
    args = []
    if q:
        where.append('(name LIKE ? OR what LIKE ? OR category LIKE ?)')
        args += ['%' + q + '%'] * 3
    wsql = ' WHERE ' + ' AND '.join(where)
    total = data.q1('SELECT COUNT(*) FROM apps' + wsql, args) or 0
    rows = data.q('SELECT * FROM apps%s ORDER BY rev DESC LIMIT ? OFFSET ?' % wsql,
                  args + [limit, offset])
    if not rows:
        return '没有匹配的早鸟 App。'
    lines = ['早鸟新苗子（已开始赚钱、小团队、刚上架）· 共 %d 个 · 第 %d–%d 个'
             % (total, offset + 1, offset + len(rows)), '']
    for i, r in enumerate(rows, offset + 1):
        d = data._row(r)
        lines.append('%d. %s（%s · %s）' % (i, d['name'], d['key'], d.get('category') or ''))
        lines.append('   月入 %s · 评分 %s（%s 条）· 上架 %s 天 · 开发者名下 %s 个 App'
                     % (fmt_money(d.get('rev')), d.get('rating'), fmt_num(d.get('ratings')),
                        d.get('age_days'), d.get('dev_apps') or 1))
        lines.append('   详情 %s/appdb/#app/%s' % (origin, d['key']))
    return '\n'.join(lines)


# ------------------------------------------------------------------ App 库

def _t_search_apps(a, data, brand, origin, libs):
    query = (a.get('query') or '').strip()
    if not query:
        return '缺参数：query。'
    limit = int(a.get('limit') or 10)
    where = ['(name LIKE ? OR what LIKE ? OR category LIKE ? OR developer LIKE ?)']
    like = '%' + query + '%'
    args = [like] * 4
    if a.get('rev_min'):
        where.append('rev>=?')
        args.append(int(a['rev_min']))
    if a.get('age_max_days'):
        where.append('age_days<=?')
        args.append(int(a['age_max_days']))
    if a.get('store'):
        where.append('store=?')
        args.append(a['store'])
    wsql = ' WHERE ' + ' AND '.join(where)
    total = data.q1('SELECT COUNT(*) FROM apps' + wsql, args) or 0
    rows = data.q('SELECT * FROM apps%s ORDER BY rev DESC LIMIT ?' % wsql, args + [limit])
    if not rows:
        return '没找到和「%s」相关的 App。换个说法试试。' % query
    lines = ['在 App 库里搜「%s」· 命中 %d 个（按收入排，显示前 %d）' % (query, total, len(rows)), '']
    for i, r in enumerate(rows, 1):
        d = data._row(r)
        lines.append('%d. %s' % (i, fmt_app_line(d, origin)))
        if d.get('what'):
            lines.append('   定位：%s' % d['what'])
    return '\n'.join(lines)


def _t_list_apps(a, data, brand, origin, libs):
    limit = int(a.get('limit') or 10)
    offset = int(a.get('offset') or 0)
    res = data.list_apps({
        'category': a.get('category'), 'store': a.get('store'),
        'rev_min': a.get('rev_min'), 'age_max_days': a.get('age_max_days'),
        'ads': a.get('ads'), 'sort': a.get('sort'),
        'limit': limit, 'offset': offset,
    })
    items, total = res['items'], res['total']
    cond = []
    if a.get('category'):
        cond.append('品类 %s' % a['category'])
    if a.get('store'):
        cond.append('商店 %s' % a['store'])
    if a.get('rev_min'):
        cond.append('月入 ≥ $%s' % fmt_num(a['rev_min']))
    if a.get('age_max_days'):
        cond.append('上架 ≤ %s 天' % a['age_max_days'])
    if a.get('ads'):
        cond.append('广告 %s' % a['ads'])
    lines = ['符合条件的 %s 个 App%s · 按%s排 · 这里是第 %d–%d 条，下一页 offset=%d'
             % (fmt_num(total), ('（' + '、'.join(cond) + '）') if cond else '',
                {'growth': '增速', 'newest': '上架时间', 'rating': '评分',
                 'ratings': '评价数', 'downloads': '下载量'}.get(a.get('sort'), '月收入'),
                offset + 1, offset + len(items), offset + limit), '']
    for i, d in enumerate(items, offset + 1):
        lines.append('%d. %s' % (i, fmt_app_line(d, origin)))
        lines.append('   %s · 上架 %s 天 · 评分 %s（%s）· 近 7 天新增评分增速 %s'
                     % (d.get('category') or '', d.get('age_days'), d.get('rating'),
                        fmt_num(d.get('ratings')), fmt_pct(d.get('growth_pct'))))
    if res.get('stats'):
        s = res['stats']
        lines.append('\n品类概况：%s 个 App · 平均月入 %s · 最高 %s · 平均评分 %s'
                     % (fmt_num(s['n']), fmt_money(s['avg_rev']), fmt_money(s['max_rev']),
                        round(s['avg_rating'] or 0, 2)))
    return '\n'.join(lines)


def _t_get_app(a, data, brand, origin, libs):
    key = a.get('key')
    if not key:
        return '缺参数：key。'
    d = data.app(key)
    if not d:
        return '没找到 %s。' % key
    out = [fmt_app(d, origin, full=True)]
    # 附上垂类库里的关联数据
    if libs is not None:
        fl = libs.get_flow(d['key'])
        if fl:
            out.append('\n## 引导与付费墙（真机拆解）')
            out.append('%d 屏 · 付费墙在第 %s 屏 · 定价 %s'
                       % (fl['screen_count'], fl['main_paywall'] or '–', fl['pricing'] or '未标注'))
            if fl.get('backlash_quote'):
                out.append('差评反噬 %.1f%%：「%s」' % (fl['backlash_pct'] or 0,
                                                    fl['backlash_quote'][:160]))
            out.append('逐屏拆解：get_flow(slug="%s")' % fl['slug'])
        aso = libs.get_aso(d.get('app_id') or '')
        if aso:
            out.append('\n## 商店页（ASO）')
            out.append('标题「%s」(%d 字符) · 副标题「%s」(%d 字符) · %d 张截图 · 色调 %s'
                       % (aso['title'], aso['tl'] or 0, aso['sub'] or '', aso['sl'] or 0,
                          aso['scnt'] or 0, aso['tone'] or '–'))
            if aso.get('one'):
                out.append('拆解：%s' % aso['one'][:200])
            if aso.get('plays'):
                out.append('用的打法：%s' % '、'.join(aso['plays']))
    return '\n'.join(out)


def _t_feed(a, data, brand, origin, libs):
    """市场动态：优先给库里增速最快的新品（真实数据），再补原站调查文本。"""
    q = (a.get('q') or '').strip()
    limit = int(a.get('limit') or 10)
    where = ['growth_pct IS NOT NULL', 'rev>=1000']
    args = []
    if q:
        where.append('(name LIKE ? OR what LIKE ? OR category LIKE ?)')
        args += ['%' + q + '%'] * 3
    rows = data.q('SELECT * FROM apps WHERE %s ORDER BY growth_pct DESC LIMIT ?'
                  % ' AND '.join(where), args + [limit])
    lines = ['市场动态：数据上突然涨起来的小产品%s · 数据 %s'
             % ((' · 关键词「%s」' % q) if q else '', data.meta('snap')), '']
    for i, r in enumerate(rows, 1):
        d = data._row(r)
        lines.append('%d. %s' % (i, fmt_app_line(d, origin)))
        lines.append('   近 7 天新增评分增速 %s · 上架 %s 天 · 评分 %s（%s 条）'
                     % (fmt_pct(d.get('growth_pct')), d.get('age_days'), d.get('rating'),
                        fmt_num(d.get('ratings'))))
        if d.get('what'):
            lines.append('   定位：%s' % d['what'])
    doc = data.mcp_text('feed')
    if doc and not q:
        lines += ['', '---', '', doc[:3000]]
    return '\n'.join(lines)


def _t_plays(a, data, brand, origin, libs):
    """打法库（plays 表）。三种用法：slug 单篇 / q 全文搜 / 无参数列全部。"""
    slug = (a.get('slug') or '').strip()
    q = (a.get('q') or '').strip()
    try:
        total = data.q1('SELECT COUNT(*) FROM plays') or 0
    except Exception:  # noqa: BLE001
        return '打法库暂无数据。先跑 python3 scripts/imp_plays.py。'
    if not total:
        return '打法库暂无数据。先跑 python3 scripts/imp_plays.py。'

    # ---- 单篇完整打法
    if slug:
        rows = data.q('SELECT * FROM plays WHERE slug=?', (slug,))
        if not rows:
            return '没有这条打法：%s。用 plays() 看有哪些。' % slug
        p = dict(rows[0])
        steps = _jload(p.get('steps'))
        verified = _jload(p.get('verified'))
        out = ['# %s' % p['title'], '',
               '%s · %d 个产品验证过%s'
               % (p['category'] or '', p['n_products'] or 0,
                  (' · 最近验证 %s' % p['last_verified']) if p.get('last_verified') else ''), '',
               '**本质**：%s' % (p.get('essence') or ''), '']
        if steps:
            out += ['## 怎么做', '']
            for s in steps:
                out.append('%d. %s' % (s.get('n') or 0, s.get('text') or ''))
                for c in (s.get('cases') or []):
                    out.append('  > %s' % c)
                out.append('')
        if verified:
            out += ['## 谁验证过（%d 个案例）' % len(verified), '']
            for v in verified:
                out.append('**%s** %s' % (v.get('name') or '', v.get('desc') or ''))
                if v.get('metric'):
                    out.append('%s' % v['metric'])
                if v.get('story'):
                    out.append(v['story'])
                if v.get('result'):
                    out.append(v['result'])
                if v.get('link'):
                    out.append('完整调查：%s' % v['link'])
                out.append('')
        if p.get('limits'):
            out += ['## 局限', '', p['limits']]
        return '\n'.join(out)

    # ---- 关键词全文搜
    if q:
        like = '%' + q + '%'
        rows = data.q(
            'SELECT * FROM plays WHERE title LIKE ? OR essence LIKE ? OR steps LIKE ? '
            'OR verified LIKE ? OR limits LIKE ? OR body LIKE ? ORDER BY rank',
            (like,) * 6)
        if not rows:
            return '打法里没搜到「%s」。换个说法试试。' % q
        out = ['打法 · 关键词「%s」· 命中 %d 条（共 %d 条，按 rank 排）' % (q, len(rows), total), '']
        for r in rows:
            p = dict(r)
            out.append('%s [%s] %s' % (p['slug'], p['category'] or '', p['title']))
            out.append('    %s · %d 个产品验证过%s'
                       % (p.get('essence') or '', p['n_products'] or 0,
                          (' · 最近验证 %s' % p['last_verified']) if p.get('last_verified') else ''))
            # 命中的片段：从 body 里截上下文（去重，最多 3 段）
            blob = p.get('body') or ''
            low, idx = blob.lower(), q.lower()
            pos, shown, seen = low.find(idx), 0, set()
            while pos >= 0 and shown < 3:
                s = max(0, pos - 60)
                frag = blob[s:pos + len(q) + 80].replace('\n', ' ').strip()
                key = frag[:80]
                if key not in seen:
                    seen.add(key)
                    out.append('    片段：…%s…' % frag)
                    shown += 1
                pos = low.find(idx, pos + len(idx))
            out.append('    完整打法：plays(slug="%s")' % p['slug'])
        return '\n'.join(out)

    # ---- 无参数：列全部
    rows = data.q('SELECT * FROM plays ORDER BY rank')
    out = ['打法 · %d 条,都是从市场动态的调查里归纳的、能照着做的做法' % total, '']
    for r in rows:
        p = dict(r)
        out.append('%d. %s [%s] %s'
                   % (p['rank'] or 0, p['slug'], p['category'] or '', p['title']))
        out.append('    %s · %d 个产品验证过%s'
                   % (p.get('essence') or '', p['n_products'] or 0,
                      (' · 最近验证 %s' % p['last_verified']) if p.get('last_verified') else ''))
        out.append('    完整打法：plays(slug="%s")' % p['slug'])
    return '\n'.join(out)


def _jload(s, default=None):
    try:
        return json.loads(s) if s else (default if default is not None else [])
    except Exception:  # noqa: BLE001
        return default if default is not None else []


# ------------------------------------------------------------------ 引导与付费墙

def _t_search_flows(a, data, brand, origin, libs):
    if libs is None:
        return _no_libs(libs)
    limit = int(a.get('limit') or 10)
    offset = int(a.get('offset') or 0)
    res = libs.search_flows(a.get('q'), a.get('category'), a.get('flag'),
                            a.get('sort') or 'rev', limit, offset)
    if res.get('error'):
        return res['error']
    if not res['items']:
        return '没有匹配的引导拆解。用 flow_stats() 看库里有什么。'
    cond = []
    if a.get('q'):
        cond.append('关键词「%s」' % a['q'])
    if a.get('category'):
        cond.append('品类 %s' % a['category'])
    if a.get('flag'):
        cond.append('特征 %s' % a['flag'])
    lines = ['引导与付费墙实采库 · %d 款%s · %s'
             % (res['total'], ('（' + '、'.join(cond) + '）') if cond else '',
                _page(res, offset, limit)), '']
    for i, f in enumerate(res['items'], offset + 1):
        on = [k for k, v in f['flags'].items() if v]
        lines.append('%d. %s（%s · %s/月 · %d 屏）'
                     % (i, f['name'], f['category'] or '', f['rev_label'] or fmt_money(f['rev']),
                        f['screen_count'] or 0))
        lines.append('   付费墙在第 %s 屏 · 定价 %s' % (f['main_paywall'] or '–',
                                                  f['pricing'] or '未标注'))
        if on:
            lines.append('   特征：%s' % '、'.join(on))
        if f.get('backlash_pct'):
            lines.append('   差评反噬 %.1f%%（%d 条差评里 %d 条和付费有关）'
                         % (f['backlash_pct'], f['reviews_neg'] or 0, f['reviews_pay_neg'] or 0))
        lines.append('   逐屏拆解：get_flow(slug="%s")' % f['slug'])
    return '\n'.join(lines)


def _t_get_flow(a, data, brand, origin, libs):
    if libs is None:
        return _no_libs(libs)
    slug = a.get('slug')
    if not slug:
        return '请传 slug（如 biblescroll、neateat、tapcook）、ios_ key 或 App 名称。'
    f = libs.get_flow(slug)
    if not f:
        return '付费墙库里没有 %s。用 search_flows() 看有哪些。' % slug
    on = [k for k, v in f['flags'].items() if v]
    out = ['# 引导与付费墙拆解：%s' % f['name'], '',
           '%s · %s · 月入 %s · 评分 %s（%s 条）· 上架 %s 天 · %d 屏'
           % (f['developer'] or '', f['category'] or '', f['rev_label'] or fmt_money(f['rev']),
              f['rating'], fmt_num(f['ratings']), f['age_days'] or '–', f['screen_count'] or 0), '']
    if f['pricing']:
        out.append('**定价**：%s' % f['pricing'])
    out.append('**付费墙位置**：第 %s 屏（主付费墙）· 付费墙步骤 %s'
               % (f['main_paywall'] or '–', f['paywall_steps'] or '无'))
    if f['exit_steps']:
        out.append('**退出挽留**：第 %s 屏' % f['exit_steps'])
    if on:
        out.append('**特征**：%s' % '、'.join(on))
    out += ['', '## 逐屏实录', '']
    for s in f['screens']:
        out.append('### 屏 %d · %s' % (s['idx'], s['stage'] or ''))
        if s.get('title'):
            out.append('标题：%s' % s['title'])
        if s.get('buttons'):
            out.append('按钮：%s' % ' | '.join(s['buttons'][:8]))
        texts = [t for t in s['texts'] if t and len(t) > 1][:10]
        if texts:
            out.append('屏内文字：%s' % ' / '.join(texts))
        out.append('')
    if f.get('reviews_total'):
        out += ['## 差评反噬', '',
                '总评论 %s · 差评 %s · 其中 %s 条和付费有关（占差评 %.0f%%）· 反噬比例 %.1f%%'
                % (fmt_num(f['reviews_total']), fmt_num(f['reviews_neg']),
                   fmt_num(f['reviews_pay_neg']),
                   100.0 * (f['reviews_pay_neg'] or 0) / max(f['reviews_neg'] or 1, 1),
                   f['backlash_pct'] or 0)]
        if f.get('backlash_quote'):
            out.append('原话：「%s」' % f['backlash_quote'][:300])
    if f.get('card_url'):
        out.append('\n流程截图：%s%s' % (origin, f['card_url']))
    return '\n'.join(out)


def _t_flow_stats(a, data, brand, origin, libs):
    if libs is None:
        return _no_libs(libs)
    ov = libs.overview()
    out = ['# 引导与付费墙大盘', '',
           '%d 款高收入 App · %d 屏逐屏实录' % (ov['flows'], ov['flow_screens']), '',
           '## 各阶段屏幕数（做引导流程时先看这个分布）', '']
    for s in libs.flow_stages():
        out.append('- %s（%s）：%d 屏' % (s['stage'], s['stage_en'] or '', s['n']))
    out += ['', '## 付费墙特征覆盖率', '']
    names = {'free_trial': '免费试用', 'multi_plan': '多档定价', 'discount': '折扣',
             'exit_offer': '退出挽留', 'trial_timeline': '试用时间线',
             'early_rating': '早期要好评', 'perm': '要系统权限', 'zero_ads': '零广告'}
    for f in libs.flow_flag_stats():
        out.append('- %s（%s）：%d 款 · %.1f%%' % (names.get(f['flag'], f['flag']),
                                                f['flag'], f['n'], f['pct']))
    out += ['', '## 真实定价样本（按收入）', '']
    for p in libs.flow_pricing(15):
        out.append('- %s（%s/月）：%s' % (p['name'], fmt_money(p['rev']), p['pricing']))
    return '\n'.join(out)


# ------------------------------------------------------------------ UI 风格

def _t_search_styles(a, data, brand, origin, libs):
    if libs is None:
        return _no_libs(libs)
    limit = int(a.get('limit') or 10)
    offset = int(a.get('offset') or 0)
    res = libs.search_styles(a.get('q'), limit, offset)
    if not res['items']:
        return '没有匹配的 UI 风格。换个关键词（比如「dark」「glass」「minimal」）。'
    lines = ['UI 风格库 · %d 套%s · %s'
             % (res['total'], (' · 关键词「%s」' % a['q']) if a.get('q') else '',
                _page(res, offset, limit)), '']
    for i, s in enumerate(res['items'], offset + 1):
        lines.append('%d. %s（%s）' % (i, s['name'], s['slug']))
        lines.append('   主色 %s · 配色 %d 组 · 排版 %d 档 · 圆角 %d 档'
                     % (s['primary_color'] or '–', len(s['colors']),
                        len(s['typography']), len(s['rounded'])))
        if s.get('description'):
            lines.append('   %s' % s['description'][:180])
        lines.append('   完整规范：get_style(slug="%s")' % s['slug'])
    return '\n'.join(lines)


def _t_get_style(a, data, brand, origin, libs):
    if libs is None:
        return _no_libs(libs)
    slug = a.get('slug')
    if not slug:
        return '缺参数：slug。用 search_styles() 挑一套。'
    s = libs.get_style(slug)
    if not s:
        return '没有这套风格：%s。' % slug
    out = ['# UI 风格：%s（%s）' % (s['name'], s['slug']), '']
    if s.get('description'):
        out += [s['description'], '']
    out += ['## 配色 Token', '']
    for k, v in s['colors'].items():
        if isinstance(v, dict):
            out.append('- %s：' % k)
            for kk, vv in v.items():
                out.append('  - %s: %s' % (kk, vv))
        else:
            out.append('- %s: %s' % (k, v))
    out += ['', '## 排版', '']
    for k, v in s['typography'].items():
        out.append('- %s: %s' % (k, json.dumps(v, ensure_ascii=False)))
    if s['rounded']:
        out += ['', '## 圆角', '']
        for k, v in s['rounded'].items():
            out.append('- %s: %s' % (k, v))
    out += ['', '---', '', '## 完整 DESIGN.md（可直接喂给 AI 照着做）', '', s['body']]
    return '\n'.join(out)


# ------------------------------------------------------------------ 动效

def _t_search_motions(a, data, brand, origin, libs):
    if libs is None:
        return _no_libs(libs)
    limit = int(a.get('limit') or 10)
    offset = int(a.get('offset') or 0)
    res = libs.search_motions(a.get('q'), a.get('category'), limit, offset)
    if not res['items']:
        cats = '、'.join(c['category_zh'] for c in libs.motion_categories()[:10])
        return '没有匹配的动效。可用分类：%s' % cats
    lines = ['动效库 · %d 条%s · %s'
             % (res['total'], (' · 关键词「%s」' % a['q']) if a.get('q') else '',
                _page(res, offset, limit)), '']
    for i, m in enumerate(res['items'], offset + 1):
        lines.append('%d. %s（%s）' % (i, m['title'], m['en'] or ''))
        lines.append('   %s · SwiftUI %d 行 · Expo %d 行 · 标签 %s'
                     % (m['category_zh'] or '', m['swiftui_lines'] or 0,
                        m['expo_lines'] or 0, '、'.join(m['tags'][:6])))
        lines.append('   源码：get_motion(slug="%s")' % m['slug'])
    return '\n'.join(lines)


def _t_get_motion(a, data, brand, origin, libs):
    if libs is None:
        return _no_libs(libs)
    slug = a.get('slug')
    if not slug:
        return '缺参数：slug。用 search_motions() 挑一条。'
    m = libs.get_motion(slug, a.get('stack') or 'both')
    if not m:
        return '没有这条动效：%s。' % slug
    out = ['# 动效：%s（%s）' % (m['title'], m['en'] or ''), '',
           '%s · 标签 %s' % (m['category_zh'] or '', '、'.join(m['tags'])), '']
    if m.get('play_url'):
        out.append('在线试玩：%s%s' % (origin, m['play_url']))
    if m.get('swiftui_code'):
        out += ['', '## SwiftUI 源码（%d 行）' % (m['swiftui_lines'] or 0), '',
                '```swift', m['swiftui_code'], '```']
    if m.get('expo_code'):
        out += ['', '## Expo 源码（%d 行）' % (m['expo_lines'] or 0), '',
                '```tsx', m['expo_code'], '```']
    if not m.get('swiftui_code') and not m.get('expo_code'):
        out.append('（这条动效的源码还没抓全，稍后重试。）')
    return '\n'.join(out)


# ------------------------------------------------------------------ 广告

def _t_search_ad_plays(a, data, brand, origin, libs):
    if libs is None:
        return _no_libs(libs)
    limit = int(a.get('limit') or 10)
    offset = int(a.get('offset') or 0)
    res = libs.search_ads(a.get('q'), a.get('category'), a.get('play'),
                          a.get('days_min'), a.get('sort') or 'days', limit, offset)
    if res.get('error'):
        return res['error']
    if not res['items']:
        return '没有匹配的广告。用 get_ad_teardown(play_id=...) 看 26 种打法。'
    cond = []
    if a.get('q'):
        cond.append('关键词「%s」' % a['q'])
    if a.get('play'):
        cond.append('打法 %s' % a['play'])
    if a.get('category'):
        cond.append('品类 %s' % a['category'])
    if a.get('days_min'):
        cond.append('连投 ≥ %s 天' % a['days_min'])
    lines = ['视频推广库 · %d 条常青广告%s · %s'
             % (res['total'], ('（' + '、'.join(cond) + '）') if cond else '',
                _page(res, offset, limit)), '']
    for i, ad in enumerate(res['items'], offset + 1):
        lines.append('%d. %s（%s · 连投 %s 天 · %s 秒 · 月入 %s）'
                     % (i, ad['app'], ad['cat'] or '', ad['days'], ad['dur'],
                        fmt_money(ad['rev'])))
        if ad.get('one'):
            lines.append('   %s' % ad['one'][:200])
        if ad['plays']:
            lines.append('   打法：%s' % '、'.join(ad['plays']))
        lines.append('   逐帧拆解：get_ad_teardown(ad_id="%s")' % ad['id'])
    return '\n'.join(lines)


def _t_get_ad_teardown(a, data, brand, origin, libs):
    if libs is None:
        return _no_libs(libs)
    play_id, ad_id = a.get('play_id'), a.get('ad_id')
    if not (play_id or ad_id):
        return '请传 ad_id（纯数字）或 play_id（如 native-disguise）；id 从 search_ad_plays() 的结果里拿。'
    if play_id:
        p = libs.get_ad_play(play_id)
        if not p:
            return '没找到打法「%s」。用 search_ad_plays() 看有哪些。' % play_id
        out = ['# 视频推广打法：%s' % p['title'], '']
        if p.get('hits'):
            out.append('全量实证：命中 %s 条常青原片 · 覆盖 %s 款 App · 横跨 %s 个品类 · '
                       '连投中位 %s 天（最长 %s 天）'
                       % (p['hits'], p['apps'], p['cats'], p['median_days'], p['max_days']))
            out.append('')
        out += ['**本质**：%s' % p['essence'], '']
        if p.get('psychology'):
            out += ['## 底层心理', '', p['psychology'], '']
        if p['execution']:
            out += ['## 执行要领', '']
            out += ['- %s' % x for x in p['execution']]
            out.append('')
        if p.get('pitfall'):
            out += ['## 避坑红线', '', p['pitfall'], '']
        if p.get('samples'):
            out += ['## 样本广告', '']
            for ad in p['samples']:
                out.append('- %s（%s · 连投 %s 天 · 月入 %s）：%s'
                           % (ad['app'], ad['cat'] or '', ad['days'], fmt_money(ad['rev']),
                              (ad['one'] or '')[:120]))
            out.append('\n逐帧拆解：get_ad_teardown(ad_id="<id>")')
        return '\n'.join(out)

    ad = libs.get_ad(ad_id)
    if not ad:
        return '没找到广告 %s。用 search_ad_plays() 看有哪些。' % ad_id
    out = ['# 广告拆解：%s（连投 %s 天 · %s 秒 · 月入 %s）'
           % (ad['app'], ad['days'], ad['dur'], fmt_money(ad['rev'])), '',
           '品类 %s · 打法 %s' % (ad['cat'] or '', '、'.join(ad['plays']) or '–'), '']
    if ad.get('one'):
        out += [ad['one'], '']
    if ad.get('report'):
        out += ['---', '', ad['report']]
    else:
        out.append('（这条的逐帧报告还没抓全。）')
    if ad.get('url'):
        out.append('\n原片：%s' % ad['url'])
    return '\n'.join(out)


def _t_ad_anti_patterns(a, data, brand, origin, libs):
    if libs is None:
        return _no_libs(libs)
    rows = libs.ad_anti()
    if not rows:
        return '反面清单暂无数据。'
    out = ['# 广告反面清单：照抄必翻车的做法', '']
    for r in rows:
        out.append('## %s' % r['name'])
        out.append(r['why'] or '')
        out.append('')
    return '\n'.join(out)


# ------------------------------------------------------------------ ASO

def _t_search_aso_patterns(a, data, brand, origin, libs):
    if libs is None:
        return _no_libs(libs)
    limit = int(a.get('limit') or 10)
    offset = int(a.get('offset') or 0)
    res = libs.search_aso(a.get('q'), a.get('category'), a.get('pattern'),
                          a.get('tone'), a.get('sort') or 'rev', limit, offset)
    if res.get('error'):
        return res['error']
    if not res['items']:
        return '没有匹配的商店页。用 get_aso_teardown(pattern_id=...) 看 22 种打法。'
    cond = []
    if a.get('q'):
        cond.append('关键词「%s」' % a['q'])
    if a.get('pattern'):
        cond.append('打法 %s' % a['pattern'])
    if a.get('category'):
        cond.append('品类 %s' % a['category'])
    if a.get('tone'):
        cond.append('色调 %s' % a['tone'])
    lines = ['商店页与 ASO 库 · %d 款%s · %s'
             % (res['total'], ('（' + '、'.join(cond) + '）') if cond else '',
                _page(res, offset, limit)), '']
    for i, s in enumerate(res['items'], offset + 1):
        lines.append('%d. %s（%s · 月入 %s · 评分 %s）'
                     % (i, s['title'], s['cat'] or '', fmt_money(s['rev']), s['rat']))
        lines.append('   标题 %d 字符「%s」· 副标题 %d 字符「%s」· %d 张截图 · %s'
                     % (s['tl'] or 0, s['title'], s['sl'] or 0, s['sub'] or '',
                        s['scnt'] or 0, '有视频' if s['vid'] else '无视频'))
        if s.get('one'):
            lines.append('   %s' % s['one'][:200])
        if s['plays']:
            lines.append('   打法：%s' % '、'.join(s['plays']))
        lines.append('   拆解：get_aso_teardown(app_id="%s")' % s['id'])
    return '\n'.join(lines)


def _t_get_aso_teardown(a, data, brand, origin, libs):
    if libs is None:
        return _no_libs(libs)
    pat_id, app_id = a.get('pattern_id'), a.get('app_id')
    if not (pat_id or app_id):
        return '请传 app_id（纯数字）或 pattern_id；id 从 search_aso_patterns() 的结果里拿。'
    if pat_id:
        p = libs.get_aso_pattern(pat_id)
        if not p:
            return '没找到打法「%s」。' % pat_id
        out = ['# 商店页打法：%s' % p['title'], '']
        if p.get('summary'):
            out += [p['summary'], '']
        if p.get('samples'):
            out += ['## 用这个打法的 App', '']
            for s in p['samples']:
                out.append('- %s（%s · 月入 %s）：%s'
                           % (s['title'], s['cat'] or '', fmt_money(s['rev']),
                              (s['one'] or '')[:120]))
        out += ['', '---', '', p['body']]
        return '\n'.join(out)

    s = libs.get_aso(app_id)
    if not s:
        return '没找到 App %s 的商店页。' % app_id
    out = ['# 商店页拆解：%s' % s['title'], '',
           '%s · %s · 月入 %s · 评分 %s（%s 条）· 上架 %s 天'
           % (s['dev'] or '', s['cat'] or '', fmt_money(s['rev']), s['rat'],
              fmt_num(s['ratn']), s['age'] or '–'), '',
           '**标题**（%d 字符）：%s' % (s['tl'] or 0, s['title']),
           '**副标题**（%d 字符）：%s' % (s['sl'] or 0, s['sub'] or '（无）'),
           '**截图**：%d 张 · %s · 色调 %s'
           % (s['scnt'] or 0, '有视频' if s['vid'] else '无视频', s['tone'] or '–'), '']
    if s.get('one'):
        out += ['## 拆解', '', s['one'], '']
    if s['plays']:
        out += ['## 用的打法', '']
        out += ['- %s（get_aso_teardown(pattern_id="%s")）' % (x, x) for x in s['plays']]
        out.append('')
    if s['thumbs']:
        out += ['## 截图直链', '']
        out += ['- %s' % t for t in s['thumbs'][:10]]
    return '\n'.join(out)


def _t_search_preflight(a, data, brand, origin, libs):
    q = (a.get('q') or '').strip()
    doc = data.doc('/preflight/index') or data.doc('/preflight/index.md')
    if not doc:
        return '预检规则库暂无数据。'
    body = doc['body']
    if not q:
        return body[:8000]
    hits = [l for l in body.split('\n') if q.lower() in l.lower()]
    return ('提审预检规则 · 关键词「%s」· 命中 %d 行\n\n' % (q, len(hits))) + '\n'.join(hits[:80]) \
        if hits else body[:4000]


# ------------------------------------------------------------------ 品牌 / 设计 Skill

def _t_search_brands(a, data, brand, origin, libs):
    if libs is None:
        return _no_libs(libs)
    limit = int(a.get('limit') or 10)
    offset = int(a.get('offset') or 0)
    res = libs.search_brands(a.get('q'), a.get('category'), a.get('mode'), limit, offset)
    if not res['items']:
        cats = '、'.join(c['cat'] for c in libs.brand_categories()[:10])
        return '没有匹配的品牌。可用分类：%s' % cats
    lines = ['品牌设计库 · %d 家%s · %s'
             % (res['total'], (' · 关键词「%s」' % a['q']) if a.get('q') else '',
                _page(res, offset, limit)), '']
    for i, b in enumerate(res['items'], offset + 1):
        lines.append('%d. %s（%s · %s · 主色 %s / 强调 %s）'
                     % (i, b['name'], b['cat'] or '', b['mode'] or '–',
                        b['bg'] or '–', b['acc'] or '–'))
        if b.get('soul'):
            lines.append('   %s' % b['soul'][:180])
        lines.append('   完整规范：get_brand(slug="%s")' % b['slug'])
    lines.append('\n注意：只借鉴设计语言，不要使用品牌商标、Logo 和原业务素材。')
    return '\n'.join(lines)


def _t_get_brand(a, data, brand, origin, libs):
    if libs is None:
        return _no_libs(libs)
    slug = a.get('slug')
    if not slug:
        return '缺参数：slug。用 search_brands() 挑一家。'
    b = libs.get_brand(slug)
    if not b:
        return '没有这家品牌：%s。' % slug
    out = ['# 品牌设计：%s（%s）' % (b['name'], b['cat'] or ''), '']
    if b.get('soul'):
        out += ['%s' % b['soul'], '']
    out += ['主色 %s · 强调色 %s · 模式 %s' % (b['bg'] or '–', b['acc'] or '–', b['mode'] or '–'),
            '', '---', '', b['body'],
            '', '注意：只借鉴设计语言，不要使用品牌商标、Logo 和原业务素材。']
    return '\n'.join(out)


def _t_search_design_skills(a, data, brand, origin, libs):
    if libs is None:
        return _no_libs(libs)
    limit = int(a.get('limit') or 10)
    offset = int(a.get('offset') or 0)
    res = libs.search_design_skills(a.get('q'), a.get('category'), limit, offset)
    if not res['items']:
        return '没有匹配的设计 Skill。换个需求描述（比如「SaaS 后台」「口播短视频」）。'
    lines = ['设计 Skill 库 · %d 个（逐一实测）· %s' % (res['total'], _page(res, offset, limit)), '']
    for i, s in enumerate(res['items'], offset + 1):
        lines.append('%d. %s' % (i, s['name'] or s['slug']))
        meta = [x for x in (s['cat'], s['scope'], s['lic']) if x]
        if meta:
            lines.append('   %s' % ' · '.join(meta))
        if s.get('summary'):
            lines.append('   %s' % s['summary'][:200])
        if s.get('repo'):
            lines.append('   仓库：%s' % s['repo'])
    return '\n'.join(lines)


# ------------------------------------------------------------------ 跨库

# notebooks 表不存在时（还没跑 build_notebooks.py）的提示
_NO_NOTEBOOKS = ('笔记库未建立：数据库里没有 notebooks 表。'
                 '先跑 python3 scripts/build_notebooks.py 生成。')

NOTE_DOMAINS = ('paywall', 'onboarding', 'pricing', 'aso', 'ads', 'ui', 'motion',
                'growth', 'preflight')


def _nb_has(data):
    return data.q1("SELECT 1 FROM sqlite_master WHERE type='table' AND name='notebooks'") is not None


def _nb_list(data, domain, limit):
    """list：按 domain 列出笔记（不给 domain 就列全部），只给标题 + 证据条数。"""
    rows = data.q('SELECT id, domain, title, n_evidence FROM notebooks '
                  '%s ORDER BY domain, id LIMIT ?'
                  % ('WHERE domain=?' if domain else ''),
                  (domain, limit) if domain else (limit,))
    total = data.q1('SELECT COUNT(*) FROM notebooks %s' % ('WHERE domain=?' if domain else ''),
                    (domain,) if domain else ())
    if not rows:
        return ('笔记本库 · 领域「%s」下没有笔记。可用领域：%s。'
                % (domain, '、'.join(NOTE_DOMAINS))) if domain else '笔记本库是空的。'
    out = ['# 实证研究员笔记本库 · %d 篇%s' % (
        total, '（领域 %s）' % domain if domain else ''), '',
        '按 domain 分布：' + '、'.join(
            '%s %d' % (r[0], r[1]) for r in data.q(
                'SELECT domain, COUNT(*) FROM notebooks GROUP BY domain ORDER BY 2 DESC')), '',
        '读全文：ask_anything(action="read", id="<笔记 id>")；'
        '搜内容：ask_anything(action="grep", pattern="<词或正则>", scope="notebooks")', '']
    cur = None
    for r in rows:
        if r['domain'] != cur:
            cur = r['domain']
            out.append('## %s' % cur)
        out.append('- `%s` %s（证据 %s 条）' % (r['id'], r['title'], r['n_evidence'] or 0))
    if total and total > len(rows):
        out.append('\n共 %d 篇，已显示前 %d 篇（用 limit 调大）。' % (total, len(rows)))
    return '\n'.join(out)


def _nb_read(data, nid):
    """read：按 id 读一篇笔记全文（id 支持只给后半段，如 "trial-length-dist"）。"""
    rows = data.q('SELECT * FROM notebooks WHERE id=?', (nid,))
    if not rows:
        rows = data.q("SELECT * FROM notebooks WHERE id LIKE ? ORDER BY id LIMIT 2", ('%' + nid + '%',))
    if not rows:
        return ('没找到笔记「%s」。先跑 ask_anything(action="list") 看全部 id。' % nid)
    if len(rows) > 1:
        return ('id「%s」匹配到多篇：%s。请写完整 id。'
                % (nid, '、'.join('`%s`' % r['id'] for r in rows)))
    n = rows[0]
    out = ['# %s' % n['title'], '',
           'id `%s` · 领域 %s · 证据 %s 条 · 生成于 %s' % (
               n['id'], n['domain'], n['n_evidence'] or 0, n['created'] or '–'), '']
    out.append(n['body'])
    try:
        srcs = json.loads(n['sources'] or '[]')
    except ValueError:
        srcs = []
    if srcs:
        out += ['', '## 证据出处（可复查）', '']
        out += ['- `%s`.%s → %s' % (s.get('table'), s.get('field'), s.get('value')) for s in srcs]
    return '\n'.join(out)


def _nb_grep(data, pattern, limit):
    """grep：在笔记标题 + 正文里搜，命中行带笔记 id，可直接拿去 read。"""
    try:
        rx = re.compile(pattern, re.I)
    except re.error as e:
        return '正则有误：%s' % e
    rows = data.q('SELECT id, domain, title, body FROM notebooks ORDER BY domain, id')
    hits, n_notes = [], 0
    for r in rows:
        matched = [ln.strip() for ln in (r['body'] or '').split('\n') if rx.search(ln)]
        if rx.search(r['title'] or ''):
            matched.insert(0, r['title'])
        if not matched:
            continue
        n_notes += 1
        hits.append((r['id'], r['domain'], matched))
        if len(hits) >= limit:
            break
    if not hits:
        return '笔记本库里没搜到「%s」。' % pattern
    out = ['笔记本库检索「%s」· 命中 %d 篇笔记%s' % (
        pattern, len(hits), '（已截断）' if len(hits) >= limit else ''), '']
    for nid, dom, lines in hits:
        out.append('## `%s`（%s）' % (nid, dom))
        for ln in lines[:3]:
            out.append('  %s' % ln[:220])
        out.append('  → 读全文：ask_anything(action="read", id="%s")' % nid)
        out.append('')
    return '\n'.join(out).rstrip()


def _t_ask_anything(a, data, brand, origin, libs):
    """实证研究员笔记本库（list / grep / read）+ 原有垂类库跨库 grep。

    action:
      list   列出笔记（可带 domain 过滤）
      read   按 id 读一篇笔记全文
      grep   检索；scope=notebooks 只搜笔记（默认），scope=libs 搜垂类库，
             scope=all（缺省）两个都搜
    不给 action 但给了 pattern → 按 grep 处理（兼容旧调用）。
    """
    action = (a.get('action') or '').strip().lower()
    pattern = (a.get('pattern') or '').strip()
    scope = (a.get('scope') or 'all').strip().lower()
    limit = int(a.get('limit') or 60)
    nid = (a.get('id') or a.get('path') or '').strip()
    domain = (a.get('domain') or '').strip()

    if not action:
        if nid:
            action = 'read'
        elif pattern:
            action = 'grep'
        else:
            action = 'list'
    if action not in ('list', 'grep', 'read'):
        return 'action 只能是 list / grep / read，收到「%s」。' % action

    has_nb = _nb_has(data)

    # ---- list / read：只跟 notebooks 打交道
    if action == 'list':
        if not has_nb:
            return _NO_NOTEBOOKS
        return _nb_list(data, domain, limit)
    if action == 'read':
        if not has_nb:
            return _NO_NOTEBOOKS
        if not nid:
            return '缺参数：id（笔记 id，先用 action="list" 看有哪些）。'
        return _nb_read(data, nid)

    # ---- grep
    if not pattern:
        return '缺参数：pattern（关键词或正则）。'
    out = []
    if scope in ('all', 'notebooks', 'notes', 'nb'):
        if not has_nb:
            out.append(_NO_NOTEBOOKS)
        else:
            out.append(_nb_grep(data, pattern, limit))
    if scope in ('all', 'libs', 'lib', 'vertical'):
        if libs is None:
            out.append(_no_libs(libs))
        else:
            res = libs.grep(pattern, limit)
            if res.get('error'):
                out.append(res['error'])
            elif not res['hits']:
                out.append('全部垂类库里都没搜到「%s」。' % pattern)
            else:
                out.append('垂类库检索「%s」· 命中 %d 条%s' % (
                    pattern, len(res['hits']), '（已截断）' if res['truncated'] else ''))
                out.append('')
                for h in res['hits']:
                    out.append('- [%s] %s：%s' % (h['kind'], h['name'] or h['ref'], h['line']))
    if scope not in ('all', 'notebooks', 'notes', 'nb', 'libs', 'lib', 'vertical'):
        return 'scope 只能是 notebooks / libs / all，收到「%s」。' % scope
    return '\n\n'.join(x for x in out if x)


def _t_check_aso_keywords(a, data, brand, origin, libs):
    terms = a.get('terms')
    if not terms:
        return '缺参数：terms。'
    out = ['ASO 关键词检查 · %d 个词' % len(terms), '']
    for t in terms[:20]:
        rows = data.q('SELECT * FROM apps WHERE name LIKE ? OR what LIKE ? ORDER BY rev DESC LIMIT 3',
                      ('%' + t + '%', '%' + t + '%'))
        out.append('## %s' % t)
        if not rows:
            out.append('- App 库里没有直接竞品占这个词，可能是空白词')
        for r in rows:
            d = data._row(r)
            out.append('- %s（%s · 月入 %s · 评分 %s）'
                       % (d['name'], d.get('category') or '', fmt_money(d.get('rev')), d.get('rating')))
        if libs is not None:
            aso = libs.search_aso(q=t, limit=3)
            if aso['items']:
                out.append('- 商店页库命中 %d 款：%s'
                           % (aso['total'], '、'.join(x['title'] for x in aso['items'])))
        out.append('')
    return '\n'.join(out)


def _t_libs_overview(a, data, brand, origin, libs):
    if libs is None:
        return _no_libs(libs)
    ov = libs.overview()
    names = {
        'styles': 'UI 风格（DESIGN.md）', 'motions': '动效（含源码）',
        'flows': '引导与付费墙拆解', 'flow_screens': '逐屏实录',
        'ads': '常青视频广告', 'ad_plays': '广告打法卡', 'ad_anti': '广告反面清单',
        'aso_apps': '商店页', 'aso_patterns': 'ASO 打法卡',
        'brands': '品牌设计', 'design_skills': '开源设计 Skill', 'waves': '赛道',
    }
    out = ['# 各库规模 · 数据 %s' % data.meta('snap'), '',
           '- App 库：%s 个 App · %s 个品类' % (fmt_num(data.count_apps()), fmt_num(data.count_cats())), '']
    for k, v in ov.items():
        out.append('- %s：%s' % (names.get(k, k), fmt_num(v)))
    # 打法条数从 plays 表 COUNT 得出，不写死
    try:
        n_plays = data.q1('SELECT COUNT(*) FROM plays') or 0
    except Exception:  # noqa: BLE001
        n_plays = 0
    out.append('- 打法（可照着做的做法）：%s' % fmt_num(n_plays))

    # 自采库（collector）：表可能不存在（没跑 imp_self.py），这时如实说未接入，
    # 不报 0 —— 0 会被读成「采过了但是空的」。
    self_names = (
        ('github_repos', 'GitHub 开源项目（自采）'),
        ('appstore_apps', 'App Store 元数据（自采）'),
        ('appstore_charts', 'App Store 榜单快照（自采）'),
        ('play_apps', 'Google Play 详情（自采）'),
        ('play_charts', 'Google Play 榜单快照（自采）'),
        ('meta_ads', 'Meta 广告资料库（自采）'),
    )
    have = [(t, label) for t, label in self_names if libs.has(t)]
    if have:
        out += ['', '## 自采库（collector，公开数据源）', '']
        for t, label in have:
            out.append('- %s：%s' % (label, fmt_num(libs.count(t))))
    else:
        out += ['', '自采库未接入（跑 python3 scripts/imp_self.py 导入 data/raw/self/）。']

    # 榜单库（imp_md.py）：4 个原本只有静态 md 的榜单页。同理，表不在就如实说未接入。
    md_names = (
        ('ext_products', 'Chrome 插件榜'),
        ('web_products', '在涨的网站榜'),
        ('hot_products', '爆款单品榜'),
        ('directions', '全部方向榜（已停更）'),
    )
    md_have = [(t, label) for t, label in md_names if libs.has(t)]
    if md_have:
        out += ['', '## 榜单库（榜单 md 解析）', '']
        for t, label in md_have:
            out.append('- %s：%s' % (label, fmt_num(libs.count(t))))
    else:
        out += ['', '榜单库未接入（跑 python3 scripts/imp_md.py 导入 data/raw/md/）。']
    return '\n'.join(out)


# ------------------------------------------------------------------ 自采库（collector）

def _no_self():
    return ('自采库未接入（数据库缺 github_repos / appstore_charts 等表）。'
            '先跑 python3 scripts/imp_self.py 导入 data/raw/self/。')


def _t_search_github(a, data, brand, origin, libs):
    """GitHub 仓库库（collector 自采，228 条）。"""
    if libs is None or not libs.has('github_repos'):
        return _no_self()
    limit = int(a.get('limit') or 10)
    offset = int(a.get('offset') or 0)
    sort = a.get('sort') or 'stars'
    where, args = [], []
    if a.get('language'):
        where.append('language = ?')
        args.append(a['language'])
    if a.get('query'):
        where.append('query = ?')
        args.append(a['query'])
    sql = 'SELECT * FROM github_repos'
    if where:
        sql += ' WHERE ' + ' AND '.join(where)
    sql += {'stars': ' ORDER BY stars DESC',
            'newest': ' ORDER BY created_at DESC',
            'forks': ' ORDER BY forks DESC'}.get(sort, ' ORDER BY stars DESC')
    try:
        rows = libs.q(sql, tuple(args))
    except Exception as e:  # noqa: BLE001
        return '查询失败：%s' % e
    # 关键词在 Python 侧做正则匹配：用户传的可能是正则，SQL LIKE 会当字面量漏结果
    # （与 libs_layer.grep 同一个坑，这里保持一致）。
    q = (a.get('q') or '').strip()
    if q:
        try:
            rx = re.compile(q, re.I)
        except re.error as e:
            return '正则有误：%s' % e
        rows = [r for r in rows
                if rx.search(r['full_name'] or '') or rx.search(r['description'] or '')
                or rx.search(r['topics'] or '')]
    total = len(rows)
    page = rows[offset:offset + limit]
    if not page:
        return '没有匹配的 GitHub 项目。'
    snap = page[0]['fetched_at'][:10] if page[0]['fetched_at'] else '–'
    lines = ['GitHub 开源项目库（自采）· 共 %d 个 · 第 %d–%d 条，下一页 offset=%d · star 快照 %s'
             % (total, offset + 1, offset + len(page), offset + limit, snap), '']
    for i, r in enumerate(page, offset + 1):
        topics = ''
        if r['topics']:
            try:
                tp = json.loads(r['topics'])
                topics = ' · ' + '、'.join(tp[:5])
            except (ValueError, TypeError):
                pass
        lines.append('%d. %s — %s ★ · %s fork · %s%s'
                     % (i, r['full_name'], fmt_num(r['stars']), fmt_num(r['forks']),
                        r['language'] or '语言未标', topics))
        if r['description']:
            lines.append('   %s' % r['description'][:220])
        lines.append('   %s · 建于 %s · %s' % (r['html_url'], (r['created_at'] or '')[:10],
                                              r['license'] or '无许可'))
    return '\n'.join(lines)


def _t_get_github_repo(a, data, brand, origin, libs):
    if libs is None or not libs.has('github_repos'):
        return _no_self()
    fn = (a.get('full_name') or '').strip()
    if not fn:
        return '缺参数：full_name（owner/repo，用 search_github 查）。'
    r = libs.q('SELECT * FROM github_repos WHERE full_name = ?', (fn,))
    if not r:
        # 大小写不敏感再试一次：GitHub 的 owner/repo 是大小写不敏感的
        r = libs.q('SELECT * FROM github_repos WHERE lower(full_name) = lower(?)', (fn,))
    if not r:
        return '没找到仓库「%s」。用 search_github() 看有哪些。' % fn
    r = r[0]
    out = ['# %s' % r['full_name'], '']
    if r['description']:
        out += [r['description'], '']
    out += ['- Star：%s（采集快照 %s，非实时）' % (fmt_num(r['stars']), (r['fetched_at'] or '')[:10]),
            '- Fork：%s · Watcher：%s · Open issue：%s'
            % (fmt_num(r['forks']), fmt_num(r['watchers']), fmt_num(r['open_issues'])),
            '- 语言：%s · 许可：%s' % (r['language'] or '未标', r['license'] or '无'),
            '- 创建：%s · 最后推送：%s' % ((r['created_at'] or '')[:10], (r['pushed_at'] or '')[:10]),
            '- 仓库体积：%s KB' % fmt_num(r['size']),
            '- 归档：%s · Fork 自他人：%s' % ('是' if r['is_archived'] else '否',
                                            '是' if r['is_fork'] else '否')]
    if r['topics']:
        try:
            out.append('- Topics：' + '、'.join(json.loads(r['topics'])))
        except (ValueError, TypeError):
            pass
    if r['homepage']:
        out.append('- 官网：%s' % r['homepage'])
    out += ['', '仓库地址：%s' % r['html_url'],
            '', '采集口径：%s（%s）' % (r['query'], r['query_text'])]
    return '\n'.join(out)


_CHART_TABLES = {'ios': ('appstore_charts', 'App Store'),
                 'play': ('play_charts', 'Google Play')}


def _t_search_store_charts(a, data, brand, origin, libs):
    """应用商店榜单快照（collector 自采）。"""
    store = (a.get('store') or '').strip().lower()
    if store and store not in _CHART_TABLES:
        return 'store 只能是 ios（App Store）或 play（Google Play），收到「%s」。' % store
    tables = [_CHART_TABLES[store]] if store in _CHART_TABLES else list(_CHART_TABLES.values())
    limit = int(a.get('limit') or 10)
    chart = (a.get('chart') or '').strip()
    date = (a.get('date') or '').strip()
    app_id = (a.get('app_id') or '').strip()
    out, total, shown = [], 0, 0
    for tbl, label in tables:
        if not libs or not libs.has(tbl):
            continue
        where, args = [], []
        if chart:
            where.append('chart = ?')
            args.append(chart)
        if date:
            where.append('date = ?')
            args.append(date)
        if app_id:
            where.append('app_id = ?')
            args.append(app_id)
        sql = 'SELECT * FROM %s' % tbl
        if where:
            sql += ' WHERE ' + ' AND '.join(where)
        sql += ' ORDER BY date DESC, chart, rank'
        try:
            rows = libs.q(sql, tuple(args))
        except Exception as e:  # noqa: BLE001
            out.append('%s 榜单查询失败：%s' % (label, e))
            continue
        if not rows:
            continue
        total += len(rows)
        # 不传 date 时取最新一天，避免把多天的快照混在一起看不出名次
        if not date:
            latest = rows[0]['date']
            rows = [r for r in rows if r['date'] == latest]
        shown += len(rows)
        out.append('## %s · %s' % (label, rows[0]['date']))
        out.append('')
        for r in rows[:limit]:
            extra = ''
            if tbl == 'appstore_charts':
                extra = ' · %s · %s' % (r['category'] or '–', r['developer'] or '–')
            out.append('%s #%d  %s  (%s)%s'
                       % (r['chart'], r['rank'], r['name'] or r['app_id'], r['app_id'], extra))
        out.append('')
    if not out:
        return _no_self() if not libs or not libs.has('appstore_charts') else '没有匹配的榜单记录。'
    head = '应用商店榜单快照（自采）· 命中 %d 条' % total
    if not date and shown != total:
        head += ' · 最新一天 %d 条（传 date 看历史）' % shown
    return head + '\n\n' + '\n'.join(out).rstrip()


def _t_search_meta_ads(a, data, brand, origin, libs):
    """Meta 广告资料库公开搜索结果（collector 自采）。"""
    if libs is None or not libs.has('meta_ads'):
        return _no_self()
    limit = int(a.get('limit') or 10)
    where, args = [], []
    if a.get('advertiser'):
        where.append('lower(advertiser) LIKE lower(?)')
        args.append('%%%s%%' % a['advertiser'])
    if a.get('days_min'):
        where.append('running_days >= ?')
        args.append(int(a['days_min']))
    sql = 'SELECT * FROM meta_ads'
    if where:
        sql += ' WHERE ' + ' AND '.join(where)
    sql += ' ORDER BY running_days DESC'
    try:
        rows = libs.q(sql, tuple(args))
    except Exception as e:  # noqa: BLE001
        return '查询失败：%s' % e
    q = (a.get('q') or '').strip()
    if q:
        try:
            rx = re.compile(q, re.I)
        except re.error as e:
            return '正则有误：%s' % e
        rows = [r for r in rows
                if rx.search(r['ad_copy'] or '') or rx.search(r['advertiser'] or '')
                or rx.search(r['landing_pages'] or '') or rx.search(r['query'] or '')]
    if not rows:
        return '没有匹配的广告。'
    page = rows[:limit]
    lines = ['Meta 广告资料库（自采，公开搜索页）· 共 %d 条 · 连投天数是采集当时的值'
             % len(rows),
             # 口径必须写在结果里：这个库只收「广告主主页与搜索词对得上」的广告，
             # 蹭词竞品广告在采集时已剔除（明细见 data/raw/self/meta_rejected.json）。
             # 不写清楚的话，agent 会把「Meta 上搜 Duolingo 的广告」理解成全量。
             '口径：只收广告主主页与搜索词对得上的广告；蹭词竞品已在采集时剔除。',
             '']
    for i, r in enumerate(page, 1):
        # 合作广告（"Dropbox with xxx"）的投放主体仍是品牌自己，但素材是网红做的，
        # 标出来免得 agent 当成品牌自投的官方素材。
        coop = ' · 合作广告' if ' with ' in (r['advertiser'] or '') else ''
        lines.append('%d. %s — 连投 %s 天 · %s · %s%s'
                     % (i, r['advertiser'] or '未知广告主', r['running_days'] or '–',
                        r['status'] or '–', r['media_type'] or '–', coop))
        if r['ad_copy']:
            try:
                cp = json.loads(r['ad_copy'])
                if isinstance(cp, list):
                    cp = ' / '.join(str(x) for x in cp if x)
                lines.append('   文案：%s' % str(cp)[:260])
            except (ValueError, TypeError):
                lines.append('   文案：%s' % str(r['ad_copy'])[:260])
        if r['landing_pages']:
            try:
                lp = json.loads(r['landing_pages'])
                if isinstance(lp, list) and lp:
                    lines.append('   落地页：%s' % str(lp[0])[:160])
            except (ValueError, TypeError):
                pass
        if r['page_url']:
            lines.append('   广告主主页：%s' % r['page_url'])
        lines.append('   %s' % r['detail_url'])
    return '\n'.join(lines)


# ------------------------------------------------------------------ 榜单库（imp_md.py）

def _no_md():
    return ('榜单库未接入（数据库缺 ext_products / web_products 等表）。'
            '先跑 python3 scripts/imp_md.py 导入 data/raw/md/ 下的榜单 md。')


GRADES = ('S', 'A', 'B', 'C', 'D', 'E')
GRADE_ZH = {
    'S': '现在就值得动手', 'A': '值得跟，有一两处要赌', 'B': '可以试，有明显短板',
    'C': '能学到东西，跟进不太划算', 'D': '了解一下就行', 'E': '别碰',
}


def _grade_note(grade):
    return '%s（%s）' % (grade, GRADE_ZH.get(grade, ''))


def _regex_filter(rows, q, fields):
    """按正则过滤。q 为空则原样返回。

    用 Python 侧正则而不是 SQL LIKE：用户传的可能是正则，LIKE 会当字面量漏结果
    （与 libs_layer.grep 同一个坑）。
    """
    q = (q or '').strip()
    if not q:
        return rows
    try:
        rx = re.compile(q, re.I)
    except re.error as e:
        return None, '正则有误：%s' % e
    return [r for r in rows if any(r[f] and rx.search(r[f]) for f in fields)]


def _tags_of(r):
    try:
        v = json.loads(r['tags'] or '[]')
        return v if isinstance(v, list) else []
    except (ValueError, TypeError):
        return []


def _grade_dist(libs, table):
    """某张榜单表的实际等级分布，形如「S 5 / A 7 / B 24」。取不到就返回空 dict。"""
    try:
        rows = libs.q('SELECT grade, COUNT(*) AS n FROM %s GROUP BY grade' % table, ())
    except Exception:  # noqa: BLE001
        return {}
    return {r['grade']: r['n'] for r in rows if r['grade']}


def _md_empty(libs, table, noun, grade=None, extra=''):
    """榜单工具的空结果提示。

    只说「没有匹配的 X」会让人以为整张榜是空的 —— 实际最常见的原因是筛了本榜
    不存在的等级（比如 Chrome 插件榜最高只到 A，筛 S 必然 0 条）。所以带上真实
    等级分布，让 agent 能直接改参数重试，而不是回一句「没找到」。
    """
    d = _grade_dist(libs, table)
    if not d:
        return ('没有匹配的%s。%s' % (noun, extra)).rstrip()
    dist = ' / '.join('%s %d' % (g, d[g]) for g in GRADES if g in d)
    if grade and grade not in d:
        return ('%s榜里没有 %s 级（本榜最高 %s）。实际等级分布：%s。%s'
                % (noun, grade, min(d, key=lambda g: GRADES.index(g) if g in GRADES else 99),
                   dist, extra)).rstrip()
    return ('没有匹配的%s。本榜等级分布：%s。%s' % (noun, dist, extra)).rstrip()


def _t_search_ext_products(a, data, brand, origin, libs):
    """Chrome 插件榜单（ext_index.md 导入）。"""
    if libs is None or not libs.has('ext_products'):
        return _no_md()
    grade = (a.get('grade') or '').strip().upper()
    if grade and grade not in GRADES:
        return 'grade 只能是 S / A / B / C / D / E，收到「%s」。' % a.get('grade')
    sort = a.get('sort') or 'rank'
    if sort not in ('rank', 'users', 'rating'):
        return 'sort 只能是 rank / users / rating，收到「%s」。' % sort
    tag = (a.get('tag') or '').strip()
    if tag and tag not in ('分发打法', '产品本身', '时机或平台事件', '靠资源', '没跑出来'):
        return ('tag 只能是 分发打法 / 产品本身 / 时机或平台事件 / 靠资源 / 没跑出来，'
                '收到「%s」。' % tag)

    where, args = [], []
    if grade:
        where.append('grade = ?')
        args.append(grade)
    if a.get('users_min'):
        where.append('users >= ?')
        args.append(int(a['users_min']))
    sql = 'SELECT * FROM ext_products'
    if where:
        sql += ' WHERE ' + ' AND '.join(where)
    order = {'rank': 'rank', 'users': 'users DESC, rank', 'rating': 'rating DESC, rank'}[sort]
    try:
        rows = libs.q(sql + ' ORDER BY ' + order, tuple(args))
    except Exception as e:  # noqa: BLE001
        return '查询失败：%s' % e

    res = _regex_filter(rows, a.get('q'), ('name', 'why', 'how_to_follow', 'author'))
    if isinstance(res, tuple):
        return res[1]
    rows = res
    if tag:
        rows = [r for r in rows if tag in _tags_of(r)]
    if not rows:
        return _md_empty(libs, 'ext_products', '插件', grade,
                         '去掉 grade / q / users_min / tag 再试。')

    limit = int(a.get('limit') or 10)
    offset = int(a.get('offset') or 0)
    page = rows[offset:offset + limit]
    if not page:
        # offset 越界：不能输出「第 N–N-1 条」这种自相矛盾的范围。
        return ('命中 %d 条，但 offset=%d 已经越过末尾（最后一页从 offset=%d 开始）。'
                % (len(rows), offset, max(0, ((len(rows) - 1) // limit) * limit)))
    out = ['Chrome 插件榜 · 命中 %d 条 · 第 %d–%d 条'
           % (len(rows), offset + 1, offset + len(page)),
           '评级含义：' + ' / '.join('%s=%s' % (g, GRADE_ZH[g]) for g in GRADES),
           '可见度：还没什么人知道 > 小圈子里在传 > 已公开（知道的人越少越有机会）',
           '']
    for r in page:
        tags = _tags_of(r)
        out.append('%d. [%s] %s' % (r['rank'], _grade_note(r['grade']), r['name']))
        meta = []
        if r['visibility']:
            meta.append(r['visibility'])
        if tags:
            meta.append(' / '.join(tags))
        out.append('   %s' % ' · '.join(meta))
        stat = []
        if r['author']:
            stat.append(r['author'])
        if r['users'] is not None:
            stat.append('%s 用户' % fmt_num(r['users']))
        if r['rating'] is not None:
            stat.append('评分 %.1f（%s）' % (r['rating'], fmt_num(r['rating_count'] or 0)))
        if stat:
            out.append('   %s' % ' · '.join(stat))
        if r['why']:
            out.append('   为什么涨：%s' % r['why'][:300])
        if r['how_to_follow']:
            out.append('   怎么跟：%s' % r['how_to_follow'][:300])
    if offset + len(page) < len(rows):
        out.append('')
        out.append('下一页 offset=%d' % (offset + limit))
    return '\n'.join(out)


def _t_search_web_products(a, data, brand, origin, libs):
    """在涨的网站榜单（web_index.md 导入）。"""
    if libs is None or not libs.has('web_products'):
        return _no_md()
    grade = (a.get('grade') or '').strip().upper()
    if grade and grade not in GRADES:
        return 'grade 只能是 S / A / B / C / D / E，收到「%s」。' % a.get('grade')
    sort = a.get('sort') or 'rank'
    if sort not in ('rank', 'rank_now', 'climb'):
        return 'sort 只能是 rank / rank_now / climb，收到「%s」。' % sort
    tag = (a.get('tag') or '').strip()
    if tag and tag not in ('分发打法', '产品本身', '时机或平台事件', '靠资源', '没跑出来'):
        return ('tag 只能是 分发打法 / 产品本身 / 时机或平台事件 / 靠资源 / 没跑出来，'
                '收到「%s」。' % tag)

    where, args = [], []
    if grade:
        where.append('grade = ?')
        args.append(grade)
    sql = 'SELECT * FROM web_products'
    if where:
        sql += ' WHERE ' + ' AND '.join(where)
    try:
        rows = libs.q(sql + ' ORDER BY rank', tuple(args))
    except Exception as e:  # noqa: BLE001
        return '查询失败：%s' % e

    res = _regex_filter(rows, a.get('q'), ('name', 'domain', 'why', 'how_to_follow'))
    if isinstance(res, tuple):
        return res[1]
    rows = res
    if tag:
        rows = [r for r in rows if tag in _tags_of(r)]
    if not rows:
        return _md_empty(libs, 'web_products', '网站', grade,
                         '去掉 grade / q / tag 再试。')

    if sort == 'rank_now':
        rows.sort(key=lambda r: (r['rank_now'] is None, r['rank_now'] or 0))
    elif sort == 'climb':
        # 爬升幅度 = 90 天前排名 - 现在排名。rank_before 为 NULL（"前 100 万外"）
        # 的排到最后 —— 它们爬升幅度算不出来，不能当成 0 混在前面。
        def _climb(r):
            if r['rank_before'] is None or r['rank_now'] is None:
                return (1, 0)
            return (0, -(r['rank_before'] - r['rank_now']))
        rows.sort(key=_climb)

    limit = int(a.get('limit') or 10)
    offset = int(a.get('offset') or 0)
    page = rows[offset:offset + limit]
    if not page:
        return ('命中 %d 条，但 offset=%d 已经越过末尾（最后一页从 offset=%d 开始）。'
                % (len(rows), offset, max(0, ((len(rows) - 1) // limit) * limit)))
    out = ['在涨的网站榜 · 命中 %d 条 · 第 %d–%d 条'
           % (len(rows), offset + 1, offset + len(page)),
           '评级含义：' + ' / '.join('%s=%s' % (g, GRADE_ZH[g]) for g in GRADES),
           '排名是 Tranco 全球排名，数字越小越靠前；「90 天前」为 NULL 表示当时在前 100 万名以外。',
           '']
    for r in page:
        tags = _tags_of(r)
        out.append('%d. [%s] %s（%s）' % (r['rank'], _grade_note(r['grade']), r['name'],
                                        r['domain'] or '域名未知'))
        meta = []
        if r['visibility']:
            meta.append(r['visibility'])
        if tags:
            meta.append(' / '.join(tags))
        out.append('   %s' % ' · '.join(meta))
        if r['rank_now'] is not None:
            before = ('%s' % fmt_num(r['rank_before'])) if r['rank_before'] else '前 100 万名外'
            climb = ''
            if r['rank_before'] and r['rank_now'] and r['rank_before'] > r['rank_now']:
                climb = '（爬升 %s 位）' % fmt_num(r['rank_before'] - r['rank_now'])
            out.append('   全球排名 %s · 90 天前 %s%s'
                       % (fmt_num(r['rank_now']), before, climb))
        if r['why']:
            out.append('   为什么涨：%s' % r['why'][:300])
        if r['how_to_follow']:
            out.append('   怎么跟：%s' % r['how_to_follow'][:300])
    if offset + len(page) < len(rows):
        out.append('')
        out.append('下一页 offset=%d' % (offset + limit))
    return '\n'.join(out)


def _t_search_hot_products(a, data, brand, origin, libs):
    """爆款单品榜（hot_index.md 导入）。"""
    if libs is None or not libs.has('hot_products'):
        return _no_md()
    basis = (a.get('rev_basis') or '').strip()
    if basis and basis not in ('实收', '估'):
        return 'rev_basis 只能是 实收 / 估，收到「%s」。' % a.get('rev_basis')

    where, args = [], []
    if basis:
        where.append('rev_basis = ?')
        args.append(basis)
    if not a.get('include_off_chart'):
        where.append('off_chart = 0')
    sql = 'SELECT * FROM hot_products'
    if where:
        sql += ' WHERE ' + ' AND '.join(where)
    try:
        rows = libs.q(sql + ' ORDER BY rank', tuple(args))
    except Exception as e:  # noqa: BLE001
        return '查询失败：%s' % e

    res = _regex_filter(rows, a.get('q'), ('name', 'summary', 'reason'))
    if isinstance(res, tuple):
        return res[1]
    rows = res
    if not rows:
        return _md_empty(libs, 'hot_products', '单品', None,
                         '默认只收在榜单品；想看下榜的传 include_off_chart=true。')

    limit = int(a.get('limit') or 10)
    page = rows[:limit]
    out = ['爆款单品榜 · 命中 %d 条 · 第 1–%d 条' % (len(rows), len(page)),
           '口径：实收 = 支付平台校验过的真实流水；估 = 第三方按下载 / 排名推算。'
           '两者不能混着排序，也不该当成同一个精度。',
           '']
    for r in page:
        out.append('%d. %s — %s/月（%s）%s'
                   % (r['rank'], r['name'], r['rev_text'] or '未知',
                      r['rev_basis'] or '口径未知',
                      ' · 已下榜' if r['off_chart'] else ''))
        if r['rev_note']:
            out.append('   备注：%s' % r['rev_note'])
        if r['summary']:
            out.append('   是什么：%s' % r['summary'][:240])
        if r['reason']:
            out.append('   为什么赚：%s' % r['reason'][:300])
    if len(rows) > limit:
        out.append('')
        out.append('还有 %d 条没显示（limit=%d）。' % (len(rows) - limit, limit))
    return '\n'.join(out)


def _t_search_directions(a, data, brand, origin, libs):
    """全部方向榜（m_index.md 导入）。"""
    if libs is None or not libs.has('directions'):
        return _no_md()
    grade = (a.get('grade') or '').strip().upper()
    if grade and grade not in GRADES:
        return 'grade 只能是 S / A / B / C / D / E，收到「%s」。' % a.get('grade')
    basis = (a.get('rev_basis') or '').strip()
    if basis and basis not in ('实收', '估', '粗估'):
        return 'rev_basis 只能是 实收 / 估 / 粗估，收到「%s」。' % a.get('rev_basis')
    sort = a.get('sort') or 'grade'
    if sort not in ('grade', 'rev'):
        return 'sort 只能是 grade / rev，收到「%s」。' % sort

    where, args = [], []
    if grade:
        where.append('grade = ?')
        args.append(grade)
    if basis:
        where.append('rev_basis = ?')
        args.append(basis)
    if a.get('rev_min'):
        where.append('rev_usd >= ?')
        args.append(float(a['rev_min']))
    sql = 'SELECT * FROM directions'
    if where:
        sql += ' WHERE ' + ' AND '.join(where)
    try:
        rows = libs.q(sql, tuple(args))
    except Exception as e:  # noqa: BLE001
        return '查询失败：%s' % e

    res = _regex_filter(rows, a.get('q'), ('title',))
    if isinstance(res, tuple):
        return res[1]
    rows = res
    if not rows:
        return _md_empty(libs, 'directions', '方向', grade,
                         '去掉 grade / rev_basis / rev_min / q 再试。')

    if sort == 'rev':
        # 按收入排时把「估不出」和「开源星数」排到最后 —— 它们没有可比金额，
        # 混进前面会让人以为 0 收入排在最前是「最差」。
        rows.sort(key=lambda r: (r['rev_usd'] is None, -(r['rev_usd'] or 0)))
    else:
        rows.sort(key=lambda r: (GRADES.index(r['grade']) if r['grade'] in GRADES else 99,
                                 r['rank']))

    limit = int(a.get('limit') or 10)
    offset = int(a.get('offset') or 0)
    page = rows[offset:offset + limit]
    if not page:
        return ('命中 %d 条，但 offset=%d 已经越过末尾（最后一页从 offset=%d 开始）。'
                % (len(rows), offset, max(0, ((len(rows) - 1) // limit) * limit)))
    out = ['全部方向榜 · 命中 %d 条 · 第 %d–%d 条'
           % (len(rows), offset + 1, offset + len(page)),
           '⚠️ 这批方向已停止更新，评级和数字停在 2026-11-12。现在每天更新的是市场动态和打法。',
           '口径：实收 = 支付平台校验；估 / 粗估 = 第三方推算，精度依次降低。'
           '开源项目那几条给的是 GitHub star 数，不是收入。',
           '']
    for r in page:
        head = '%s.%d [%s] %s' % (r['grade'], r['rank'],
                                  '%s · %s' % (r['grade'], r['grade_label']),
                                  r['title'][:200])
        if r['updated_on']:
            head += '（%s 更新）' % r['updated_on']
        out.append(head)
        if r['metric_type'] == 'revenue':
            out.append('   %s/月（%s）' % (r['metric_text'], r['rev_basis'] or '口径未知'))
        elif r['metric_type'] == 'stars':
            out.append('   %s（开源项目，看 star 不看钱）' % r['metric_text'])
        else:
            out.append('   收入估不出')
    if offset + len(page) < len(rows):
        out.append('')
        out.append('下一页 offset=%d' % (offset + limit))
    return '\n'.join(out)


# ------------------------------------------------------------------ 需 Key

READONLY_BAD = ('insert', 'update', 'delete', 'drop', 'alter', 'attach', 'create',
                'replace', 'pragma', 'vacuum', 'reindex')


def _t_query_sql(a, data, brand, origin, libs):
    sql = (a.get('sql') or '').strip().rstrip(';')
    if not sql:
        return '缺参数：sql。'
    low = re.sub(r'\s+', ' ', sql.lower())
    if not low.startswith('select') and not low.startswith('with'):
        return '只允许只读 SELECT / WITH 查询。'
    if any(re.search(r'\b%s\b' % k, low) for k in READONLY_BAD):
        return '只允许只读查询：检测到写操作关键字。'
    try:
        rows = data.q(sql)
    except Exception as e:  # noqa: BLE001
        return 'SQL 报错：%s' % e
    if not rows:
        return '查询成功，0 行。'
    cols = list(rows[0].keys())
    out = [' | '.join(cols), ' | '.join(['---'] * len(cols))]
    for r in rows[:200]:
        out.append(' | '.join(str(r[c]) if r[c] is not None else '' for c in cols))
    out.append('\n共 %d 行%s。' % (len(rows), '（显示前 200）' if len(rows) > 200 else ''))
    return '\n'.join(out)


def _t_research_app(a, data, brand, origin, libs):
    key = a.get('key')
    if not key:
        return '缺参数：key。'
    d = data.app(key)
    if not d:
        return '没找到 %s。' % key
    out = [fmt_app(d, origin, full=True, research=True)]
    if libs is None:
        return '\n'.join(out)
    fl = libs.get_flow(d['key'])
    if fl:
        out += ['', '## 引导与付费墙（真机逐屏）', '',
                '%d 屏 · 付费墙在第 %s 屏 · 定价 %s · 特征 %s'
                % (fl['screen_count'], fl['main_paywall'] or '–', fl['pricing'] or '未标注',
                   '、'.join(k for k, v in fl['flags'].items() if v) or '无')]
        for s in fl['screens'][:8]:
            out.append('- 屏%d [%s] %s' % (s['idx'], s['stage'], (s['title'] or '')[:60]))
        if fl.get('backlash_quote'):
            out.append('\n差评反噬 %.1f%%：「%s」' % (fl['backlash_pct'] or 0,
                                                fl['backlash_quote'][:200]))
    aso = libs.get_aso(d.get('app_id') or '')
    if aso:
        out += ['', '## 商店页（ASO）', '',
                '标题「%s」(%d 字符) · 副标题「%s」(%d 字符) · %d 张截图 · 色调 %s'
                % (aso['title'], aso['tl'] or 0, aso['sub'] or '', aso['sl'] or 0,
                   aso['scnt'] or 0, aso['tone'] or '–')]
        if aso.get('one'):
            out.append(aso['one'][:300])
        if aso['plays']:
            out.append('用的打法：%s' % '、'.join(aso['plays']))
    ads = libs.search_ads(q=d['name'], limit=5)
    if ads['items']:
        out += ['', '## 在投广告（%d 条）' % ads['total'], '']
        for ad in ads['items']:
            out.append('- 连投 %s 天 · %s 秒 · 打法 %s：%s'
                       % (ad['days'], ad['dur'], '、'.join(ad['plays']), (ad['one'] or '')[:120]))
    return '\n'.join(out)


def _t_compare_apps(a, data, brand, origin, libs):
    keys = a.get('keys') or []
    if not keys:
        return '缺参数：keys。'
    ds = [data.app(k) for k in keys[:5]]
    ds = [d for d in ds if d]
    if not ds:
        return '没找到这些 App。'
    out = ['# 竞品对比（%d 款）' % len(ds), '',
           '| App | 月入 | 评分 | 评价数 | 上架天数 | 品类 | 开发者 |',
           '| --- | --- | --- | --- | --- | --- | --- |']
    for d in ds:
        out.append('| %s | %s | %s | %s | %s | %s | %s |'
                   % (d['name'], fmt_money(d.get('rev')), d.get('rating'),
                      fmt_num(d.get('ratings')), d.get('age_days'), d.get('category') or '',
                      d.get('developer') or ''))
    if libs is not None:
        rows = []
        for d in ds:
            f = libs.get_flow(d['key'])
            if f:
                rows.append((d['name'], f))
        if rows:
            out += ['', '## 付费墙对比', '',
                    '| App | 屏数 | 付费墙位置 | 定价 | 差评反噬 |', '| --- | --- | --- | --- | --- |']
            for name, f in rows:
                out.append('| %s | %s | 第 %s 屏 | %s | %s |'
                           % (name, f['screen_count'], f['main_paywall'] or '–',
                              f['pricing'] or '未标注',
                              ('%.1f%%' % f['backlash_pct']) if f.get('backlash_pct') else '–'))
    out.append('')
    for d in ds:
        out.append('## %s' % d['name'])
        if d.get('what'):
            out.append('定位：%s' % d['what'])
        out.append('详情 %s/appdb/#app/%s' % (origin, d['key']))
    return '\n'.join(out)


def _t_get_reviews(a, data, brand, origin, libs):
    key = a.get('key')
    if not key:
        return '缺参数：key。'
    d = data.app(key)
    if not d:
        return '没找到 %s。' % key
    out = ['# %s 的差评结构' % d['name'], '',
           '评分 %s（%s 条，近 30 天新增 %s）· 收入区间 %s – %s'
           % (d.get('rating'), fmt_num(d.get('ratings')), fmt_num(d.get('ratings_new_30d')),
              fmt_money(d.get('rev_lo')), fmt_money(d.get('rev_hi'))), '']
    fl = libs.get_flow(d['key']) if libs is not None else None
    if fl and fl.get('reviews_total'):
        neg = fl['reviews_neg'] or 0
        pay = fl['reviews_pay_neg'] or 0
        out += ['## 差评分布', '',
                '- 总评论：%s' % fmt_num(fl['reviews_total']),
                '- 差评：%s（占 %.1f%%）' % (fmt_num(neg),
                                       100.0 * neg / max(fl['reviews_total'], 1)),
                '- 其中和付费有关：%s（占差评 %.0f%%）' % (fmt_num(pay),
                                                 100.0 * pay / max(neg, 1)),
                '- 反噬比例：%.1f%%' % (fl['backlash_pct'] or 0), '']
        if fl.get('backlash_quote'):
            out += ['## 最有代表性的差评原话', '', '> %s' % fl['backlash_quote'], '']
        out.append('（完整评论文本需要评论库；当前收录的是差评结构与代表性原话。）')
    else:
        out.append('这款还没有评论结构数据（只有进入引导拆解库的 App 才有）。')
        out.append('用 list_apps(sort="rating") 找评分低的，或用 search_flows() 看有拆解的。')
    if d.get('why'):
        out.append('\n调研结论：%s' % d['why'])
    out.append('详情 %s/appdb/#app/%s' % (origin, d['key']))
    return '\n'.join(out)


def _t_publish_board(a, data, brand, origin, libs):
    keys = a.get('keys') or []
    if not keys:
        return '缺参数：keys。'
    items = [data.app(k) for k in keys[:50]]
    items = [d for d in items if d]
    if not items:
        return '没找到这些 App。'
    import secrets
    bid = ''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789')
                  for _ in range(8))
    out = ['# 选品清单：%s（%d 条）' % (a.get('title') or '选品清单', len(items)), '']
    for i, d in enumerate(items, 1):
        out.append('%d. %s — %s · %s'
                   % (i, d['name'], fmt_money(d.get('rev')), d.get('what') or d.get('category') or ''))
    out.append('\n清单页：%s/appdb/#b/%s' % (origin, bid))
    return '\n'.join(out)


# ------------------------------------------------------------------ 注册表

_DISPATCH = {
    'list_waves': _t_list_waves,
    'get_wave': _t_get_wave,
    'list_early_apps': _t_list_early_apps,
    'search_apps': _t_search_apps,
    'list_apps': _t_list_apps,
    'get_app': _t_get_app,
    'feed': _t_feed,
    'plays': _t_plays,
    'search_flows': _t_search_flows,
    'get_flow': _t_get_flow,
    'flow_stats': _t_flow_stats,
    'search_styles': _t_search_styles,
    'get_style': _t_get_style,
    'search_motions': _t_search_motions,
    'get_motion': _t_get_motion,
    'search_ad_plays': _t_search_ad_plays,
    'get_ad_teardown': _t_get_ad_teardown,
    'ad_anti_patterns': _t_ad_anti_patterns,
    'search_aso_patterns': _t_search_aso_patterns,
    'get_aso_teardown': _t_get_aso_teardown,
    'search_preflight': _t_search_preflight,
    'search_brands': _t_search_brands,
    'get_brand': _t_get_brand,
    'search_design_skills': _t_search_design_skills,
    'ask_anything': _t_ask_anything,
    'check_aso_keywords': _t_check_aso_keywords,
    'libs_overview': _t_libs_overview,
    'search_github': _t_search_github,
    'get_github_repo': _t_get_github_repo,
    'search_store_charts': _t_search_store_charts,
    'search_meta_ads': _t_search_meta_ads,
    'search_ext_products': _t_search_ext_products,
    'search_web_products': _t_search_web_products,
    'search_hot_products': _t_search_hot_products,
    'search_directions': _t_search_directions,
    'query_sql': _t_query_sql,
    'research_app': _t_research_app,
    'compare_apps': _t_compare_apps,
    'get_reviews': _t_get_reviews,
    'publish_board': _t_publish_board,
}
