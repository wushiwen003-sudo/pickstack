#!/usr/bin/env python3
"""把 data/raw/ 下的原始抓取结果导入 SQLite（库名取自 config/brand.json）。

零依赖，只用标准库 sqlite3。导入后服务端直接查库，不再依赖原站。
用法：python3 scripts/build_db.py
"""
import json
import os
import re
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, 'data', 'raw')
with open(os.path.join(ROOT, 'config', 'brand.json'), encoding='utf-8') as _f:
    DB_NAME = json.load(_f)['install']['db_name']
DB = os.path.join(ROOT, 'data', DB_NAME + '.db')


def jload(name, default=None):
    p = os.path.join(RAW, name)
    if not os.path.exists(p):
        print('  缺失 %s' % name)
        return default
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def mdload(name):
    p = os.path.join(RAW, 'md', name)
    if not os.path.exists(p):
        return ''
    with open(p, encoding='utf-8') as f:
        return f.read()


SCHEMA = """
CREATE TABLE IF NOT EXISTS apps (
  key TEXT PRIMARY KEY, store TEXT, app_id TEXT, name TEXT, developer TEXT,
  category TEXT, what TEXT, genre TEXT, is_game INTEGER, release_date TEXT,
  age_days INTEGER, rating REAL, ratings INTEGER, ratings_new_30d INTEGER,
  downloads_basis TEXT, downloads_month INTEGER, us_grossing_overall INTEGER,
  us_grossing_cat INTEGER, best_grossing_cat INTEGER, grossing_countries INTEGER,
  rev INTEGER, rev_lo INTEGER, rev_hi INTEGER, growth_pct REAL, on_grossing INTEGER,
  price REAL, url TEXT, has_iap INTEGER, rev_is_floor INTEGER, icon TEXT,
  dev_apps INTEGER, dev_rev INTEGER, ads_checked INTEGER, ads_active INTEGER,
  ads_new_7d INTEGER, ads_longest_days INTEGER, researched INTEGER, grade TEXT,
  why TEXT, page TEXT, spark TEXT, extra TEXT
);
CREATE INDEX IF NOT EXISTS idx_apps_rev ON apps(rev DESC);
CREATE INDEX IF NOT EXISTS idx_apps_cat ON apps(category);
CREATE INDEX IF NOT EXISTS idx_apps_store ON apps(store);
CREATE INDEX IF NOT EXISTS idx_apps_age ON apps(age_days);
CREATE INDEX IF NOT EXISTS idx_apps_growth ON apps(growth_pct DESC);

CREATE TABLE IF NOT EXISTS categories (
  category TEXT PRIMARY KEY, n INTEGER, fresh INTEGER, d90 INTEGER, top TEXT
);

CREATE TABLE IF NOT EXISTS stores (key TEXT PRIMARY KEY, shots TEXT, raw TEXT);

CREATE TABLE IF NOT EXISTS presets (
  name TEXT PRIMARY KEY, filters TEXT, total INTEGER, items TEXT
);

CREATE TABLE IF NOT EXISTS mcp_tools (
  tool TEXT PRIMARY KEY, args TEXT, text TEXT
);

CREATE TABLE IF NOT EXISTS docs (
  path TEXT PRIMARY KEY, title TEXT, body TEXT
);

CREATE TABLE IF NOT EXISTS waves (
  idx INTEGER PRIMARY KEY, raw TEXT
);

CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
"""

APP_COLS = [
    'key', 'store', 'app_id', 'name', 'developer', 'category', 'what', 'genre',
    'is_game', 'release_date', 'age_days', 'rating', 'ratings', 'ratings_new_30d',
    'downloads_basis', 'downloads_month', 'us_grossing_overall', 'us_grossing_cat',
    'best_grossing_cat', 'grossing_countries', 'rev', 'rev_lo', 'rev_hi',
    'growth_pct', 'on_grossing', 'price', 'url', 'has_iap', 'rev_is_floor',
    'icon', 'dev_apps', 'dev_rev', 'ads_checked', 'ads_active', 'ads_new_7d',
    'ads_longest_days', 'researched', 'grade', 'why', 'page',
]
KNOWN = set(APP_COLS)


def app_row(a):
    row = {}
    for c in APP_COLS:
        v = a.get(c)
        if isinstance(v, bool):
            v = 1 if v else 0
        row[c] = v
    row['spark'] = json.dumps(a.get('spark') or [], ensure_ascii=False)
    extra = {k: v for k, v in a.items() if k not in KNOWN and k not in ('spark', 'error')}
    row['extra'] = json.dumps(extra, ensure_ascii=False) if extra else None
    return row


def main():
    if os.path.exists(DB):
        os.remove(DB)
    con = sqlite3.connect(DB)
    con.executescript(SCHEMA)
    cur = con.cursor()

    # ---- apps：详情优先，列表补齐
    apps = jload('appdb_apps.json', {}) or {}
    bycat = jload('appdb_by_category.json', {}) or {}
    presets = jload('appdb_presets.json', {}) or {}
    home = jload('appdb_home.json', {}) or {}

    merged = {}
    for cat_items in bycat.values():
        for it in cat_items:
            merged.setdefault(it['key'], dict(it))
    for p in presets.values():
        for it in p.get('items') or []:
            merged.setdefault(it['key'], dict(it))
    for c in home.get('cats') or []:
        for it in c.get('top') or []:
            merged.setdefault(it['key'], dict(it))
    print('列表条目 %d，详情 %d' % (len(merged), len(apps)))

    # 详情覆盖列表字段
    for k, d in apps.items():
        if 'error' in d:
            continue
        base = merged.get(k, {})
        base.update({kk: vv for kk, vv in d.items() if vv is not None})
        merged[k] = base

    rows = [app_row(a) for a in merged.values()]
    cols = APP_COLS + ['spark', 'extra']
    cur.executemany(
        'INSERT OR REPLACE INTO apps (%s) VALUES (%s)'
        % (','.join(cols), ','.join('?' * len(cols))),
        [[r.get(c) for c in cols] for r in rows],
    )
    print('apps 入库 %d' % len(rows))

    # ---- categories
    crows = []
    for c in home.get('cats') or []:
        crows.append((c['category'], c.get('n'), c.get('fresh'), c.get('d90'),
                      json.dumps(c.get('top') or [], ensure_ascii=False)))
    cur.executemany('INSERT OR REPLACE INTO categories VALUES (?,?,?,?,?)', crows)
    print('categories 入库 %d' % len(crows))

    # ---- stores
    stores = jload('appdb_stores.json', {}) or {}
    srows = []
    for k, v in stores.items():
        srows.append((k, json.dumps(v.get('shots') or [], ensure_ascii=False),
                      json.dumps(v, ensure_ascii=False)))
    cur.executemany('INSERT OR REPLACE INTO stores VALUES (?,?,?)', srows)
    print('stores 入库 %d' % len(srows))

    # ---- presets
    prows = [(n, json.dumps(p.get('filters') or {}, ensure_ascii=False), p.get('total'),
              json.dumps(p.get('items') or [], ensure_ascii=False))
             for n, p in presets.items()]
    cur.executemany('INSERT OR REPLACE INTO presets VALUES (?,?,?,?)', prows)
    print('presets 入库 %d' % len(prows))

    # ---- mcp tools
    mcp = jload('mcp_trial.json', {}) or {}
    mrows = [(t, json.dumps(v.get('args') or {}, ensure_ascii=False), v.get('text'))
             for t, v in mcp.items()]
    cur.executemany('INSERT OR REPLACE INTO mcp_tools VALUES (?,?,?)', mrows)
    print('mcp_tools 入库 %d' % len(mrows))

    # ---- docs（垂类站点 Markdown）
    md_dir = os.path.join(RAW, 'md')
    drows = []
    if os.path.isdir(md_dir):
        for fn in sorted(os.listdir(md_dir)):
            body = mdload(fn)
            if not body:
                continue
            m = re.search(r'^#\s+(.+)$', body, re.M)
            title = m.group(1).strip() if m else fn
            path = '/' + fn.replace('_', '/').replace('.md', '')
            drows.append((path, title, body))
    cur.executemany('INSERT OR REPLACE INTO docs VALUES (?,?,?)', drows)
    print('docs 入库 %d' % len(drows))

    # ---- meta
    cur.executemany('INSERT OR REPLACE INTO meta VALUES (?,?)', [
        ('snap', home.get('snap') or ''),
        ('total_apps', str(home.get('total') or 0)),
        ('ncat', str(home.get('ncat') or 0)),
        ('imported_apps', str(len(rows))),
    ])

    con.commit()
    con.close()
    print('\n完成 → %s (%.1f MB)' % (DB, os.path.getsize(DB) / 1024 / 1024))


if __name__ == '__main__':
    main()
