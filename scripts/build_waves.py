#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""赛道（waves）自研发现算法 —— 纯 Python 3.13 标准库，零依赖。

背景
----
「赛道」= 一件具体的事：先有一家做出量，别人再跟进。判断口径是
「近 3 个月有新进者且赚到钱（月入 >= $1K）」的家数。

原来的 waves 表是从 flows.wave 字段反推的 15 条，不是自己算的。
本脚本直接从 apps 表全量 2,923 行自己算出赛道，只写 waves 表。

算法思路（5 步）
----------------
1) 中文短语词表（自动挖掘，不依赖分词库）
   what 是一句话中文定位。标准库没有分词器，所以先用「左右邻接熵 + PMI」
   从全部 what 里挖出真正的短语词表：
     - 候选 = 所有 2~6 字中文 n-gram
     - 过滤低频（< 3 次）
     - 过滤左右邻接熵过低的（说明它只是某个更长词的固定片段，如「频编辑」）
     - 过滤 PMI 过低的（说明它是两个独立词硬拼的，如「和电」）
     - 去掉被更长词包含且频次接近的冗余短词、首尾是虚词的伪词
   再用最长正向匹配 + 单字兜底做分词。

2) 概念（concept）= 同义 / 强共现的词簇
   一个 App 的特征 = what 的中文词 + App 名里的英文词（tracker / scanner / vpn…）。
   中文词和英文词常常说的是同一件事（「扫描」= scanner），所以先在「词」这一侧
   做一次平均连接层次聚类，相似度用「出现 App 集合的 Jaccard」，把同义 / 强共现
   的词并成一个概念。后续所有计算都在概念上做，天然解决中英混写问题。
   同时给每个概念算「品类熵」：熵越高说明它越是跨品类的泛词（ai / video / 手机），
   熵低的才是「一件具体的事」。

3) 种子赛道 = 具体概念上的闭合频繁项集（closed frequent itemsets）
   「一件具体的事」在数据里表现为「几个具体概念总是同时出现」：
     植物 + 识别 + 养护  -> 「拍照识别植物并给养护指南」
     pdf + 扫描 + 文档   -> 「手机扫描文档转 PDF」
   只用品类熵 < MAX_ENTROPY 的概念做 tidset 版 Apriori，挖 size 2~3 的闭合项集
   （闭合 = 没有同样支持度的超集，天然去掉「植物」这种只有一半信息的父集）。
   过滤：
     - 项集内任意两概念 Jaccard >= PAIR_JAC 的丢弃（那是同义重复，不是赛道）
     - 横跨 >= 6 个品类且纯度 < 0.3 的丢弃（那是泛词组合）

4) 贪心定簇 + 画像合并
   按覆盖 App 数从大到小排种子，一个 App 只进第一条赛道（保证赛道之间不重叠，
   避免「扫描 PDF」和「PDF 扫描」变成两条）。然后给每条赛道算「概念画像」
   （覆盖 >= 40% 成员的概念），画像余弦 >= MERGE_THR 的赛道再合并一次，
   收掉「睡眠/冥想」与「睡眠追踪」这类近义簇。

5) 收尾：没被任何赛道覆盖的 App，按它与各赛道画像的余弦归入最像的一条
   （>= ASSIGN_THR）；归不进去的孤立 App 不成赛道（赛道至少 3 个 App）。

赛道名生成
----------
不用品类名（「健康健美」这种无信息量），而是：
   取簇内 what 的中文词，按覆盖 App 数排序，保留覆盖 >= 40% 的词，去掉互为
   子串的冗余，取最多 3 个，按它们在代表句（簇内月入最高的那句 what）里出现
   的先后顺序拼成「A与B」「A、B与C」。
   如果拼出来的名字恰好等于某个品类名（等于没信息量），退回代表句原文。

排序
----
口径对齐原站：按「近 3 个月（age_days <= 90）新进且月入 >= $1K 的家数」降序，
其次按总赚钱家数 n_earning，再按 n_apps。
注意：下游 server/libs_layer.list_waves() 会按 n_earning DESC, n_apps DESC 重排，
本脚本的排序只体现在写入顺序与控制台输出里。

用法
----
    python3 scripts/build_waves.py            # 计算 + 写库 + 打印前 25 条
    python3 scripts/build_waves.py --dry-run  # 只算不写
    python3 scripts/build_waves.py --top 40   # 打印更多
"""
import argparse
import collections
import heapq
import json
import math
import os
import re
import sqlite3
import statistics

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'data', 'pickstack.db')

# ---------------------------------------------------------------- 可调参数
MIN_FREQ = 3        # 词表挖掘：n-gram 最小出现次数
MIN_ENTROPY = 0.8   # 词表挖掘：左右邻接熵下限（越低越像固定片段）
MIN_PMI = 1.3       # 词表挖掘：与最佳二分切分相比的独立性比率下限
MAX_WORD = 6        # 词表挖掘：最长中文词
MIN_WORD_DF = 2     # 只出现 1 次的词不参与聚类（噪声）
MIN_SUP = 3         # 种子赛道最小 App 数
MAX_K = 3           # 项集最大长度（几个概念共同定义一件事）
TERM_JAC = 0.30     # 词 -> 概念 的 Jaccard 阈值
MAX_ENTROPY = 3.0   # 概念品类熵上限（超过 = 泛词，不参与定赛道）
PAIR_JAC = 0.5      # 同一项集内两概念 Jaccard 上限（超过 = 同义重复）
MERGE_THR = 0.5     # 赛道画像余弦 >= 该值则合并
ASSIGN_THR = 0.6    # 剩余 App 归入赛道的最低画像余弦
MIN_APPS = 3        # 一条赛道至少几个 App
NEW_DAYS = 90       # 「近 3 个月」
EARN_REV = 1000     # 「赚到钱」= 月入 >= $1K

# what 里的无信息量词（介词 / 泛化动词 / 万能名词），不参与命名也不参与聚类
STOP = set('''的 了 和 与 及 并 或 等 在 为 是 把 被 让 给 向 从 到 对 有 可 能 会 可以 一个 提供 支持 使用 通过 帮助 用户 轻松 快速 简单 全新 官方 免费 每天 每日 随时 任何 更多 各种 多种 各类 其它 所有 以及 一键 智能 个性化 定制 专属 打造 发现 探索 分享 社区 平台 应用 工具 服务 系统 软件 助手 管家 大全 指南 记录 管理 追踪'''.split())

# App 名里的英文泛词
EN_STOP = set('''the and for with your you app apps free pro plus lite daily day new all from get use my me of to in on at by is are ai smart best top it its this that or as an be can will not now more most any every into out up off over per via vs let just like make made how what who when where why'''.split())

# 单独出现时没有信息量的词（「聊天」「设计」「工具」）：不能单独当赛道名，
# 也不能单独组合成种子赛道
GENERIC = set('''ai 聊天 设计 学习 阅读 编辑 生成 播放 识别 扫描 记录 存储 清理 安全 导航
管理 追踪 工具 应用 平台 服务 助手 视频 照片 图片 音频 音乐 文本 文档 文件 计划
课程 游戏 故事 内容 社区 直播 语音 实时 智能 计算'''.split())

CJK = '\u4e00-\u9fff'
ZH = re.compile('[%s]' % CJK)

# 泛品类：品类名本身不是「一件具体的事」，不能直接当赛道名。
# 本库 72 个品类（购物电商 / 医疗健康 / 植物识别 / 扫描PDF …）全都是具体的一件事，
# 所以这里是空集；换数据源时如果引入「工具」「社交」这类泛品类，往这里加。
VAGUE_CATEGORY = set()


# ================================================================ 1. 分词
def segments(text):
    """切成连续中文片段 / 英文数字片段：[(kind, s)]，kind = 'c' | 'l'"""
    out = []
    for m in re.finditer(r'[\u4e00-\u9fff]+|[a-zA-Z0-9]+', text or ''):
        s = m.group(0)
        out.append(('c', s) if ZH.match(s) else ('l', s.lower()))
    return out


def _entropy(counter):
    total = sum(counter.values())
    return -sum(v / total * math.log(v / total, 2) for v in counter.values())


def mine_vocab(docs):
    """从全部 what 里挖中文短语词表：{词: 出现次数}"""
    cnt = collections.Counter()
    left = collections.defaultdict(collections.Counter)
    right = collections.defaultdict(collections.Counter)
    for d in docs:
        for kind, s in segments(d):
            if kind != 'c':
                continue
            n = len(s)
            for L in range(2, min(MAX_WORD, n) + 1):
                for i in range(n - L + 1):
                    g = s[i:i + L]
                    cnt[g] += 1
                    left[g][s[i - 1] if i > 0 else '^'] += 1
                    right[g][s[i + L] if i + L < n else '$'] += 1

    total = sum(cnt.values()) or 1
    cands = {}
    for g, c in cnt.items():
        if c < MIN_FREQ:
            continue
        # 邻接熵低 => 它只是更长词的固定片段
        if min(_entropy(left[g]), _entropy(right[g])) < MIN_ENTROPY:
            continue
        # PMI：与所有二分切分比，取最小值；太小 => 两词独立，硬拼在一起
        worst = None
        for k in range(1, len(g)):
            a, b = g[:k], g[k:]
            if cnt[a] < 2 or cnt[b] < 2:
                continue
            ratio = (c / total) / ((cnt[a] / total) * (cnt[b] / total))
            worst = ratio if worst is None else min(worst, ratio)
        if worst is not None and worst < MIN_PMI:
            continue
        cands[g] = c
    # 去掉被更长词包含、且频次接近的冗余短词
    keep = {}
    for g in sorted(cands, key=len, reverse=True):
        c = cands[g]
        if any(g in L and cnt[L] >= 0.75 * c for L in keep):
            continue
        keep[g] = c
    # 去掉首尾是虚词的伪词（「和电」「理与」这类）
    bad_head = '的和与及并或了等在为是把被让给向从到对'
    bad_tail = '的和与及并或了等在为是把被让给向从到'
    return {g: c for g, c in keep.items() if g[0] not in bad_head and g[-1] not in bad_tail}


def tokenize(text, vocab):
    """最长正向匹配 + 单字兜底"""
    toks = []
    for kind, s in segments(text):
        if kind == 'l':
            if len(s) >= 2:
                toks.append(s)
            continue
        i, n = 0, len(s)
        while i < n:
            hit = None
            for L in range(min(MAX_WORD, n - i), 1, -1):
                if s[i:i + L] in vocab:
                    hit = s[i:i + L]
                    break
            if hit:
                toks.append(hit)
                i += len(hit)
            else:
                toks.append(s[i:i + 1])
                i += 1
    return toks


def name_tokens(name):
    """App 名里的英文词（只参与聚类，不参与命名）"""
    return [w for w in re.findall(r'[a-z0-9]+', (name or '').lower())
            if len(w) >= 3 and w not in EN_STOP]


# ================================================================ 2. 层次聚类
def avg_link(n, sim, thr):
    """平均连接层次聚类（Lance-Williams 增量更新）。sim[(i,j)] 且 i<j。
    返回 [[成员下标], ...]"""
    members = {i: [i] for i in range(n)}
    size = {i: 1 for i in range(n)}
    ver = collections.Counter()
    active = set(range(n))
    heap = [(-s, i, j, 0, 0) for (i, j), s in sim.items()]
    heapq.heapify(heap)
    while heap:
        ns, i, j, vi, vj = heapq.heappop(heap)
        if i not in active or j not in active or vi != ver[i] or vj != ver[j]:
            continue
        if -ns < thr:
            break
        if size[i] < size[j]:
            i, j = j, i
        si, sj = size[i], size[j]
        upd = {}
        for key in [k for k in sim if k[0] in (i, j) or k[1] in (i, j)]:
            o = key[1] if key[0] in (i, j) else key[0]
            x = sim.get((min(i, o), max(i, o)), 0.0)
            y = sim.get((min(j, o), max(j, o)), 0.0)
            del sim[key]
            upd[(min(i, o), max(i, o))] = (si * x + sj * y) / (si + sj)
        sim.update(upd)
        members[i] += members[j]
        del members[j]
        size[i] = si + sj
        del size[j]
        active.discard(j)
        ver[i] += 1
        for (a, b), v in upd.items():
            heapq.heappush(heap, (-v, a, b, ver[a], ver[b]))
    return list(members.values())


def jaccard(a, b):
    u = len(a | b)
    return len(a & b) / u if u else 0.0


def cos_sets(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / math.sqrt(len(a) * len(b))


# ================================================================ 3. 概念
def build_concepts(items):
    """词 -> 概念。items[i] = App i 的词集合。
    词侧平均连接聚类，相似度 = 出现 App 集合的 Jaccard。
    返回 (groups, t2c, tids)：概念成员词、词到概念 id、概念覆盖的 App 集合。"""
    sup = collections.defaultdict(set)
    for i, s in enumerate(items):
        for t in s:
            sup[t].add(i)
    terms = sorted(sup, key=lambda t: (-len(sup[t]), t))
    m = len(terms)
    sim = {}
    for a in range(m):
        A = sup[terms[a]]
        if len(A) < 2:
            continue
        for b in range(a + 1, m):
            B = sup[terms[b]]
            inter = len(A & B)
            if inter < 2:
                continue
            j = inter / len(A | B)
            if j >= TERM_JAC:
                sim[(a, b)] = j
    groups = [[terms[k] for k in g] for g in avg_link(m, sim, TERM_JAC)]
    groups.sort(key=lambda g: -max(len(sup[t]) for t in g))
    t2c = {}
    for cid, g in enumerate(groups):
        for t in g:
            t2c[t] = cid
    tids = collections.defaultdict(set)
    for i, s in enumerate(items):
        for t in s:
            if t in t2c:
                tids[t2c[t]].add(i)
    return groups, t2c, tids, sup


def concept_entropy(rows, tids):
    """概念品类熵：越高越像跨品类泛词"""
    ent = {}
    for c, ts in tids.items():
        cc = collections.Counter(rows[i]['category'] or '?' for i in ts)
        n = len(ts)
        ent[c] = -sum(v / n * math.log(v / n, 2) for v in cc.values())
    return ent


def concept_name(g, sup):
    """概念的代表词：优先中文、优先覆盖大"""
    zh = sorted((t for t in g if ZH.search(t)), key=lambda t: -len(sup[t]))
    return zh[0] if zh else sorted(g, key=lambda t: -len(sup[t]))[0]


# ================================================================ 4. 种子赛道
def closed_itemsets(tids, min_sup, max_k):
    """tidset 版闭合频繁项集：{frozenset(概念 id): set(App 下标)}"""
    L = {frozenset([t]): s for t, s in tids.items() if len(s) >= min_sup}
    allsets = dict(L)
    cur = list(L.items())
    for k in range(2, max_k + 1):
        nxt = {}
        for i in range(len(cur)):
            si, ti = cur[i]
            for j in range(i + 1, len(cur)):
                sj, tj = cur[j]
                u = si | sj
                if len(u) != k or u in nxt:
                    continue
                inter = ti & tj
                if len(inter) >= min_sup:
                    nxt[u] = inter
        allsets.update(nxt)
        cur = list(nxt.items())
        if not cur:
            break
    by_len = collections.defaultdict(list)
    for s in allsets:
        by_len[len(s)].append(s)
    closed = {}
    for s, t in allsets.items():
        ok = True
        for sup in by_len.get(len(s) + 1, ()):   # 存在同支持度超集 => 非闭合
            if s < sup and allsets[sup] == t:
                ok = False
                break
        if ok:
            closed[s] = t
    return closed


def find_seeds(rows, tids, ent, groups, sup):
    """具体概念上的闭合项集 -> 种子赛道 [(frozenset(概念), set(App))]"""
    spec = {c: ts for c, ts in tids.items() if ent[c] < MAX_ENTROPY and len(ts) >= MIN_SUP}
    closed = closed_itemsets(spec, MIN_SUP, MAX_K)
    out = []
    for s, ts in closed.items():
        if len(s) < 2:
            continue
        cs = sorted(s)
        # 同义重复：项集里两概念本来就高度重叠
        if max(jaccard(spec[cs[a]], spec[cs[b]])
               for a in range(len(cs)) for b in range(a + 1, len(cs))) >= PAIR_JAC:
            continue
        # 泛词组合不成赛道：全是「聊天 / 设计 / 视频」这类词，说不清是哪件事
        if all(concept_name(groups[c], sup) in GENERIC for c in s):
            continue
        cc = collections.Counter(rows[i]['category'] or '?' for i in ts)
        n = len(ts)
        purity = cc.most_common(1)[0][1] / n
        # 横跨太多品类 = 两个不同的事被泛词粘在一起
        if (len(cc) >= 6 and purity < 0.3) or (len(cc) >= 3 and purity < 0.5):
            continue
        out.append((s, set(ts)))
    return out, spec


def profile(ids, items, t2c, ratio=0.4):
    """赛道画像：覆盖 >= ratio 成员的概念集合"""
    cnt = collections.Counter()
    for i in ids:
        for t in items[i]:
            if t in t2c:
                cnt[t2c[t]] += 1
    floor = max(2, math.ceil(len(ids) * ratio))
    return {c for c, v in cnt.items() if v >= floor}


def make_waves(rows, items, t2c, seeds):
    """贪心不相交定簇 -> 画像余弦合并 -> 吸收剩余 App"""
    # 1) 贪心：一个 App 只进覆盖最大的那条种子
    order = sorted(seeds, key=lambda x: (-len(x[1]), sorted(x[0])))
    taken = set()
    waves = []
    for s, ts in order:
        rest = ts - taken
        if len(rest) < MIN_SUP:
            continue
        waves.append(set(rest))
        taken |= rest
    # 2) 画像合并：近义赛道并成一条
    #    （已丢弃的小簇不再参与合并，避免 4 个 App 的小簇被并进大簇里搅浑）
    profs = [profile(w, items, t2c) for w in waves]
    n = len(waves)
    sim = {}
    for a in range(n):
        for b in range(a + 1, n):
            s = cos_sets(profs[a], profs[b])
            if s > 0.3:
                sim[(a, b)] = s
    merged = []
    for g in avg_link(n, sim, MERGE_THR):
        ids = set()
        for k in g:
            ids |= waves[k]
        # 合并后如果变成一锅粥（跨 >=3 个品类且纯度 < 0.5），就退回不合并
        cc = collections.Counter(rows[i]['category'] or '?' for i in ids)
        if len(g) > 1 and len(cc) >= 3 and cc.most_common(1)[0][1] / len(ids) < 0.5:
            merged.extend(waves[k] for k in g)
        else:
            merged.append(ids)
    waves = [w for w in merged if len(w) >= MIN_APPS]
    # 3) 吸收剩余 App
    profs = [profile(w, items, t2c) for w in waves]
    covered = set().union(*waves) if waves else set()
    assigned = 0
    for i in range(len(rows)):
        if i in covered:
            continue
        cs = {t2c[t] for t in items[i] if t in t2c}
        if not cs:
            continue
        best, best_s = None, 0.0
        for k, p in enumerate(profs):
            s = cos_sets(cs, p)
            if s > best_s:
                best, best_s = k, s
        if best is not None and best_s >= ASSIGN_THR:
            waves[best].add(i)
            assigned += 1
    return waves, assigned


# ================================================================ 5. 命名

def make_name(ids, rows, items, categories):
    """给一条赛道起名。

    策略（按优先级）：
      1. **主导品类名**：簇内占比 >= 55% 的品类直接当赛道名。
         「植物识别」「扫描PDF」这种品类名本身就是一件具体的事，比
         「植物与识别」「扫描、文档与手机」这类拼词准确得多。
      2. **品类名 + 差异词**：品类名不够具体（撞上泛品类，如「工具」「社交」）
         或纯度不够时，用品类名打底，再补簇内高频词。
      3. **高频词拼接**：没有主导品类时，沿用原来的拼词逻辑。
      4. **代表句**：只有泛词时退回簇内最有代表性的那句 what。
    """
    n = len(ids)
    rep = max(ids, key=lambda i: (rows[i]['rev'] or 0, -len(rows[i]['what'] or '')))
    rep_what = (rows[rep]['what'] or '').strip()

    cov = collections.Counter()
    for i in ids:
        for t in items[i]:
            if ZH.search(t) and t not in STOP and len(t) >= 2:
                cov[t] += 1

    def take(floor, k):
        """取覆盖 >= floor 的前 k 个词，去掉互为子串的冗余"""
        cands = sorted((t for t, c in cov.items() if c >= floor),
                       key=lambda t: (-cov[t], -len(t), t))
        picked = []
        for t in cands:
            if any(t in p or p in t for p in picked):
                continue
            picked.append(t)
            if len(picked) == k:
                break
        return picked

    # ---- 1. 主导品类
    cats = collections.Counter(rows[i]['category'] for i in ids if rows[i].get('category'))
    dom, dom_n = cats.most_common(1)[0] if cats else ('', 0)
    dom_pur = dom_n / sum(cats.values()) if cats else 0.0

    def clean(s):
        s = re.sub(r'^(?:观看|提供|使用|支持|通过|帮助|发现|管理|打造|创建|查看)\s*', '', s or '')
        return re.sub(r'[，,。.！!？?、\s]+$', '', s).strip()

    # 品类名本身够具体（不是泛品类）且占主导：直接用品类名
    if dom and dom_pur >= 0.55 and dom not in VAGUE_CATEGORY and len(dom) >= 2:
        return clean(dom)

    picked = take(max(2, math.ceil(n * 0.4)), 3)
    if not picked or (len(picked) == 1 and picked[0] in GENERIC):
        extra = take(max(2, math.ceil(n * 0.25)), 3)
        picked = (picked + [e for e in extra if e not in picked])[:3]
    if len(picked) == 1 and picked[0] in GENERIC:
        # 只有泛词可拼：退回簇内最有代表性的那句话
        picked = [rep_what[:20].rstrip('，,、')] if rep_what else picked

    if picked:
        # 按在代表句里出现的先后排序，读起来像一句话
        picked.sort(key=lambda t: (rep_what.find(t) if t in rep_what else 10 ** 6))
        if len(picked) == 1:
            name = picked[0]
        elif len(picked) == 2:
            name = picked[0] + '与' + picked[1]
        else:
            name = '、'.join(picked[:2]) + '与' + picked[2]
        # ---- 2. 有主导品类但不够纯 / 是泛品类：品类名打底，补一个差异词
        if dom and dom not in VAGUE_CATEGORY and dom not in name:
            name = '%s（%s）' % (dom, name)
        name = clean(name)
    else:
        ec = collections.Counter()
        for i in ids:
            for t in items[i]:
                if not ZH.search(t):
                    ec[t] += 1
        top = [t for t, c in ec.most_common(2) if c >= 2]
        name = ' / '.join(top) if top else (rep_what or rows[rep]['name'])

    return clean(name) or (rows[rep]['name'] or '未命名赛道')


# ================================================================ 6. 主流程
def load_apps(db):
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(
        'SELECT key, name, category, what, rev, age_days FROM apps')]
    con.close()
    return rows


def build(db, verbose=True):
    rows = load_apps(db)
    vocab = mine_vocab([r['what'] or '' for r in rows])
    items = []
    for r in rows:
        s = {t for t in tokenize(r['what'] or '', vocab) if t not in STOP and len(t) >= 2
             and (ZH.search(t) or len(t) >= 3)}
        s |= set(name_tokens(r['name']))
        items.append(s)
    # 只出现 1 次的词是噪声，丢掉
    df = collections.Counter()
    for s in items:
        for t in s:
            df[t] += 1
    items = [{t for t in s if df[t] >= MIN_WORD_DF} for s in items]
    categories = {r['category'] for r in rows if r['category']}

    groups, t2c, tids, sup = build_concepts(items)
    ent = concept_entropy(rows, tids)
    seeds, spec = find_seeds(rows, tids, ent, groups, sup)
    waves, n_assigned = make_waves(rows, items, t2c, seeds)

    seen = collections.Counter()
    out = []
    for ids in waves:
        ids = sorted(ids)
        name = make_name(ids, rows, items, categories)
        seen[name] += 1
        if seen[name] > 1:
            rep = max(ids, key=lambda i: rows[i]['rev'] or 0)
            alt = (rows[rep]['what'] or '').strip().rstrip('。.')
            name = alt if alt and alt not in seen else '%s（%d）' % (name, seen[name])
            seen[name] += 1
        apps = sorted(ids, key=lambda i: -(rows[i]['rev'] or 0))
        revs = [rows[i]['rev'] or 0 for i in ids]
        ages = [rows[i]['age_days'] for i in ids if rows[i]['age_days'] is not None]
        out.append({
            'name': name,
            'n_apps': len(ids),
            'n_earning': sum(1 for v in revs if v >= EARN_REV),
            'top_rev': max(revs) if revs else 0,
            'top_app': rows[apps[0]]['name'] if apps else '',
            'top_key': rows[apps[0]]['key'] if apps else '',
            'median_age': int(statistics.median(ages)) if ages else None,
            'apps': [{'key': rows[i]['key'], 'name': rows[i]['name'],
                      'rev': rows[i]['rev'] or 0} for i in apps[:40]],
            '_recent': sum(1 for i in ids
                           if (rows[i]['rev'] or 0) >= EARN_REV
                           and rows[i]['age_days'] is not None
                           and rows[i]['age_days'] <= NEW_DAYS),
        })

    out.sort(key=lambda w: (-w['_recent'], -w['n_earning'], -w['n_apps'], w['name']))
    if verbose:
        covered = set().union(*waves) if waves else set()
        print('词表 %d 词 / 概念 %d 个（具体概念 %d 个）/ 种子 %d 条 / 吸收剩余 App %d 个'
              % (len(vocab), len(groups), len(spec), len(seeds), n_assigned))
        print('最终赛道 %d 条，覆盖 App %d / %d' % (len(out), len(covered), len(rows)))
    return out


def write(db, waves):
    con = sqlite3.connect(db)
    cur = con.cursor()
    cur.execute('DELETE FROM waves')
    cur.executemany(
        'INSERT OR REPLACE INTO waves (name, n_apps, n_earning, top_rev, top_app, '
        'top_key, median_age, apps) VALUES (?,?,?,?,?,?,?,?)',
        [(w['name'], w['n_apps'], w['n_earning'], w['top_rev'], w['top_app'],
          w['top_key'], w['median_age'],
          json.dumps(w['apps'], ensure_ascii=False)) for w in waves])
    con.commit()
    con.close()


def main():
    ap = argparse.ArgumentParser(description='自研赛道发现算法')
    ap.add_argument('--db', default=DB)
    ap.add_argument('--top', type=int, default=25)
    ap.add_argument('--dry-run', action='store_true', help='只计算不写库')
    a = ap.parse_args()

    waves = build(a.db)
    if not a.dry_run:
        write(a.db, waves)
        print('已写入 waves 表：%d 条' % len(waves))

    print('\n前 %d 条赛道（按「近 3 个月新进且赚到钱」家数降序）：' % a.top)
    print('%-4s %-30s %4s %5s %5s %9s  %s'
          % ('#', '赛道', 'App', '赚钱', '新进', '最高月入', '领头 App'))
    for k, w in enumerate(waves[:a.top], 1):
        print('%-4d %-30s %4d %5d %5d %9d  %s'
              % (k, w['name'][:28], w['n_apps'], w['n_earning'], w['_recent'],
                 w['top_rev'], w['top_app'][:34]))


if __name__ == '__main__':
    main()
