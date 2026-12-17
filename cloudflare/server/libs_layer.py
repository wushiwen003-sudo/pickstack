#!/usr/bin/env python3
"""垂类库查询层：8 条工具线的结构化查询入口。

与 data_layer.py 分工：
  data_layer.py  App 库（apps / categories / stores / presets / docs）
  libs_layer.py  垂类库（styles / motions / flows / ads / aso / brands / design_skills / waves）

所有方法返回 dict / list，供 mcp_tools.py 组装成给 AI 读的 Markdown。
"""
import json
import sqlite3
import threading


def _j(s, default):
    if not s:
        return default
    try:
        return json.loads(s)
    except (ValueError, TypeError):
        return default


class LibsLayer:
    """垂类库查询层。

    两种后端：
      - 默认 `LibsLayer(db_path)` 走本机 sqlite3
      - `LibsLayer(backend=D1Layer(...))` 走 Cloudflare D1（见 cloudflare/d1_layer.py）
    backend 只要实现 q / q1 / has / count 即可，其余方法全走这四个。
    """

    def __init__(self, db_path=None, backend=None):
        self.db_path = db_path
        self._backend = backend
        # threading 在 Pyodide 里不可用（可导入但不工作），所以只有本机后端才建
        self._local = threading.local() if backend is None else None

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

    def _exact_then_like(self, table, exact_col, like_col, val, extra_exact=None):
        """按主键精确取一行，取不到再按名称模糊取 —— 精确优先。

        为什么需要：原来 9 个 get_* 都写成
        `WHERE slug=? OR name LIKE ? LIMIT 1`，**没有 ORDER BY**。
        SQLite 不保证 OR 各分支的返回顺序，实测传 `vinyls` 会返回
        `VinylSnap: Scan & Value Record`（`%vinyls%` 命中它的前缀 `VinylS`）——
        agent 以为拿到的是 A 款，实际是 B 款，且没有任何提示。

        现在：精确命中直接返回；只有精确取不到才退到模糊，模糊最多取 2 条，
        多于 1 条时把候选 slug 塞进 `ambiguous`，让调用方能提示「你是指哪个」。
        """
        if extra_exact:
            sql = 'SELECT * FROM "%s" WHERE "%s"=? OR "%s"=? LIMIT 1' % (
                table, exact_col, extra_exact)
            rows = self.q(sql, (val, val))
        else:
            rows = self.q('SELECT * FROM "%s" WHERE "%s"=? LIMIT 1' % (table, exact_col),
                          (val,))
        if rows:
            return rows
        return self.q('SELECT * FROM "%s" WHERE "%s" LIKE ? ORDER BY "%s" LIMIT 2'
                      % (table, like_col, exact_col), ('%' + val + '%',))

    def has(self, table):
        return self.q1("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)) is not None

    def count(self, table):
        return self.q1('SELECT COUNT(*) FROM %s' % table) or 0 if self.has(table) else 0

    # ------------------------------------------------------------ 计数概览

    def overview(self):
        return {t: self.count(t) for t in (
            'styles', 'motions', 'flows', 'flow_screens', 'ads', 'ad_plays',
            'ad_anti', 'aso_apps', 'aso_patterns', 'brands', 'design_skills', 'waves')}

    # ------------------------------------------------------------ styles

    def search_styles(self, q=None, limit=10, offset=0):
        """按关键词搜 UI 风格。命中 name / description / 配色 / 排版。"""
        where, args = [], []
        if q:
            like = '%' + q + '%'
            where.append('(name LIKE ? OR description LIKE ? OR body LIKE ?)')
            args += [like, like, like]
        wsql = (' WHERE ' + ' AND '.join(where)) if where else ''
        total = self.q1('SELECT COUNT(*) FROM styles' + wsql, args) or 0
        rows = self.q('SELECT * FROM styles%s ORDER BY name LIMIT ? OFFSET ?' % wsql,
                      args + [limit, offset])
        return {'total': total, 'items': [self._style(r) for r in rows]}

    def _style(self, r):
        d = dict(r)
        d['colors'] = _j(d.get('colors'), {})
        d['typography'] = _j(d.get('typography'), {})
        d['rounded'] = _j(d.get('rounded'), {})
        d.pop('body', None)
        return d

    def get_style(self, slug):
        rows = self._exact_then_like('styles', 'slug', 'name', slug)
        if not rows:
            return None
        d = self._style(rows[0])
        if len(rows) > 1:
            d['ambiguous'] = [r['slug'] for r in rows]
        d['body'] = rows[0]['body']
        return d

    # ------------------------------------------------------------ motions

    def search_motions(self, q=None, category=None, limit=10, offset=0):
        where, args = [], []
        if q:
            like = '%' + q + '%'
            where.append('(title LIKE ? OR en LIKE ? OR tags LIKE ? OR category_zh LIKE ?)')
            args += [like] * 4
        if category:
            where.append('(category=? OR category_zh=? OR category_en=?)')
            args += [category] * 3
        wsql = (' WHERE ' + ' AND '.join(where)) if where else ''
        total = self.q1('SELECT COUNT(*) FROM motions' + wsql, args) or 0
        rows = self.q('SELECT * FROM motions%s ORDER BY featured DESC, title LIMIT ? OFFSET ?' % wsql,
                      args + [limit, offset])
        return {'total': total, 'items': [self._motion(r) for r in rows]}

    def _motion(self, r, with_code=False):
        d = dict(r)
        d['tags'] = _j(d.get('tags'), [])
        d.pop('raw', None)
        if not with_code:
            d.pop('swiftui_code', None)
            d.pop('expo_code', None)
        return d

    def get_motion(self, slug, stack='both'):
        rows = self._exact_then_like('motions', 'slug', 'title', slug, extra_exact='mid')
        if not rows:
            return None
        d = self._motion(rows[0], with_code=True)
        if len(rows) > 1:
            d['ambiguous'] = [r['slug'] for r in rows]
        if stack == 'swiftui':
            d['expo_code'] = ''
        elif stack == 'expo':
            d['swiftui_code'] = ''
        return d

    def motion_categories(self):
        return [dict(r) for r in self.q(
            'SELECT category, category_zh, category_en, COUNT(*) n FROM motions '
            'GROUP BY category ORDER BY n DESC')]

    # ------------------------------------------------------------ flows

    def search_flows(self, q=None, category=None, flag=None, sort='rev',
                     limit=10, offset=0):
        """搜引导与付费墙拆解。flag 可筛付费墙特征（free_trial / exit_offer 等）。"""
        where, args = [], []
        if q:
            like = '%' + q + '%'
            where.append('(name LIKE ? OR developer LIKE ? OR category LIKE ? OR pricing LIKE ?)')
            args += [like] * 4
        if category:
            where.append('(category=? OR category_en=?)')
            args += [category] * 2
        if flag:
            # 用 json_extract 而不是 LIKE：json.dumps 默认带空格，LIKE '"x": true' 会漏
            if not flag.replace('_', '').isalnum():
                return {'total': 0, 'items': [], 'error': 'flag 只能含字母数字下划线'}
            where.append("json_extract(flags, '$.%s') = 1" % flag)
        wsql = (' WHERE ' + ' AND '.join(where)) if where else ''
        order = {'rev': 'rev DESC', 'screens': 'screen_count DESC',
                 'newest': 'age_days ASC', 'backlash': 'backlash_pct DESC'}.get(sort, 'rev DESC')
        total = self.q1('SELECT COUNT(*) FROM flows' + wsql, args) or 0
        rows = self.q('SELECT * FROM flows%s ORDER BY %s LIMIT ? OFFSET ?' % (wsql, order),
                      args + [limit, offset])
        return {'total': total, 'items': [self._flow(r) for r in rows]}

    def _flow(self, r):
        d = dict(r)
        d['paywall_steps'] = _j(d.get('paywall_steps'), [])
        d['exit_steps'] = _j(d.get('exit_steps'), [])
        d['flags'] = _j(d.get('flags'), {})
        d.pop('raw', None)
        return d

    def get_flow(self, slug):
        """按 slug / key / App 名取一款的完整逐屏拆解。

        精确匹配必须优先于模糊匹配：原来一条 SQL 用 `slug=? OR key=? OR name LIKE ?`
        加 `LIMIT 1`，没有排序 —— 实测传 `vinyls` 会被 `VinylSnap: Scan & Value Record`
        顶掉（`%vinyls%` 命中它的前缀 `VinylS`），返回的是另一款 App。
        改成先精确、再模糊，模糊命中多于一条时报出来而不是悄悄取第一条。
        """
        rows = self.q('SELECT * FROM flows WHERE slug=? OR key=? LIMIT 1', (slug, slug))
        if not rows:
            rows = self.q('SELECT * FROM flows WHERE name LIKE ? ORDER BY slug LIMIT 2',
                          ('%' + slug + '%',))
        if not rows:
            return None
        d = self._flow(rows[0])
        if len(rows) > 1:
            d['ambiguous'] = [r['slug'] for r in rows]
        d['screens'] = [self._screen(s) for s in self.q(
            'SELECT * FROM flow_screens WHERE slug=? ORDER BY idx', (d['slug'],))]
        return d

    def _screen(self, r):
        d = dict(r)
        d['texts'] = _j(d.get('texts'), [])
        d['buttons'] = _j(d.get('buttons'), [])
        return d

    def flow_stages(self):
        """各阶段的屏幕数分布（做引导流程时先看大盘）。"""
        return [dict(r) for r in self.q(
            'SELECT stage, stage_en, grp, COUNT(*) n FROM flow_screens '
            'GROUP BY stage ORDER BY n DESC')]

    def flow_flag_stats(self):
        """付费墙特征覆盖率：多少款做了免费试用 / 退出挽留 / 多档定价等。"""
        rows = self.q('SELECT flags FROM flows WHERE flags != ""')
        total = len(rows) or 1
        cnt = {}
        for r in rows:
            for k, v in _j(r['flags'], {}).items():
                if v:
                    cnt[k] = cnt.get(k, 0) + 1
        return [{'flag': k, 'n': v, 'pct': round(v * 100.0 / total, 1)}
                for k, v in sorted(cnt.items(), key=lambda kv: -kv[1])]

    def flow_pricing(self, limit=20):
        """真实定价文本样本（做付费墙定价时直接参考）。"""
        rows = self.q('SELECT name, rev, pricing, flags FROM flows '
                      'WHERE pricing != "" ORDER BY rev DESC LIMIT ?', (limit,))
        return [dict(r) for r in rows]

    # ------------------------------------------------------------ ads

    def search_ads(self, q=None, category=None, play=None, days_min=None,
                   sort='days', limit=10, offset=0):
        where, args = [], []
        if q:
            like = '%' + q + '%'
            where.append('(app LIKE ? OR title LIKE ? OR one LIKE ? OR cat LIKE ?)')
            args += [like] * 4
        if category:
            where.append('cat=?')
            args.append(category)
        if play:
            if not str(play).replace('-', '').replace('_', '').isalnum():
                return {'total': 0, 'items': [], 'error': 'play 只能含字母数字连字符'}
            where.append('plays LIKE ?')
            args.append('%%"%s"%%' % play)
        if days_min:
            where.append('days>=?')
            args.append(int(days_min))
        wsql = (' WHERE ' + ' AND '.join(where)) if where else ''
        order = {'days': 'days DESC', 'rev': 'rev DESC', 'dur': 'dur ASC'}.get(sort, 'days DESC')
        total = self.q1('SELECT COUNT(*) FROM ads' + wsql, args) or 0
        rows = self.q('SELECT * FROM ads%s ORDER BY %s LIMIT ? OFFSET ?' % (wsql, order),
                      args + [limit, offset])
        return {'total': total, 'items': [self._ad(r) for r in rows]}

    def _ad(self, r, with_report=False):
        d = dict(r)
        d['plays'] = _j(d.get('plays'), [])
        if not with_report:
            d.pop('report', None)
        return d

    def get_ad(self, ad_id):
        rows = self.q('SELECT * FROM ads WHERE id=?', (str(ad_id),))
        return self._ad(rows[0], with_report=True) if rows else None

    def ad_plays(self, q=None, limit=30):
        where, args = [], []
        if q:
            like = '%' + q + '%'
            where.append('(title LIKE ? OR essence LIKE ? OR psychology LIKE ?)')
            args += [like] * 3
        wsql = (' WHERE ' + ' AND '.join(where)) if where else ''
        rows = self.q('SELECT * FROM ad_plays%s ORDER BY hits DESC LIMIT ?' % wsql, args + [limit])
        out = []
        for r in rows:
            d = dict(r)
            d['execution'] = _j(d.get('execution'), [])
            d['ad_ids'] = _j(d.get('ad_ids'), [])
            d.pop('body', None)
            out.append(d)
        return out

    def get_ad_play(self, slug):
        rows = self._exact_then_like('ad_plays', 'slug', 'title', slug)
        if not rows:
            return None
        d = dict(rows[0])
        if len(rows) > 1:
            d['ambiguous'] = [r['slug'] for r in rows]
        d['execution'] = _j(d.get('execution'), [])
        d['ad_ids'] = _j(d.get('ad_ids'), [])
        # 附上该打法下的样本广告
        ids = d['ad_ids'][:10]
        if ids:
            q = 'SELECT * FROM ads WHERE id IN (%s) ORDER BY days DESC' % ','.join(['?'] * len(ids))
            d['samples'] = [self._ad(r) for r in self.q(q, ids)]
        return d

    def ad_anti(self):
        return [dict(r) for r in self.q('SELECT * FROM ad_anti')]

    def ad_tiers(self):
        return [dict(r) for r in self.q(
            'SELECT tier, COUNT(*) n, AVG(days) avg_days, AVG(rev) avg_rev '
            'FROM ads GROUP BY tier ORDER BY n DESC')]

    # ------------------------------------------------------------ aso

    def search_aso(self, q=None, category=None, pattern=None, tone=None,
                   sort='rev', limit=10, offset=0):
        where, args = [], []
        if q:
            like = '%' + q + '%'
            where.append('(title LIKE ? OR sub LIKE ? OR dev LIKE ? OR one LIKE ?)')
            args += [like] * 4
        if category:
            where.append('cat=?')
            args.append(category)
        if pattern:
            if not str(pattern).replace('-', '').replace('_', '').isalnum():
                return {'total': 0, 'items': [], 'error': 'pattern 只能含字母数字连字符'}
            where.append('plays LIKE ?')
            args.append('%%"%s"%%' % pattern)
        if tone:
            where.append('tone=?')
            args.append(tone)
        wsql = (' WHERE ' + ' AND '.join(where)) if where else ''
        # 默认排序从 rev 改成 ratn：aso_apps 换成自采后 rev 一律 0（Apple 不公开
        # 收入），按 rev 排等于随机。ratn（评分数）是公开真实数据，且原站那 1000
        # 款的 ratn 区间（375 万 → 516）本来就是按「有量」筛出来的，语义对得上。
        order = {'rev': 'rev DESC', 'rating': 'rat DESC', 'ratings': 'ratn DESC',
                 'newest': 'age ASC'}.get(sort, 'ratn DESC')
        total = self.q1('SELECT COUNT(*) FROM aso_apps' + wsql, args) or 0
        rows = self.q('SELECT * FROM aso_apps%s ORDER BY %s LIMIT ? OFFSET ?' % (wsql, order),
                      args + [limit, offset])
        return {'total': total, 'items': [self._aso(r) for r in rows]}

    def _aso(self, r):
        d = dict(r)
        d['thumbs'] = _j(d.get('thumbs'), [])
        d['plays'] = _j(d.get('plays'), [])
        d.pop('raw', None)
        return d

    def get_aso(self, app_id):
        rows = self._exact_then_like('aso_apps', 'id', 'title', str(app_id))
        if not rows:
            return None
        d = self._aso(rows[0])
        if len(rows) > 1:
            d['ambiguous'] = [r['id'] for r in rows]
        return d

    def aso_patterns(self, q=None, limit=30):
        where, args = [], []
        if q:
            like = '%' + q + '%'
            where.append('(title LIKE ? OR summary LIKE ? OR body LIKE ?)')
            args += [like] * 3
        wsql = (' WHERE ' + ' AND '.join(where)) if where else ''
        rows = self.q('SELECT * FROM aso_patterns%s LIMIT ?' % wsql, args + [limit])
        return [dict(r) for r in rows]

    def get_aso_pattern(self, slug):
        rows = self._exact_then_like('aso_patterns', 'slug', 'title', slug)
        if not rows:
            return None
        d = dict(rows[0])
        if len(rows) > 1:
            d['ambiguous'] = [r['slug'] for r in rows]
        # 附上用这个打法的样本 App
        # 同样：aso_apps 自采后 rev 一律 0，样本按 ratn 排（plays 字段自采后是空
        # 数组，这个查询在自采库上本来就命中 0 条；保留是给未来补评测标注留的口子）。
        hits = self.q('SELECT * FROM aso_apps WHERE plays LIKE ? ORDER BY ratn DESC LIMIT 8',
                      ('"%s"' % d['slug'],))
        d['samples'] = [self._aso(r) for r in hits]
        return d

    # ------------------------------------------------------------ brands

    def search_brands(self, q=None, category=None, mode=None, limit=10, offset=0):
        where, args = [], []
        if q:
            like = '%' + q + '%'
            where.append('(name LIKE ? OR soul LIKE ? OR body LIKE ?)')
            args += [like] * 3
        if category:
            where.append('cat=?')
            args.append(category)
        if mode:
            where.append('mode=?')
            args.append(mode)
        wsql = (' WHERE ' + ' AND '.join(where)) if where else ''
        total = self.q1('SELECT COUNT(*) FROM brands' + wsql, args) or 0
        rows = self.q('SELECT slug, name, cat, hue, mode, bg, acc, soul FROM brands%s '
                      'ORDER BY name LIMIT ? OFFSET ?' % wsql, args + [limit, offset])
        return {'total': total, 'items': [dict(r) for r in rows]}

    def get_brand(self, slug):
        rows = self._exact_then_like('brands', 'slug', 'name', slug)
        if not rows:
            return None
        d = dict(rows[0])
        if len(rows) > 1:
            d['ambiguous'] = [r['slug'] for r in rows]
        return d

    def brand_categories(self):
        return [dict(r) for r in self.q(
            'SELECT cat, COUNT(*) n FROM brands WHERE cat != "" GROUP BY cat ORDER BY n DESC')]

    # ------------------------------------------------------------ design skills

    def search_design_skills(self, q=None, category=None, limit=10, offset=0):
        where, args = [], []
        if q:
            like = '%' + q + '%'
            where.append('(name LIKE ? OR summary LIKE ? OR repo LIKE ?)')
            args += [like] * 3
        if category:
            where.append('cat=?')
            args.append(category)
        wsql = (' WHERE ' + ' AND '.join(where)) if where else ''
        total = self.q1('SELECT COUNT(*) FROM design_skills' + wsql, args) or 0
        rows = self.q('SELECT slug, name, repo, cat, scope, lic, summary FROM design_skills%s '
                      'LIMIT ? OFFSET ?' % wsql, args + [limit, offset])
        return {'total': total, 'items': [dict(r) for r in rows]}

    def get_design_skill(self, slug):
        rows = self._exact_then_like('design_skills', 'slug', 'name', slug)
        if not rows:
            return None
        d = dict(rows[0])
        if len(rows) > 1:
            d['ambiguous'] = [r['slug'] for r in rows]
        d['raw'] = _j(d.get('raw'), {})
        return d

    # ------------------------------------------------------------ waves

    def list_waves(self, q=None, limit=10, offset=0):
        where, args = [], []
        if q:
            where.append('name LIKE ?')
            args.append('%' + q + '%')
        wsql = (' WHERE ' + ' AND '.join(where)) if where else ''
        total = self.q1('SELECT COUNT(*) FROM waves' + wsql, args) or 0
        rows = self.q('SELECT * FROM waves%s ORDER BY n_earning DESC, n_apps DESC LIMIT ? OFFSET ?' % wsql,
                      args + [limit, offset])
        out = []
        for r in rows:
            d = dict(r)
            d['apps'] = _j(d.get('apps'), [])
            out.append(d)
        return {'total': total, 'items': out}

    def get_wave(self, name):
        rows = self._exact_then_like('waves', 'name', 'name', name)
        if not rows:
            return None
        d = dict(rows[0])
        if len(rows) > 1:
            d['ambiguous'] = [r['name'] for r in rows]
        d['apps'] = _j(d.get('apps'), [])
        # 附上赛道内 App 的引导拆解（如果有）
        keys = [a.get('key') for a in d['apps'] if a.get('key')]
        if keys:
            q = 'SELECT * FROM flows WHERE key IN (%s)' % ','.join(['?'] * len(keys))
            d['flows'] = [self._flow(r) for r in self.q(q, keys)]
        return d

    # ------------------------------------------------------------ 全文检索

    GREP_SOURCES = (
        ('styles', ('name', 'description', 'body'), 'style'),
        ('motions', ('title', 'en', 'swiftui_code', 'expo_code'), 'motion'),
        ('flows', ('name', 'pricing', 'backlash_quote'), 'flow'),
        ('ads', ('app', 'title', 'one'), 'ad'),
        ('ad_plays', ('title', 'essence', 'psychology'), 'ad_play'),
        ('aso_apps', ('title', 'sub', 'one'), 'aso'),
        ('aso_patterns', ('title', 'summary', 'body'), 'aso_pattern'),
        ('brands', ('name', 'soul', 'body'), 'brand'),
        ('design_skills', ('name', 'summary', 'repo'), 'design_skill'),
    )

    def grep(self, pattern, limit=60):
        """跨垂类库 grep：支持正则。

        SQL 层不用 LIKE 预筛 —— 用户传的是正则，LIKE 会把它当字面量漏掉结果。
        改成全表扫 + Python 侧正则匹配；这些表都在几万行量级，够快。
        """
        import re
        try:
            rx = re.compile(pattern, re.I)
        except re.error as e:
            return {'error': '正则有误：%s' % e}
        hits = []
        for table, cols, kind in self.GREP_SOURCES:
            if not self.has(table):
                continue
            try:
                rows = self.q('SELECT * FROM %s' % table)
            except Exception:  # noqa: BLE001
                continue
            for r in rows:
                keys = r.keys()
                ref = r['slug'] if 'slug' in keys else (r['id'] if 'id' in keys else '')
                name = (r['name'] if 'name' in keys else
                        (r['title'] if 'title' in keys else
                         (r['app'] if 'app' in keys else ref)))
                found = None
                for col in cols:
                    if col not in keys:
                        continue
                    for ln in (r[col] or '').split('\n'):
                        if rx.search(ln):
                            found = ln.strip()[:300]
                            break
                    if found:
                        break
                if found:
                    hits.append({'kind': kind, 'ref': ref, 'name': name, 'line': found})
                    if len(hits) >= limit:
                        return {'hits': hits, 'truncated': True}
        return {'hits': hits, 'truncated': False}
