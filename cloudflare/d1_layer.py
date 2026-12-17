"""把 libs_layer / data_layer 的 sqlite3 访问换成 D1。

D1 的 JS 绑定只能 await 调用，而 tools.py 的 2031 行代码全是同步的
`libs.q(sql, args)` —— 直接改异步会波及所有工具。所以这里用 JSPI
（JavaScript Promise Integration）把异步 D1 调用在 Python 侧变成同步阻塞。

行对象契约：sqlite3.Row 支持 `r['col']` / `r.keys()` / `in` 判断，
tools.py 大量依赖这三点（见 libs_layer.grep 的 `keys = r.keys()`）。
所以这里返回 RowDict —— dict 子类，补上 keys() 方法。

REAL 列为什么要单独还原
-----------------------
本机 sqlite3 把 REAL 列读成 Python float，`25.0` 打印出来就是 `25.0`。
D1 这条路走的是 `JSON.stringify`，JS 侧 `25.0` 序列化后是 `25`，json.loads
回来成 int —— 于是线上 `search_ad_plays` 输出「25 秒」，本机是「25.0 秒」。
全库 17 个 REAL 列（apps.rating / ads.dur / hot_products.rev_usd_low …）
都有这个隐患，所以按表名查 PRAGMA 拿列类型再还原，而不是硬编码列名。
"""
import json
import re


class RowDict(dict):
    """dict + sqlite3.Row 的兼容点。

    sqlite3.Row 支持三件事，tools.py 与两个 layer 都依赖：
      1. `r['col']` 按列名取 —— dict 天然支持
      2. `r.keys()` 返回列名列表 —— dict 的 keys() 是视图，补一个方法版
      3. `r[0]` 按**位置**取第一列 —— dict 不支持，必须补
    第 3 点是实测踩出来的：`LibsLayer.q1` / `has` 写的是 `rows[0][0]`，
    直接喂 dict 会 KeyError: 0。
    """

    def keys(self):
        return list(super().keys())

    def __getitem__(self, k):
        if isinstance(k, int):
            # sqlite3.Row 的数字下标按列顺序取，D1 的 results 数组保序
            return list(self.values())[k]
        return super().__getitem__(k)


def _to_rows(payload):
    """D1 返回的 JSON -> RowDict 列表。

    sync_query 给回来的是整个 D1Result（``{"success","results","meta"}``），
    不是裸 results 数组 —— 因为没法用 js.eval 造函数在 JS 侧拆，只能
    ``.then(JSON.stringify)`` 整体序列化。顺手把 success/error 也拿到，
    错误信息比原来清楚。
    """
    if isinstance(payload, dict):
        if not payload.get('success', True):
            raise RuntimeError('D1 查询失败：%s' % (payload.get('error') or 'unknown'))
        payload = payload.get('results') or []
    return [RowDict(r) for r in payload]


# 浮点列的类型名（SQLite 的类型亲和性里这几个算 REAL）
_FLOAT_TYPES = {'REAL', 'FLOAT', 'DOUBLE', 'DOUBLE PRECISION'}

_WORD = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')


class D1Layer:
    """与 libs_layer.LibsLayer / data_layer.DataLayer 同形的 D1 后端。

    只实现 q / q1 / has / count —— 这是两个 layer 接触 DB 的全部面
    （已用 grep 确认：`.con` 只在两个 layer 内部使用，tools.py 不碰 DB）。
    """

    def __init__(self, db, sync_query):
        # db: JS 侧 D1Database 绑定
        # sync_query: 同步函数 (db, sql, args_json) -> results_json
        self.db = db
        self._sync = sync_query
        self._tables = None
        self._cols = {}      # table -> {col: declared_type}
        self._float = {}     # table -> frozenset(REAL 列名)

    # ---- 内部：schema
    def _raw(self, sql, args=()):
        out = self._sync(self.db, sql, json.dumps(list(args), default=str))
        return _to_rows(json.loads(out))

    def _table_names(self):
        if self._tables is None:
            rows = self._raw("SELECT name FROM sqlite_master WHERE type='table'")
            self._tables = {r['name'] for r in rows}
        return self._tables

    def _float_cols(self, table):
        """某张表的 REAL 列名集合（查一次就缓存）。"""
        if table in self._float:
            return self._float[table]
        cols = set()
        try:
            for r in self._raw('PRAGMA table_info("%s")' % table):
                if (r['type'] or '').upper() in _FLOAT_TYPES:
                    cols.add(r['name'])
        except Exception:  # noqa: BLE001 —— 拿不到就按无浮点列处理
            cols = set()
        self._float[table] = frozenset(cols)
        return self._float[table]

    def _float_cols_for_sql(self, sql):
        """从 SQL 文本里认出涉及的表，返回它们的 REAL 列名并集。

        只做词法扫描，不解析 SQL：命中表名就算。漏判（子查询里的表没扫到）
        的后果是那一列保持 int，与本机差一个 `.0`；误判的后果是把 INTEGER
        列转成 float —— 但 sqlite 本机对 REAL 列也是这个行为，所以只要
        表名判对就一致。
        """
        names = self._table_names()
        words = {w for w in _WORD.findall(sql)}
        hit = words & names
        out = set()
        for t in hit:
            out |= self._float_cols(t)
        return out

    @staticmethod
    def _restore_floats(rows, float_cols):
        """把 JSON 往返后变 int 的 REAL 值还原成 float。

        只动 int 且不是 bool 的值（bool 是 int 子类，不能碰）。
        """
        if not float_cols or not rows:
            return rows
        for r in rows:
            for c in float_cols:
                if c in r:
                    v = r[c]
                    if isinstance(v, int) and not isinstance(v, bool):
                        r[c] = float(v)
        return rows

    # ---- 对外面
    def q(self, sql, args=()):
        rows = self._raw(sql, args)
        return self._restore_floats(rows, self._float_cols_for_sql(sql))

    def q1(self, sql, args=()):
        rows = self.q(sql, args)
        return rows[0][0] if rows else None

    def has(self, table):
        return table in self._table_names()

    def count(self, table):
        if not self.has(table):
            return 0
        return self.q1('SELECT COUNT(*) FROM "%s"' % table) or 0
