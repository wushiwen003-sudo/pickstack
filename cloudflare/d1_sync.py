"""把 D1 的异步查询变成 Python 侧的同步调用。

tools.py（2031 行）全部用 `libs.q()` / `data.q()` 同步访问数据，一行都不
能改。D1 的 `stmt.all()` 返回 Promise，所以这里用 Pyodide 的 JSPI 把它包成
一个普通函数：Python 调用时挂起整个 Wasm 栈，等 Promise 落定后恢复执行。

两个前提
--------
1. `run_sync` 需要处在异步上下文里 —— Worker 的 `async def fetch` 满足。
2. 挂起等待**不占 CPU 预算**：官方文档明确「Waiting on network requests —
   such as fetch() calls, KV reads, or database queries — does not count
   toward CPU time」。所以阻塞等 D1 不花 10 ms。

踩过的四个坑（都留在这，免得下次重写）
--------------------------------------
1. **不能把 Promise 的结果拿回 Python 再读属性。**
   `run_sync(stmt.all())` 返回的是 borrowed proxy，取 `res.results` 时报
   ``This borrowed proxy was automatically destroyed when an iterator was
   exhausted``。必须在 JS 侧就把结果变成字符串。

2. **不能用 `js.eval` 造 JS 函数。**
   Workers 运行时禁掉了字符串代码生成，报 ``EvalError: Code generation from
   strings disallowed for this context``。

3. **所以走「链式 `.then(js.JSON.stringify)`」这条路。**
   不需要 eval，也不需要自己的 JS 模块：在 Promise proxy 上调 `.then` 是
   合法的 JS 方法调用，把 `js.JSON.stringify` 当回调传进去，返回值就是
   序列化好的字符串 —— 字符串是基本类型，跨界没有 proxy 生命周期问题。
   代价是 stringify 的是整个 D1Result，Python 侧自己取 `['results']`。

4. **`self.env.DB` 不是原始 JS 绑定。**
   SDK 的 `_EnvWrapper` 认出 `D1Database` 后会套一层 `_BindingWrapper`
   （workers/rpc.py），它把返回的 Promise 包成 Python coroutine，于是
   `stmt.all()` 交回来的是 coroutine，`.then` 就没了：
   ``AttributeError: 'coroutine' object has no attribute 'then'``。
   要先剥掉 wrapper 拿 `_binding`。

参数为什么走 JSON 而不是 Python list
------------------------------------
`stmt.bind(*args)` 直接传 Python 值时，`None` 经 Pyodide 隐式转换是 JS
`undefined`，D1 会当成「没传这个参数」而报 binding 数量不对。走 JSON 后
`None` → `null`，D1 认。d1_layer 那边已经用 `default=str` 处理了 datetime
这类非 JSON 类型。
"""
import json

import js
from pyodide.ffi import run_sync

try:
    from pyodide.ffi import jsnull
except ImportError:  # 老 Pyodide 没有这个哨兵
    jsnull = None


def _raw_binding(db):
    """剥掉 SDK 的 _BindingWrapper，拿原始 JS D1Database。

    判据是构造函数名，避免误伤本来就裸的绑定。
    """
    inner = getattr(db, '_binding', None)
    if inner is None:
        return db
    name = getattr(getattr(inner, 'constructor', None), 'name', '')
    if name == 'D1Database':
        return inner
    return db


def _bind(stmt, params):
    """把参数绑到 statement 上，None 显式转成 JS null。"""
    if not params:
        return stmt
    return stmt.bind(*[jsnull if p is None else p for p in params])


def make_sync_query(db):
    """返回一个 `sync_query(db, sql, params_json) -> json_str` 函数。

    签名对齐 D1Layer 的 sync_query 参数，方便以后换别的实现（本地 sqlite
    模拟、R2 快照等）。

    返回的 JSON 是整个 D1Result：`{"success":bool,"results":[...],"meta":{}}`
    """
    raw = _raw_binding(db)
    stringify = js.JSON.stringify

    def sync_query(_db, sql, params_json):
        params = json.loads(params_json)
        stmt = _bind(raw.prepare(sql), params)
        # Promise<string>，run_sync 在 JSPI 下同步等它落定
        out = run_sync(stmt.all().then(stringify))
        return str(out)

    return sync_query
