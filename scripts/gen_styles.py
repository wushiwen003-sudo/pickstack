#!/usr/bin/env python3
"""自研 DESIGN.md 生成器：用 Workers AI 批量产出移动端 UI 设计风格规范。

为什么需要：库里的 301 套 styles 是从原站抓来的（`scripts/fetch_libs.py`）。
本脚本不碰原站任何接口，完全自研产出同规格的 DESIGN.md，格式与消费方
（`build_libs.py` 的 frontmatter 解析、`libs_layer.get_style`、`/styles/` 页面）
完全兼容，所以换数据源不用改任何下游代码。

模型：`@cf/openai/gpt-oss-120b`（实测三个候选里唯一零填充语的，见 README 的选型记录）。
走 `cf ai run` 子进程，不直连 REST —— 认证在 cf 自己的 OAuth 存储里，本脚本不碰凭据。

用法：
  python3 scripts/gen_styles.py --group 暗黑仪表 --limit 4      # 单组小批
  python3 scripts/gen_styles.py --limit 60                      # 六组均衡
  python3 scripts/gen_styles.py --limit 300 --jobs 4            # 全量
  python3 scripts/gen_styles.py --check                         # 只校验已落盘的

落盘：data/raw/self/styles/<slug>.md（一个文件一套，天然幂等、可续跑）
索引：data/raw/self/styles_index.json（slug → {name, group, mode, brief, model}）

三个坑（都是实测踩出来的，代码里已处理）：
  1. gpt-oss-120b 是推理模型，reasoning 会吃掉 max_tokens 导致 content 为 null。
     必须带 `reasoning_effort: low` 并把 max_tokens 给到 8000。
  2. 模型爱写「designed for clarity and legibility」这类填充语。提示词里明确禁止，
     校验器再扫一遍，命中就判不合格重试。
  3. 偶发输出被 ``` 包裹或前面带一句寒暄。取第一个 `---` 到末尾，剥掉代码围栏。
"""
import argparse
import json
import os
import random
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'data', 'raw', 'self', 'styles')
INDEX = os.path.join(ROOT, 'data', 'raw', 'self', 'styles_index.json')
CF = os.path.join(ROOT, 'node_modules', '.bin', 'cf')

MODEL = '@cf/openai/gpt-oss-120b'
MAX_TOKENS = 8000

# ------------------------------------------------------------------ 种子库
# 六个分组沿用站点已有的分类口径（暗黑仪表 / 极简现代 / 杂志排版 / 趣味插画 /
# 复古拟物 / 大胆撞色），每组一套专属的命名词表与氛围词，保证同组内不撞脸、
# 跨组不串味。名字统一是「材质/色彩词 + 物件/结构词」两词 kebab，与既有 301 套一致。

GROUPS = {
    '暗黑仪表': {
        'mode': '深色',
        'first': ['Abyss', 'Basalt', 'Carbon', 'Cinder', 'Graphite', 'Obsidian', 'Onyx',
                  'Pitch', 'Slate', 'Soot', 'Trench', 'Void', 'Tidal', 'Night', 'Umber',
                  'Inkwell', 'Fathom', 'Coal', 'Nocturne', 'Borehole'],
        'second': ['Dial', 'Gauge', 'Ledger', 'Meter', 'Panel', 'Readout', 'Scope',
                   'Console', 'Register', 'Instrument', 'Tally', 'Beacon', 'Altimeter',
                   'Plotter', 'Manifold', 'Chrono', 'Sextant', 'Wavemeter', 'Rangefinder', 'Balance'],
        'mood': ['cold and precise like a night-shift instrument panel',
                 'quiet, calibrated, zero decoration',
                 'a cockpit at 3am — everything legible, nothing loud',
                 'lab-grade seriousness with a single signal colour',
                 'deep and absorbing, built for long sessions in the dark'],
        'palette': ['near-black canvas, one signal accent, one warning tone',
                    'charcoal layers stepping up in luminance, one electric accent',
                    'deep navy-black with a phosphor accent',
                    'graphite surfaces with a single high-visibility accent',
                    'ink-black canvas, desaturated chrome, one saturated action colour'],
        'apps': [('a personal cash-flow forecaster', 'Tideline'),
                 ('a sleep-stage analyser', 'Slumber Log'),
                 ('a home energy monitor', 'Kilowatt'),
                 ('a server uptime dashboard', 'Pingdeck'),
                 ('a glucose trend tracker', 'Gluco Trail'),
                 ('a tide and swell forecaster', 'Swellmark'),
                 ('a crypto portfolio watch', 'Blockscope'),
                 ('a car diagnostics reader', 'Odometer'),
                 ('a grow-light controller', 'Photoperiod'),
                 ('a noise-level meter', 'Decibel')],
    },
    '极简现代': {
        'mode': '浅色',
        'first': ['Ivory', 'Linen', 'Chalk', 'Porcelain', 'Alabaster', 'Oat', 'Pearl',
                  'Mist', 'Frost', 'Cashmere', 'Bone', 'Eggshell', 'Vellum', 'Paper',
                  'Salt', 'Cream', 'Cloud', 'Snow', 'Tofu', 'Plaster'],
        'second': ['Tide', 'Fold', 'Drift', 'Margin', 'Quiet', 'Lull', 'Hollow',
                   'Still', 'Slate', 'Rest', 'Pause', 'Ledger', 'Note', 'Frame',
                   'Field', 'Line', 'Plane', 'Cove', 'Reach', 'Span'],
        'mood': ['calm and unhurried, generous whitespace as the main feature',
                 'soft daylight, nothing competing for attention',
                 'a single quiet idea per screen',
                 'weightless and airy, built around one gentle accent',
                 'restrained to the point of feeling effortless'],
        'palette': ['warm off-white canvas, one muted accent, near-black ink',
                    'paper-white with a single cool accent and warm grey secondary text',
                    'cream background, soft shadow only, one restrained action colour',
                    'near-white surfaces with hairline borders and a pastel accent',
                    'pale neutral canvas, ink text, one small saturated accent used sparingly'],
        'apps': [('a daily journaling prompt app', 'Marginalia'),
                 ('a habit tracker', 'Cadence'),
                 ('a plant care reminder', 'Watering Can'),
                 ('a reading list manager', 'Bookplate'),
                 ('a meditation timer', 'Stillpoint'),
                 ('a recipe keeper', 'Pantry Note'),
                 ('a budgeting app', 'Envelope'),
                 ('a packing list builder', 'Carry On'),
                 ('a fasting tracker', 'Fastlane'),
                 ('a water intake logger', 'Carafe')],
    },
    '杂志排版': {
        'mode': '浅色',
        'first': ['Broadsheet', 'Folio', 'Galley', 'Masthead', 'Colophon', 'Serif',
                  'Gutter', 'Kerning', 'Quarto', 'Octavo', 'Rubric', 'Deck', 'Byline',
                  'Halftone', 'Letterpress', 'Engraving', 'Woodtype', 'Didone',
                  'Bodoni', 'Caslon'],
        'second': ['Press', 'Column', 'Spread', 'Feature', 'Issue', 'Index', 'Digest',
                   'Review', 'Gazette', 'Herald', 'Tabloid', 'Supplement', 'Proof',
                   'Plate', 'Caption', 'Sidebar', 'Pull', 'Kicker', 'Standfirst', 'Archive'],
        'mood': ['editorial authority — type is the interface',
                 'a print magazine that happens to scroll',
                 'strong hierarchy, big headlines, confident rules',
                 'reading-first, with type scale doing all the work',
                 'curated and opinionated, like a well-edited issue'],
        'palette': ['paper-white with black type and one spot colour',
                    'warm newsprint ground, dense black ink, a single red accent',
                    'cream stock, deep ink, one muted editorial accent',
                    'off-white with heavy black rules and a single ochre highlight',
                    'uncoated paper tone with charcoal type and one blue spot colour'],
        'apps': [('a long-form article reader', 'Longform'),
                 ('a film review journal', 'Matinee'),
                 ('a cookbook', 'Mise'),
                 ('a city guide', 'Wayfarer'),
                 ('a music review magazine', 'B-Side'),
                 ('a personal newsletter reader', 'Inbox Edition'),
                 ('a design essay reader', 'Gridline'),
                 ('a history digest', 'Almanack'),
                 ('a wine tasting notebook', 'Vintage'),
                 ('a running journal', 'Split Time')],
    },
    '趣味插画': {
        'mode': '浅色',
        'first': ['Bumble', 'Sprout', 'Pickle', 'Waffle', 'Mochi', 'Pebble', 'Noodle',
                  'Biscuit', 'Peanut', 'Tangerine', 'Bubble', 'Jelly', 'Pompom',
                  'Dumpling', 'Kiwi', 'Toffee', 'Pumpkin', 'Clover', 'Thimble', 'Acorn'],
        'second': ['Orbit', 'Garden', 'Parade', 'Carousel', 'Pond', 'Picnic', 'Rocketship',
                   'Treehouse', 'Kite', 'Bicycle', 'Playground', 'Bakery', 'Nest',
                   'Trolley', 'Balloon', 'Windmill', 'Sandbox', 'Paperboat', 'Hopscotch', 'Wagon'],
        'mood': ['playful and warm, drawn rather than designed',
                 'a friendly character-led world with soft chunky shapes',
                 'cheerful without being childish — rounded, tactile, hand-made',
                 'storybook warmth with bouncy, generous spacing',
                 'light-hearted, sticker-like, a little bit silly'],
        'palette': ['warm cream ground with two candy accents and a deep ink',
                    'soft pastel ground, chunky saturated shapes, dark friendly ink',
                    'sunny yellow ground with a cool secondary and a deep navy ink',
                    'mint ground with coral accents and a chocolate ink',
                    'sky blue ground with warm orange accents and a plum ink'],
        'apps': [('a kids sleep-story player', 'Lullaby'),
                 ('a language flashcard game', 'Word Garden'),
                 ('a chore rewards app for families', 'Tidy Team'),
                 ('a plant watering game', 'Sprout Squad'),
                 ('a mood tracker', 'Feels'),
                 ('a grocery list app', 'Basket Case'),
                 ('a step counter with a mascot', 'Pacer'),
                 ('a period tracker', 'Moonbean'),
                 ('a dog walking log', 'Walkies'),
                 ('a savings goal app', 'Piggy Trail')],
    },
    '复古拟物': {
        'mode': '浅色',
        'first': ['Brass', 'Bakelite', 'Walnut', 'Leather', 'Velvet', 'Copper', 'Tin',
                  'Enamel', 'Mahogany', 'Cast', 'Steel', 'Ivory', 'Gilt', 'Pewter',
                  'Bronze', 'Aluminium', 'Burl', 'Lacquer', 'Porcelain', 'Tortoise'],
        'second': ['Radio', 'Typewriter', 'Cash Register', 'Compass', 'Dial', 'Switchboard',
                   'Cabinet', 'Ledger', 'Dialer', 'Valve', 'Turntable', 'Calculator',
                   'Barometer', 'Telegraph', 'Sewing', 'Scale', 'Lamp', 'Metronome',
                   'Hourglass', 'Thermos'],
        'mood': ['tactile and physical — every control feels like it has weight',
                 'mid-century hardware warmth with honest materials',
                 'a desk instrument you want to pick up',
                 'nostalgic but crisp, never muddy or kitsch',
                 'mechanical precision with visible, satisfying affordances'],
        'palette': ['warm cream panel, brass accents, deep brown ink',
                    'aged ivory face with black dial markings and a red needle accent',
                    'walnut ground with brass highlights and cream labels',
                    'deep green panel with brass trim and cream type',
                    'charcoal panel with amber indicator glow and cream markings'],
        'apps': [('a mechanical metronome and tuner', 'Tempo'),
                 ('a film camera companion', 'Shutter'),
                 ('a kitchen timer', 'Dial'),
                 ('a coin collection catalogue', 'Mintage'),
                 ('a vinyl record collection log', 'Crate'),
                 ('a sewing pattern library', 'Bolt'),
                 ('a tea brewing timer', 'Steep'),
                 ('a typewriter-style note app', 'Carriage'),
                 ('a pocket radio app', 'Dial Tone'),
                 ('a barista recipe timer', 'Pull')],
    },
    '大胆撞色': {
        'mode': '深色',
        'first': ['Acid', 'Volt', 'Neon', 'Hyper', 'Blaze', 'Electric', 'Shock', 'Rave',
                  'Ultraviolet', 'Laser', 'Turbo', 'Fever', 'Nitro', 'Chrome', 'Prism',
                  'Magenta', 'Cyan', 'Solstice', 'Saturate', 'Overdrive'],
        'second': ['Starburst', 'Slab', 'Marquee', 'Strobe', 'Poster', 'Block', 'Bolt',
                   'Rush', 'Slam', 'Banner', 'Stripe', 'Splash', 'Burst', 'Flood',
                   'Jolt', 'Flash', 'Glow', 'Pulse', 'Surge', 'Kick'],
        'mood': ['loud and confident — colour is the product',
                 'poster-grade contrast, nothing apologetic',
                 'high-energy, built to be noticed in a feed',
                 'unapologetically bold with hard edges and saturated fills',
                 'kinetic and punchy, every screen has one loud move'],
        'palette': ['near-black canvas with two clashing saturated accents',
                    'pure black ground, one hot accent, one cold counter-accent',
                    'deep violet ground with acid yellow and hot pink',
                    'ink black with electric cyan and a warm orange warning',
                    'charcoal ground with a gradient accent pair and off-white type'],
        'apps': [('a beat-synced video editor', 'Strobo'),
                 ('a live quiz game', 'Buzzline'),
                 ('a streetwear drop alert app', 'Dropday'),
                 ('a concert ticket wallet', 'Gatecrash'),
                 ('a fitness interval timer', 'Tabata'),
                 ('a meme maker', 'Caption'),
                 ('a DJ setlist builder', 'Deckplan'),
                 ('a sneaker release tracker', 'Laces'),
                 ('a party game host app', 'Round One'),
                 ('a flash-sale hunter', 'Countdown')],
    },
}

# ------------------------------------------------------------------ 提示词
PROMPT = """You are a senior mobile UI design-systems author. Write ONE complete DESIGN.md for an iOS app UI style.

STYLE BRIEF
- Style name: {name}
- Group: {group} ({mode}-mode native)
- Fictional app it dresses: {app_desc} called "{app_name}"
- Mood: {mood}
- Palette direction: {palette}

OUTPUT FORMAT — follow EXACTLY. No preamble, no code fence, no closing remarks. Start with `---`.

---
version: alpha
name: {name}
description: "<one paragraph, 45-70 words: name the canvas colour, the type voice, how the accent is used, and the one signature component. Concrete, no adjectives without a number attached.>"
colors:
  primary: "#XXXXXX"
  accent: "#XXXXXX"
  {mode_key}:
    canvas: "#XXXXXX"
    surface: "#XXXXXX"
    raised: "#XXXXXX"
    hairline: "#XXXXXXXX"
    text: "#XXXXXX"
    secondary: "#XXXXXXXX"
    tertiary: "#XXXXXXXX"
typography:
  display: {{ fontFamily: SF Pro, fontSize: NNpx, fontWeight: NNN, lineHeight: N.N, letterSpacing: Npx }}
  title: {{ fontFamily: SF Pro, fontSize: NNpx, fontWeight: NNN, lineHeight: N.N }}
  body: {{ fontFamily: SF Pro, fontSize: NNpx, fontWeight: NNN, lineHeight: N.N }}
  meta: {{ fontFamily: SF Pro, fontSize: NNpx, fontWeight: NNN, lineHeight: N.N }}
rounded:
  card: NNpx
  control: NNpx
  chip: 9999px
spacing:
  margin: NNpx
  grid-gap: NNpx
  card-padding: NNpx
  section-gap: NNpx
---

# Design System: {name} (iOS)

All dimensions are iOS points (front matter writes `px`; 1px = 1pt). Reference device: iPhone 17 Pro, 402pt wide.

## 1. Visual Theme & Atmosphere
Three paragraphs of prose (at least 400 words total) describing what the style looks like, why it suits the app, and how the accent earns its place. Then a `**Key Characteristics:**` bullet list of 8 items, each carrying a concrete hex value or point size.

## 2. Color Palette & Roles
At least four `###` sub-headings grouping the colours, with at least 14 bullets in total. Every bullet is `**Name** \\`#HEX\\`: its exact role in the UI`. Include a semantic group (success / warning / destructive) and a note on the opposite appearance.

## 3. Typography & Hierarchy
A markdown table with columns `Role | Font | Size | Weight | Use` and at least 9 rows, then a `Principles` paragraph of at least 100 words.

## 4. Component & Surface Craft
At least 10 bullets. Each names one component and gives its exact dimensions, radii and stroke widths. Include the signature component from the brief. Cover at least: a button, a card, a list row, an input, a chip/tag, a navigation element, and a data display.

## 5. Layout, Spacing & Rhythm
At least 5 bullets with exact point values, including one about the grid and one about safe areas.

## 6. Data, Media & Interactive States
At least 7 bullets covering charts or gauges with stroke widths, and the selected / pressed / disabled / loading / empty states.

## 7. Do's & Don'ts
A `**Do**` list of 5 bullets, then a `**Don't**` list of 5 bullets. Each bullet names a concrete measurement or colour, never a vague preference.

HARD RULES
- Every colour must be a real 6- or 8-digit hex. Every size must be numeric.
- At least 20 distinct hex values and 30 distinct point/px sizes across the document. The colour section alone must name at least 12 different hexes; the component section alone must give at least 12 different point sizes.
- Target 9,000-13,000 characters of output. Write every section out in full; never abbreviate, summarise or skip a section.
- Banned filler: "clarity and legibility", "designed to be", "focus on creating", "optimal legibility", "highly readable", "strong hierarchy", "user-friendly", "seamless", "intuitive". Name a measurement instead.
- Never invent an app feature the brief did not mention.
- Never mention this brief, the group name, or that you are an AI.
- Output the markdown only."""


# ------------------------------------------------------------------ 校验
SECTIONS = ['Visual Theme & Atmosphere', 'Color Palette & Roles',
            'Typography & Hierarchy', 'Component & Surface Craft',
            'Layout, Spacing & Rhythm', 'Data, Media & Interactive States',
            "Do's & Don'ts"]
FILLER = re.compile(
    r'clarity and legibility|designed to be|focus on creating|optimal legibility'
    r'|highly readable|strong hierarchy|user-friendly|seamless experience|intuitive interface',
    re.I)
HEX = re.compile(r'#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?\b')
SIZE = re.compile(r'\b\d+(?:\.\d+)?\s*(?:pt|px)\b')
FM_KEYS = ['name:', 'description:', 'colors:', 'typography:', 'rounded:', 'spacing:']


def clean(text):
    """剥掉代码围栏与前导寒暄，让正文从第一个 `---` 开始。"""
    t = text.strip()
    if t.startswith('```'):
        t = re.sub(r'^```[a-zA-Z]*\n', '', t)
        t = re.sub(r'\n```\s*$', '', t)
    i = t.find('---')
    if i > 0 and i < 400:
        t = t[i:]
    return t.strip() + '\n'


def validate(text, name):
    """返回 (ok, reasons)。reasons 是给人看的失败原因。"""
    bad = []
    if not text.startswith('---'):
        bad.append('没有 frontmatter 开头')
        return False, bad
    parts = text.split('---', 2)
    if len(parts) < 3:
        bad.append('frontmatter 未闭合')
        return False, bad
    fm, body = parts[1], parts[2]

    for k in FM_KEYS:
        if k not in fm:
            bad.append('frontmatter 缺 %s' % k.rstrip(':'))
    if 'name: %s' % name not in fm:
        bad.append('frontmatter name 与要求不符')

    for sec in SECTIONS:
        if sec not in body:
            bad.append('缺章节 %s' % sec)

    hexes = set(m.group(0).upper() for m in HEX.finditer(text))
    if len(hexes) < 16:
        bad.append('不同 hex 只有 %d 个（要求 ≥16）' % len(hexes))
    sizes = set(m.group(0) for m in SIZE.finditer(text))
    if len(sizes) < 25:
        bad.append('不同尺寸只有 %d 个（要求 ≥25）' % len(sizes))

    n = FILLER.findall(text)
    if n:
        bad.append('命中填充语 %d 处：%s' % (len(n), n[0]))

    if len(text) < 7500:
        bad.append('正文只有 %d 字符（要求 ≥7500，原站中位 9368）' % len(text))
    if len(text) > 30000:
        bad.append('正文 %d 字符，过长' % len(text))

    # 正文里不该出现提示词的痕迹
    for leak in ('STYLE BRIEF', 'HARD RULES', 'Fictional app it dresses', 'as an AI'):
        if leak in text:
            bad.append('泄漏提示词：%s' % leak)
    return (not bad), bad


# ------------------------------------------------------------------ 调用
# 当日免费额度（10,000 neurons）用尽后置 True：整个批次立刻收摊，不再让剩余
# 种子逐个撞墙各等 5 轮退避。额度按日重置，重跑本脚本即可续跑（已落盘的跳过）。
QUOTA_DEAD = False


def call_ai(prompt, retries=2):
    global QUOTA_DEAD
    body = json.dumps({
        'messages': [{'role': 'user', 'content': prompt}],
        'max_tokens': MAX_TOKENS,
        'temperature': 0.85,
        'reasoning_effort': 'low',
    }, ensure_ascii=False)
    last = ''
    # 429 有两种，处置完全不同（实测 2026-12-17）：
    #   code 971  「发太快」→ 退避后重试，能救回来。
    #   code 4006 「当日 10,000 neurons 免费额度用尽」→ 退避没用，
    #             重试只会把额度再刷一遍。这里直接终止整个批次，
    #             避免 261 套逐个撞墙各等 5 轮退避（≈ 数小时空转）。
    backoff = 20
    quota_dead = False
    for attempt in range(retries + 1):
        while True:
            try:
                p = subprocess.run([CF, 'ai', 'run', MODEL, '--body', body],
                                   capture_output=True, text=True, timeout=300, cwd=ROOT)
            except subprocess.TimeoutExpired:
                last = 'timeout'
                break
            err = (p.stderr or '')
            if p.returncode != 0 and ('429' in err or 'rate_limit' in err):
                if '4006' in err or 'daily free allocation' in err:
                    quota_dead = True
                    QUOTA_DEAD = True
                    last = '当日 Workers AI 免费额度（10,000 neurons）已用尽：%s' % err[:160]
                    break
                # 最多等 5 轮（约 20+40+80+160+320 秒）；还限流就认了，交给外层记失败
                if backoff > 320:
                    last = '持续限流（已退避 5 轮）：%s' % err[:160]
                    break
                print('  ⏳ 限流，退避 %ds' % backoff, flush=True)
                time.sleep(backoff)
                backoff *= 2
                continue
            break
        if quota_dead:
            return None, last
        if p.returncode != 0:
            last = 'exit %d: %s' % (p.returncode, err[:200])
            continue
        try:
            d = json.loads(p.stdout)
        except Exception as e:
            last = 'JSON 解析失败：%s / %s' % (e, p.stdout[:200])
            continue
        if d.get('response'):
            return d['response'], None
        ch = d.get('choices') or []
        if ch:
            c = (ch[0].get('message') or {}).get('content')
            if c:
                return c, None
            last = 'content 为 null（reasoning 吃掉 max_tokens？）'
            continue
        last = '空响应'
    return None, last


# ------------------------------------------------------------------ 种子
def build_seeds(n, seed=20261217):
    """确定性生成 n 个风格种子（同名同序，重跑结果一致）。"""
    rng = random.Random(seed)
    seeds, seen = [], set()
    groups = list(GROUPS)
    # 六组按站点既有配比分配（暗黑仪表 88/301 等），小批量时轮转保证都覆盖
    weights = {'暗黑仪表': 88, '极简现代': 66, '杂志排版': 46,
               '趣味插画': 44, '大胆撞色': 40, '复古拟物': 17}
    total = sum(weights.values())
    quota = {g: max(1, round(n * weights[g] / total)) for g in groups}
    # 配比取整后补齐到 n
    while sum(quota.values()) < n:
        quota[max(groups, key=lambda g: weights[g] / max(quota[g], 1))] += 1
    while sum(quota.values()) > n:
        g = max(groups, key=lambda g: quota[g] - weights[g] / total * n)
        quota[g] -= 1

    for g in groups:
        cfg = GROUPS[g]
        tries = 0
        made = 0
        while made < quota[g] and tries < quota[g] * 40:
            tries += 1
            name = '%s %s' % (rng.choice(cfg['first']), rng.choice(cfg['second']))
            slug = name.lower().replace(' ', '-')
            if slug in seen:
                continue
            seen.add(slug)
            app_desc, app_name = rng.choice(cfg['apps'])
            seeds.append({
                'slug': slug, 'name': name, 'group': g, 'mode': cfg['mode'],
                'app_desc': app_desc, 'app_name': app_name,
                'mood': rng.choice(cfg['mood']),
                'palette': rng.choice(cfg['palette']),
            })
            made += 1
    return seeds


def existing_slugs():
    """已落盘的 + 库里已有的（原站 301 套），避免撞名。"""
    s = set()
    if os.path.isdir(OUT):
        s |= {f[:-3] for f in os.listdir(OUT) if f.endswith('.md')}
    try:
        import sqlite3
        db = os.path.join(ROOT, 'data', 'pickstack.db')
        if os.path.exists(db):
            c = sqlite3.connect(db)
            s |= {r[0] for r in c.execute('SELECT slug FROM styles')}
            c.close()
    except Exception:
        pass
    return s


def load_index():
    if os.path.exists(INDEX):
        with open(INDEX, encoding='utf-8') as f:
            return json.load(f)
    return {}


def save_index(idx):
    os.makedirs(os.path.dirname(INDEX), exist_ok=True)
    with open(INDEX, 'w', encoding='utf-8') as f:
        json.dump(idx, f, ensure_ascii=False, indent=2, sort_keys=True)


def generate(seed):
    prompt = PROMPT.format(
        name=seed['name'], group=seed['group'], mode=seed['mode'],
        mode_key='dark' if seed['mode'] == '深色' else 'light',
        app_desc=seed['app_desc'], app_name=seed['app_name'],
        mood=seed['mood'], palette=seed['palette'])
    last = []
    # 校验不过就带着失败原因重试：模型不是不会写，是不知道上一版差在哪。
    # 不重试的话质量不达标的那批会直接丢，300 套跑下来会缺一大片。
    for attempt in range(3):
        if QUOTA_DEAD:
            # 额度已尽：再重试只是白撞墙，直接判失败
            return seed, None, ['额度已尽，未生成']
        p = prompt
        if last:
            p += ('\n\nYOUR PREVIOUS ATTEMPT WAS REJECTED for: %s\n'
                  'Fix every one of those. Count your hex values and point sizes '
                  'before you answer.' % '；'.join(last))
        raw, err = call_ai(p)
        if raw is None:
            last = ['调用失败：%s' % err]
            if QUOTA_DEAD:
                return seed, None, last
            continue
        text = clean(raw)
        ok, reasons = validate(text, seed['name'])
        if ok:
            return seed, text, []
        last = reasons
    return seed, None, last


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--limit', type=int, default=6, help='生成多少套')
    ap.add_argument('--group', help='只生成某一组（暗黑仪表/极简现代/杂志排版/趣味插画/复古拟物/大胆撞色）')
    ap.add_argument('--jobs', type=int, default=4, help='并发数')
    ap.add_argument('--seed', type=int, default=20261217)
    ap.add_argument('--check', action='store_true', help='只校验已落盘产物')
    ap.add_argument('--force', action='store_true', help='已存在的也重生成')
    args = ap.parse_args()

    os.makedirs(OUT, exist_ok=True)

    if args.check:
        idx = load_index()
        bad = 0
        for slug, meta in sorted(idx.items()):
            p = os.path.join(OUT, slug + '.md')
            if not os.path.exists(p):
                print('✗ %-28s 文件缺失' % slug)
                bad += 1
                continue
            text = open(p, encoding='utf-8').read()
            ok, reasons = validate(text, meta['name'])
            if ok:
                print('✓ %-28s %s · %d 字符' % (slug, meta['group'], len(text)))
            else:
                print('✗ %-28s %s' % (slug, '；'.join(reasons)))
                bad += 1
        print('\n共 %d 套，不合格 %d 套' % (len(idx), bad))
        return 1 if bad else 0

    seeds = build_seeds(args.limit, args.seed)
    if args.group:
        seeds = [s for s in seeds if s['group'] == args.group]
    done = existing_slugs()
    todo = [s for s in seeds if args.force or s['slug'] not in done]
    print('种子 %d 套，已存在 %d 套，本次生成 %d 套（并发 %d）'
          % (len(seeds), len(seeds) - len(todo), len(todo), args.jobs), flush=True)
    if not todo:
        return 0

    idx = load_index()
    ok_n = fail_n = 0
    skipped = 0
    with ThreadPoolExecutor(max_workers=args.jobs) as ex:
        for seed, text, reasons in ex.map(generate, todo):
            if text is None:
                if QUOTA_DEAD and reasons == ['额度已尽，未生成']:
                    # 额度用尽后的失败不是「这套生成不出来」，是「今天跑不动了」。
                    # 逐条打印只会刷 200 多行同一个原因，折叠成一句总结。
                    skipped += 1
                    continue
                fail_n += 1
                print('✗ %-28s %s' % (seed['slug'], '；'.join(reasons)), flush=True)
                continue
            with open(os.path.join(OUT, seed['slug'] + '.md'), 'w', encoding='utf-8') as f:
                f.write(text)
            idx[seed['slug']] = {
                'name': seed['name'], 'group': seed['group'], 'mode': seed['mode'],
                'app': seed['app_name'], 'app_desc': seed['app_desc'],
                'model': MODEL, 'chars': len(text),
            }
            save_index(idx)
            ok_n += 1
            print('✓ %-28s %s · %d 字符' % (seed['slug'], seed['group'], len(text)), flush=True)

    print('\n完成：成功 %d，失败 %d，累计索引 %d 套' % (ok_n, fail_n, len(idx)))
    if QUOTA_DEAD:
        print('⚠️  当日 Workers AI 免费额度（10,000 neurons）已用尽，剩余 %d 套未生成。'
              '额度按日重置，明天重跑本脚本即可续跑（已落盘的 %d 套会跳过）。'
              % (skipped, len(idx)))
        return 2
    return 1 if fail_n else 0


if __name__ == '__main__':
    sys.exit(main())
