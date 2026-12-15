"""把 libs_layer / data_layer 的 sqlite3 访问换成 D1。

D1 的 JS 绑定只能 await 调用，而 tools.py 的 2031 行代码全是同步的
`libs.q(sql, args)` —— 直接改异步会波及所有工具。所以这里用 JSPI
（JavaScript Promise Integration）把异步 D1 调用在 Python 侧变成同步阻塞。

行对象契约：sqlite3.Row 支持 `r['col']` / `r.keys()` / `in` 判断，
tools.py 大量依赖这三点（见 libs_layer.grep 的 `keys = r.keys()`）。
所以这里返回 RowDict —— dict 子类，补上 keys() 方法。
"""
import json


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
    """D1 返回的 JSON -> RowDict 列表。"""
    return [RowDict(r) for r in payload]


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

    def q(self, sql, args=()):
        out = self._sync(self.db, sql, json.dumps(list(args), default=str))
        return _to_rows(json.loads(out))

    def q1(self, sql, args=()):
        rows = self.q(sql, args)
        return rows[0][0] if rows else None

    def has(self, table):
        if self._tables is None:
            rows = self.q("SELECT name FROM sqlite_master WHERE type='table'")
            self._tables = {r['name'] for r in rows}
        return table in self._tables

    def count(self, table):
        if not self.has(table):
            return 0
        return self.q1('SELECT COUNT(*) FROM "%s"' % table) or 0
