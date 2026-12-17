#!/usr/bin/env python3
"""垂类库建表：把 data/raw/lib/ 下的抓取结果导入 SQLite。

新增 12 张表（不改动原有 apps / categories / stores / presets / docs）：
  styles        301 套 UI 风格（YAML frontmatter 解析出配色 / 排版 / 圆角）
  motions       100 条动效（catalog 元数据 + SwiftUI / Expo 源码）
  flows         166 款引导与付费墙拆解（付费墙步骤、定价、评论反噬）
  flow_screens  1757 屏逐屏 OCR 文本与按钮
  ads           814 条常青广告（连投天数、月入、打法标签）
  ad_plays      26 张广告打法卡
  ad_reports    逐帧拆解报告
  aso_apps      1000 款商店页（标题 / 副标题 / 截图 / 品类）
  aso_patterns  22 张 ASO 打法卡
  brands        300 家品牌 DESIGN.md
  design_skills 743 个开源设计 Skill 实测记录
  waves         赛道（由 apps + flows 的 wave 字段聚合）

用法：python3 scripts/build_libs.py
"""
import json
import os
import re
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
from brand import INSTALL  # noqa: E402

RAW = os.path.join(ROOT, 'data', 'raw')
LIB = os.path.join(RAW, 'lib')
DB = os.path.join(ROOT, 'data', INSTALL['db_name'] + '.db')

SCHEMA = """
CREATE TABLE IF NOT EXISTS styles (
  slug TEXT PRIMARY KEY, name TEXT, description TEXT, primary_color TEXT,
  colors TEXT, typography TEXT, rounded TEXT, spacing TEXT, components TEXT,
  body TEXT, body_len INTEGER
);
CREATE INDEX IF NOT EXISTS idx_styles_name ON styles(name);

CREATE TABLE IF NOT EXISTS motions (
  slug TEXT PRIMARY KEY, mid TEXT, title TEXT, en TEXT, category TEXT,
  category_zh TEXT, category_en TEXT, tier TEXT, featured INTEGER,
  crop TEXT, tone TEXT, tags TEXT, swiftui_code TEXT, swiftui_lines INTEGER,
  expo_code TEXT, expo_lines INTEGER, play_url TEXT, poster TEXT, raw TEXT
);
CREATE INDEX IF NOT EXISTS idx_motions_cat ON motions(category);

CREATE TABLE IF NOT EXISTS flows (
  slug TEXT PRIMARY KEY, key TEXT, name TEXT, short_name TEXT, developer TEXT,
  category TEXT, category_en TEXT, release_date TEXT, rev INTEGER, rev_label TEXT,
  dl INTEGER, wow_pct REAL, ads INTEGER, rating REAL, ratings INTEGER,
  wave TEXT, wave_rank INTEGER, screen_count INTEGER, paywall_steps TEXT,
  main_paywall INTEGER, exit_steps TEXT, pricing TEXT, flags TEXT,
  reviews_total INTEGER, reviews_neg INTEGER, reviews_pay_neg INTEGER,
  backlash_pct REAL, backlash_quote TEXT, card_url TEXT, age_days INTEGER, raw TEXT
);
CREATE INDEX IF NOT EXISTS idx_flows_rev ON flows(rev DESC);
CREATE INDEX IF NOT EXISTS idx_flows_key ON flows(key);
CREATE INDEX IF NOT EXISTS idx_flows_cat ON flows(category);

CREATE TABLE IF NOT EXISTS flow_screens (
  slug TEXT, idx INTEGER, file TEXT, url TEXT, stage TEXT, stage_en TEXT,
  grp TEXT, title TEXT, texts TEXT, buttons TEXT,
  PRIMARY KEY (slug, idx)
);
CREATE INDEX IF NOT EXISTS idx_screens_stage ON flow_screens(stage);

CREATE TABLE IF NOT EXISTS ads (
  id TEXT PRIMARY KEY, app TEXT, title TEXT, cat TEXT, days INTEGER, rev INTEGER,
  dur REAL, tier TEXT, ip INTEGER, jpg INTEGER, one TEXT, plays TEXT, url TEXT,
  report TEXT
);
CREATE INDEX IF NOT EXISTS idx_ads_days ON ads(days DESC);
CREATE INDEX IF NOT EXISTS idx_ads_rev ON ads(rev DESC);
CREATE INDEX IF NOT EXISTS idx_ads_cat ON ads(cat);

CREATE TABLE IF NOT EXISTS ad_plays (
  slug TEXT PRIMARY KEY, title TEXT, essence TEXT, psychology TEXT,
  execution TEXT, pitfall TEXT, snippet TEXT, hits INTEGER, apps INTEGER,
  cats INTEGER, median_days INTEGER, max_days INTEGER, ad_ids TEXT, body TEXT
);

CREATE TABLE IF NOT EXISTS aso_apps (
  id TEXT PRIMARY KEY, title TEXT, sub TEXT, tl INTEGER, sl INTEGER, cat TEXT,
  dev TEXT, rev INTEGER, dl INTEGER, age INTEGER, rat REAL, ratn INTEGER,
  vid INTEGER, scnt INTEGER, ico TEXT, thumbs TEXT, tone TEXT, one TEXT,
  flow TEXT, plays TEXT, raw TEXT
);
CREATE INDEX IF NOT EXISTS idx_aso_rev ON aso_apps(rev DESC);
CREATE INDEX IF NOT EXISTS idx_aso_cat ON aso_apps(cat);

CREATE TABLE IF NOT EXISTS aso_patterns (
  slug TEXT PRIMARY KEY, title TEXT, summary TEXT, body TEXT
);

CREATE TABLE IF NOT EXISTS brands (
  slug TEXT PRIMARY KEY, name TEXT, cat TEXT, hue TEXT, mode TEXT, bg TEXT,
  acc TEXT, soul TEXT, pal TEXT, laws TEXT, notes TEXT, shots TEXT, body TEXT
);
CREATE INDEX IF NOT EXISTS idx_brands_cat ON brands(cat);

CREATE TABLE IF NOT EXISTS design_skills (
  slug TEXT PRIMARY KEY, name TEXT, repo TEXT, cat TEXT, scope TEXT, lic TEXT,
  summary TEXT, raw TEXT
);
CREATE INDEX IF NOT EXISTS idx_dskills_cat ON design_skills(cat);

CREATE TABLE IF NOT EXISTS waves (
  name TEXT PRIMARY KEY, n_apps INTEGER, n_earning INTEGER, top_rev INTEGER,
  top_app TEXT, top_key TEXT, median_age INTEGER, apps TEXT
);
"""


def jload(name, default=None):
    p = os.path.join(LIB, name)
    if not os.path.exists(p):
        print('  缺失 %s' % name)
        return default
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def tload(name, default=''):
    p = os.path.join(LIB, name)
    if not os.path.exists(p):
        return default
    with open(p, encoding='utf-8') as f:
        return f.read()


def J(v):
    return json.dumps(v, ensure_ascii=False)


def num(v, default=None):
    try:
        return type(default)(v) if default is not None else v
    except (TypeError, ValueError):
        return default


def bool_int(v):
    return 1 if v else 0


def _age_days(release_date, snap='2026-12-14'):
    """由上架日期算上架天数（快照日取抓取当天）。"""
    import datetime
    if not release_date:
        return None
    try:
        d = datetime.date.fromisoformat(str(release_date)[:10])
        s = datetime.date.fromisoformat(snap)
        return (s - d).days
    except (ValueError, TypeError):
        return None


# ------------------------------------------------------------------ YAML frontmatter

def parse_frontmatter(text):
    """解析 Markdown 的 YAML frontmatter（只支持本项目用到的子集）。

    返回 (dict, 正文)。支持：
      key: value
      key: "quoted"
      key: { a: 1, b: 2 }        单行内联映射
      key:                        嵌套块（缩进键值 / 列表）
        sub: value
        - item
    """
    if not text.startswith('---'):
        return {}, text
    end = text.find('\n---', 3)
    if end < 0:
        return {}, text
    head = text[3:end]
    body = text[end + 4:].lstrip('\n')

    root = {}
    stack = [(-1, root)]
    for raw in head.split('\n'):
        if not raw.strip() or raw.strip().startswith('#'):
            continue
        indent = len(raw) - len(raw.lstrip())
        line = raw.strip()

        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        cur = stack[-1][1]

        if line.startswith('- '):
            item = line[2:].strip()
            if isinstance(cur, list):
                cur.append(_scalar(item))
            continue

        if ':' not in line:
            continue
        k, _, v = line.partition(':')
        k, v = k.strip(), v.strip()

        if v == '':
            # 下一层可能是 dict 或 list，先按 dict 建，遇到 "- " 再转 list
            nxt = {}
            cur[k] = nxt
            stack.append((indent, nxt))
        elif v.startswith('{') and v.endswith('}'):
            cur[k] = _inline_map(v[1:-1])
        else:
            cur[k] = _scalar(v)
    return root, body


def _inline_map(s):
    out = {}
    for part in re.split(r',\s*(?![^{]*\})', s):
        if ':' not in part:
            continue
        k, _, v = part.partition(':')
        out[k.strip()] = _scalar(v.strip())
    return out


def _scalar(s):
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in '"\'':
        return s[1:-1]
    if s in ('true', 'false'):
        return s == 'true'
    if s in ('null', '~', ''):
        return None
    if re.fullmatch(r'-?\d+', s):
        return int(s)
    if re.fullmatch(r'-?\d*\.\d+', s):
        return float(s)
    return s


def md_title(text):
    m = re.search(r'^#\s+(.+)$', text, re.M)
    return m.group(1).strip() if m else ''


def md_summary(text, n=200):
    """取正文里第一段有实质内容的话（跳过标题、引用、代码块）。"""
    for ln in text.split('\n'):
        s = ln.strip()
        if not s or s.startswith(('#', '>', '```', '|', '-', '*', '![')):
            continue
        return s[:n]
    return ''


# ------------------------------------------------------------------ 各表导入

def imp_styles(cur):
    # 自研产物优先：data/raw/self/styles/<slug>.md（scripts/gen_styles.py 用 Workers AI
    # 生成的 DESIGN.md）。同 slug 时自研覆盖抓取结果 —— 目标是逐步把库换成自研数据，
    # 所以「自研有就先用自研」。没有自研产物时回退到 data/raw/lib/styles.json（原站）。
    self_dir = os.path.join(RAW, 'self', 'styles')
    data = {}
    lib = jload('styles.json', {}) or {}
    if os.path.isdir(self_dir):
        for fn in sorted(os.listdir(self_dir)):
            if not fn.endswith('.md'):
                continue
            with open(os.path.join(self_dir, fn), encoding='utf-8') as f:
                data[fn[:-3]] = f.read()
    n_self = len(data)
    for slug, text in lib.items():
        data.setdefault(slug, text)
    rows = []
    for slug, text in data.items():
        fm, body = parse_frontmatter(text)
        colors = fm.get('colors') or {}
        typo = fm.get('typography') or {}
        rows.append((
            slug, fm.get('name') or slug, fm.get('description') or '',
            (colors.get('primary') if isinstance(colors, dict) else None) or '',
            J(colors), J(typo), J(fm.get('rounded') or {}),
            J(fm.get('spacing') or {}), J(fm.get('components') or {}),
            text, len(text),
        ))
    cur.executemany('INSERT OR REPLACE INTO styles VALUES (%s)' % ','.join(['?'] * 11), rows)
    print('styles 入库 %d（自研 %d + 抓取 %d）' % (len(rows), n_self, len(rows) - n_self))


def imp_motions(cur):
    cat = jload('motion_catalog.json', {}) or {}
    items = cat.get('items') or []
    code = jload('motion_code.json', {}) or {}
    rows = []
    for it in items:
        sw = it.get('swiftui') or {}
        ex = it.get('expo') or {}
        tags = sorted(set((sw.get('tags') or []) + (ex.get('tags') or [])))
        rows.append((
            it.get('slug'), it.get('id'), it.get('title'), it.get('en'),
            it.get('category'), it.get('category_zh'), it.get('category_en'),
            it.get('tier'), bool_int(it.get('featured')), it.get('crop'),
            it.get('tone'), J(tags),
            code.get(sw.get('code')) or '', sw.get('lines') or 0,
            code.get(ex.get('code')) or '', ex.get('lines') or 0,
            it.get('play') or '', it.get('poster') or '', J(it),
        ))
    cur.executemany('INSERT OR REPLACE INTO motions VALUES (%s)' % ','.join(['?'] * 19), rows)
    n_code = sum(1 for r in rows if r[12]) + sum(1 for r in rows if r[14])
    print('motions 入库 %d（源码 %d 份）' % (len(rows), n_code))


def imp_flows(cur):
    data = jload('flows_catalog.json', []) or []
    items = data if isinstance(data, list) else (data.get('items') or [])
    rows, srows = [], []
    for a in items:
        rows.append((
            a.get('slug'), a.get('key'), a.get('name'), a.get('short_name'),
            a.get('developer'), a.get('category'), a.get('category_en'),
            a.get('release_date'), a.get('rev'), a.get('rev_label'), a.get('dl'),
            a.get('wow_pct'), a.get('ads'), a.get('rating'), a.get('ratings'),
            a.get('wave') or '', a.get('wave_rank'), a.get('screen_count'),
            J(a.get('paywall_steps') or []), a.get('main_paywall'),
            J(a.get('exit_steps') or []), a.get('pricing') or '',
            J(a.get('flags') or {}), a.get('reviews_total'), a.get('reviews_neg'),
            a.get('reviews_pay_neg'), a.get('backlash_pct'), a.get('backlash_quote'),
            a.get('card_url'), _age_days(a.get('release_date')),
            J({k: v for k, v in a.items() if k != 'screens'}),
        ))
        for s in a.get('screens') or []:
            srows.append((
                a.get('slug'), s.get('idx'), s.get('file'), s.get('url'),
                s.get('stage'), s.get('stage_en'), s.get('group'),
                s.get('title'), J(s.get('texts') or []), J(s.get('buttons') or []),
            ))
    # 占位符数量从表结构取，避免手数字段数出错
    ncol = len(cur.execute('PRAGMA table_info(flows)').fetchall())
    cur.executemany('INSERT OR REPLACE INTO flows VALUES (%s)' % ','.join(['?'] * ncol), rows)
    cur.executemany('INSERT OR REPLACE INTO flow_screens VALUES (?,?,?,?,?,?,?,?,?,?)', srows)
    print('flows 入库 %d 款 / %d 屏' % (len(rows), len(srows)))


def imp_ads(cur):
    idx = jload('ads_index.json', {}) or {}
    ads = (idx.get('ads') if isinstance(idx, dict) else idx) or []
    reps = jload('ads_reports.json', {}) or {}
    rows = [(
        str(a.get('id')), a.get('app'), a.get('title'), a.get('cat'),
        a.get('days'), a.get('rev'), a.get('dur'), a.get('tier'),
        bool_int(a.get('ip')), bool_int(a.get('jpg')), a.get('one'),
        J(a.get('plays') or []), a.get('url'), reps.get(str(a.get('id'))),
    ) for a in ads]
    cur.executemany('INSERT OR REPLACE INTO ads VALUES (%s)' % ','.join(['?'] * 14), rows)

    # 打法卡：优先用索引里的结构化字段，缺失再从 Markdown 正文解析
    plays_idx = {p.get('id'): p for p in (idx.get('plays') or []) if isinstance(p, dict)}
    plays = jload('ads_plays.json', {}) or {}
    prows = []
    for slug, text in plays.items():
        pi = plays_idx.get(slug) or {}
        m = re.search(r'全量实证[：:]\s*命中\s*(\d+)\s*条.*?(\d+)\s*款.*?(\d+)\s*个品类'
                      r'.*?中位\s*(\d+)\s*天.*?最长\s*(\d+)\s*天', text)
        title = pi.get('name') or re.sub(r'^视频推广打法[：:]\s*', '', md_title(text))
        prows.append((
            slug, title, pi.get('essence') or md_summary(text),
            pi.get('psychology') or '', J(pi.get('execution') or []),
            pi.get('pitfall') or '', pi.get('snippet') or '',
            num(m.group(1)) if m else None, num(m.group(2)) if m else None,
            num(m.group(3)) if m else None, num(m.group(4)) if m else None,
            num(m.group(5)) if m else None, J(pi.get('ad_ids') or []), text,
        ))
    ncol = len(cur.execute('PRAGMA table_info(ad_plays)').fetchall())
    cur.executemany('INSERT OR REPLACE INTO ad_plays VALUES (%s)' % ','.join(['?'] * ncol), prows)

    # 反面清单：照抄必翻车的做法
    anti = idx.get('anti_patterns') or []
    cur.execute('DROP TABLE IF EXISTS ad_anti')
    cur.execute('CREATE TABLE ad_anti (name TEXT PRIMARY KEY, why TEXT)')
    cur.executemany('INSERT OR REPLACE INTO ad_anti VALUES (?,?)',
                    [(a.get('name'), a.get('why')) for a in anti if a.get('name')])
    print('ads 入库 %d 条 / 打法卡 %d 张 / 反面清单 %d 条 / 逐帧报告 %d 份'
          % (len(rows), len(prows), len(anti), sum(1 for r in rows if r[13])))


def imp_aso(cur):
    idx = jload('aso_index.json', {}) or {}
    apps = idx.get('apps') or []
    rows = []
    for a in apps:
        rows.append((
            str(a.get('id')), a.get('title'), a.get('sub'), a.get('tl'), a.get('sl'),
            a.get('cat'), a.get('dev'), a.get('rev'), a.get('dl'), a.get('age'),
            a.get('rat'), a.get('ratn'), bool_int(a.get('vid')), a.get('scnt'),
            a.get('ico'), J(a.get('thumbs') or []), a.get('tone') or '',
            a.get('one') or '', a.get('flow') or '', J(a.get('plays') or []), J(a),
        ))
    ncol = len(cur.execute('PRAGMA table_info(aso_apps)').fetchall())
    cur.executemany('INSERT OR REPLACE INTO aso_apps VALUES (%s)' % ','.join(['?'] * ncol), rows)

    pats = jload('aso_patterns.json', {}) or {}
    prows = []
    for slug, text in pats.items():
        title = md_title(text)
        title = re.sub(r'^商店页打法[：:]\s*', '', title)
        prows.append((slug, title, md_summary(text), text))
    cur.executemany('INSERT OR REPLACE INTO aso_patterns VALUES (?,?,?,?)', prows)
    print('aso_apps 入库 %d 款 / 打法卡 %d 张' % (len(rows), len(prows)))


def imp_brands(cur):
    html = tload('brands_page.html')
    meta = {}
    # 页面内嵌了一段 JSON 数组，逐个对象里带 slug / name / cat / pal / laws
    for m in re.finditer(r'\{"slug":"([a-z0-9-]+)","n":\d+,"name":"((?:[^"\\]|\\.)*)"'
                         r'[^}]*?"cat":"((?:[^"\\]|\\.)*)"[^}]*?"hue":"([^"]*)"'
                         r'[^}]*?"mode":"([^"]*)"[^}]*?"bg":"([^"]*)"'
                         r'(?:[^}]*?"acc":"([^"]*)")?'
                         r'[^}]*?"soul":"((?:[^"\\]|\\.)*)"', html):
        slug = m.group(1)
        meta[slug] = {
            'name': m.group(2), 'cat': m.group(3), 'hue': m.group(4),
            'mode': m.group(5), 'bg': m.group(6), 'acc': m.group(7) or '',
            'soul': m.group(8),
        }
    bodies = jload('brands.json', {}) or {}
    rows = []
    for slug, body in bodies.items():
        mm = meta.get(slug) or {}
        rows.append((
            slug, mm.get('name') or slug, mm.get('cat') or '', mm.get('hue') or '',
            mm.get('mode') or '', mm.get('bg') or '', mm.get('acc') or '',
            mm.get('soul') or md_summary(body), '[]', '[]', '[]', '[]', body,
        ))
    cur.executemany('INSERT OR REPLACE INTO brands VALUES (%s)' % ','.join(['?'] * 13), rows)
    print('brands 入库 %d 家（元数据命中 %d）' % (len(rows), sum(1 for r in rows if r[1] != r[0])))


def imp_design_skills(cur):
    idx = jload('skills_index.json', {}) or {}
    skills = idx.get('skills') or []
    rows = []
    for s in skills:
        if not isinstance(s, dict):
            continue
        slug = s.get('slug') or s.get('id') or s.get('name') or ''
        if not slug:
            continue
        rows.append((
            str(slug), s.get('name') or s.get('title') or '',
            s.get('repo') or s.get('url') or '', s.get('cat') or s.get('category') or '',
            s.get('scope') or '', s.get('lic') or s.get('license') or '',
            s.get('summary') or s.get('desc') or '', J(s),
        ))
    cur.executemany('INSERT OR REPLACE INTO design_skills VALUES (?,?,?,?,?,?,?,?)', rows)
    print('design_skills 入库 %d 个' % len(rows))


def imp_waves(cur):
    """赛道：从 flows 的 wave 字段 + apps 的 category 聚合。"""
    cur.execute('DELETE FROM waves')
    # 1) flows 里带 wave 的（真实赛道名）
    rows = cur.execute(
        'SELECT wave, COUNT(*) n, SUM(CASE WHEN rev>=1000 THEN 1 ELSE 0 END) earn, '
        'MAX(rev) top_rev, SUM(COALESCE(age_days,0)) age_sum, COUNT(age_days) age_n '
        'FROM flows WHERE wave != "" GROUP BY wave ORDER BY earn DESC, n DESC'
    ).fetchall()
    out = []
    for wave, n, earn, top_rev, age_sum, age_n in rows:
        top = cur.execute('SELECT name, key FROM flows WHERE wave=? ORDER BY rev DESC LIMIT 1',
                          (wave,)).fetchone()
        apps = cur.execute('SELECT key, name, rev FROM flows WHERE wave=? ORDER BY rev DESC LIMIT 20',
                           (wave,)).fetchall()
        out.append((wave, n, earn or 0, top_rev or 0, top[0] if top else '',
                    top[1] if top else '', int(age_sum / age_n) if age_n else None,
                    J([{'key': a[0], 'name': a[1], 'rev': a[2]} for a in apps])))
    cur.executemany('INSERT OR REPLACE INTO waves VALUES (?,?,?,?,?,?,?,?)', out)
    print('waves 入库 %d 条赛道（来自 flows）' % len(out))


def main():
    con = sqlite3.connect(DB)
    cur = con.cursor()
    # 垂类表由本脚本独占，重建时先删旧表（apps 等原有表不动）
    for t in ('styles', 'motions', 'flows', 'flow_screens', 'ads', 'ad_plays',
              'ad_anti', 'aso_apps', 'aso_patterns', 'brands', 'design_skills', 'waves'):
        cur.execute('DROP TABLE IF EXISTS %s' % t)
    cur.executescript(SCHEMA)
    for fn in (imp_styles, imp_motions, imp_flows, imp_ads, imp_aso,
               imp_brands, imp_design_skills, imp_waves):
        try:
            fn(cur)
        except Exception as e:  # noqa: BLE001
            print('!! %s 失败：%s' % (fn.__name__, e))
    con.commit()
    con.close()
    print('\n完成 → %s (%.1f MB)' % (DB, os.path.getsize(DB) / 1024 / 1024))


if __name__ == '__main__':
    main()
