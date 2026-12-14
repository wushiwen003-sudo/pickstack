#!/usr/bin/env python3
"""垂类库抓取器：把原站 8 条工具线的数据底料抓到 data/raw/。

只抓公开、免登录、无鉴权的静态数据文件与 Markdown：
  styles    301 套 UI 风格 DESIGN.md        /styles/cards/<slug>.md
  motion    100 条动效 catalog + 源码        /motion/catalog.json + /motion/code/*
  flows     166 款引导与付费墙逐屏拆解        /flows/catalog.json
  ads       814 条常青广告索引 + 26 打法卡     /ads/ads_814_index.json + /ads/plays/*.md
  aso       1000 款商店页索引 + 22 打法卡     /aso/aso_1000_index.json + /aso/patterns/*.md
  brands    300 家品牌 DESIGN.md             /brands/（页面内嵌 JSON）+ /brands/md/<slug>.md
  skills    743 个设计 Skill 实测索引         /skills/reports/index.json
  preflight 26 条提审红线                    /preflight/index.md
  plays     打法库                           /plays/index.md

增量落盘：每抓一批就写盘，中断后可续跑。
用法：
  python3 scripts/fetch_libs.py styles
  python3 scripts/fetch_libs.py all
  python3 scripts/fetch_libs.py all --only styles,motion
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, 'data', 'raw')
LIB = os.path.join(RAW, 'lib')
ORIGIN = os.environ.get('STRINGERS_ORIGIN', 'https://stringers.io').rstrip('/')
UA = ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/126.0 Safari/537.36')


def ensure():
    os.makedirs(LIB, exist_ok=True)


def fetch(path, timeout=60, retries=4):
    """抓一个 URL，返回字节。429/5xx 指数退避重试。"""
    url = path if path.startswith('http') else ORIGIN + path
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(3 * (i + 1))
                continue
            raise
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 * (i + 1))
    raise last


def fetch_text(path, **kw):
    return fetch(path, **kw).decode('utf-8', 'replace')


def fetch_json(path, **kw):
    return json.loads(fetch_text(path, **kw))


def save_json(name, obj):
    ensure()
    p = os.path.join(LIB, name)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    return p


def save_text(name, text):
    ensure()
    p = os.path.join(LIB, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f:
        f.write(text)
    return p


def load_json(name, default=None):
    p = os.path.join(LIB, name)
    if not os.path.exists(p):
        return default
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def slugs_from_index(index_md, pattern):
    return sorted(set(re.findall(pattern, index_md)))


# ------------------------------------------------------------------ styles

def fetch_styles():
    """301 套 UI 风格：先抓索引拿 slug，再逐个抓 DESIGN.md。"""
    idx = fetch_text('/styles/index.md')
    save_text('styles_index.md', idx)
    slugs = slugs_from_index(idx, r'cards/([a-z0-9-]+)\.md')
    print('[styles] 索引 %d 套' % len(slugs))

    out = load_json('styles.json', {}) or {}
    todo = [s for s in slugs if s not in out]
    print('  待抓 %d（已有 %d）' % (len(todo), len(out)))
    for i, s in enumerate(todo, 1):
        try:
            out[s] = fetch_text('/styles/cards/%s.md' % s)
        except Exception as e:  # noqa: BLE001
            print('  ✗ %s %s' % (s, e))
            continue
        if i % 20 == 0:
            save_json('styles.json', out)
            print('  %d/%d' % (i, len(todo)))
        time.sleep(0.15)
    save_json('styles.json', out)
    print('[styles] 完成 %d 套 → styles.json' % len(out))
    return out


# ------------------------------------------------------------------ motion

def fetch_motion():
    """100 条动效：catalog.json + SwiftUI / Expo 源码。"""
    cat = fetch_json('/motion/catalog.json')
    save_json('motion_catalog.json', cat)
    items = cat.get('items') or []
    print('[motion] catalog %d 条' % len(items))

    tsv = fetch_text('/motion/index.tsv')
    save_text('motion_index.tsv', tsv)

    code = load_json('motion_code.json', {}) or {}
    todo = []
    for it in items:
        for key in ('swiftui', 'expo'):
            c = (it.get(key) or {}).get('code')
            if c and c not in code:
                todo.append(c)
    print('  待抓源码 %d 个' % len(todo))
    for i, c in enumerate(todo, 1):
        try:
            code[c] = fetch_text(c)
        except Exception as e:  # noqa: BLE001
            print('  ✗ %s %s' % (c, e))
            continue
        if i % 20 == 0:
            save_json('motion_code.json', code)
            print('  %d/%d' % (i, len(todo)))
        time.sleep(0.12)
    save_json('motion_code.json', code)
    print('[motion] 完成 %d 份源码' % len(code))
    return cat


# ------------------------------------------------------------------ flows

def fetch_flows():
    """166 款引导与付费墙逐屏拆解（含每屏 OCR 文本）。"""
    cat = fetch_json('/flows/catalog.json', timeout=120)
    save_json('flows_catalog.json', cat)
    n = len(cat) if isinstance(cat, list) else len(cat.get('items') or [])
    screens = sum(len(a.get('screens') or []) for a in (cat if isinstance(cat, list) else cat.get('items') or []))
    print('[flows] %d 款 App · %d 屏' % (n, screens))
    return cat


# ------------------------------------------------------------------ ads

def fetch_ads():
    """814 条常青广告索引 + 26 张打法卡 + 逐帧拆解报告。"""
    idx = fetch_json('/ads/ads_814_index.json', timeout=120)
    save_json('ads_index.json', idx)
    ads = idx.get('items') or idx if isinstance(idx, list) else idx.get('ads') or []
    print('[ads] 索引 %d 条' % len(ads))

    idx_md = fetch_text('/ads/index.md')
    save_text('ads_index.md', idx_md)
    plays = slugs_from_index(idx_md, r'/ads/plays/([a-z0-9-]+)\.md')
    print('  打法卡 %d 张' % len(plays))

    out = load_json('ads_plays.json', {}) or {}
    for i, s in enumerate(plays, 1):
        if s in out:
            continue
        try:
            out[s] = fetch_text('/ads/plays/%s.md' % s)
        except Exception as e:  # noqa: BLE001
            print('  ✗ %s %s' % (s, e))
            continue
        time.sleep(0.15)
    save_json('ads_plays.json', out)
    print('  打法卡完成 %d' % len(out))

    # 逐帧拆解报告：先抓 120 条高连投样本（按 days 降序）
    ids = sorted({str(a.get('id')) for a in ads if a.get('id')},
                 key=lambda x: -next((a.get('days') or 0) for a in ads if str(a.get('id')) == x))
    reps = load_json('ads_reports.json', {}) or {}
    todo = [i for i in ids[:120] if i not in reps]
    print('  待抓逐帧报告 %d 条' % len(todo))
    for i, aid in enumerate(todo, 1):
        try:
            reps[aid] = fetch_text('/ads/reports/%s.md' % aid)
        except Exception as e:  # noqa: BLE001
            print('  ✗ %s %s' % (aid, e))
            continue
        if i % 20 == 0:
            save_json('ads_reports.json', reps)
            print('  %d/%d' % (i, len(todo)))
        time.sleep(0.15)
    save_json('ads_reports.json', reps)
    print('[ads] 完成：%d 打法卡 + %d 逐帧报告' % (len(out), len(reps)))
    return idx


# ------------------------------------------------------------------ aso

def fetch_aso():
    """1000 款商店页索引 + 22 张打法卡。"""
    idx = fetch_json('/aso/aso_1000_index.json', timeout=120)
    save_json('aso_index.json', idx)
    apps = idx.get('apps') or []
    print('[aso] 索引 %d 款 · 打法 %s · 公式 %s'
          % (len(apps), len(idx.get('patterns') or []), len(idx.get('formulas') or [])))

    idx_md = fetch_text('/aso/index.md')
    save_text('aso_index.md', idx_md)
    pats = slugs_from_index(idx_md, r'/aso/patterns/([a-z0-9-]+)\.md')
    print('  打法卡 %d 张' % len(pats))

    out = load_json('aso_patterns.json', {}) or {}
    for s in pats:
        if s in out:
            continue
        try:
            out[s] = fetch_text('/aso/patterns/%s.md' % s)
        except Exception as e:  # noqa: BLE001
            print('  ✗ %s %s' % (s, e))
            continue
        time.sleep(0.15)
    save_json('aso_patterns.json', out)
    print('[aso] 完成 %d 张打法卡' % len(out))
    return idx


# ------------------------------------------------------------------ brands

def fetch_brands():
    """300 家品牌：页面内嵌 JSON 拿元数据 + 逐家抓 DESIGN.md。"""
    html = fetch_text('/brands/', timeout=120)
    save_text('brands_page.html', html)
    slugs = sorted(set(re.findall(r'"slug":"([a-z0-9-]+)"', html)))
    print('[brands] 页面内 %d 家' % len(slugs))

    out = load_json('brands.json', {}) or {}
    todo = [s for s in slugs if s not in out]
    print('  待抓 DESIGN.md %d（已有 %d）' % (len(todo), len(out)))
    for i, s in enumerate(todo, 1):
        try:
            out[s] = fetch_text('/brands/md/%s.md' % s)
        except Exception as e:  # noqa: BLE001
            print('  ✗ %s %s' % (s, e))
            continue
        if i % 20 == 0:
            save_json('brands.json', out)
            print('  %d/%d' % (i, len(todo)))
        time.sleep(0.15)
    save_json('brands.json', out)
    print('[brands] 完成 %d 家' % len(out))
    return out


# ------------------------------------------------------------------ skills

def fetch_skills():
    """743 个设计 Skill 实测索引。"""
    idx = fetch_json('/skills/reports/index.json', timeout=120)
    save_json('skills_index.json', idx)
    n = len(idx.get('skills') or [])
    print('[skills] %d 个 Skill' % n)
    return idx


# ------------------------------------------------------------------ 文档类

DOC_PAGES = {
    'preflight': '/preflight/index.md',
    'plays': '/plays/index.md',
    'today': '/today.md',
    'reports': '/reports.md',
    'tools': '/tools/index.md',
    'about': '/about.md',
}


def fetch_docs():
    for name, path in DOC_PAGES.items():
        try:
            save_text('%s_index.md' % name, fetch_text(path))
            print('[docs] %-10s ✓' % name)
        except Exception as e:  # noqa: BLE001
            print('[docs] %-10s ✗ %s' % (name, e))
        time.sleep(0.2)


# ------------------------------------------------------------------ 入口

ALL = {
    'styles': fetch_styles,
    'motion': fetch_motion,
    'flows': fetch_flows,
    'ads': fetch_ads,
    'aso': fetch_aso,
    'brands': fetch_brands,
    'skills': fetch_skills,
    'docs': fetch_docs,
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('what', nargs='?', default='all')
    ap.add_argument('--only', default='', help='逗号分隔，只跑这几项')
    args = ap.parse_args()

    names = list(ALL) if args.what == 'all' else [args.what]
    if args.only:
        names = [n.strip() for n in args.only.split(',') if n.strip() in ALL]

    t0 = time.time()
    for n in names:
        try:
            ALL[n]()
        except Exception as e:  # noqa: BLE001
            print('!! %s 失败：%s' % (n, e))
    print('\n全部完成，用时 %.0f 秒 → %s' % (time.time() - t0, LIB))


if __name__ == '__main__':
    main()
