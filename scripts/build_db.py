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
    _BRAND = json.load(_f)
DB_NAME = _BRAND['install']['db_name']
AUTH_MODE = (_BRAND.get('auth') or {}).get('mode', 'open')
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
  name TEXT PRIMARY KEY, filters TEXT, total INTEGER, items TEXT,
  total_claimed INTEGER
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

    # raw 里少数 App 的 icon 是 null，但它们的 icon 只存在于别处（icon_cache 抓取
    # 缓存，已 gitignore），重建时补不回来 —— 这是已知缺口，不影响统计口径。
    rows = [app_row(a) for a in merged.values()]
    cols = APP_COLS + ['spark', 'extra']
    cur.executemany(
        'INSERT OR REPLACE INTO apps (%s) VALUES (%s)'
        % (','.join(cols), ','.join('?' * len(cols))),
        [[r.get(c) for c in cols] for r in rows],
    )
    print('apps 入库 %d' % len(rows))

    # ---- categories
    # 【不要直接写 raw 里的 n / fresh / d90 / top】—— appdb_home.json 里那几个数字
    # 是原站全量口径（AI视频 n=996、约会交友 n=2530，合计 91,885），而本库只导入了
    # 2,923 行。直接写会让「类目 App 数」比库里实际多 31 倍，health_check 也会一直
    # 判 aggregate_mismatch。
    #
    # 三个口径都是对 apps 表重算的（逐类核对 74/74 一致）：
    #   n     = 该类 App 数
    #   fresh = age_days <= 365
    #   d90   = age_days <= 90
    #   top   = 该类按 rev 降序的前 min(3, n) 个，字段 key/name/store/icon/rev
    #
    # 另有两类（其它 / 未分类）只在 appdb_apps.json 的详情里出现、home.cats 里没有，
    # 必须从 apps 表补出来 —— 否则这两类 App 在类目页上查不到，类目数也少 2。
    TOP_N = 3
    top_fields = ('key', 'name', 'store', 'icon', 'rev')
    cat_names = [c['category'] for c in (home.get('cats') or [])]
    for (cat,) in cur.execute(
            'SELECT DISTINCT category FROM apps WHERE category IS NOT NULL'):
        if cat not in cat_names:
            cat_names.append(cat)
    crows = []
    for name in cat_names:
        rows = cur.execute(
            'SELECT key, name, store, icon, rev FROM apps WHERE category = ? '
            'ORDER BY rev DESC LIMIT ?', (name, TOP_N)).fetchall()
        if not rows:
            continue
        n = cur.execute('SELECT COUNT(*) FROM apps WHERE category = ?',
                        (name,)).fetchone()[0]
        fresh = cur.execute(
            'SELECT COUNT(*) FROM apps WHERE category = ? AND age_days <= 365',
            (name,)).fetchone()[0]
        d90 = cur.execute(
            'SELECT COUNT(*) FROM apps WHERE category = ? AND age_days <= 90',
            (name,)).fetchone()[0]
        top = [dict(zip(top_fields, r)) for r in rows]
        crows.append((name, n, fresh, d90,
                      json.dumps(top, ensure_ascii=False)))
    cur.executemany('INSERT OR REPLACE INTO categories VALUES (?,?,?,?,?)', crows)
    print('categories 入库 %d（n / fresh / d90 / top 按 apps 表重算）' % len(crows))

    # ---- stores
    stores = jload('appdb_stores.json', {}) or {}
    srows = []
    for k, v in stores.items():
        srows.append((k, json.dumps(v.get('shots') or [], ensure_ascii=False),
                      json.dumps(v, ensure_ascii=False)))
    cur.executemany('INSERT OR REPLACE INTO stores VALUES (?,?,?)', srows)
    print('stores 入库 %d' % len(srows))

    # ---- presets
    # total 同样不能直接写 raw：appdb_presets.json 里的 total 是原站全量口径
    # （top_all 声称 442,878，实际库内 2,923）。按 filters 的真实语义对 apps 重算，
    # 原值存进 total_claimed 备查。
    prows = []
    for name, p in presets.items():
        f = p.get('filters') or {}
        where, args = [], []
        if f.get('age_max_days') is not None:
            where.append('age_days <= ?')
            args.append(f['age_max_days'])
        if f.get('rev_min') is not None:
            where.append('rev >= ?')
            args.append(f['rev_min'])
        if f.get('store'):
            where.append('store = ?')
            args.append(f['store'])
        if f.get('ads') == 'active':
            where.append('ads_active > 0')
        sql = 'SELECT COUNT(*) FROM apps'
        if where:
            sql += ' WHERE ' + ' AND '.join(where)
        total = cur.execute(sql, tuple(args)).fetchone()[0]
        prows.append((name, json.dumps(f, ensure_ascii=False), total,
                      json.dumps(p.get('items') or [], ensure_ascii=False),
                      p.get('total')))
    cur.executemany('INSERT OR REPLACE INTO presets VALUES (?,?,?,?,?)', prows)
    print('presets 入库 %d（total 按 filters 重算，原值存 total_claimed）' % len(prows))

    # ---- mcp tools
    # mcp_tools.text 是原站抓下来的「工具回放缓存」，feed 等工具会把它整段拼进输出
    # （见 server/tools.py 的 _t_feed）。原文末尾带一段原站的额度话术：
    #   [Stringers 免登录试查 18/20（今日）· 解锁全部 23 个工具…30 秒免费领 STRINGERS_API_KEY…]
    # open 模式下既没有额度也没有 Key，这段留着就是**对外撒谎**：agent 会把
    # 「18/20（今日）」当成真有限额，转头去跟用户要 API Key。
    # 所以 open 模式整段砍掉（连同前面的 `---` 分隔线），key / phone 模式保留。
    # rebrand_data.py 只换品牌与工具数，砍不掉这段 —— 必须在入库时处理。
    mcp = jload('mcp_trial.json', {}) or {}
    trial_tail = re.compile(r'\n*---\n*\[Stringers 免登录试查[^\]]*\]\s*$')
    mrows, cut = [], 0
    for t, v in mcp.items():
        text = v.get('text')
        if AUTH_MODE == 'open' and text:
            new_text, n = trial_tail.subn('', text)
            cut += n
            text = new_text.rstrip()
        mrows.append((t, json.dumps(v.get('args') or {}, ensure_ascii=False), text))
    cur.executemany('INSERT OR REPLACE INTO mcp_tools VALUES (?,?,?)', mrows)
    print('mcp_tools 入库 %d%s'
          % (len(mrows),
             '（open 模式：砍掉 %d 条原站额度话术）' % cut if cut else ''))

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
    # total_apps / ncat 同样按库内实际写，原站全量值存 *_claimed。
    # （health_check 会比 meta.ncat 与 categories 实际行数，不改就永远判 WARN。）
    cur.executemany('INSERT OR REPLACE INTO meta VALUES (?,?)', [
        ('snap', home.get('snap') or ''),
        ('total_apps', str(len(merged))),
        ('ncat', str(len(crows))),
        ('imported_apps', str(len(merged))),
        ('total_apps_claimed', str(home.get('total') or 0)),
        ('ncat_claimed', str(home.get('ncat') or 0)),
    ])

    con.commit()
    con.close()
    print('\n完成 → %s (%.1f MB)' % (DB, os.path.getsize(DB) / 1024 / 1024))


if __name__ == '__main__':
    main()
