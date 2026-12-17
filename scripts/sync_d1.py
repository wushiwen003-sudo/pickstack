#!/usr/bin/env python3
"""把本机 data/pickstack.db 同步到 Cloudflare D1。

为什么需要
----------
线上 Worker 读的是 D1，本机建库链（build_db / build_libs / build_waves /
build_notebooks / imp_self_apps …）改的是本地 sqlite。两者不同步，线上 API
就会一直返回旧口径 —— 实测线上仍是「App 库 2,923 个 App」「UI 风格 301」
「赛道 229」，而本机已经是 3,510 / 361 / 262。仓库里原先没有任何灌库脚本。

D1 的三个硬限制（全部实测，不是猜的）
--------------------------------------
1. **单条语句最多 101 个绑定变量**（SQLite SQLITE_MAX_VARIABLE_NUMBER）。
   试 1000 个直接报 `too many SQL variables at offset 328`。所以每条 INSERT
   的行数 = 101 // 列数；apps 33 列 → 一次 3 行。
2. **batch 里的 `meta.changes` 只报最后一条语句的 changes**，不是批总量
   （实测 50 条 INSERT 报 changes=1，实际写入 50 行）。所以校验必须回读
   `COUNT(*)`，不能信 meta。
3. **命令行传大 JSON 会撞 ARG_MAX**。走 `--body` 传原始 JSON，且每批控制
   体积；正文列最长 1.3 MB（docs.body），一批塞太多会超请求体上限。

策略
----
逐表「DELETE 全表 + 分批 INSERT」，在一个批里完成，表内不会出现半新半旧。
表小（< 200 行）一次性一个 batch；大表按行分批，批间回读计数。

    python3 scripts/sync_d1.py --check                 # 只比对，不写
    python3 scripts/sync_d1.py --table apps waves      # 只同步指定表
    python3 scripts/sync_d1.py --apply                 # 真正写入

注意：**本机库必须先跑过 scripts/rebrand_data.py --apply**。D1 里存的是
已品牌化的正文，本机若还是原站文案，灌进去会把线上品牌退回 STRINGERS
（实测 brands.body 300 行有 501 处差异正是这个原因）。
"""
import argparse
import json
import os
import sqlite3
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))

import d1cli  # noqa: E402

DB = os.path.join(ROOT, 'data', 'pickstack.db')

# D1 单语句绑定变量上限（实测 101，留 1 个余量）
MAX_VARS = 100
# 单批请求体上限（字节）。**这是 macOS 的单参数长度上限，不是 D1 的限制。**
# cf d1 query 的 --body 是一个命令行参数，macOS 的 MAX_ARG_STRLEN 是 1 MB
# （实测二分：1,018,679 字节 OK，再大就 OSError: Argument list too long）。
# 第一次灌 apps 就是按「估算体积 3 MB」切批，撞的正是这个 —— D1 本身收 1.3 MB
# 的 docs.body 毫无问题。留 200 KB 余量给 JSON 转义与外壳。
MAX_BODY = 800_000
# 单批最多语句数。实测 400 条 OK，但批太大失败时重试代价高。
MAX_STMTS = 200


def local_tables(con):
    return [r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]


def cols_of(con, t):
    return [r[1] for r in con.execute('PRAGMA table_info("%s")' % t)]


def pk_of(con, t):
    pk = [r[1] for r in con.execute('PRAGMA table_info("%s")' % t) if r[5]]
    return pk or ['rowid']


def col_types(con, t):
    return {r[1]: (r[2] or '').upper()
            for r in con.execute('PRAGMA table_info("%s")' % t)}


def fp_expr(typ):
    """指纹表达式。

    REAL 列不能比 LENGTH(CAST(col AS TEXT))：SQLite 的 REAL 亲和性下 25.0 == 25，
    D1 会把 25.0 存成 25，CAST 成文本后长度就差 2 个字符。实测 ext_products.rating
    522 行逐行值完全相同，只因 255 个整数值 rating 在 D1 侧是 `1` 而非 `1.0`，
    长度和差 345 —— 会被误判成「需要同步」，白灌 589 行还可能把浮点身份弄丢。
    所以 REAL 列比 ROUND(SUM(col), 6) 的数值和。
    """
    if typ == 'REAL':
        return 'CAST(ROUND(SUM("%s"), 6) AS TEXT)'
    return 'SUM(LENGTH(CAST("%s" AS TEXT)))'


def fingerprint(con, t, cols, types=None):
    """表内容指纹：行数 + 每列一个聚合值。

    用聚合而不是 CRC：sqlite 两侧都能算，且能定位到「哪一列」不一致。
    """
    types = types or col_types(con, t)
    expr = ', '.join(fp_expr(types.get(c, '')) % c for c in cols)
    sql = 'SELECT COUNT(*) AS n, %s FROM "%s"' % (expr, t)
    r = con.execute(sql).fetchone()
    return [r[0]] + [v or 0 for v in r[1:]]


def remote_fingerprint(t, cols, types):
    expr = ', '.join(fp_expr(types.get(c, '')) % c for c in cols)
    sql = 'SELECT COUNT(*) AS n, %s FROM "%s"' % (expr, t)
    r = d1cli.rows(sql)[0]
    # 必须和 fingerprint() 一样把 NULL 归一成 0，否则「整列全是 NULL」会被
    # 误判成不一致：SUM(LENGTH(...)) 在全 NULL 列上返回 NULL，本机侧 `v or 0`
    # 归成 0，D1 侧返回 JSON null → 0 != None → 假差异。
    # 实测 aso_apps 换自采后 sub/sl/vid/tone/one/flow 6 列全 NULL，同步完
    # 复核一直报「仍有不一致」，逐列对比两侧都是 None —— 就是这个 bug。
    return [r['n']] + [v or 0 for k, v in r.items() if k != 'n']


def build_batches(con, t, cols, pk=None):
    """生成 [{'sql':..,'params':[..]}, ...] —— 全部 INSERT，调用方自己加 DELETE。

    每条 INSERT 的行数受绑定变量上限约束：rows_per_stmt = max(1, MAX_VARS // len(cols))。
    批的切分按**序列化后的真实字节数**，不是估算 —— 估算会漏掉 JSON 转义
    （中文在 ensure_ascii=False 下不转义，但引号/反斜杠/控制字符会膨胀），
    第一次灌 apps 就是按估算切批撞的 ARG_MAX。

    单行超限的行（docs./apps/index 的 body 有 1.3 MB）走分片追加：
    先 INSERT 一行把大列留空，再 UPDATE 用 `col = col || ?` 逐段拼回去。
    代价是这条路径不能和其他语句同批（必须顺序执行），所以单独 yield。
    """
    ph = '(%s)' % ', '.join(['?'] * len(cols))
    rows_per = max(1, MAX_VARS // max(1, len(cols)))
    cur = con.execute('SELECT %s FROM "%s"' % (
        ', '.join('"%s"' % c for c in cols), t))
    batch = []
    buf = []
    size = 0
    bsize = 0  # 当前 batch 已积累的序列化字节数
    oversized = []

    def stmt_size(sql, params):
        return len(json.dumps({'sql': sql, 'params': params},
                              ensure_ascii=False).encode('utf-8'))

    def flush_buf():
        nonlocal buf, size, bsize
        if not buf:
            return
        sql = 'INSERT INTO "%s" (%s) VALUES %s' % (
            t, ', '.join('"%s"' % c for c in cols), ', '.join([ph] * len(buf)))
        params = [v for row in buf for v in row]
        batch.append({'sql': sql, 'params': params})
        bsize += stmt_size(sql, params)
        buf = []
        size = 0

    def flush_batch():
        nonlocal batch, bsize
        if batch:
            yield_batch = batch
            batch = []
            bsize = 0
            return yield_batch
        return None

    # 累计的是「这条语句序列化后的真实字节数」。按估算切批不可靠：
    # 估算只算了参数长度，漏了 SQL 文本本身，而 styles.body / apps.extra 这类
    # 大正文列会让一条语句的 SQL 文本与参数同量级 —— 实测按估算切出来的
    # styles 单批 5.2 MB、apps 单批 1.1 MB，都超了 macOS 的 1 MB 单参数上限。
    for row in cur:
        vals = list(row)
        one_sql = 'INSERT INTO "%s" (%s) VALUES %s' % (
            t, ', '.join('"%s"' % c for c in cols), ph)
        sz = stmt_size(one_sql, vals)
        if sz > MAX_BODY:
            if not pk:
                raise RuntimeError(
                    '%s 有单行超上限（%d 字节）且表没有主键，无法分片追加。'
                    % (t, sz))
            oversized.append(vals)
            continue
        if buf and (len(buf) >= rows_per or size + sz > MAX_BODY):
            flush_buf()
        buf.append(vals)
        size += sz
        # 必须连 batch 的累计体积一起看：只卡语句数（200 条）时，
        # 一条语句塞 3 行 styles 就是 600 行正文，远超 1 MB。
        if len(batch) >= MAX_STMTS or bsize + size > MAX_BODY:
            flush_buf()
            b = flush_batch()
            if b:
                yield b
    flush_buf()
    b = flush_batch()
    if b:
        yield b

    # 超大行：每个大列单独分片，单条语句单发（顺序必须保证，不能同批）
    for vals in oversized:
        for st in chunked_insert(t, cols, pk, vals):
            yield [st]


def chunked_insert(t, cols, pk, vals):
    """把一行超大的数据拆成「INSERT 占位 + 逐段 UPDATE 追加」。

    只对超长的**文本**列分片；其余列正常 INSERT。大列先写空串，之后每段
    `col = col || ?` 拼上去，每段控制在 MAX_BODY 以内。
    """
    idx = {c: i for i, c in enumerate(cols)}
    pk_idx = [idx[k] for k in pk]
    big = [c for c in cols
           if isinstance(vals[idx[c]], str) and len(vals[idx[c]]) > 200_000]

    head = list(vals)
    for c in big:
        head[idx[c]] = ''
    ph = '(%s)' % ', '.join(['?'] * len(cols))
    sql = 'INSERT INTO "%s" (%s) VALUES %s' % (
        t, ', '.join('"%s"' % c for c in cols), ph)
    yield {'sql': sql, 'params': head}

    where = ' AND '.join('"%s" = ?' % k for k in pk)
    for c in big:
        text = vals[idx[c]]
        # 每段留足余量：一个批只放一条语句，JSON 外壳与 SQL 文本都要算进去
        step = MAX_BODY // 2
        for off in range(0, len(text), step):
            yield {'sql': 'UPDATE "%s" SET "%s" = "%s" || ? WHERE %s'
                          % (t, c, c, where),
                   'params': [text[off:off + step]] + [vals[i] for i in pk_idx]}


def send(stmts, label):
    # 预检：--body 是命令行参数，超了会在 exec 阶段才炸（OSError: Argument list
    # too long），那时已经没法给出有用的上下文。这里先按真实序列化体积拦下来。
    body = json.dumps({'batch': stmts}, ensure_ascii=False).encode('utf-8')
    if len(body) > 1_000_000:
        raise RuntimeError('%s 批体积 %d 字节超 macOS 单参数上限（1 MB）'
                           % (label, len(body)))
    r = d1cli.batch(stmts)
    bad = [x for x in r if isinstance(x, dict) and not x.get('success', True)]
    if bad:
        raise RuntimeError('%s 有 %d 条语句失败：%s'
                           % (label, len(bad), str(bad[0])[:400]))
    return r


def sync_table(con, t, apply):
    cols = cols_of(con, t)
    if not cols:
        return None
    n_local = con.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    if not apply:
        return n_local

    # 先清空再灌：表内不会出现半新半旧。DELETE 单独发一条，确认成功再灌。
    send([{'sql': 'DELETE FROM "%s"' % t}], '%s 清空' % t)

    sent = 0
    for i, batch in enumerate(build_batches(con, t, cols, pk_of(con, t)), 1):
        send(batch, '%s 第 %d 批' % (t, i))
        sent += len(batch)
        if i % 20 == 0:
            print('    %s 已发 %d 批 / %d 条语句' % (t, i, sent), flush=True)

    # 校验必须回读 —— meta.changes 只报批内最后一条语句，不可信。
    n_remote = d1cli.rows('SELECT COUNT(*) AS n FROM "%s"' % t)[0]['n']
    if n_remote != n_local:
        raise RuntimeError('%s 行数对不上：本机 %d，D1 %d' % (t, n_local, n_remote))
    return n_local


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true', help='真正写入（默认只比对）')
    ap.add_argument('--table', nargs='*', help='只处理这些表')
    ap.add_argument('--all', action='store_true',
                    help='同步全部表（默认只同步内容不一致的表）')
    a = ap.parse_args()

    if not os.path.exists(DB):
        raise SystemExit('找不到本机库：%s' % DB)
    con = sqlite3.connect(DB)

    remote = set(d1cli.tables())
    local = set(local_tables(con))
    only_local = local - remote
    if only_local:
        print('⚠️  本机有、D1 没有的表（会被跳过）：%s' % sorted(only_local))

    tabs = sorted(local & remote)
    if a.table:
        missing = set(a.table) - local
        if missing:
            raise SystemExit('本机没有这些表：%s' % sorted(missing))
        tabs = [t for t in tabs if t in a.table]

    todo = []
    print('%-16s %8s %8s  %s' % ('表', '本机', 'D1', '状态'))
    print('-' * 56)
    for t in tabs:
        cols = cols_of(con, t)
        types = col_types(con, t)
        lf = fingerprint(con, t, cols, types)
        rf = remote_fingerprint(t, cols, types)
        same = lf == rf
        mark = '✓' if same else '✗'
        print('%-16s %8d %8d  %s' % (t, lf[0], rf[0], mark))
        if not same:
            diff = [cols[i] for i in range(len(cols)) if lf[i + 1] != rf[i + 1]]
            print('      差异列：%s' % diff[:8])
        if not same or (a.all and a.apply):
            todo.append(t)

    if not todo:
        print('\nD1 与本机一致，无需同步。')
        return 0

    print('\n待同步：%s' % todo)
    if not a.apply:
        print('干跑结束。加 --apply 真正写入。')
        return 0

    t0 = time.time()
    for t in todo:
        print('\n▶ %s' % t, flush=True)
        n = sync_table(con, t, True)
        print('  ✓ %s → %d 行' % (t, n), flush=True)

    # 全量复核
    print('\n=== 复核 ===')
    bad = []
    for t in todo:
        cols = cols_of(con, t)
        types = col_types(con, t)
        lf = fingerprint(con, t, cols, types)
        rf = remote_fingerprint(t, cols, types)
        ok = lf == rf
        print('%-16s %s' % (t, '✓' if ok else '✗'))
        if not ok:
            bad.append(t)
            print('      差异列：%s' % [cols[i] for i in range(len(cols))
                                       if lf[i + 1] != rf[i + 1]][:8])
    con.close()
    print('\n耗时 %.1fs' % (time.time() - t0))
    if bad:
        print('❌ 仍有不一致：%s' % bad)
        return 2
    print('✅ D1 已与本机一致')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
