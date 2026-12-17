#!/usr/bin/env python3
"""数据访问层：所有 App 库查询走这里，接口形状对齐原站 /api/appdb2/*。"""
import json
import os
import sqlite3
import threading

APP_FIELDS = [
    'key', 'store', 'app_id', 'name', 'developer', 'category', 'what', 'genre',
    'is_game', 'release_date', 'age_days', 'rating', 'ratings', 'ratings_new_30d',
    'downloads_basis', 'downloads_month', 'us_grossing_overall', 'us_grossing_cat',
    'best_grossing_cat', 'grossing_countries', 'rev', 'rev_lo', 'rev_hi',
    'growth_pct', 'on_grossing', 'price', 'url', 'has_iap', 'rev_is_floor',
    'icon', 'dev_apps', 'dev_rev', 'ads_checked', 'ads_active', 'ads_new_7d',
    'ads_longest_days', 'researched', 'grade', 'why', 'page',
]

SORTS = {
    'rev': 'rev DESC NULLS LAST',
    'growth': 'growth_pct DESC NULLS LAST',
    'newest': 'age_days ASC NULLS LAST',
    'rating': 'rating DESC NULLS LAST',
    'ratings': 'ratings DESC NULLS LAST',
    'downloads': 'downloads_month DESC NULLS LAST',
}


class DataLayer:
    """App 库查询层。

    两种后端：默认走本机 sqlite3；`backend=D1Layer(...)` 走 Cloudflare D1
    （见 cloudflare/d1_layer.py）。backend 只要实现 q / q1 即可。
    """

    def __init__(self, db_path=None, backend=None):
        self.db_path = db_path
        self._backend = backend
        # threading 在 Pyodide 里不可用（可导入但不工作），所以只有本机后端才建
        self._local = threading.local() if backend is None else None
        self._cache = {}

    # ---- 连接
    @property
    def con(self):
        if self._backend is not None:
            raise RuntimeError('D1 后端没有同步连接对象，用 q() / q1()')
        c = getattr(self._local, 'con', None)
        if c is None:
            c = sqlite3.connect(self.db_path)
            c.row_factory = sqlite3.Row
            c.execute('PRAGMA journal_mode=WAL')
            self._local.con = c
        return c

    def q(self, sql, args=()):
        if self._backend is not None:
            return self._backend.q(sql, args)
        return self.con.execute(sql, args).fetchall()

    def q1(self, sql, args=()):
        if self._backend is not None:
            return self._backend.q1(sql, args)
        r = self.con.execute(sql, args).fetchone()
        return r[0] if r else None

    # ---- 计数
    def count_apps(self):
        return self.q1('SELECT COUNT(*) FROM apps') or 0

    def count_cats(self):
        return self.q1('SELECT COUNT(*) FROM categories') or 0

    def meta(self, k, d=''):
        v = self.q1('SELECT v FROM meta WHERE k=?', (k,))
        return v if v is not None else d

    # ---- 行 → dict
    def _row(self, r, full=False):
        d = {k: r[k] for k in r.keys() if k in APP_FIELDS}
        spark = r['spark'] if 'spark' in r.keys() else None
        if spark:
            try:
                d['spark'] = json.loads(spark)
            except Exception:  # noqa: BLE001
                pass
        if full:
            extra = r['extra'] if 'extra' in r.keys() else None
            if extra:
                try:
                    d.update(json.loads(extra))
                except Exception:  # noqa: BLE001
                    pass
        return d

    # ---- home
    def home(self):
        if 'home' in self._cache:
            return self._cache['home']
        cats = []
        for r in self.q('SELECT * FROM categories ORDER BY n DESC'):
            try:
                top = json.loads(r['top'] or '[]')
            except Exception:  # noqa: BLE001
                top = []
            cats.append({'category': r['category'], 'n': r['n'], 'fresh': r['fresh'],
                         'd90': r['d90'], 'top': top})
        h = {
            'snap': self.meta('snap'),
            'total': self.count_apps(),
            'ncat': self.count_cats(),
            'cats': cats,
        }
        self._cache['home'] = h
        return h

    # ---- list
    def list_apps(self, f):
        where, args = [], []
        if f.get('category'):
            where.append('category=?')
            args.append(f['category'])
        if f.get('store'):
            where.append('store=?')
            args.append(f['store'])
        if f.get('q'):
            where.append('(name LIKE ? OR what LIKE ? OR developer LIKE ?)')
            like = '%' + f['q'] + '%'
            args += [like, like, like]
        if f.get('rev_min'):
            where.append('rev>=?')
            args.append(int(f['rev_min']))
        if f.get('rev_max'):
            where.append('rev<=?')
            args.append(int(f['rev_max']))
        if f.get('age_max_days'):
            where.append('age_days<=?')
            args.append(int(f['age_max_days']))
        if f.get('small_team'):
            where.append('(dev_apps IS NULL OR dev_apps<=3)')
        if f.get('ads') == 'active':
            where.append('ads_active>0')
        elif f.get('ads') == 'none':
            where.append('(ads_checked=1 AND (ads_active IS NULL OR ads_active=0))')

        wsql = (' WHERE ' + ' AND '.join(where)) if where else ''
        order = SORTS.get(f.get('sort') or 'rev', SORTS['rev'])
        limit = max(1, min(int(f.get('limit') or 30), 200))
        offset = max(0, int(f.get('offset') or 0))

        total = self.q1('SELECT COUNT(*) FROM apps' + wsql, args) or 0
        rows = self.q('SELECT * FROM apps%s ORDER BY %s LIMIT ? OFFSET ?' % (wsql, order),
                      args + [limit, offset])
        items = [self._row(r) for r in rows]

        stats = None
        if f.get('category') and not offset:
            stats = self._cat_stats(f['category'])
        return {'total': total, 'items': items, 'stats': stats}

    def _cat_stats(self, cat):
        r = self.q('SELECT COUNT(*) n, AVG(rev) avg_rev, MAX(rev) max_rev, '
                   'AVG(rating) avg_rating, SUM(CASE WHEN age_days<=365 THEN 1 ELSE 0 END) fresh '
                   'FROM apps WHERE category=?', (cat,))
        if not r:
            return None
        r = r[0]
        return {'n': r['n'], 'avg_rev': r['avg_rev'], 'max_rev': r['max_rev'],
                'avg_rating': r['avg_rating'], 'fresh': r['fresh']}

    # ---- app
    def app(self, key):
        r = self.q('SELECT * FROM apps WHERE key=?', (key,))
        if not r:
            return None
        d = self._row(r[0], full=True)
        # 补充同开发者其他 App
        if d.get('developer'):
            sib = self.q('SELECT * FROM apps WHERE developer=? AND key!=? ORDER BY rev DESC LIMIT 8',
                         (d['developer'], key))
            d['dev_other'] = [self._row(x) for x in sib]
        # 补充同品类竞品
        if d.get('category'):
            comp = self.q('SELECT * FROM apps WHERE category=? AND key!=? ORDER BY rev DESC LIMIT 8',
                          (d['category'], key))
            d['competitors'] = [self._row(x) for x in comp]
        return d

    # ---- store
    def store(self, key):
        r = self.q('SELECT shots, raw FROM stores WHERE key=?', (key,))
        if not r:
            return None
        try:
            return json.loads(r[0]['raw'])
        except Exception:  # noqa: BLE001
            return {'shots': json.loads(r[0]['shots'] or '[]')}

    # ---- suggest
    def suggest(self, q):
        if not q or len(q.strip()) < 2:
            return []
        like = '%' + q.strip() + '%'
        rows = self.q(
            'SELECT * FROM apps WHERE name LIKE ? OR what LIKE ? ORDER BY rev DESC LIMIT 10',
            (like, like))
        out = []
        for r in rows:
            d = self._row(r)
            out.append({'key': d['key'], 'name': d['name'], 'developer': d.get('developer'),
                        'store': d['store'], 'icon': d.get('icon'), 'rev': d.get('rev'),
                        'category': d.get('category')})
        return out

    # ---- board（选品清单页）
    def board(self, bid):
        if not bid:
            return {'error': 'missing id'}
        key = 'board:' + bid
        if key in self._cache:
            return self._cache[key]
        # 用固定种子挑一批高收入新品，生成可分享清单
        import random as _r
        rnd = _r.Random(bid)
        rows = self.q('SELECT * FROM apps WHERE rev>=1000 AND age_days<=365 '
                      'ORDER BY rev DESC LIMIT 300')
        picks = rnd.sample(list(rows), min(18, len(rows))) if rows else []
        items = [self._row(x) for x in picks]
        b = {'id': bid, 'title': '选品清单', 'count': len(items), 'items': items,
             'snap': self.meta('snap')}
        self._cache[key] = b
        return b

    # ---- 文本检索（供 MCP 工具用）
    def search_text(self, table, col, kw, limit=20):
        like = '%' + kw + '%'
        return self.q('SELECT * FROM %s WHERE %s LIKE ? LIMIT ?' % (table, col), (like, limit))

    def doc(self, path):
        r = self.q('SELECT * FROM docs WHERE path=?', (path,))
        return dict(r[0]) if r else None

    def docs(self):
        return [dict(r) for r in self.q('SELECT path, title FROM docs ORDER BY path')]

    def mcp_text(self, tool):
        r = self.q('SELECT text FROM mcp_tools WHERE tool=?', (tool,))
        return r[0]['text'] if r else None
