#!/usr/bin/env python3
"""产出 skill 承诺的静态索引资源（index.tsv / 卡片包 / 精简 JSON）。

为什么需要：`skill/skills/pickstack/references/` 里 flows.md / motion.md /
design.md / design-skills.md 的 Step 1 全是「先 curl 一份紧凑索引」，但站点从未产出
这些文件 —— 装上 skill 后这四条 track 第一步就 404。本脚本从库里生成它们。

产出（都写进 dist/，随静态站一起部署）：
  motion/index.tsv              100 条动效，10 列（skill 里写明的列）
  flows/index.tsv               166 款流程，含 backlash_pct / pricing / flags
  styles/index.tsv              N 套风格，10 列 visual-DNA
  skills/data/skills-cards.tar.gz  cards/<slug>.md + index.tsv + excluded.md
  en/ads/ads_814_index.json     814 条广告精简索引
  en/aso/aso_1000_slim.json     1000 款商店页精简索引

两个必须说明的口径问题（不要当成 bug 修掉）：
  1. **styles 的 tier / skeleton / mood / material / reskin_fits 库里没有**。
     原站这些字段在它自己的索引里，我们抓的时候只抓了 DESIGN.md 正文。
     这里从 DESIGN.md 正文启发式推导（关键词计数选 skeleton、colors 里有没有
     dark/light 判 variants、accent 色判 accent、fontFamily 判 typeface）。
     tier 无法推导 —— 一律给 `A`，并在文件头注明。
  2. **design_skills 的 743 条里只有 8 条 badge=暂不推荐**，而 skill 文案说的是
     「723 卡片 + 20 条 excluded」。库里没有那 20 条的独立清单，所以这里
     excluded.md 只列实际标了「暂不推荐」的 8 条，index.tsv 只收 735 条。
     skill 文案里的 723/20 是原站口径，与本库不符，需要改文案（见 README）。

用法：python3 scripts/build_indexes.py [--check]
"""
import argparse
import io
import json
import os
import re
import sqlite3
import sys
import tarfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
from brand import INSTALL  # noqa: E402

DB = os.path.join(ROOT, 'data', INSTALL['db_name'] + '.db')
DIST = os.path.join(ROOT, 'dist')
ORIGIN = 'https://pickstack-web.hh7516428.workers.dev'

# ------------------------------------------------------------------ styles
# design.md 里列的 8 个 UI 骨架。按关键词计数投票，命中词表来自各骨架的视觉特征。
SKELETON_KW = {
    'hero-metric': ['gauge', 'ring', 'kpi', 'hero figure', 'big number', 'metric card',
                    'progress ring', 'stat hero', 'dial gauge'],
    'editorial-list': ['list', 'reading', 'journal', 'article', 'feed', 'note', 'essay',
                       'byline', 'headline', 'serif'],
    'visual-grid': ['grid', 'gallery', 'thumbnail', 'cover', 'album', 'masonry',
                    'staggered', 'two-column', 'card grid'],
    'tactile-tool': ['dial', 'knob', 'slider', 'toggle', 'calculator', 'hardware',
                     'switch', 'lever', 'bezel', 'physical'],
    'atmosphere-media': ['full-bleed', 'artwork', 'ambient', 'player', 'gradient',
                         'blur', 'waveform', 'bokeh', 'atmosphere'],
    'timeline-tracker': ['calendar', 'streak', 'timeline', 'schedule', 'daily',
                         'habit', 'log', 'date', 'countdown'],
    'playful-guide': ['mascot', 'sticker', 'character', 'illustration', 'playful',
                      'badge', 'confetti', 'sparkle', 'bouncy'],
    'data-console': ['dashboard', 'chart', 'bar', 'candlestick', 'table', 'dense',
                     'console', 'ticker', 'sparkline', 'multi-metric'],
}
MOOD_KW = {
    'cold-precise': ['precise', 'calibrated', 'instrument', 'lab', 'cold', 'clinical'],
    'calm-airy': ['calm', 'airy', 'whitespace', 'quiet', 'unhurried', 'weightless'],
    'editorial': ['editorial', 'magazine', 'print', 'type is the interface', 'headline'],
    'playful': ['playful', 'cheerful', 'bouncy', 'storybook', 'friendly', 'silly'],
    'tactile': ['tactile', 'physical', 'hardware', 'weight', 'mechanical', 'nostalgic'],
    'loud': ['loud', 'bold', 'poster', 'punchy', 'kinetic', 'high-energy'],
}
MATERIAL_KW = {
    'glass': ['glass', 'blur', 'frosted', 'translucent', 'refractive'],
    'paper': ['paper', 'newsprint', 'stock', 'uncoated', 'print'],
    'metal': ['brass', 'metal', 'steel', 'chrome', 'aluminium', 'bezel'],
    'matte': ['matte', 'flat', 'no shadow', 'hairline'],
    'glow': ['glow', 'neon', 'phosphor', 'luminous', 'emissive'],
    'soft': ['soft shadow', 'elevat', 'cushion', 'plush', 'rounded'],
}
RESKIN_KW = {
    'finance': ['cash', 'budget', 'expense', 'ledger', 'portfolio', 'money', 'revenue'],
    'health': ['sleep', 'heart', 'glucose', 'fitness', 'workout', 'calorie', 'meditat'],
    'media': ['video', 'music', 'audio', 'podcast', 'photo', 'camera', 'player'],
    'productivity': ['task', 'todo', 'note', 'calendar', 'reminder', 'habit'],
    'commerce': ['shop', 'cart', 'product', 'price', 'order', 'checkout'],
    'social': ['chat', 'message', 'friend', 'feed', 'profile', 'community'],
    'travel': ['map', 'trip', 'flight', 'hotel', 'route', 'itinerary'],
}


def _vote(body, table, default):
    low = body.lower()
    best, score = default, 0
    for key, words in table.items():
        s = sum(low.count(w) for w in words)
        if s > score:
            best, score = key, s
    return best if score >= 2 else default


def _style_row(r):
    body = r['body'] or ''
    try:
        colors = json.loads(r['colors'] or '{}')
    except ValueError:
        colors = {}
    try:
        typo = json.loads(r['typography'] or '{}')
    except ValueError:
        typo = {}
    # 库里 18 套的 typography 是空对象，1 套（scarlet-dock）是纯字符串
    # （"# all SF Pro (Chinese: PingFang SC)"）—— 原站那批的 frontmatter 写法不统一。
    if not isinstance(typo, dict):
        typo = {}
    has_dark = 'dark' in colors
    has_light = 'light' in colors
    variants = 'light+dark' if (has_dark and has_light) else ('dark' if has_dark else 'light')
    accent = colors.get('accent') or colors.get('primary') or ''
    fam = ''
    for role in ('display', 'title', 'body'):
        v = typo.get(role)
        if isinstance(v, dict) and v.get('fontFamily'):
            fam = str(v['fontFamily'])
            break
    if not fam:
        # typography 缺结构时从正文里捞字体名（scarlet-dock 那类）
        m = re.search(r'\b(SF Pro[A-Za-z ]*|PingFang SC|Inter|Roboto|Georgia|'
                      r'SF Mono|JetBrains Mono|DIN[A-Za-z ]*|Helvetica[A-Za-z ]*)\b',
                      body)
        fam = m.group(1).strip() if m else ''
    return {
        'slug': r['slug'],
        'tier': 'A',            # 库里没有 craft tier，无法推导
        'mode': 'dark' if variants == 'dark' else 'light',
        'variants': variants,
        'accent': accent,
        'skeleton': _vote(body, SKELETON_KW, 'editorial-list'),
        'mood': _vote(body, MOOD_KW, 'calm-airy'),
        'material': _vote(body, MATERIAL_KW, 'matte'),
        'typeface': fam or '未标注',
        'reskin_fits': _vote(body, RESKIN_KW, 'productivity'),
    }


STYLE_COLS = ['slug', 'tier', 'mode', 'variants', 'accent', 'skeleton',
              'mood', 'material', 'typeface', 'reskin_fits']


def build_styles_tsv(cur):
    rows = [_style_row(r) for r in cur.execute('SELECT * FROM styles ORDER BY slug')]
    out = ['\t'.join(STYLE_COLS)]
    for r in rows:
        out.append('\t'.join(str(r[c]).replace('\t', ' ') for c in STYLE_COLS))
    return '\n'.join(out) + '\n', len(rows)


# ------------------------------------------------------------------ motion
MOTION_COLS = ['slug', 'tier', 'category', 'interactive', 'gesture', 'title',
               'en', 'stacks', 'swiftui_code', 'expo_code']


def build_motion_tsv(cur):
    rows = []
    for r in cur.execute('SELECT * FROM motions ORDER BY slug'):
        stacks = []
        if r['swiftui_code']:
            stacks.append('swiftui')
        if r['expo_code']:
            stacks.append('expo')
        play = r['play_url'] or ''
        # swiftui_code / expo_code 两列给的是**路径**，不是源码本身（skill 的 Step 2
        # 就是按这个路径去 curl 单文件）。库里存的是完整源码（SwiftUI 2.2 MB +
        # Expo 2.5 MB），直接写进 tsv 会让索引从 23 KB 涨到 4.6 MB —— 索引的意义
        # 正是「先看目录再按需取」，所以这里写路径，源码另存到 dist/motion/code/。
        rows.append([
            r['slug'], r['tier'] or 'essential', r['category'] or '',
            '1' if play else '0',
            _gesture(r),
            r['title'] or '', r['en'] or '',
            ','.join(stacks),
            '%s/motion/code/swiftui/%s.swift' % (ORIGIN, r['slug']) if r['swiftui_code'] else '',
            '%s/motion/code/expo/%s.tsx' % (ORIGIN, r['slug']) if r['expo_code'] else '',
        ])
    out = ['\t'.join(MOTION_COLS)]
    out += ['\t'.join(str(x).replace('\t', ' ') for x in row) for row in rows]
    return '\n'.join(out) + '\n', len(rows)


GESTURE_KW = [('drag', ['drag', 'swipe', 'pan', 'pull', 'fling', 'drawer']),
              ('hold', ['hold', 'long-press', 'long press', 'press and hold']),
              ('tap', ['tap', 'click', 'press', 'button', 'toggle']),
              ('ambient', ['ambient', 'idle', 'loop', 'breathing', 'orb', 'shader'])]


def _gesture(r):
    """库里没有 gesture 字段，从 tags / 标题 / 分类推。"""
    blob = ' '.join(filter(None, [r['tags'], r['title'], r['en'], r['category']])).lower()
    for name, words in GESTURE_KW:
        if any(w in blob for w in words):
            return name
    return 'ambient'


# ------------------------------------------------------------------ flows
def _flow_card_url(slug, raw):
    """card_url 有 43 条是完整的 stringers.io 绝对地址，123 条是站内相对路径。
    统一成站内绝对地址，否则 skill 拿到 43 条死链。"""
    if raw and raw.startswith('http'):
        return '%s/flows/cards/%s.md' % (ORIGIN, slug)
    return '%s%s' % (ORIGIN, raw or '/flows/cards/%s.md' % slug)


FLOW_COLS = ['slug', 'name', 'category', 'mrr_usd', 'main_paywall', 'backlash_pct',
             'screen_count', 'paywall_steps', 'exit_steps', 'flags', 'pricing',
             'card_url', 'rating', 'ratings']


def build_flows_tsv(cur):
    rows = []
    for r in cur.execute('SELECT * FROM flows ORDER BY rev DESC'):
        # flags 在库里是**全量布尔对象**（8 个键，false 的也占位），
        # 不是数组。只导出为 true 的，否则每行都挂着 8 个假标签，
        # skill 里「flags 含 exit_offer」的判断会永远命中。
        try:
            fobj = json.loads(r['flags'] or '{}')
        except ValueError:
            fobj = {}
        if isinstance(fobj, dict):
            flags = [k for k, v in fobj.items() if v]
        elif isinstance(fobj, list):
            flags = fobj
        else:
            flags = []
        # pricing 在库里是**字符串**（"$79.99/yr ($1.54/wk, 7-day free trial)"），
        # 不是对象 —— 63 款有值，103 款为空。paywall_steps / exit_steps 是 JSON 数组
        # （如 [4] 表示第 4 屏是付费墙），不是文本。
        pricing = r['pricing'] or ''
        try:
            pw = json.loads(r['paywall_steps'] or '[]')
        except ValueError:
            pw = [r['paywall_steps']] if r['paywall_steps'] else []
        try:
            ex_steps = json.loads(r['exit_steps'] or '[]')
        except ValueError:
            ex_steps = [r['exit_steps']] if r['exit_steps'] else []
        rows.append([
            r['slug'], r['name'] or r['short_name'] or '',
            r['category'] or '', r['rev'] or 0,
            r['main_paywall'] or '', r['backlash_pct'] if r['backlash_pct'] is not None else '',
            r['screen_count'] or '', ','.join(str(x) for x in pw),
            ','.join(str(x) for x in ex_steps),
            ','.join(str(f) for f in flags), pricing,
            _flow_card_url(r['slug'], r['card_url']), r['rating'] or '', r['ratings'] or '',
        ])
    out = ['\t'.join(FLOW_COLS)]
    out += ['\t'.join(str(x).replace('\t', ' ') for x in row) for row in rows]
    return '\n'.join(out) + '\n', len(rows)


# ------------------------------------------------------------------ skills
def build_skills_pack(cur):
    """cards/<slug>.md + index.tsv + excluded.md，打成 tar.gz。

    index.tsv 的列按 design-skills.md 里写的 `slug tier cat stars compare stack summary`。
    库里的 cat 是中文（UI / 平面 / 动效 / 视频），skill 文案要的是
    ui-app | ui-product | ui-web | motion | video | print —— 这里按 medium 重新映射，
    映射不出来的落到 ui-web。
    """
    cat_map = {'UI': 'ui-web', '平面': 'print', '动效': 'motion', '视频': 'video'}
    cards, index, excluded = {}, [], []
    for r in cur.execute('SELECT * FROM design_skills ORDER BY slug'):
        try:
            d = json.loads(r['raw'] or '{}')
        except ValueError:
            d = {}
        slug = r['slug']
        badge = d.get('badge') or ''
        if badge == '暂不推荐':
            excluded.append((slug, d))
            continue
        medium = d.get('medium') or []
        cat = cat_map.get(d.get('cat') or '', '')
        if not cat:
            cat = 'ui-app' if 'mobile' in medium else 'ui-web'
        if 'mobile' in medium and cat == 'ui-web':
            cat = 'ui-app'
        tier = 'S' if badge == '值得装' else ('A' if badge == '看场景备选' else 'B')
        stack = ','.join(medium) or 'web'
        summary = (d.get('oneliner') or d.get('verdict') or '')[:160]
        vibe = '、'.join(d.get('visual_vibe') or [])
        keywords = ' '.join(filter(None, [
            d.get('name'), d.get('native_name'), vibe,
            ' '.join(d.get('best_for') or []), ' '.join(medium),
        ]))
        # 卡片：skill 要求 `^- Keywords:` / `^- Stack:` / `^- License:` / `## Summary`
        lines = [
            '# %s' % (d.get('name') or slug),
            '',
            '- Slug: %s' % slug,
            '- Repo: %s' % (d.get('repo_url') or d.get('repo') or ''),
            '- Stars: %s' % (d.get('stars') or 0),
            '- Tier: %s' % tier,
            '- Cat: %s' % cat,
            '- Badge: %s' % badge,
            '- Stack: %s' % stack,
            '- Delivery: %s' % (d.get('delivery_mode') or ''),
            '- License: %s' % (d.get('license') or '未检出'),
            '- Install: %s' % (d.get('install_cmd') or ''),
            '- Keywords: %s' % keywords,
            '',
            '## Summary',
            '',
            d.get('title') or '',
            '',
            d.get('verdict') or d.get('oneliner') or '',
            '',
            '## Best for',
            '',
        ]
        lines += ['- %s' % x for x in (d.get('best_for') or ['（未记录）'])]
        lines += ['', '## Avoid', '']
        lines += ['- %s' % x for x in (d.get('avoid_when') or ['（未记录）'])]
        lines += ['', '## Zero-install prompt', '', d.get('zero_install_prompt') or '']
        cards[slug] = '\n'.join(lines) + '\n'
        index.append([slug, tier, cat, d.get('stars') or 0, badge, stack, summary])

    # Tier S→A→B，再按 stars 降序（skill 文案写明的排序）
    rank = {'S': 0, 'A': 1, 'B': 2}
    index.sort(key=lambda x: (rank.get(x[1], 9), -int(x[3] or 0)))
    tsv = ['\t'.join(['slug', 'tier', 'cat', 'stars', 'compare', 'stack', 'summary'])]
    tsv += ['\t'.join(str(x).replace('\t', ' ') for x in row) for row in index]

    ex = ['# 未通过实测、不建议安装的 Skill', '',
          '实测结论来自同一 brief 下「装 / 不装」的对照跑。共 %d 条。' % len(excluded), '']
    for slug, d in excluded:
        ex += ['## %s' % (d.get('name') or slug), '',
               '- Slug: %s' % slug,
               '- Repo: %s' % (d.get('repo_url') or ''),
               '- 实测结论: %s' % (d.get('verdict') or d.get('oneliner') or ''),
               '- 建议替代方向: %s' % '；'.join(d.get('best_for') or ['（未记录）']),
               '']

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as tf:
        def add(name, text):
            data = text.encode('utf-8')
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            ti.mtime = 1797465600     # 固定时间戳，保证可复现
            ti.mode = 0o644
            tf.addfile(ti, io.BytesIO(data))
        for slug, text in sorted(cards.items()):
            add('cards/%s.md' % slug, text)
        add('index.tsv', '\n'.join(tsv) + '\n')
        add('excluded.md', '\n'.join(ex) + '\n')
    return buf.getvalue(), len(cards), len(excluded)


# ------------------------------------------------------------------ ads / aso
def build_ads_json(cur):
    """814 条广告索引。

    顶层键必须是 `ads`（不是 items）：ads.md 里的筛选脚本写的是
    `json.load(...)['ads']`，键名错了 agent 拿到的是 KeyError。
    每条要带 `one`（一句话洞察），ads.md 的字段说明里列了它。
    """
    items = []
    for r in cur.execute('SELECT * FROM ads ORDER BY days DESC'):
        try:
            plays = json.loads(r['plays'] or '[]')
        except ValueError:
            plays = []
        items.append({
            'id': r['id'], 'app': r['app'], 'title': r['title'], 'cat': r['cat'],
            'days': r['days'], 'rev': r['rev'], 'dur': r['dur'], 'tier': r['tier'],
            'ip': r['ip'], 'jpg': r['jpg'], 'url': r['url'], 'one': r['one'],
            'plays': plays, 'report': r['report'],
        })
    return json.dumps({'total': len(items), 'ads': items},
                      ensure_ascii=False, separators=(',', ':')), len(items)


def build_aso_json(cur, full=False):
    """1000 款商店页索引。顶层键必须是 `apps`（aso.md 的脚本按它取）。

    slim 只带前 6 张截图（~1.6 MB，agent 检索用）；full 带全部截图
    （aso.md 提到约 2.9 MB，agent 要逐屏看图时用）。
    """
    items = []
    for r in cur.execute('SELECT * FROM aso_apps ORDER BY rev DESC'):
        try:
            thumbs = json.loads(r['thumbs'] or '[]')
        except ValueError:
            thumbs = []
        try:
            plays = json.loads(r['plays'] or '[]')
        except ValueError:
            plays = []
        items.append({
            'id': r['id'], 'title': r['title'], 'sub': r['sub'],
            'cat': r['cat'], 'dev': r['dev'], 'rev': r['rev'], 'dl': r['dl'],
            'age': r['age'], 'rat': r['rat'], 'ratn': r['ratn'],
            'scnt': r['scnt'], 'ico': r['ico'],
            'thumbs': thumbs if full else thumbs[:6],
            'tone': r['tone'], 'one': r['one'], 'plays': plays,
        })
    return json.dumps({'total': len(items), 'apps': items},
                      ensure_ascii=False, separators=(',', ':')), len(items)


# ------------------------------------------------------------------ main
def write(rel, content):
    p = os.path.join(DIST, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    mode = 'wb' if isinstance(content, bytes) else 'w'
    kw = {} if isinstance(content, bytes) else {'encoding': 'utf-8'}
    with open(p, mode, **kw) as f:
        f.write(content)
    size = len(content) if isinstance(content, bytes) else len(content.encode('utf-8'))
    print('  %-38s %8.1f KB' % (rel, size / 1024))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    args = ap.parse_args()

    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    print('生成 skill 承诺的静态索引：')
    tsv, n = build_styles_tsv(cur)
    print('  styles/index.tsv  %d 套（tier 一律 A —— 库里没有 craft tier）' % n)
    if not args.check:
        write('styles/index.tsv', tsv)

    tsv, n = build_motion_tsv(cur)
    print('  motion/index.tsv  %d 条' % n)
    if not args.check:
        write('motion/index.tsv', tsv)
    n_sw = n_ex2 = 0
    for r in cur.execute('SELECT slug, swiftui_code, expo_code FROM motions'):
        if r['swiftui_code']:
            write('motion/code/swiftui/%s.swift' % r['slug'], r['swiftui_code'])
            n_sw += 1
        if r['expo_code']:
            write('motion/code/expo/%s.tsx' % r['slug'], r['expo_code'])
            n_ex2 += 1
    print('  motion/code/  swiftui %d 份 + expo %d 份' % (n_sw, n_ex2))

    tsv, n = build_flows_tsv(cur)
    print('  flows/index.tsv   %d 款' % n)
    if not args.check:
        write('flows/index.tsv', tsv)

    blob, n_cards, n_ex = build_skills_pack(cur)
    print('  skills/data/skills-cards.tar.gz  %d 卡片 + %d excluded' % (n_cards, n_ex))
    if not args.check:
        write('skills/data/skills-cards.tar.gz', blob)
        # skills_index.md 还承诺了一份独立的 /skills/data/index.tsv（不想解包时直接取）。
        # 与 tar.gz 里那份同源，这里解出来另存一份，不重复生成。
        tf = tarfile.open(fileobj=io.BytesIO(blob), mode='r:gz')
        write('skills/data/index.tsv',
              tf.extractfile('index.tsv').read().decode('utf-8'))

    js, n = build_ads_json(cur)
    print('  ads/ads_814_index.json  %d 条' % n)
    if not args.check:
        write('ads/ads_814_index.json', js)

    js, n = build_aso_json(cur)
    print('  aso/aso_1000_slim.json  %d 款' % n)
    if not args.check:
        write('aso/aso_1000_slim.json', js)

    # aso.md 提到了「完整版 aso_1000_index.json 约 ~2.9MB」—— slim 只带前 6 张
    # 截图，agent 想看全屏就得抓完整版。之前没产出这份，skill 那句话就是死链。
    js, n = build_aso_json(cur, full=True)
    print('  aso/aso_1000_index.json %d 款（完整版）' % n)
    if not args.check:
        write('aso/aso_1000_index.json', js)

    con.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
