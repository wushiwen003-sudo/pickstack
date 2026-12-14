#!/usr/bin/env python3
"""把抓来的 52 篇打法（plays）解析入库，建 data/pickstack.db 的 plays 表。

数据底料（原始抓取，只读，不改）：
  data/raw/lib/plays_index.json   52 条索引元信息（slug / rank / title / essence / n_products / last_verified / category）
  data/raw/lib/plays_detail.json  {slug: 详情页 Markdown 原文}

详情页结构（全部 52 篇一致，实测）：
  # 标题
  > 来源:...            ← 原站 agent 提示头，入库剥掉
  > 什么值得做每天追踪…   ← 同上
  > 给 agent:...        ← 同上
  > 一句话摘要（本质的展开版）
  [← 打法](…)           ← 返回链接，入库剥掉
  分类
  # 标题
  副标题（本质）
  N 个产品验证过 · 最近验证 X 月 X 日   （无新证据时写「近期没有新证据」）
  ## 怎么做            → 编号步骤 + 每步一条 `  > ` 案例
  ## 谁验证过          → 每条：**名字** 描述 / 指标行 / 做了什么 / 结果…因果:X / 截图说明 / [看它的完整调查 →](url)
  ## 照做了但没成的
  ## 适合谁,什么时候不灵
  ## 值得多说两句的

幂等：CREATE TABLE IF NOT EXISTS + INSERT OR REPLACE（按 slug 主键覆盖），重复跑不会重复入库。

用法：
  python3 scripts/imp_plays.py
"""
import json
import os
import re
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))

# 品牌清洗沿用 rebrand_data 的策略：**URL 原样保留，只换非 URL 的品牌提及**。
# 库里大量 URL 指向我们没有的媒体/深链，换域名等于造死链。
from rebrand_data import apply_text, split_urls  # noqa: E402
import brand  # noqa: E402

DB = os.path.join(ROOT, 'data', brand.B['install']['db_name'] + '.db')
RAW = os.path.join(ROOT, 'data', 'raw', 'lib')

# ---- 入库前要剥掉的东西 ------------------------------------------------------
# 原站的 agent 提示头（3 行）与返回链接
HEAD_STRIP = (
    re.compile(r'^>\s*来源[:：]'),
    re.compile(r'^>\s*什么值得做每天追踪'),
    re.compile(r'^>\s*给\s*agent[:：]'),
)
BACKLINK = re.compile(r'^\[←\s*打法\]')
# 抓取残留：夹在段落之间的 1–2 个字符的孤立行（例：「A」「K」「伯」「R R」）
STRAY_LINE = re.compile(r'^\S{1,2}$')
# 「N 个产品验证过」行前面偶尔粘着抓取残留的孤立字符（例：「伯 15 个产品验证过」）
VERIFIED_LINE = re.compile(r'^(\d+)\s*个产品验证过(?:\s*·\s*(.+))?$')
VERIFIED_PREFIX = re.compile(r'^\D{0,6}?(?=\d+\s*个产品验证过)')
# 步骤行 / 案例行
STEP_LINE = re.compile(r'^(\d+)\.\s+(.*)$')
CASE_LINE = re.compile(r'^\s*>\s?(.*)$')
# 结果行尾部的因果判定
CAUSALITY = re.compile(r'因果[:：]\s*(\S+)')
LINK_LINE = re.compile(r'^\[.*?\]\((https?://[^)]+)\)\s*$')


def sections(text):
    """按 `## ` 二级标题切段 → {标题: [行]}。"""
    out, cur = {}, None
    for ln in text.split('\n'):
        if ln.startswith('## '):
            cur = ln[3:].strip()
            out[cur] = []
        elif cur is not None:
            out[cur].append(ln)
    return out


def parse_steps(sec_lines):
    """解析「怎么做」：返回 [{n, text, cases}]。

    步骤行形如 `1. 说明`，紧跟一条缩进的 `  > 案例原文`（实测 52 篇 259 步全部一一对应）。
    """
    steps = []
    for ln in sec_lines:
        m = STEP_LINE.match(ln.strip() if ln[:1].isdigit() else '')
        if m and ln[:1].isdigit():
            steps.append({'n': int(m.group(1)), 'text': m.group(2).strip(), 'cases': []})
            continue
        cm = CASE_LINE.match(ln)
        if cm and steps:
            cases = steps[-1]['cases']
            cases.append(cm.group(1).strip())
    return steps


def parse_verified(sec_lines):
    """解析「谁验证过」：返回 [{name, desc, metric, result, causality, link, story}]。

    段落顺序（实测）：`**名字** 描述` → 指标行（如「单日收入 $69 → $274」，可选）
    → 做了什么 → `结果…因果:X` → 截图说明（可选） → `[看它的完整调查 →](url)`。
    缺指标 / 缺截图说明的条目照样能解析，只是对应字段为空。
    """
    blocks = [b.strip() for b in '\n'.join(sec_lines).split('\n\n') if b.strip()]
    out, cur = [], None
    for b in blocks:
        if STRAY_LINE.match(b):  # 抓取残留的孤立字符行，丢掉
            continue
        if b.startswith('**') and '**' in b[2:]:
            end = b.index('**', 2)
            cur = {'name': b[2:end].strip(), 'desc': b[end + 2:].strip(),
                   'metric': '', 'result': '', 'causality': '', 'link': '', 'story': []}
            out.append(cur)
            continue
        if cur is None:  # 标题之前的孤儿段落，忽略
            continue
        lm = LINK_LINE.match(b)
        if lm:
            cur['link'] = lm.group(1)
            continue
        if b.startswith('结果'):
            cm = CAUSALITY.search(b)
            cur['causality'] = cm.group(1) if cm else ''
            cur['result'] = b
            continue
        if not cur['metric'] and len(b) <= 45 and ('→' in b or '->' in b):
            cur['metric'] = b
            continue
        cur['story'].append(b)
    for e in out:
        e['story'] = '\n\n'.join(e['story'])
    return out


def clean_body(text):
    """剥掉 agent 提示头、返回链接、孤立字符行与重复的一级标题，返回清洗后的正文。"""
    lines = text.split('\n')
    out, dropped_h1 = [], False
    for ln in lines:
        if any(rx.match(ln) for rx in HEAD_STRIP):
            continue
        if BACKLINK.match(ln):
            continue
        if ln.strip() and STRAY_LINE.match(ln.strip()) and not ln.startswith('#'):
            continue
        # 「伯 15 个产品验证过…」这类行前面的孤立字符是抓取残留，剥掉
        ln = VERIFIED_PREFIX.sub('', ln.strip() if '个产品验证过' in ln else ln) \
            if '个产品验证过' in ln else ln
        if ln.startswith('# ') and not dropped_h1:
            dropped_h1 = True  # 第一行 H1 与正文里的 H1 重复，只留后者
            continue
        out.append(ln)
    return '\n'.join(out).strip()


def rebrand(text):
    """品牌替换：URL 原样保留，只换非 URL 的品牌提及。"""
    if not text:
        return text
    return apply_text(text)[0]


def residual_non_url(text):
    """剥掉 URL 之后用 brand.residual() 校验，返回 [(标识, 次数)]。"""
    plain = ''.join(seg for is_url, seg in split_urls(text) if not is_url)
    return brand.residual(plain)


def main():
    with open(os.path.join(RAW, 'plays_index.json'), encoding='utf-8') as f:
        index = json.load(f)
    with open(os.path.join(RAW, 'plays_detail.json'), encoding='utf-8') as f:
        detail = json.load(f)

    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    # 只建 / 写 plays 表，不动库里任何其它表
    db.execute('''CREATE TABLE IF NOT EXISTS plays (
        slug TEXT PRIMARY KEY,
        title TEXT,
        essence TEXT,
        category TEXT,
        n_products INTEGER,
        last_verified TEXT,
        rank INTEGER,
        steps TEXT,
        verified TEXT,
        limits TEXT,
        body TEXT)''')
    db.execute('CREATE INDEX IF NOT EXISTS idx_plays_rank ON plays(rank)')

    rows, stat = [], {'steps': 0, 'verified': 0, 'no_steps': [], 'no_verified': [],
                      'limits': 0, 'residual': 0, 'raw_residual': 0}
    for meta in index:
        slug = meta['slug']
        raw = detail.get(slug) or ''
        secs = sections(raw)
        steps = parse_steps(secs.get('怎么做') or [])
        verified = parse_verified(secs.get('谁验证过') or [])
        # 局限 = 「照做了但没成的」+「适合谁,什么时候不灵」两段原文
        limits = '\n\n'.join(
            ('## %s\n%s' % (h, '\n'.join(secs.get(h) or []).strip())).strip()
            for h in ('照做了但没成的', '适合谁,什么时候不灵') if secs.get(h)).strip()
        if not steps:
            stat['no_steps'].append(slug)
        if not verified:
            stat['no_verified'].append(slug)
        if limits:
            stat['limits'] += 1
        stat['steps'] += len(steps)
        stat['verified'] += len(verified)

        body = rebrand(clean_body(raw))
        stat['raw_residual'] += sum(n for _, n in residual_non_url(raw))
        stat['residual'] += sum(n for _, n in residual_non_url(body))

        # 「近期没有新证据」→ 空串
        lv = (meta.get('last_verified') or '').strip()
        if lv in ('近期没有新证据', '无'):
            lv = ''
        # 索引里的 essence 偶尔粘着抓取残留的孤立字符，以详情页副标题为准
        lines = [l for l in raw.split('\n') if l.strip()]
        i = next(n for n, l in enumerate(lines) if l.startswith('[← 打法]'))
        essence = lines[i + 3].strip() if len(lines) > i + 3 else (meta.get('essence') or '')

        rows.append((
            slug, meta['title'], rebrand(essence), meta['category'], int(meta['n_products']),
            lv, int(meta['rank']),
            json.dumps([{'n': s['n'], 'text': rebrand(s['text']),
                         'cases': [rebrand(c) for c in s['cases']]}
                        for s in steps], ensure_ascii=False),
            json.dumps([{k: rebrand(v) if isinstance(v, str) else v for k, v in e.items()}
                        for e in verified], ensure_ascii=False),
            rebrand(limits), body))

    # 幂等：按主键覆盖，重复跑不会重复入库
    db.executemany(
        'INSERT OR REPLACE INTO plays (slug, title, essence, category, n_products, '
        'last_verified, rank, steps, verified, limits, body) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
        rows)
    db.commit()

    total = db.execute('SELECT COUNT(*) FROM plays').fetchone()[0]
    cols = [r[1] for r in db.execute('PRAGMA table_info(plays)')]
    db.close()

    print('plays 表：%d 行' % total)
    print('字段：%s' % ' / '.join(cols))
    print('步骤合计 %d 条 · 验证案例合计 %d 条' % (stat['steps'], stat['verified']))
    print('有限落的打法 %d 篇' % stat['limits'])
    print('解析失败 —— 无步骤：%s；无验证案例：%s'
          % (stat['no_steps'] or '无', stat['no_verified'] or '无'))
    print('品牌残留（非 URL）：清洗前 %d 处 → 入库后 %d 处'
          % (stat['raw_residual'], stat['residual']))


if __name__ == '__main__':
    main()
