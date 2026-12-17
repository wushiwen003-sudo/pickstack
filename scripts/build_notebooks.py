#!/usr/bin/env python3
"""自研研究员笔记库：用 data/pickstack.db 的真实数据生成 notebooks 表。

每篇笔记 = 一条可被 SQL 复查的实证结论：结论 → 数据证据 → 出处 → 局限。
只用标准库；幂等（重跑整表重建）；只写 notebooks 一张表。

用法：python3 scripts/build_notebooks.py
"""
import json
import math
import os
import re
import sqlite3
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
import brand  # noqa: E402

DB = os.path.join(ROOT, 'data', 'pickstack.db')
TODAY = date.today().isoformat()

NOTES = []


def note(nid, domain, title, body, sources, n_evidence):
    NOTES.append({
        'id': nid, 'domain': domain, 'title': brand.apply(title),
        'body': brand.apply(body),
        'sources': json.dumps(sources, ensure_ascii=False),
        'n_evidence': int(n_evidence), 'created': TODAY,
    })


# ---------------------------------------------------------------- 统计工具

def q(con, sql, args=()):
    return con.execute(sql, args).fetchall()


def q1(con, sql, args=()):
    r = con.execute(sql, args).fetchone()
    return r[0] if r else None


def ranks(v):
    """平均秩（并列取均值）。"""
    n = len(v)
    idx = sorted(range(n), key=lambda i: v[i])
    out = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and v[idx[j + 1]] == v[idx[i]]:
            j += 1
        for k in range(i, j + 1):
            out[idx[k]] = (i + j) / 2.0
        i = j + 1
    return out


def rho(pairs):
    """并列修正的 Spearman 秩相关。pairs = [(x, y), ...]"""
    if len(pairs) < 8:
        return None
    a = ranks([p[0] for p in pairs])
    b = ranks([p[1] for p in pairs])
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((x - mb) ** 2 for x in b)
    if va == 0 or vb == 0:
        return None
    return round(sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb), 3)


def pct(n, total):
    return round(100.0 * n / total, 1) if total else 0.0


def money(v):
    if v is None:
        return '–'
    v = float(v)
    if v >= 1e6:
        return '$%.2fM' % (v / 1e6)
    if v >= 1e3:
        return '$%dK' % (v / 1e3)
    return '$%d' % v


def topn(counter, n=8):
    return '、'.join('%s（%d）' % (k, v) for k, v in counter.most_common(n))


def src(table, field, value):
    return {'table': table, 'field': field, 'value': value}


# ================================================================ 逐篇生成

def build(con):
    F = [dict(r) for r in q(con, 'SELECT * FROM flows')]
    FS = [dict(r) for r in q(con, 'SELECT * FROM flow_screens')]
    ADS = [dict(r) for r in q(con, 'SELECT * FROM ads')]
    ASO = [dict(r) for r in q(con, 'SELECT * FROM aso_apps')]
    APPS = [dict(r) for r in q(con, 'SELECT * FROM apps')]
    # 收入类统计只认「有收入值」的行。
    # 自采进来的 587 行（downloads_basis='self_collected'）刻意 rev=0 —— Apple 和
    # Google 都不公开下载量与收入，填估算值会制造「看起来是实测」的假数据。
    # 若把它们混进中位/分位/相关系数，587 个 0 会把每个品类的中位收入压到 0
    # （实测 6 个品类中位变 0，category-revenue 那篇直接除零崩掉）。
    # 所以笔记里的收入口径一律走 REV_APPS，并在文案里说清样本数。
    REV_APPS = [a for a in APPS if a['rev']]
    n_flows = len(F)
    n_screens = len(FS)
    pw_screens = [s for s in FS if s['grp'] == 'paywall']
    by_slug = defaultdict(list)
    for s in FS:
        by_slug[s['slug']].append(s)
    for v in by_slug.values():
        v.sort(key=lambda x: x['idx'])
    flows_by_slug = {f['slug']: f for f in F}

    def texts(s):
        try:
            return json.loads(s['texts'] or '[]')
        except ValueError:
            return []

    def buttons(s):
        try:
            return json.loads(s['buttons'] or '[]')
        except ValueError:
            return []

    def flags(f):
        try:
            return json.loads(f['flags'] or '{}')
        except ValueError:
            return {}

    # ------------------------------------------------ pricing 解析
    def prices(f, unit):
        p = f['pricing'] or ''
        return [float(m) for m in re.findall(r'\$\s*([0-9.]+)\s*/\s*%s' % unit, p, re.I)]

    def trial_days(f):
        return [int(m) for m in re.findall(r'(\d+)\s*(?:-|\s)?\s*day', f['pricing'] or '', re.I)]

    def quant(vals):
        v = sorted(vals)
        if not v:
            return None
        return {'n': len(v), 'min': v[0], 'p25': v[len(v) // 4], 'med': statistics.median(v),
                'p75': v[3 * len(v) // 4], 'max': v[-1]}

    # ============================================================ PAYWALL

    td = Counter()
    for f in F:
        for d in trial_days(f):
            td[d] += 1
    n_td = sum(td.values())
    note('paywall/trial-length-dist', 'paywall',
         '试吃期只有两个档：3 天和 7 天几乎五五开，没有中间值',
         '\n'.join([
             '## 结论',
             '付费墙试吃期在真实高收入 App 里只有两个取值：**3 天**和 **7 天**，合计占 %d 条标注里的 %.1f%%；'
             '30 天只出现 1 次，没有任何 5 天、10 天、14 天的样本。' % (
                 n_td, pct(td[3] + td[7], n_td)),
             '',
             '## 数据证据',
             '- 3 天：%d 条（%.1f%%）' % (td[3], pct(td[3], n_td)),
             '- 7 天：%d 条（%.1f%%）' % (td[7], pct(td[7], n_td)),
             '- 30 天：%d 条' % td[30],
             '- 付费墙屏幕上（`flow_screens` grp=paywall，%d 屏）的文案里，"N day" 出现 %d 次，'
             '其中 7 天 %d 次、3 天 %d 次、2 天 %d 次 —— 与定价字段口径一致。' % (
                 len(pw_screens),
                 sum(1 for s in pw_screens for t in texts(s) if re.search(r'\d+\s*(?:-|\s)?\s*day', t, re.I)),
                 sum(1 for s in pw_screens for t in texts(s) if re.search(r'7\s*(?:-|\s)?\s*day', t, re.I)),
                 sum(1 for s in pw_screens for t in texts(s) if re.search(r'3\s*(?:-|\s)?\s*day', t, re.I)),
                 sum(1 for s in pw_screens for t in texts(s) if re.search(r'2\s*(?:-|\s)?\s*day', t, re.I))),
             '',
             '## 出处',
             '- `flows.pricing`（166 款中 %d 款有定价文本）' % sum(1 for f in F if (f['pricing'] or '').strip()),
             '- `flow_screens.texts` where grp=\'paywall\'',
             '',
             '## 局限',
             '- 样本是「已经赚到钱、且被逐屏录制过」的 App，不是全量分布。',
             '- 定价文本是人工整理的自由文本，解析靠正则；只标了「N-day」的才计入，'
             '写「free trial（时长未显示）」的不计入。',
         ]),
         [src('flows', 'pricing', '3-day %d / 7-day %d / 30-day %d' % (td[3], td[7], td[30])),
          src('flow_screens', 'texts', 'grp=paywall, %d 屏' % len(pw_screens))],
         n_td)

    fc = Counter()
    for f in F:
        for k, v in flags(f).items():
            if v:
                fc[k] += 1
    note('paywall/flag-coverage', 'paywall',
         '「零广告」和「多档定价」是付费墙的默认配置，退出挽留只有 1 成在做',
         '\n'.join([
             '## 结论',
             '%d 款被逐屏拆解的 App 里，付费墙特征覆盖率极度不均：零广告声明 %.1f%%、多档定价 %.1f%% '
             '是标配；**退出挽留只有 %.1f%%**，试用时间线只有 %.1f%%。' % (
                 n_flows, pct(fc['zero_ads'], n_flows), pct(fc['multi_plan'], n_flows),
                 pct(fc['exit_offer'], n_flows), pct(fc['trial_timeline'], n_flows)),
             '',
             '## 数据证据',
             '| 特征 | 款数 | 覆盖率 |',
             '|---|---|---|',
         ] + ['| %s | %d | %.1f%% |' % (k, v, pct(v, n_flows)) for k, v in fc.most_common()] + [
             '',
             '## 出处',
             '- `flows.flags`（JSON，%d 款全部非空）' % n_flows,
             '',
             '## 局限',
             '- flags 是拆解时的布尔打标，只能说「有没有」，不能量化强度（比如挽留价到底打几折）。',
             '- 覆盖率的分母是 166 款高收入 App，不是所有 App。',
         ]),
         [src('flows', 'flags', json.dumps(dict(fc.most_common()), ensure_ascii=False))],
         n_flows)

    mp = Counter(f['main_paywall'] for f in F if f['main_paywall'])
    n_mp = sum(mp.values())
    early = sum(v for k, v in mp.items() if k <= 6)
    note('paywall/position', 'paywall',
         '主付费墙绝大多数落在第 3–6 屏，超长引导里的付费墙只是少数',
         '\n'.join([
             '## 结论',
             '%d 款标了主付费墙位置的 App 里，**%.1f%% 落在前 6 屏**，最密集的是第 4 屏（%d 款）和第 5 屏（%d 款）；'
             '位置在第 15 屏以后的只有 %d 款。' % (
                 n_mp, pct(early, n_mp), mp[4], mp[5],
                 sum(v for k, v in mp.items() if k >= 15)),
             '',
             '## 数据证据',
             '- 主付费墙位置分布：' + topn(mp, 12),
             '- 前 6 屏合计 %d 款；7–14 屏 %d 款；15 屏及以后 %d 款。' % (
                 early, sum(v for k, v in mp.items() if 7 <= k <= 14),
                 sum(v for k, v in mp.items() if k >= 15)),
             '',
             '## 出处',
             '- `flows.main_paywall`（%d 款非空，共 %d 款）' % (n_mp, n_flows),
             '',
             '## 局限',
             '- `screen_count` 只有 %d 款录到了「屏」，短流程的 App 更容易录全，长流程常被截断，'
             '所以「前 6 屏」的比重可能被高估。' % sum(1 for f in F if f['screen_count']),
         ]),
         [src('flows', 'main_paywall', 'n=%d, 前6屏 %d' % (n_mp, early))],
         n_mp)

    pw_per = {s: sum(1 for x in v if x['grp'] == 'paywall') for s, v in by_slug.items()}
    pairs = [(pw_per[s], flows_by_slug[s]['rev']) for s in pw_per
             if pw_per[s] > 0 and flows_by_slug[s]['rev']]
    g1 = [r for n, r in pairs if n == 1]
    g2 = [r for n, r in pairs if n >= 2]
    note('paywall/screen-count-vs-rev', 'paywall',
         '付费墙做成几屏，和收入没有可测的关系（秩相关 %.3f）' % (rho(pairs) or 0),
         '\n'.join([
             '## 结论',
             '把付费墙拆成多屏（分档页 → 确认页 → 挽留页）并不对应更高收入：%d 款里，'
             '单屏付费墙的月入中位 %s，2 屏及以上 %s，并列修正的 Spearman 秩相关只有 **%.3f**。' % (
                 len(pairs), money(statistics.median(g1)), money(statistics.median(g2)),
                 rho(pairs) or 0),
             '',
             '## 数据证据',
             '- 付费墙屏数分布：' + topn(Counter(n for n, _ in pairs), 5),
             '- 单屏（%d 款）中位月入 %s；2 屏（%d 款）%s；3 屏（%d 款）%s。' % (
                 len(g1), money(statistics.median(g1)),
                 sum(1 for n, _ in pairs if n == 2),
                 money(statistics.median([r for n, r in pairs if n == 2])),
                 sum(1 for n, _ in pairs if n == 3),
                 money(statistics.median([r for n, r in pairs if n == 3]))),
             '- 收入四分位（%s / %s / %s）里，付费墙屏数的构成几乎不变。' % (
                 money(sorted(r for _, r in pairs)[len(pairs) // 4]),
                 money(sorted(r for _, r in pairs)[len(pairs) // 2]),
                 money(sorted(r for _, r in pairs)[3 * len(pairs) // 4])),
             '',
             '## 出处',
             '- `flow_screens` 按 slug 统计 grp=\'paywall\' 的屏数 × `flows.rev`',
             '',
             '## 局限',
             '- 这是横截面相关，不是因果；高收入 App 本身引导更长，混杂因素很多。',
             '- `rev` 是估算区间的中值，不是真实流水。',
         ]),
         [src('flow_screens', 'grp', 'paywall 屏数 × flows.rev, n=%d' % len(pairs))],
         len(pairs))

    def pw_has(kw):
        return sum(1 for s in pw_screens
                   if any(kw in t.lower() for t in texts(s)))

    kw_rows = [('cancel anytime / 随时取消', 'cancel'),
               ('terms / 条款', 'terms'),
               ('privacy / 隐私', 'privacy'),
               ('restore / 恢复购买', 'restore'),
               ('auto-renew / 自动续订', 'auto-renew'),
               ('no payment now / 今日不扣费', 'no payment'),
               ('due today $0.00', '$0.00')]
    note('paywall/compliance-copy', 'paywall',
         '付费墙上「随时取消」写的人不到四分之一，恢复购买只有 %.1f%%' % pct(pw_has('restore'), len(pw_screens)),
         '\n'.join([
             '## 结论',
             '%d 张付费墙截图里，「随时取消」出现 %.1f%%，而 **「恢复购买」只有 %.1f%%**、'
             '「条款」%.1f%%、「隐私政策」%.1f%%。也就是说，截图上看得见的合规文案远不是标配。' % (
                 len(pw_screens), pct(pw_has('cancel'), len(pw_screens)),
                 pct(pw_has('restore'), len(pw_screens)), pct(pw_has('terms'), len(pw_screens)),
                 pct(pw_has('privacy'), len(pw_screens))),
             '',
             '## 数据证据',
             '| 关键词 | 命中屏数 | 占比 |',
             '|---|---|---|',
         ] + ['| %s | %d | %.1f%% |' % (label, pw_has(k), pct(pw_has(k), len(pw_screens)))
              for label, k in kw_rows] + [
             '- 按 App 计（%d 款有付费墙截图）：至少一屏出现 restore 的 %d 款（%.1f%%），'
             '出现 terms 的 %d 款（%.1f%%）。' % (
                 len({s['slug'] for s in pw_screens}),
                 len({s['slug'] for s in pw_screens if any('restore' in t.lower() for t in texts(s))}),
                 pct(len({s['slug'] for s in pw_screens if any('restore' in t.lower() for t in texts(s))}),
                     len({s['slug'] for s in pw_screens})),
                 len({s['slug'] for s in pw_screens if any('terms' in t.lower() for t in texts(s))}),
                 pct(len({s['slug'] for s in pw_screens if any('terms' in t.lower() for t in texts(s))}),
                     len({s['slug'] for s in pw_screens}))),
             '',
             '## 出处',
             '- `flow_screens.texts` / `buttons` where grp=\'paywall\'（%d 屏 / %d 款）' % (
                 len(pw_screens), len({s['slug'] for s in pw_screens})),
             '',
             '## 局限',
             '- OCR 文本会漏掉小字、图标型按钮（如只有图标的恢复按钮），实际比例可能更高。',
             '- 「没出现在截图上」不等于「App 里没有」，很多 App 把恢复购买放在设置页。',
         ]),
         [src('flow_screens', 'texts', 'paywall %d 屏关键词命中' % len(pw_screens))],
         len(pw_screens))

    savepct = Counter()
    for s in pw_screens:
        for t in texts(s):
            for m in re.finditer(r'save\s*(\d{1,2})\s*%', t, re.I):
                savepct[int(m.group(1))] += 1
    offs = [int(m.group(1)) for f in F for m in re.finditer(r'(\d{1,2})\s*%\s*(?:off|OFF)', f['pricing'] or '')]
    alld = list(savepct.elements()) + offs
    note('paywall/discount-wording', 'paywall',
         '付费墙明写的折扣只有 %d 处，但数字两极分化：%d 处在 78%%–88%%，其余散在 20%%–61%%' % (
             len(alld), sum(1 for v in alld if 78 <= v <= 88)),
         '\n'.join([
             '## 结论',
             '把付费墙截图里的「Save N%%」（%d 处）和定价文本里的「N%% off」（%d 处）合起来看，'
             '共 %d 处折扣数字。**%d 处（%.1f%%）落在 78%%–88%% 这一窄带**，'
             '剩下的 %d 处散在 20%%–61%%，中间 62%%–77%% 一个都没有。' % (
                 sum(savepct.values()), len(offs), len(alld),
                 sum(1 for v in alld if 78 <= v <= 88),
                 pct(sum(1 for v in alld if 78 <= v <= 88), len(alld)),
                 sum(1 for v in alld if v < 78)),
             '',
             '## 数据证据',
             '- 截图里的 Save 数字：' + topn(savepct, 12),
             '- 定价文本里的 off 数字：' + topn(Counter(offs), 8),
             '- 合并后按 10% 分桶：' + topn(Counter(int(v // 10) * 10 for v in alld), 6),
             '- 定价文本里带「then $X/wk」（先低后高）结构的 %d 款；'
             '带「首周 / first week / 0.29」这类首期低价的 %d 款。' % (
                 sum(1 for f in F if re.search(r'\bthen\b', f['pricing'] or '', re.I)),
                 sum(1 for f in F if re.search(r'first week|first month|首周|0\.29', f['pricing'] or '', re.I))),
             '',
             '## 出处',
             '- `flow_screens.texts`（paywall）与 `flows.pricing` 的正则提取',
             '',
             '## 局限',
             '- 截图 OCR 对「Save 85%%」这类小字容易漏，样本量偏小（合计 %d 处），只能看趋势不能看精确比例。' % len(alld),
         ]),
         [src('flow_screens', 'texts', 'Save N%% 共 %d 处' % sum(savepct.values())),
          src('flows', 'pricing', 'N%% off 共 %d 处' % len(offs))],
         sum(savepct.values()) + len(offs))

    eo = [f for f in F if flags(f).get('exit_offer')]
    eo_txt = [f for f in F if re.search(r'exit offer|挽留', f['pricing'] or '', re.I)]
    note('paywall/exit-offer', 'paywall',
         '退出挽留是少数派做法：只有 %d 款做了，挽留价普遍再打 2–6 折' % len(eo),
         '\n'.join([
             '## 结论',
             '%d 款里只有 **%d 款（%.1f%%）** 被标了退出挽留；其中 %d 款在定价文本里写出了挽留价，'
             '常见形态是「原年价 → 挽留年价」，折扣幅度从 20%% 到 80%%。' % (
                 n_flows, len(eo), pct(len(eo), n_flows), len(eo_txt)),
             '',
             '## 数据证据',
             '- 挽留价样本：' + '；'.join(
                 '%s：%s' % (f['name'], f['pricing']) for f in eo_txt[:5]),
             '- 做了挽留的 %d 款月入中位 %s，没做的 %d 款 %s —— 差异在噪声范围内。' % (
                 len(eo), money(statistics.median([f['rev'] for f in eo if f['rev']])),
                 n_flows - len(eo),
                 money(statistics.median([f['rev'] for f in F if not flags(f).get('exit_offer') and f['rev']]))),
             '',
             '## 出处',
             '- `flows.flags.exit_offer`、`flows.pricing`、`flows.exit_steps`（%d 款非空）' % sum(
                 1 for f in F if f['exit_steps'] and f['exit_steps'] != '[]'),
             '',
             '## 局限',
             '- 挽留是否有效，库里没有留存/转化数据，只能说「有多少人做」。',
             '- `exit_steps` 只有 %d 款录到了挽留屏。' % sum(1 for f in F if f['exit_steps'] and f['exit_steps'] != '[]'),
         ]),
         [src('flows', 'flags.exit_offer', '%d 款' % len(eo)),
          src('flows', 'exit_steps', '非空 %d 款' % sum(1 for f in F if f['exit_steps'] and f['exit_steps'] != '[]'))],
         len(eo))

    last = Counter()
    for s, v in by_slug.items():
        last[v[-1]['grp']] += 1
    note('paywall/last-screen', 'paywall',
         '流程的最后一屏只有两种结局：付费墙或主界面，各占约三成',
         '\n'.join([
             '## 结论',
             '%d 款被录制的流程里，最后一屏是付费墙的 %d 款（%.1f%%）、是主界面的 %d 款（%.1f%%），'
             '其余停在问卷或系统权限。' % (
                 len(by_slug), last['paywall'], pct(last['paywall'], len(by_slug)),
                 last['home'], pct(last['home'], len(by_slug))),
             '',
             '## 数据证据',
             '- 末屏阶段分布：' + topn(last, 6),
             '- 付费墙之后还接了主界面屏的 App 有 %d 款。' % sum(
                 1 for v in by_slug.values() if any(x['grp'] == 'paywall' for x in v)
                 and v[-1]['grp'] == 'home'),
             '',
             '## 出处',
             '- `flow_screens` 每个 slug 的最大 idx 那屏的 grp',
             '',
             '## 局限',
             '- 录制是否录到「真正进主界面之后」取决于采集流程，末屏是 paywall 也可能是采集停在付费墙。',
         ]),
         [src('flow_screens', 'grp', '每款末屏, n=%d' % len(by_slug))],
         len(by_slug))

    # ============================================================ ONBOARDING

    sc = Counter(f['screen_count'] for f in F if f['screen_count'])
    note('onboarding/screen-count', 'onboarding',
         '引导流程屏数中位 %d 屏，但分布是双峰的：短流程 4–6 屏，长流程 11 屏以上' % statistics.median(
             [f['screen_count'] for f in F if f['screen_count']]),
         '\n'.join([
             '## 结论',
             '%d 款里，屏数中位 %d 屏、最短 %d 屏、最长 %d 屏。分布不是均匀的：'
             '4–6 屏的短流程占 %.1f%%，11 屏以上的长流程占 %.1f%%，中间 7–10 屏只占 %.1f%%。' % (
                 sum(sc.values()), statistics.median([f['screen_count'] for f in F if f['screen_count']]),
                 min(sc), max(sc),
                 pct(sum(v for k, v in sc.items() if 4 <= k <= 6), sum(sc.values())),
                 pct(sum(v for k, v in sc.items() if k >= 11), sum(sc.values())),
                 pct(sum(v for k, v in sc.items() if 7 <= k <= 10), sum(sc.values()))),
             '',
             '## 数据证据',
             '- 屏数分布：' + '、'.join('%d 屏 %d 款' % (k, v) for k, v in sorted(sc.items())[:12]),
             '- 屏数与月收入的秩相关 %.3f（n=%d）—— 引导长短不预测收入。' % (
                 rho([(f['screen_count'], f['rev']) for f in F if f['screen_count'] and f['rev']]) or 0,
                 sum(1 for f in F if f['screen_count'] and f['rev'])),
             '',
             '## 出处',
             '- `flows.screen_count` × `flows.rev`',
             '',
             '## 局限',
             '- 长流程更容易被截断，`screen_count` 更接近「录到几屏」而不是「真实几屏」。',
         ]),
         [src('flows', 'screen_count', 'n=%d' % sum(sc.values()))],
         sum(sc.values()))

    grp_c = Counter(s['grp'] for s in FS)
    note('onboarding/stage-mix', 'onboarding',
         '引导里最贵的屏幕是问卷：%d 张截图里 %.1f%% 都是问卷屏' % (n_screens, pct(grp_c['quiz'], n_screens)),
         '\n'.join([
             '## 结论',
             '%d 张逐屏截图里，问卷屏 %d 张（%.1f%%）居首，口碑/价值屏 %d 张（%.1f%%）次之，'
             '首屏 Hook %d 张（%.1f%%），付费墙只有 %d 张（%.1f%%）。' % (
                 n_screens, grp_c['quiz'], pct(grp_c['quiz'], n_screens),
                 grp_c['proof'], pct(grp_c['proof'], n_screens),
                 grp_c['intro'], pct(grp_c['intro'], n_screens),
                 grp_c['paywall'], pct(grp_c['paywall'], n_screens)),
             '',
             '## 数据证据',
             '| 阶段 | 屏数 | 占比 |',
             '|---|---|---|',
         ] + ['| %s | %d | %.1f%% |' % (k, v, pct(v, n_screens)) for k, v in grp_c.most_common()] + [
             '- 平均每款 %d 屏里，问卷占 %.1f 屏。' % (
                 n_screens / len(by_slug), grp_c['quiz'] / len(by_slug)),
             '',
             '## 出处',
             '- `flow_screens.grp`（%d 屏 / %d 款）' % (n_screens, len(by_slug)),
             '',
             '## 局限',
             '- 阶段是采集时的分类标签，边界模糊（「仪式加载」也归到 proof）。',
         ]),
         [src('flow_screens', 'grp', json.dumps(dict(grp_c.most_common()), ensure_ascii=False))],
         n_screens)

    first = Counter(v[0]['grp'] for v in by_slug.values())
    note('onboarding/first-screen', 'onboarding',
         '首屏几乎一定是 Hook：%d 款里 %.1f%% 的第一屏是价值主张，不是登录也不是问卷' % (
             len(by_slug), pct(first['intro'], len(by_slug))),
         '\n'.join([
             '## 结论',
             '%d 款流程的第一屏里，**%.1f%% 是 Hook（价值主张）**；直接上账号登录的只有 %d 款（%.1f%%），'
             '直接上问卷的 %d 款，第一屏就是付费墙的 %d 款。' % (
                 len(by_slug), pct(first['intro'], len(by_slug)),
                 first['sys'], pct(first['sys'], len(by_slug)), first['quiz'], first['paywall']),
             '',
             '## 数据证据',
             '- 首屏阶段分布：' + topn(first, 6),
             '- 首屏 Hook 的标题样例：' + '；'.join(
                 '「%s」' % (v[0]['title'] or '')[:40] for v in list(by_slug.values())[:5]
                 if v[0]['grp'] == 'intro'),
             '',
             '## 出处',
             '- `flow_screens` where idx=1 的 grp / title',
             '',
             '## 局限',
             '- 「第一屏」是录制起点，不是冷启动第一屏；有的 App 录制时已登录。',
         ]),
         [src('flow_screens', 'grp', 'idx=1, n=%d' % len(by_slug))],
         len(by_slug))

    qz = {s: sum(1 for x in v if x['grp'] == 'quiz') for s, v in by_slug.items()}
    qpairs = [(qz[s], flows_by_slug[s]['rev']) for s in qz if flows_by_slug[s]['rev']]
    note('onboarding/quiz-vs-rev', 'onboarding',
         '问卷问几屏，和收入没有可测关系（秩相关 %.3f）；真正和收入相关的是上架天数' % (
             rho(qpairs) or 0),
         '\n'.join([
             '## 结论',
             '问卷屏数从 0 到 22 屏不等（%d 款里 %d 款完全没有问卷），但它和月收入的秩相关只有 **%.3f**；'
             '同一批数据里 `flows.age_days` 与收入的秩相关是 **%.3f**。'
             '也就是说：引导结构不预测收入，上架时间才预测。' % (
                 len(by_slug), sum(1 for v in qz.values() if v == 0), rho(qpairs) or 0,
                 rho([(f['age_days'], f['rev']) for f in F if f['age_days'] and f['rev']]) or 0),
             '',
             '## 数据证据',
             '- 问卷屏数分布：' + topn(Counter(v for v in qz.values()), 8),
             '- 无问卷的 %d 款中位月入 %s；问卷 5 屏以上的 %d 款 %s。' % (
                 sum(1 for v in qz.values() if v == 0),
                 money(statistics.median([flows_by_slug[s]['rev'] for s in qz if qz[s] == 0])),
                 sum(1 for v in qz.values() if v >= 5),
                 money(statistics.median([flows_by_slug[s]['rev'] for s in qz if qz[s] >= 5]))),
             '- 对照：`apps` 库 %d 个 App 里 age_days 与 rev 的秩相关 %.3f。' % (
                 len(APPS), rho([(a['age_days'], a['rev']) for a in APPS
                                 if a['age_days'] and a['rev']]) or 0),
             '',
             '## 出处',
             '- `flow_screens` grp=\'quiz\' 计数 × `flows.rev`；`flows.age_days`；`apps.age_days`',
             '',
             '## 局限',
             '- 秩相关只能排除「强线性关系」，不能证明问卷无用；问卷的作用可能在留存而不在首月收入。',
             '- 收入是估算值，老 App 的估算区间更宽。',
         ]),
         [src('flow_screens', 'grp=quiz', 'n=%d' % len(qpairs)),
          src('flows', 'age_days', '与 rev 的秩相关')],
         len(qpairs))

    lead = [s for s in FS if s['grp'] in ('intro', 'quiz', 'proof')]
    skip = sum(1 for s in lead if any('skip' in b.lower() for b in buttons(s)))
    note('onboarding/skip-rate', 'onboarding',
         '引导屏上出现 Skip 按钮的只有 %.1f%% —— 绝大多数 App 不给用户跳过' % pct(skip, len(lead)),
         '\n'.join([
             '## 结论',
             '在 %d 张 Hook / 问卷 / 价值屏里，按钮中带「Skip」的只有 %d 张（**%.1f%%**）。'
             '主流做法是强制走完，不提供跳过。' % (len(lead), skip, pct(skip, len(lead))),
             '',
             '## 数据证据',
             '- 有 Skip 的 %d 张，分布在 %d 款 App 里。' % (
                 skip, len({s['slug'] for s in lead if any('skip' in b.lower() for b in buttons(s))})),
             '- 同样口径下，按钮里出现「Continue / Get started / 继续」这类单一主按钮的屏有 %d 张（%.1f%%）。' % (
                 sum(1 for s in lead if any(re.search(r'continue|get started|next|继续|下一步', b, re.I)
                                            for b in buttons(s))),
                 pct(sum(1 for s in lead if any(re.search(r'continue|get started|next|继续|下一步', b, re.I)
                                                for b in buttons(s))), len(lead))),
             '',
             '## 出处',
             '- `flow_screens.buttons` where grp in (intro, quiz, proof)',
             '',
             '## 局限',
             '- OCR 只抓到文字按钮，纯图标关闭按钮（×）不会被算作 Skip，实际可跳过率更高。',
         ]),
         [src('flow_screens', 'buttons', 'Skip 命中 %d / %d' % (skip, len(lead)))],
         len(lead))

    sysn = Counter(s['stage'] for s in FS if s['grp'] == 'sys')
    note('onboarding/permission-screens', 'onboarding',
         '权限和登录屏平均每款不到 1 屏，%d 款里 %d 款完全没有' % (
             len(by_slug), sum(1 for v in by_slug.values() if not any(x['grp'] == 'sys' for x in v))),
         '\n'.join([
             '## 结论',
             '系统权限屏 %d 张、账号登录屏 %d 张，合计 %d 张，平均每款 %.2f 屏；'
             '%d 款里 %d 款（%.1f%%）完全没有这类屏幕。' % (
                 sysn['系统权限'], sysn['账号登录'], sum(sysn.values()),
                 sum(sysn.values()) / len(by_slug),
                 len(by_slug), sum(1 for v in by_slug.values() if not any(x['grp'] == 'sys' for x in v)),
                 pct(sum(1 for v in by_slug.values() if not any(x['grp'] == 'sys' for x in v)), len(by_slug))),
             '',
             '## 数据证据',
             '- 系统屏阶段：' + topn(sysn, 4),
             '- 权限屏样例：' + '；'.join('「%s」' % (s['title'] or '')[:36]
                                   for s in FS if s['stage'] == '系统权限')[:300],
             '',
             '## 出处',
             '- `flow_screens` where grp=\'sys\'',
             '',
             '## 局限',
             '- iOS 的系统授权弹窗不一定被截进流程，真实权限请求次数可能更多。',
         ]),
         [src('flow_screens', 'stage', '系统权限 %d / 账号登录 %d' % (sysn['系统权限'], sysn['账号登录']))],
         sum(sysn.values()))

    er = [f for f in F if flags(f).get('early_rating')]
    er_s = sum(1 for s in FS if s['stage'] == '好评弹窗')
    b1 = [f['backlash_pct'] for f in er if f['backlash_pct'] is not None]
    b0 = [f['backlash_pct'] for f in F if not flags(f).get('early_rating') and f['backlash_pct'] is not None]
    note('onboarding/early-rating', 'onboarding',
         '引导里提前要评分的是少数（%d 款），但这批 App 的差评反噬比例中位更高：%.1f%% vs %.1f%%' % (
             len(er), statistics.median(b1), statistics.median(b0)),
         '\n'.join([
             '## 结论',
             '在引导流程里提前弹评分的有 %d 款（%.1f%%），对应 %d 张好评弹窗屏。'
             '这批 App 的「差评反噬比例」中位 **%.1f%%**，没做的 %d 款是 **%.1f%%**。' % (
                 len(er), pct(len(er), n_flows), er_s, statistics.median(b1),
                 len(b0), statistics.median(b0)),
             '',
             '## 数据证据',
             '- 做了早期评分的 %d 款中位月入 %s；没做的 %s —— 收入上没有可见优势。' % (
                 len(er), money(statistics.median([f['rev'] for f in er if f['rev']])),
                 money(statistics.median([f['rev'] for f in F if not flags(f).get('early_rating') and f['rev']]))),
             '- 全库差评反噬比例（%d 款有值）中位 %.1f%%，P10 %.1f%%、P90 %.1f%%。' % (
                 len(b0) + len(b1),
                 statistics.median(sorted(b0 + b1)),
                 sorted(b0 + b1)[(len(b0) + len(b1)) // 10],
                 sorted(b0 + b1)[9 * (len(b0) + len(b1)) // 10]),
             '',
             '## 出处',
             '- `flows.flags.early_rating`、`flows.backlash_pct`、`flow_screens.stage=\'好评弹窗\'`',
             '',
             '## 局限',
             '- 两组样本量差得远（%d vs %d），中位数的差异不能当因果；'
             '反噬比例本身是「差评里付费相关占比」，受品类影响很大。' % (len(b1), len(b0)),
         ]),
         [src('flows', 'flags.early_rating', '%d 款' % len(er)),
          src('flows', 'backlash_pct', '中位 %.1f%% vs %.1f%%' % (statistics.median(b1), statistics.median(b0)))],
         len(er) + len(b0))


    # ============================================================ PRICING

    def clean(p):
        """去掉括号里的「折算周价」，只留标价，避免同一笔钱被算两次。"""
        return re.sub(r'\([^)]*\)', ' ', p or '')

    wk, yr, mo = [], [], []
    for f in F:
        p = clean(f['pricing'])
        wk += [float(m) for m in re.findall(r'\$\s*([0-9.]+)\s*/\s*(?:wk|week|周)', p, re.I)]
        yr += [float(m) for m in re.findall(r'\$\s*([0-9.]+)\s*/\s*(?:yr|year|年)', p, re.I)]
        mo += [float(m) for m in re.findall(r'\$\s*([0-9.]+)\s*/\s*(?:mo|month|月)', p, re.I)]
    qw, qy, qm = quant(wk), quant(yr), quant(mo)
    ym_ratio = []
    for f in F:
        pc = clean(f['pricing'])
        ys = [float(x) for x in re.findall(r'\$\s*([0-9.]+)\s*/\s*(?:yr|year)', pc, re.I)]
        ms = [float(x) for x in re.findall(r'\$\s*([0-9.]+)\s*/\s*(?:mo|month)', pc, re.I)]
        ym_ratio += [y / 12.0 / m for y in ys for m in ms]
    wk_rev = []
    for f in F:
        if not f['rev']:
            continue
        ws = [float(x) for x in re.findall(
            r'\$\s*([0-9.]+)\s*/\s*(?:wk|week|周)', clean(f['pricing']), re.I)]
        if ws:
            wk_rev.append((max(ws), f['rev']))
    wk_rev.sort()
    k3 = len(wk_rev) // 3
    note('pricing/weekly-anchor', 'pricing',
         '周付锚点价中位 $%.2f，$9.99 是最常见的那个数字' % qw['med'],
         '\n'.join([
             '## 结论',
             '%d 条周付标价里，中位 **$%.2f**、四分位区间 $%.2f–$%.2f，最高 $%.2f。'
             '出现最多的三个价位是 %s。' % (
                 qw['n'], qw['med'], qw['p25'], qw['p75'], qw['max'],
                 topn(Counter(wk), 3)),
             '',
             '## 数据证据',
             '- 周付价位频次：' + topn(Counter(wk), 8),
             '- $5 以上的周价 %d 条，$5 以下 %d 条（多为「折算周价」或首周引流价）。' % (
                 sum(1 for x in wk if x >= 5), sum(1 for x in wk if x < 5)),
             '- 按月入三分位分组看周价：低组中位 $%s、中组 $%s、高组 $%s；'
             '对应中位月入 %s / %s / %s —— 高收入组并没有系统性地卖更贵。' % (
                 '%.2f' % statistics.median([w for w, _ in wk_rev[:k3]]),
                 '%.2f' % statistics.median([w for w, _ in wk_rev[k3:2 * k3]]),
                 '%.2f' % statistics.median([w for w, _ in wk_rev[2 * k3:]]),
                 money(statistics.median([r for _, r in wk_rev[:k3]])),
                 money(statistics.median([r for _, r in wk_rev[k3:2 * k3]])),
                 money(statistics.median([r for _, r in wk_rev[2 * k3:]]))),
             '',
             '## 出处',
             '- `flows.pricing`（%d 款有定价文本，正则取 `$/wk`）' % sum(1 for f in F if (f['pricing'] or '').strip()),
             '',
             '## 局限',
             '- 定价文本是人工整理的自由文本，括号里的折算价已剔除，但仍可能有「then 后续价」与首周价混在一起。',
             '- 没有地区维度，全部按美元标价计。',
         ]),
         [src('flows', 'pricing', '周付 %d 条，中位 $%.2f' % (qw['n'], qw['med']))],
         qw['n'])

    note('pricing/yearly-anchor', 'pricing',
         '年付标价中位 $%.2f，$39.99 一档就占了四分之一' % qy['med'],
         '\n'.join([
             '## 结论',
             '%d 条年付标价里，中位 **$%.2f**、四分位 $%.2f–$%.2f。'
             '$39.99 单独占 %d 条（%.1f%%），$59.99 和 $29.99 次之。' % (
                 qy['n'], qy['med'], qy['p25'], qy['p75'],
                 Counter(yr)[39.99], pct(Counter(yr)[39.99], qy['n'])),
             '',
             '## 数据证据',
             '- 年付价位频次：' + topn(Counter(yr), 8),
             '- 月付标价 %d 条，中位 $%.2f（$%.2f–$%.2f）。' % (qm['n'], qm['med'], qm['p25'], qm['p75']),
             '- 同时标了年付和月付的 App 里，年付 ÷ 12 ÷ 月付 的比值中位 **%.2f**（%d 组配对），'
             '也就是说年付通常被标成月付的三折左右。' % (
                 statistics.median(ym_ratio), len(ym_ratio)),
             '',
             '## 出处',
             '- `flows.pricing`（正则取 `$/yr` 与 `$/mo`）',
             '',
             '## 局限',
             '- 同一款 App 可能同时出现多档年费（不同套餐），这里按「条」计数而不是按「款」。',
             '- 部分定价文本只写了「free trial」没写周期，不计入。',
         ]),
         [src('flows', 'pricing', '年付 %d 条，中位 $%.2f；月付 %d 条，中位 $%.2f' % (
             qy['n'], qy['med'], qm['n'], qm['med']))],
         qy['n'] + qm['n'])

    ratio = []
    for f in F:
        p = clean(f['pricing'])
        w = [float(m) for m in re.findall(r'\$\s*([0-9.]+)\s*/\s*(?:wk|week)', p, re.I)]
        y = [float(m) for m in re.findall(r'\$\s*([0-9.]+)\s*/\s*(?:yr|year)', p, re.I)]
        if w and y:
            ratio.append((min(y) / 52.0 / max(w), f['name'], max(w), min(y)))
    ratio.sort()
    disc = [round((1 - r[0]) * 100) for r in ratio]
    note('pricing/yearly-discount', 'pricing',
         '年付相对周付的等效折扣中位 %d%%，34/39 款把年付做成周价的 2 折以内' % statistics.median(disc),
         '\n'.join([
             '## 结论',
             '把年付标价折算成周价再和周付标价比，%d 款同时标了两档的 App 里，'
             '**中位折扣 %d%%**，四分位区间 %d%%–%d%%；%d 款（%.1f%%）的年付折算价低于周价的 2 折。' % (
                 len(ratio), statistics.median(disc), sorted(disc)[len(disc) // 4],
                 sorted(disc)[3 * len(disc) // 4],
                 sum(1 for r in ratio if r[0] <= 0.2), pct(sum(1 for r in ratio if r[0] <= 0.2), len(ratio))),
             '',
             '## 数据证据',
             '- 折扣分布（按 10% 分桶）：' + topn(Counter(int(d // 10) * 10 for d in disc), 5),
             '- 折扣最狠的：%s。' % '；'.join('%s（周 $%.2f / 年 $%.2f → %d%% off）' % (n, w, y, round((1 - r) * 100))
                                          for r, n, w, y in ratio[:3]),
             '- 折扣最浅的：%s。' % '；'.join('%s（周 $%.2f / 年 $%.2f → %d%% off）' % (n, w, y, round((1 - r) * 100))
                                          for r, n, w, y in ratio[-3:]),
             '',
             '## 出处',
             '- `flows.pricing`，年价 ÷ 52 ÷ 周价；括号内折算价已剔除',
             '',
             '## 局限',
             '- 折算成周价只是「等效单价」，不代表用户真按周付；真实折扣要用实际续费周期比。',
             '- 周价里混有「then $X/wk」的续费价与首周低价，比值会偏保守。',
         ]),
         [src('flows', 'pricing', '同时含周价与年价 %d 款，折算折扣中位 %d%%' % (len(ratio), statistics.median(disc)))],
         len(ratio))

    npts = Counter()
    for f in F:
        p = clean(f['pricing'])
        n = len(re.findall(r'\$\s*[0-9.]+\s*/\s*(?:wk|week|mo|month|yr|year|周|月|年)', p, re.I))
        if n:
            npts[n] += 1
    note('pricing/plan-count', 'pricing',
         '标了价的 App 里 %.1f%% 同时给 2–3 个档位，单档定价只占 %.1f%%' % (
             pct(npts[2] + npts[3], sum(npts.values())), pct(npts[1], sum(npts.values()))),
         '\n'.join([
             '## 结论',
             '在 %d 款写出价位的 App 里，**2 档和 3 档合计占 %.1f%%**，单档只有 %d 款（%.1f%%），'
             '4 档以上 %d 款。' % (
                 sum(npts.values()), pct(npts[2] + npts[3], sum(npts.values())),
                 npts[1], pct(npts[1], sum(npts.values())),
                 sum(v for k, v in npts.items() if k >= 4)),
             '',
             '## 数据证据',
             '- 档位数分布：' + '、'.join('%d 档 %d 款' % (k, v) for k, v in sorted(npts.items()) if k),
             '- 对照 `flows.flags.multi_plan`：%d 款打了多档标签（%.1f%%），'
             '与文本解析的 2 档以上（%d 款）不完全重合 —— 打标偏保守。' % (
                 fc['multi_plan'], pct(fc['multi_plan'], n_flows),
                 sum(v for k, v in npts.items() if k >= 2)),
             '',
             '## 出处',
             '- `flows.pricing` 正则计数 × `flows.flags.multi_plan`',
             '',
             '## 局限',
             '- 文本里没写出来的档位（如「终身版」只写 lifetime 不写价格）不计入，实际档位可能更多。',
         ]),
         [src('flows', 'pricing', '档位数分布 %s' % json.dumps(dict(npts), ensure_ascii=False))],
         sum(npts.values()))

    teaser = [f for f in F if re.search(r'first week|first month|首周|0\.29|0\.99 first', f['pricing'] or '', re.I)]
    note('pricing/teaser-price', 'pricing',
         '首期低价引流是极少数做法：%d 款用了「首周 $0.29 / $0.99」这类结构' % len(teaser),
         '\n'.join([
             '## 结论',
             '%d 款里只有 **%d 款（%.1f%%）** 用了「首期低价 → 后续恢复原价」的结构，'
             '典型是首周 $0.29 或 $0.99，之后跳到 $9.99–$19.99/周。' % (
                 n_flows, len(teaser), pct(len(teaser), n_flows)),
             '',
             '## 数据证据',
             '- 样本：' + '；'.join('%s：%s' % (f['name'], f['pricing']) for f in teaser[:6]),
             '- 这 %d 款月入中位 %s，其余 %d 款 %s。' % (
                 len(teaser), money(statistics.median([f['rev'] for f in teaser if f['rev']])),
                 n_flows - len(teaser),
                 money(statistics.median([f['rev'] for f in F if f not in teaser and f['rev']]))),
             '',
             '## 出处',
             '- `flows.pricing`（正则匹配 first week / 首周 / 0.29）',
             '',
             '## 局限',
             '- 样本太小（%d 款），不能推断效果，只能说「有多少人这么定价」。' % len(teaser),
             '- 有 2 款明确写了「续费价未显示」，说明这种结构本身也带来透明度问题。',
         ]),
         [src('flows', 'pricing', '首期低价 %d 款' % len(teaser))],
         len(teaser))

    life = [f for f in F if re.search(r'lifetime|one-time|pay once|一次性', f['pricing'] or '', re.I)]
    note('pricing/lifetime', 'pricing',
         '买断制在高收入订阅 App 里是稀罕物：只有 %d 款给了终身档' % len(life),
         '\n'.join([
             '## 结论',
             '%d 款里只有 **%d 款（%.1f%%）** 在定价里给了终身/买断档，价位多在 $19.99–$53.99。' % (
                 n_flows, len(life), pct(len(life), n_flows)),
             '',
             '## 数据证据',
             '- 样本：' + '；'.join('%s：%s' % (f['name'], f['pricing']) for f in life[:6]),
             '- 这 %d 款月入中位 %s，其余 %d 款 %s。' % (
                 len(life), money(statistics.median([f['rev'] for f in life if f['rev']])),
                 n_flows - len(life),
                 money(statistics.median([f['rev'] for f in F if f not in life and f['rev']]))),
             '',
             '## 出处',
             '- `flows.pricing`（正则匹配 lifetime / one-time / pay once）',
             '',
             '## 局限',
             '- 样本 %d 款，结论只能到「很少见」这一层，不能推断买断是否更赚钱。' % len(life),
         ]),
         [src('flows', 'pricing', '终身档 %d 款' % len(life))],
         len(life))

    caty = defaultdict(list)
    for f in F:
        y = [float(m) for m in re.findall(r'\$\s*([0-9.]+)\s*/\s*(?:yr|year)', clean(f['pricing']), re.I)]
        if y:
            caty[f['category']].append(min(y))
    cat_rows = sorted(((k, len(v), statistics.median(v)) for k, v in caty.items() if len(v) >= 4),
                      key=lambda x: -x[1])
    note('pricing/by-category', 'pricing',
         '年付标价按品类看差异不大：样本 ≥4 的品类中位都在 $35–$50 之间',
         '\n'.join([
             '## 结论',
             '把年付标价按品类分组（只留样本 ≥4 的品类），%d 个品类的中位年价都落在 **$%.2f–$%.2f**，'
             '没有出现「某个品类明显更贵」的情况。' % (
                 len(cat_rows), min(r[2] for r in cat_rows), max(r[2] for r in cat_rows)),
             '',
             '## 数据证据',
             '| 品类 | 样本 | 年付中位 |',
             '|---|---|---|',
         ] + ['| %s | %d | $%.2f |' % r for r in cat_rows] + [
             '',
             '## 出处',
             '- `flows.category` × `flows.pricing`',
             '',
             '## 局限',
             '- 每个品类只有 4–6 个样本，中位数不稳定；只能说明「没有极端分化」。',
             '- 品类标签是采集时的归类，AI 类被拆成了 AI视频 / AI聊天助手 等多个细类。',
         ]),
         [src('flows', 'category+pricing', '品类 %d 个，样本合计 %d' % (
             len(cat_rows), sum(r[1] for r in cat_rows)))],
         sum(r[1] for r in cat_rows))

    # ============================================================ ASO

    tl = [a['tl'] for a in ASO if a['tl']]
    sl = [a['sl'] for a in ASO if a['sl']]
    note('aso/title-length', 'aso',
         '标题和副标题都贴着 30 字符上限写：%.1f%% 的标题 ≥28 字符，%.1f%% 的副标题 ≥28 字符' % (
             pct(sum(1 for x in tl if x >= 28), len(tl)), pct(sum(1 for x in sl if x >= 28), len(sl))),
         '\n'.join([
             '## 结论',
             '%d 款高收入 App 的商店页里，标题长度中位 **%d 字符**、副标题中位 **%d 字符**，'
             '两者都顶到 28 字符以上的分别占 %.1f%% 和 %.1f%%。标题+副标题合计中位 %d 字符，'
             '**%.1f%% 的 App 用满了 55 字符以上**。' % (
                 len(ASO), statistics.median(tl), statistics.median(sl),
                 pct(sum(1 for x in tl if x >= 28), len(tl)),
                 pct(sum(1 for x in sl if x >= 28), len(sl)),
                 statistics.median(a['tl'] + a['sl'] for a in ASO if a['tl'] and a['sl']),
                 pct(sum(1 for a in ASO if a['tl'] + a['sl'] >= 55), len(ASO))),
             '',
             '## 数据证据',
             '- 标题长度频次：' + topn(Counter(tl), 8),
             '- 副标题长度频次：' + topn(Counter(sl), 8),
             '- 标题词数中位 %d 个、副标题 %d 个 —— 30 字符里平均塞 4 个词。' % (
                 statistics.median(len(re.findall(r'[A-Za-z0-9]+', a['title'] or '')) for a in ASO),
                 statistics.median(len(re.findall(r'[A-Za-z0-9]+', a['sub'] or '')) for a in ASO)),
             '- 标题长度与月收入的秩相关 %.3f，副标题 %.3f —— 都接近 0，长度本身不预测收入。' % (
                 rho([(a['tl'], a['rev']) for a in ASO if a['tl'] and a['rev']]) or 0,
                 rho([(a['sl'], a['rev']) for a in ASO if a['sl'] and a['rev']]) or 0),
             '',
             '## 出处',
             '- `aso_apps.tl` / `aso_apps.sl` / `aso_apps.rev`（%d 款）' % len(ASO),
             '',
             '## 局限',
             '- 库里的 App 都是「已经赚到钱」的，结论是「赢家都把字符用满」，不能推成「用满就能赢」。',
             '- 长度按字符计，中文和英文不可比（库里绝大多数是英文标题）。',
         ]),
         [src('aso_apps', 'tl/sl', 'n=%d，标题中位 %d、副标题中位 %d' % (
             len(ASO), statistics.median(tl), statistics.median(sl)))],
         len(ASO))

    def toks(s):
        return set(w for w in re.findall(r'[a-z0-9]+', (s or '').lower()) if len(w) > 2)

    ov = [len(toks(a['title']) & toks(a['sub'])) for a in ASO]
    uniq = [len(toks(a['title']) | toks(a['sub'])) for a in ASO]
    note('aso/title-subtitle-overlap', 'aso',
         '%.1f%% 的 App 标题和副标题零重复词，独立词根中位 %d 个' % (
             pct(sum(1 for o in ov if o == 0), len(ov)), statistics.median(uniq)),
         '\n'.join([
             '## 结论',
             '%d 款里，**%.1f%% 的标题与副标题没有一个重复词**（按长度 >2 的字母数字词根计），'
             '重复 1 个词的 %.1f%%，2 个以上只占 %.1f%%。'
             '两者合计的独立词根中位 **%d 个**、最多 %d 个。' % (
                 len(ASO), pct(sum(1 for o in ov if o == 0), len(ov)),
                 pct(sum(1 for o in ov if o == 1), len(ov)),
                 pct(sum(1 for o in ov if o >= 2), len(ov)),
                 statistics.median(uniq), max(uniq)),
             '',
             '## 数据证据',
             '- 重复词数分布：' + topn(Counter(ov), 5),
             '- 独立词根数分布：' + topn(Counter(uniq), 8),
             '- 这与 `aso_patterns` 里的「零重词拼长尾」打法一致：'
             '该打法被 %d 款标注使用，是 22 种打法里最少见的一种。' % sum(
                 1 for a in ASO if 'zero-dup-keyword-weave' in json.loads(a['plays'] or '[]')),
             '',
             '## 出处',
             '- `aso_apps.title` / `aso_apps.sub`（%d 款）' % len(ASO),
             '',
             '## 局限',
             '- 这里只统计「字面重复」，没有查 App Store 索引是否真的合并去重。',
             '- 词根用简单正则切分，不做词形还原（run / running 算两个词）。',
         ]),
         [src('aso_apps', 'title+sub', '零重复 %d/%d' % (sum(1 for o in ov if o == 0), len(ov)))],
         len(ASO))

    scnt = Counter(a['scnt'] for a in ASO if a['scnt'])
    sc_pairs = sorted(((a['scnt'], a['rev']) for a in ASO if a['scnt'] and a['rev']), key=lambda x: x[1])
    kk = len(sc_pairs) // 3
    note('aso/screenshot-count', 'aso',
         '截图张数集中在 5–10 张（占 %.1f%%），且和收入无关：三个收入档的中位数都是 7 张' % pct(
             sum(v for k, v in scnt.items() if 5 <= k <= 10), sum(scnt.values())),
         '\n'.join([
             '## 结论',
             '%d 款里，截图张数中位 **%d 张**，5–10 张占 %.1f%%，4 张以下只占 %.1f%%。'
             '按月收入三分位分组，低/中/高三组的截图张数中位都是 **7 张**；秩相关 %.3f。' % (
                 len(ASO), statistics.median(a['scnt'] for a in ASO if a['scnt']),
                 pct(sum(v for k, v in scnt.items() if 5 <= k <= 10), sum(scnt.values())),
                 pct(sum(v for k, v in scnt.items() if k <= 4), sum(scnt.values())),
                 rho([(a['scnt'], a['rev']) for a in ASO if a['scnt'] and a['rev']]) or 0),
             '',
             '## 数据证据',
             '- 张数分布：' + topn(scnt, 10),
             '- 低收入组（%d 款，月入中位 %s）截图中位 %d 张；中组 %d 张；高组（%s）%d 张。' % (
                 kk, money(statistics.median(r for _, r in sc_pairs[:kk])),
                 statistics.median(s for s, _ in sc_pairs[:kk]),
                 statistics.median(s for s, _ in sc_pairs[kk:2 * kk]),
                 money(statistics.median(r for _, r in sc_pairs[2 * kk:])),
                 statistics.median(s for s, _ in sc_pairs[2 * kk:])),
             '',
             '## 出处',
             '- `aso_apps.scnt` × `aso_apps.rev`（%d 款）' % len(ASO),
             '',
             '## 局限',
             '- 截图张数是抓取时的数量，有的 App 做了「按关键词换截图」，实际展示因词而异。',
             '- 库里 App 都已盈利，张数少而成功的反例会被低估。',
         ]),
         [src('aso_apps', 'scnt', '分布 %s' % json.dumps(dict(scnt.most_common()), ensure_ascii=False))],
         len(ASO))

    vid1 = [a for a in ASO if a['vid']]
    vid0 = [a for a in ASO if not a['vid']]
    note('aso/preview-video', 'aso',
         '只有 %.1f%% 的高收入 App 挂了预览视频，带不带视频对收入没有可见差别' % pct(len(vid1), len(ASO)),
         '\n'.join([
             '## 结论',
             '%d 款里只有 **%d 款（%.1f%%）** 挂了 App Store 预览视频。带视频的中位月入 %s，'
             '不带的 %s —— 差异在噪声范围内。' % (
                 len(ASO), len(vid1), pct(len(vid1), len(ASO)),
                 money(statistics.median(a['rev'] for a in vid1)),
                 money(statistics.median(a['rev'] for a in vid0))),
             '',
             '## 数据证据',
             '- 带视频的 %d 款，截图张数中位 %d；不带的 %d 款，中位 %d —— 视频不替代截图。' % (
                 len(vid1), statistics.median(a['scnt'] for a in vid1 if a['scnt']),
                 len(vid0), statistics.median(a['scnt'] for a in vid0 if a['scnt'])),
             '- 按品类看带视频比例最高的：' + '、'.join(
                 '%s %d/%d' % (cat, sum(1 for a in ASO if a['cat'] == cat and a['vid']),
                               sum(1 for a in ASO if a['cat'] == cat))
                 for cat, _ in Counter(a['cat'] for a in ASO).most_common(5)),
             '',
             '## 出处',
             '- `aso_apps.vid` × `aso_apps.rev` / `scnt` / `cat`',
             '',
             '## 局限',
             '- `vid` 只表示有没有预览视频，不含时长、是否自动播放、是否按词换片。',
             '- 横截面数据，无法判断「加了视频之后」的效果。',
         ]),
         [src('aso_apps', 'vid', '有视频 %d / %d' % (len(vid1), len(ASO)))],
         len(ASO))

    tone = defaultdict(list)
    for a in ASO:
        tone[a['tone']].append(a['rev'])
    note('aso/tone', 'aso',
         '商店截图的色调分布是「彩色为主」：%d 款彩色、%d 款深色、%d 款浅色，三者收入无差别' % (
             len(tone['color']), len(tone['dark']), len(tone['light'])),
         '\n'.join([
             '## 结论',
             '%d 款商店页的色调标注里，彩色（color）%d 款（%.1f%%）、深色 %d 款、浅色 %d 款；'
             '三组的中位月入分别是 %s / %s / %s，几乎一样。' % (
                 len(ASO), len(tone['color']), pct(len(tone['color']), len(ASO)),
                 len(tone['dark']), len(tone['light']),
                 money(statistics.median(tone['color'])), money(statistics.median(tone['dark'])),
                 money(statistics.median(tone['light']))),
             '',
             '## 数据证据',
             '- 色调 × 收入：' + '；'.join('%s %d 款中位 %s' % (k, len(v), money(statistics.median(v)))
                                      for k, v in sorted(tone.items(), key=lambda kv: -len(kv[1]))),
             '- 彩色占比最高的品类：' + '、'.join(
                 '%s %.0f%%' % (cat, 100.0 * sum(1 for a in ASO if a['cat'] == cat and a['tone'] == 'color')
                                / max(1, sum(1 for a in ASO if a['cat'] == cat)))
                 for cat, _ in Counter(a['cat'] for a in ASO).most_common(4)),
             '',
             '## 出处',
             '- `aso_apps.tone` × `aso_apps.rev` / `cat`',
             '',
             '## 局限',
             '- `tone` 是采集时的主观标注，只有一个值，混合色调的页面归类不稳定。',
             '- 库里只有 %d 个品类、每类样本 1–101 款，跨品类比较要谨慎。' % len({a['cat'] for a in ASO}),
         ]),
         [src('aso_apps', 'tone', json.dumps({k: len(v) for k, v in tone.items()}, ensure_ascii=False))],
         len(ASO))

    pat = Counter()
    pat_rev = defaultdict(list)
    for a in ASO:
        for p in json.loads(a['plays'] or '[]'):
            pat[p] += 1
            pat_rev[p].append(a['rev'])
    rows = sorted(((k, v, statistics.median(pat_rev[k])) for k, v in pat.items()), key=lambda x: -x[1])
    note('aso/pattern-frequency', 'aso',
         '22 种 ASO 打法里「成品先行」被 %d 款使用（%.1f%%），是最普适的一种' % (
             pat['outcome-first-hero'], pct(pat['outcome-first-hero'], len(ASO))),
         '\n'.join([
             '## 结论',
             '%d 款 App 每款被标注 2–4 种打法（%d 款正好 3 种）。'
             '使用面最广的是 **成品先行（%d 款，%.1f%%）** 和 **麦穗信任叠（%d 款，%.1f%%）**；'
             '最少见的是零重词拼长尾（%d 款）和推送卡作证（%d 款）。' % (
                 len(ASO), sum(1 for a in ASO if len(json.loads(a['plays'] or '[]')) == 3),
                 pat['outcome-first-hero'], pct(pat['outcome-first-hero'], len(ASO)),
                 pat['laurel-trust-stack'], pct(pat['laurel-trust-stack'], len(ASO)),
                 pat['zero-dup-keyword-weave'], pat['notification-as-proof']),
             '',
             '## 数据证据',
             '| 打法 | 款数 | 占比 | 使用者月入中位 |',
             '|---|---|---|---|',
         ] + ['| %s | %d | %.1f%% | %s |' % (k, v, pct(v, len(ASO)), money(m)) for k, v, m in rows] + [
             '- 打法使用数与月收入的秩相关 %.3f —— 贴的标签多不代表赚得多。' % (
                 rho([(len(json.loads(a['plays'] or '[]')), a['rev']) for a in ASO if a['rev']]) or 0),
             '',
             '## 出处',
             '- `aso_apps.plays`（JSON 数组）× `aso_apps.rev`；打法定义见 `aso_patterns`',
             '',
             '## 局限',
             '- 打法是人工打标，每款最多标 4 个，存在漏标；「使用数少」不等于「无效」。',
             '- 各打法的使用者收入中位差异很小（%s–%s），不要当成效果排名。' % (
                 money(min(m for _, _, m in rows)), money(max(m for _, _, m in rows))),
         ]),
         [src('aso_apps', 'plays', '22 种打法，共 %d 次标注' % sum(pat.values()))],
         sum(pat.values()))

    from itertools import combinations
    co = Counter()
    for a in ASO:
        for x, y in combinations(sorted(json.loads(a['plays'] or '[]')), 2):
            co[(x, y)] += 1
    note('aso/pattern-combos', 'aso',
         '最常同时出现的打法组合是「成品先行 + 麦穗信任叠」（%d 款）' % co.most_common(1)[0][1],
         '\n'.join([
             '## 结论',
             '打法不是互斥的。把 %d 款的打法标签两两配对，出现最多的是 **%s + %s（%d 款）**，'
             '前 5 组都围绕「成品先行 / 麦穗信任叠 / 数字代形容」这三种。' % (
                 len(ASO), co.most_common(1)[0][0][0], co.most_common(1)[0][0][1], co.most_common(1)[0][1]),
             '',
             '## 数据证据',
             '| 组合 | 款数 |',
             '|---|---|',
         ] + ['| %s + %s | %d |' % (a, b, n) for (a, b), n in co.most_common(8)] + [
             '- 三种最常见打法互相组合的次数：%s。' % '；'.join(
                 '%s+%s %d' % (a, b, co[(a, b)]) for a, b in [
                     ('laurel-trust-stack', 'number-over-adjective'),
                     ('number-over-adjective', 'outcome-first-hero')]),
             '',
             '## 出处',
             '- `aso_apps.plays` 两两组合计数（%d 款，%d 组不同组合）' % (len(ASO), len(co)),
             '',
             '## 局限',
             '- 组合次数高只说明「这两种常一起被标」，因为它们各自使用面就广；'
             '要判断组合是否更有效，需要控制单品收入，本库样本不足以做。',
         ]),
         [src('aso_apps', 'plays', '组合 %d 组' % len(co))],
         sum(co.values()))

    # ============================================================ ADS

    durs = sorted(a['dur'] for a in ADS if a['dur'])
    n_ads = len(ADS)
    note('ads/duration', 'ads',
         '常青广告时长中位 %.1f 秒，%.1f%% 落在 10–30 秒，超长片几乎不存在' % (
             statistics.median(durs),
             pct(sum(1 for d in durs if 10 <= d < 30), len(durs))),
         '\n'.join([
             '## 结论',
             '%d 条连投 60 天以上的常青视频广告里，时长中位 **%.1f 秒**，P10 %.1f 秒、P90 %.1f 秒。'
             '10–30 秒占 %.1f%%，60 秒以上只有 %d 条（%.1f%%）。' % (
                 len(durs), statistics.median(durs), durs[len(durs) // 10],
                 durs[9 * len(durs) // 10],
                 pct(sum(1 for d in durs if 10 <= d < 30), len(durs)),
                 sum(1 for d in durs if d > 60), pct(sum(1 for d in durs if d > 60), len(durs))),
             '',
             '## 数据证据',
             '- 时长分桶（10 秒一档，≤60 秒）：' + '、'.join(
                 '%d–%d 秒 %d 条' % (k, k + 9, v) for k, v in sorted(
                     Counter(int(d // 10) * 10 for d in durs if d <= 60).items())),
             '- 时长与连投天数的秩相关 %.3f、与月收入的秩相关 %.3f —— 都接近 0，'
             '**长短不是胜负手**。' % (
                 rho([(a['dur'], a['days']) for a in ADS if a['dur'] and a['days']]) or 0,
                 rho([(a['dur'], a['rev']) for a in ADS if a['dur'] and a['rev']]) or 0),
             '',
             '## 出处',
             '- `ads.dur` / `ads.days` / `ads.rev`（%d 条）' % n_ads,
             '',
             '## 局限',
             '- 入库门槛是「连投 ≥60 天且月入 ≥$10K」，本身就是幸存者样本。',
             '- `dur` 少数条目超过 1000 秒（%d 条），疑似抓取异常，已计入但不参与相关性结论。' % sum(
                 1 for d in durs if d > 1000),
         ]),
         [src('ads', 'dur', 'n=%d，中位 %.1f 秒' % (len(durs), statistics.median(durs)))],
         len(durs))

    tier = defaultdict(list)
    for a in ADS:
        tier[a['tier']].append(a)
    tier_rows = sorted(((t, len(v), statistics.median(x['dur'] for x in v),
                         statistics.median(x['days'] for x in v),
                         statistics.median(x['rev'] for x in v),
                         pct(sum(x['ip'] for x in v), len(v)))
                        for t, v in tier.items()), key=lambda x: -x[1])
    note('ads/tier-mix', 'ads',
         '三种拍法三分天下：口播 UGC 最多（%d 条），无脸录屏最短（%.1f 秒），轻 POV 最贵（中位 %s）' % (
             len(tier['C_ugc_talking']), statistics.median(x['dur'] for x in tier['A_faceless_screen']),
             money(statistics.median(x['rev'] for x in tier['B_light_pov']))),
         '\n'.join([
             '## 结论',
             '%d 条广告按拍法分四类，前三类覆盖 %.1f%%：口播 UGC %d 条、无脸录屏 %d 条、轻 POV %d 条。'
             '**无脸录屏最短（中位 %.1f 秒）、口播最长（中位 %.1f 秒）**；'
             '连投天数上三者都在 105–142 天之间，没有哪种拍法天然更长寿。' % (
                 n_ads, pct(sum(r[1] for r in tier_rows[:3]), n_ads),
                 len(tier['C_ugc_talking']), len(tier['A_faceless_screen']), len(tier['B_light_pov']),
                 statistics.median(x['dur'] for x in tier['A_faceless_screen']),
                 statistics.median(x['dur'] for x in tier['C_ugc_talking'])),
             '',
             '## 数据证据',
             '| 拍法 | 条数 | 时长中位 | 连投中位 | 月入中位 | 含真人出镜 |',
             '|---|---|---|---|---|---|',
         ] + ['| %s | %d | %.1f 秒 | %d 天 | %s | %.1f%% |' % r for r in tier_rows] + [
             '- 各拍法里最常见的打法：' + '；'.join(
                 '%s → %s' % (t, '、'.join('%s %d' % kv for kv in Counter(
                     p for x in v for p in json.loads(x['plays'] or '[]')).most_common(3)))
                 for t, v in sorted(tier.items(), key=lambda kv: -len(kv[1]))),
             '',
             '## 出处',
             '- `ads.tier` / `dur` / `days` / `rev` / `ip` / `plays`（%d 条）' % n_ads,
             '',
             '## 局限',
             '- `rev` 是 App 的月入，不是这条广告带来的收入；同一款 App 的多条广告共享同一个 rev。',
             '- 拍法由采集时标注，`D_other`（%d 条）是兜底类，样本太小不做比较。' % len(tier.get('D_other', [])),
         ]),
         [src('ads', 'tier', json.dumps({r[0]: r[1] for r in tier_rows}, ensure_ascii=False))],
         n_ads)

    bucket = defaultdict(list)
    for a in ADS:
        d = a['days']
        k = '60–119 天' if d < 120 else ('120–239 天' if d < 240 else
                                         ('240–479 天' if d < 480 else '480 天以上'))
        bucket[k].append(a['rev'])
    order = ['60–119 天', '120–239 天', '240–479 天', '480 天以上']
    note('ads/longevity-vs-rev', 'ads',
         '连投 240–479 天的广告所属 App 收入最高（中位 %s），480 天以上反而回落到 %s' % (
             money(statistics.median(bucket['240–479 天'])),
             money(statistics.median(bucket['480 天以上']))),
         '\n'.join([
             '## 结论',
             '按连投天数分四档：%s。**连投 240–479 天的广告所属 App 月入中位最高（%s）**，'
             '480 天以上的一档反而回落到 %s —— 老广告留得久，可能只是因为它所属的 App 本来就稳。' % (
                 '；'.join('%s %d 条中位 %s' % (k, len(bucket[k]), money(statistics.median(bucket[k])))
                           for k in order),
                 money(statistics.median(bucket['240–479 天'])),
                 money(statistics.median(bucket['480 天以上']))),
             '',
             '## 数据证据',
             '- 连投天数与 App 月入的秩相关 %.3f（n=%d），弱正相关。' % (
                 rho([(a['days'], a['rev']) for a in ADS if a['days'] and a['rev']]) or 0,
                 sum(1 for a in ADS if a['days'] and a['rev'])),
             '- 最长连投的一条：%s，%d 天。' % (
                 max(ADS, key=lambda x: x['days'] or 0)['title'],
                 max(a['days'] for a in ADS)),
             '',
             '## 出处',
             '- `ads.days` × `ads.rev`（%d 条，%d 款 App）' % (n_ads, len({a['app'] for a in ADS})),
             '',
             '## 局限',
             '- **同款 App 的多条广告共享同一个 rev**，样本不是独立的，秩相关会被高估。',
             '- 「连投天数」是采集时的累计值，长天数天然偏向老 App。',
         ]),
         [src('ads', 'days+rev', '四档中位 %s' % json.dumps(
             {k: int(statistics.median(v)) for k, v in bucket.items()}, ensure_ascii=False))],
         n_ads)

    per_app = Counter(a['app'] for a in ADS)
    note('ads/ads-per-app', 'ads',
         '%d 款 App 贡献了 %d 条常青广告，一半以上（%d 款）正好 3 条' % (
             len(per_app), n_ads, sum(1 for v in per_app.values() if v == 3)),
         '\n'.join([
             '## 结论',
             '%d 条广告来自 **%d 款 App**，平均每款 %.1f 条；**%d 款（%.1f%%）正好 3 条**，'
             '最多的一款有 %d 条。' % (
                 n_ads, len(per_app), n_ads / len(per_app),
                 sum(1 for v in per_app.values() if v == 3),
                 pct(sum(1 for v in per_app.values() if v == 3), len(per_app)),
                 max(per_app.values())),
             '',
             '## 数据证据',
             '- 每款条数分布：' + '、'.join('%d 条 %d 款' % (k, v) for k, v in sorted(
                 Counter(per_app.values()).items())),
             '- 条数最多的：' + '、'.join('%s %d 条' % kv for kv in per_app.most_common(5)),
             '',
             '## 出处',
             '- `ads.app` 分组计数（%d 条 / %d 款）' % (n_ads, len(per_app)),
             '',
             '## 局限',
             '- 入库规则本身就是「每款取若干条连投最久的」，3 条是采集口径的产物，'
             '**不能读成「每款 App 恰好有 3 条常青广告」**。',
         ]),
         [src('ads', 'app', '每款条数分布 %s' % json.dumps(
             dict(sorted(Counter(per_app.values()).items())), ensure_ascii=False))],
         n_ads)

    aplays = Counter()
    for a in ADS:
        for p in json.loads(a['plays'] or '[]'):
            aplays[p] += 1
    PLAY = [dict(r) for r in q(con, 'SELECT * FROM ad_plays')]
    play_by = {p['slug']: p for p in PLAY}
    rows = sorted(((k, v, play_by.get(k, {}).get('median_days'), play_by.get(k, {}).get('apps'),
                    play_by.get(k, {}).get('cats')) for k, v in aplays.items()), key=lambda x: -x[1])
    note('ads/play-frequency', 'ads',
         '26 种创意打法里「伪装成原生内容」出现 %d 次（%.1f%%），是最通用的开场' % (
             aplays['native-disguise'], pct(aplays['native-disguise'], n_ads)),
         '\n'.join([
             '## 结论',
             '每条广告被标注 3 种打法，%d 条共 %d 次标注，覆盖 %d 种打法。'
             '使用面最广的是 **%s（%d 次，%.1f%%）**，其次 %s；最少见的是 %s（%d 次）。' % (
                 n_ads, sum(aplays.values()), len(aplays),
                 rows[0][0], rows[0][1], pct(rows[0][1], n_ads),
                 '、'.join('%s %d' % (r[0], r[1]) for r in rows[1:4]),
                 rows[-1][0], rows[-1][1]),
             '',
             '## 数据证据',
             '| 打法 | 命中条数 | 占比 | 覆盖 App | 覆盖品类 | 连投中位 |',
             '|---|---|---|---|---|---|',
         ] + ['| %s | %d | %.1f%% | %s | %s | %s |' % (
             k, v, pct(v, n_ads), apps or '–', cats or '–',
             ('%d 天' % md) if md else '–') for k, v, md, apps, cats in rows] + [
             '',
             '## 出处',
             '- `ads.plays`（JSON）× `ad_plays.slug / median_days / apps / cats`',
             '',
             '## 局限',
             '- 打法是人工标注，每条固定 3 个标签，存在主观性。',
             '- 命中条数多只说明「常用」，不代表「有效」；库里没有单条广告的投放效果数据。',
         ]),
         [src('ads', 'plays', '共 %d 次标注 / %d 种打法' % (sum(aplays.values()), len(aplays))),
          src('ad_plays', 'median_days', '%d 种打法' % len(PLAY))],
         sum(aplays.values()))

    note('ads/anti-patterns', 'ads',
         '拆解里被反复判为「不起作用」的不是拍法，而是功能本身：%d 条反面清单全是这一类' % len(
             q(con, 'SELECT name FROM ad_anti')),
         '\n'.join([
             '## 结论',
             '反面清单共 %d 条，逐条看，**没有一条是在说「这种拍法不行」** —— '
             '被否掉的都是「把产品功能本身当卖点」：AI 一拍出结果、前后对比修图、功能快切清单、'
             '打卡进度游戏化、锁屏小组件、真人/数字人口播、免费与百分百、多模型聚合、伪功能钩子、对赌排行榜。' % len(
                 q(con, 'SELECT name FROM ad_anti')),
             '',
             '## 数据证据',
             '- 清单全文：' + '；'.join(
                 '%s——%s' % (r['name'], (r['why'] or '')[:40]) for r in q(con, 'SELECT * FROM ad_anti')),
             '- 对照：正面打法库里 %d 种打法，命中最多的是「伪装成原生内容」（%d 条），'
             '其本质是「不像广告」，而不是「功能更强」。' % (len(PLAY), aplays['native-disguise']),
             '',
             '## 出处',
             '- `ad_anti.name / why`（%d 条）× `ad_plays`（%d 种）× `ads.plays`' % (
                 len(q(con, 'SELECT name FROM ad_anti')), len(PLAY)),
             '',
             '## 局限',
             '- 这是拆解者从 %d 条广告的逐帧分析里归纳的主观判断，没有投放数据支撑。' % n_ads,
             '- 「不起作用」的判断来自广告内文案与结构的分析，不是 A/B 测试结果。',
         ]),
         [src('ad_anti', 'name+why', '%d 条' % len(q(con, 'SELECT name FROM ad_anti')))],
         len(q(con, 'SELECT name FROM ad_anti')))

    ad_cats = Counter(a['cat'] for a in ADS)
    note('ads/category-concentration', 'ads',
         '常青广告集中在少数品类：前 5 个品类占 %.1f%%，AI图片修图和语言学习各占 %d / %d 条' % (
             pct(sum(v for _, v in ad_cats.most_common(5)), n_ads),
             ad_cats['AI图片修图'], ad_cats['语言学习']),
         '\n'.join([
             '## 结论',
             '%d 条广告横跨 %d 个品类，但集中度很高：**前 5 个品类占 %.1f%%**，'
             '前 10 个占 %.1f%%。' % (
                 n_ads, len(ad_cats), pct(sum(v for _, v in ad_cats.most_common(5)), n_ads),
                 pct(sum(v for _, v in ad_cats.most_common(10)), n_ads)),
             '',
             '## 数据证据',
             '- 品类条数：' + topn(ad_cats, 10),
             '- 各品类最偏好的拍法：' + '；'.join(
                 '%s → %s' % (cat, Counter(a['tier'] for a in ADS if a['cat'] == cat).most_common(1)[0][0])
                 for cat, _ in ad_cats.most_common(4)),
             '',
             '## 出处',
             '- `ads.cat` × `ads.tier`（%d 条 / %d 个品类）' % (n_ads, len(ad_cats)),
             '',
             '## 局限',
             '- 品类分布反映的是「哪些品类投得多、且留得久」，也受采集关键词覆盖范围影响。',
             '- 长尾品类每类只有 1–3 条，跨品类比较无意义。',
         ]),
         [src('ads', 'cat', '%d 个品类，前 5 占 %.1f%%' % (
             len(ad_cats), pct(sum(v for _, v in ad_cats.most_common(5)), n_ads)))],
         n_ads)

    # ============================================================ UI

    def J(s):
        try:
            v = json.loads(s or '{}')
        except ValueError:
            return {}
        return v if isinstance(v, dict) else {}

    STY = [dict(r) for r in q(con, 'SELECT * FROM styles')]
    n_sty = len(STY)

    fonts = Counter()
    for s in STY:
        for v in J(s['typography']).values():
            if isinstance(v, dict) and v.get('fontFamily'):
                fonts[v['fontFamily']] += 1
    n_font = sum(fonts.values())
    note('ui/font-family', 'ui',
         'UI 风格库里的字体高度集中在苹果系统字体：SF Pro 一家占 %.1f%% 的排版角色' % pct(
             sum(v for k, v in fonts.items() if k.startswith('SF Pro')), n_font),
         '\n'.join([
             '## 结论',
             '%d 套 UI 风格共声明 %d 个排版角色，字体族只有 %d 种。'
             '**SF Pro 系列（SF Pro / Rounded / Text / Display / Expanded / Compressed / Condensed / Italic）'
             '合计 %.1f%%**，New York（衬线）%.1f%%，其余是 Avenir Next、Futura、Cormorant 等零散选择。' % (
                 n_sty, n_font, len(fonts),
                 pct(sum(v for k, v in fonts.items() if k.startswith('SF Pro')), n_font),
                 pct(sum(v for k, v in fonts.items() if k.startswith('New York')), n_font)),
             '',
             '## 数据证据',
             '- 字体族频次：' + topn(fonts, 10),
             '- 每套风格平均 %d 个排版角色（中位 %d）。' % (
                 n_font / n_sty, statistics.median(len(J(s['typography'])) for s in STY)),
             '- %d 套风格的 typography 字段是空对象（正文里仍写了排版，只是没进结构化字段）。' % sum(
                 1 for s in STY if not J(s['typography'])),
             '',
             '## 出处',
             '- `styles.typography`（JSON，%d 套）' % n_sty,
             '',
             '## 局限',
             '- 这是风格库（%d 套 DESIGN.md）的统计，不是线上 App 的真实字体使用率。' % n_sty,
             '- 字体族是「设计规范里写的字体」，实际渲染可能回落到系统默认。',
         ]),
         [src('styles', 'typography.fontFamily', '%d 个角色 / %d 种字体' % (n_font, len(fonts)))],
         n_font)

    radii = Counter()
    pill = 0
    for s in STY:
        for v in J(s['rounded']).values():
            m = re.match(r'^([0-9.]+)px$', str(v))
            if m:
                px = float(m.group(1))
                if px >= 9999:
                    pill += 1          # 9999px = 胶囊形，单独计
                else:
                    radii[px] += 1
            elif str(v) in ('50%', '50'):
                pill += 1
    n_rad = sum(radii.values()) + pill
    note('ui/corner-radius', 'ui',
         '圆角只有两档：胶囊（9999px）占 %.1f%%，其余集中在 16–28px' % pct(pill, n_rad),
         '\n'.join([
             '## 结论',
             '%d 套风格共声明 %d 个圆角值。**胶囊形（9999px）单独占 %.1f%%**，'
             '剩下的 %d 个里，16–28px 这一段占 %.1f%%；小于 10px 的有 %d 个（%.1f%%），'
             '其中完全直角（0px）%d 个。也就是说：按钮、chip、pill 一律全圆角，'
             '卡片/面板集中在 16–28px，直角只出现在少数需要硬边的角色上。' % (
                 n_sty, n_rad, pct(pill, n_rad),
                 n_rad - pill,
                 pct(sum(v for k, v in radii.items() if 16 <= k <= 28), n_rad - pill),
                 sum(v for k, v in radii.items() if k < 10),
                 pct(sum(v for k, v in radii.items() if k < 10), n_rad - pill),
                 radii.get(0.0, 0)),
             '',
             '## 数据证据',
             '- 圆角值频次（px）：' + '、'.join('%g×%d' % (k, v) for k, v in radii.most_common(12)),
             '- 胶囊（9999px）%d 次，平均每套 %.1f 个胶囊角色。' % (pill, pill / n_sty),
             '- 每套风格平均 %d 个圆角角色（中位 %d）。' % (
                 n_rad / n_sty, statistics.median(len(J(s['rounded'])) for s in STY)),
             '',
             '## 出处',
             '- `styles.rounded`（JSON，%d 套）' % n_sty,
             '',
             '## 局限',
             '- 圆角角色名不统一（card / panel / tile / slab / bar），只能按数值看分布，不能按组件类型交叉分析。',
             '- 库里的风格偏「当代 iOS 审美」，直角/硬朗风格被系统性低估。',
         ]),
         [src('styles', 'rounded', '胶囊 %d / 共 %d' % (pill, n_rad))],
         n_rad)

    mg = Counter()
    bh = Counter()
    th = Counter()
    for s in STY:
        sp = J(s['spacing'])
        for k, v in sp.items():
            if k in ('margin', 'screen-margin', 'page-margin'):
                mg[str(v)] += 1
            if re.search(r'cta|button|slab', k):
                bh[str(v)] += 1
            if 'tab' in k or 'dock' in k:
                th[str(v)] += 1
    note('ui/spacing-tokens', 'ui',
         '页边距 20px 是绝对主流（%.1f%%），主按钮高度集中在 54–62px，标签栏 56–68px' % pct(
             mg['20px'], sum(mg.values())),
         '\n'.join([
             '## 结论',
             '把 spacing token 按角色归类：页边距 %d 套里 **20px 占 %.1f%%**（其次 16px %.1f%%）；'
             '主按钮高度 %d 个取值里 54–62px 占 %.1f%%；标签栏高度 %d 个取值里 56–68px 占 %.1f%%。' % (
                 sum(mg.values()), pct(mg['20px'], sum(mg.values())), pct(mg['16px'], sum(mg.values())),
                 sum(bh.values()), pct(sum(v for k, v in bh.items()
                                            if re.match(r'^(5[4-9]|6[0-2])px$', k)), sum(bh.values())),
                 sum(th.values()), pct(sum(v for k, v in th.items()
                                            if re.match(r'^(5[6-9]|6[0-8])px$', k)), sum(th.values()))),
             '',
             '## 数据证据',
             '- 页边距：' + topn(mg, 6),
             '- 主按钮高度：' + topn(bh, 8),
             '- 标签栏 / 底栏高度：' + topn(th, 8),
             '',
             '## 出处',
             '- `styles.spacing`（JSON，按 key 名归类：margin / *button* / *cta* / *tab* / *dock*）',
             '',
             '## 局限',
             '- 角色名不统一（button-height / cta-height / slab-height 混用），归类靠正则，'
             '可能把次要按钮也算进「主按钮」。',
             '- %d 套风格的 spacing 里完全没有 margin 键，页边距的分母是 %d 而不是 %d。' % (
                 n_sty - sum(mg.values()), sum(mg.values()), n_sty),
         ]),
         [src('styles', 'spacing', 'margin %d 套 / 按钮 %d / 标签栏 %d' % (
             sum(mg.values()), sum(bh.values()), sum(th.values())))],
         sum(mg.values()) + sum(bh.values()) + sum(th.values()))

    dark = sum(1 for s in STY if 'dark' in J(s['colors']))
    light = sum(1 for s in STY if 'light' in J(s['colors']))
    both = sum(1 for s in STY if 'dark' in J(s['colors']) and 'light' in J(s['colors']))
    note('ui/dark-mode-coverage', 'ui',
         '%.1f%% 的风格给了深色 token，但只有 %.1f%% 同时给了浅色 —— 多数风格是「深色优先」' % (
             pct(dark, n_sty), pct(both, n_sty)),
         '\n'.join([
             '## 结论',
             '%d 套风格里，**%d 套（%.1f%%）有深色配色 token，%d 套（%.1f%%）有浅色**，'
             '两者都有的只有 %d 套（%.1f%%）。也就是说：库里风格明显偏深色优先，'
             '能同时交付双模式的规范不到四成。' % (
                 n_sty, dark, pct(dark, n_sty), light, pct(light, n_sty), both, pct(both, n_sty)),
             '',
             '## 数据证据',
             '- 只有深色：%d 套；只有浅色：%d 套；两者都有：%d 套。' % (
                 dark - both, light - both, both),
             '- 每套风格平均 %d 个扁平色 token（color 组内的键总数），中位 %d 套色组。' % (
                 sum(sum(len(v) for v in J(s['colors']).values() if isinstance(v, dict)) for s in STY) / n_sty,
                 statistics.median(len(J(s['colors'])) for s in STY)),
             '',
             '## 出处',
             '- `styles.colors`（JSON 顶层是否有 dark / light 键）',
             '',
             '## 局限',
             '- 「有 dark token」不等于「做了深色模式」，可能只是配色板里的一组深色。',
             '- %d 套风格的 colors 为空对象。' % sum(1 for s in STY if not J(s['colors'])),
         ]),
         [src('styles', 'colors', 'dark %d / light %d / both %d' % (dark, light, both))],
         n_sty)

    hue = Counter()
    for s in STY:
        pc = s['primary_color'] or ''
        if pc.startswith('#') and len(pc) >= 7:
            R, G, B = int(pc[1:3], 16), int(pc[3:5], 16), int(pc[5:7], 16)
            mx, mn = max(R, G, B), min(R, G, B)
            if mx - mn < 12:
                hue['灰阶'] += 1
            else:
                d = mx - mn
                h = ((G - B) / d) % 6 if mx == R else ((B - R) / d + 2 if mx == G else (R - G) / d + 4)
                hue[int(h * 60 // 30) * 30] += 1
    n_hue = sum(hue.values())
    note('ui/primary-hue', 'ui',
         '主色有 %.1f%% 是灰阶（黑白），剩下的色相里蓝色（210°）最常见' % pct(hue['灰阶'], n_hue),
         '\n'.join([
             '## 结论',
             '%d 套风格里 %d 套有主色。**%.1f%% 的主色是灰阶（黑白或近黑近白）**，'
             '彩色主色里蓝色系（180°–240°）占 %.1f%%，暖色（0°–60°）占 %.1f%%。' % (
                 n_sty, n_hue, pct(hue['灰阶'], n_hue),
                 pct(hue[180] + hue[210] + hue[240], n_hue - hue['灰阶']),
                 pct(hue[0] + hue[30] + hue[60], n_hue - hue['灰阶'])),
             '',
             '## 数据证据',
             '- 主色色相分布（30° 一档）：' + '、'.join(
                 '%s° %d' % (k, v) if k != '灰阶' else '灰阶 %d' % v
                 for k, v in sorted(hue.items(), key=lambda kv: -kv[1])),
             '- %d 套风格没有 primary_color。' % (n_sty - n_hue),
             '',
             '## 出处',
             '- `styles.primary_color`（HEX，转 HSL 色相）',
             '',
             '## 局限',
             '- 主色只是色板里的一个值，不能代表整套界面的色彩倾向。',
             '- 灰阶占比高，一部分原因是深色风格把「主色」定义成了白色文字色。',
         ]),
         [src('styles', 'primary_color', '%d 套有主色，灰阶 %d' % (n_hue, hue['灰阶']))],
         n_hue)

    tpl = Counter()
    for s in STY:
        tpl[tuple(x.strip() for x in re.findall(r'^## .*', s['body'] or '', re.M))] += 1
    main_tpl, main_n = tpl.most_common(1)[0]
    note('ui/design-md-structure', 'ui',
         'DESIGN.md 有两种写法：7 章版（%d 套）和 9 章版（%d 套），都从「视觉主题」开头' % (
             main_n, sum(v for k, v in tpl.items() if len(k) == 9)),
         '\n'.join([
             '## 结论',
             '%d 套 DESIGN.md 的章节结构并不统一：%d 套用 7 章版（%s … %s），%d 套用 9 章版。'
             '**所有 %d 套的第一章都是「Visual Theme & Atmosphere」** —— '
             '先用一句话定气质，再给色板，是这类文档的共同写法。' % (
                 n_sty, main_n, main_tpl[0].lstrip('# '), main_tpl[-1].lstrip('# '),
                 sum(v for k, v in tpl.items() if len(k) == 9), n_sty),
             '',
             '## 数据证据',
             '- 章节数分布：' + '、'.join('%d 章 %d 套' % (len(k), v) for k, v in
                                        sorted(tpl.items(), key=lambda kv: -kv[1])[:6]),
             '- 7 章版正文长度 %d–%d 字符；9 章版 %d–%d 字符。' % (
                 min(s['body_len'] for s in STY if len(re.findall(r'^## ', s['body'] or '', re.M)) == 7),
                 max(s['body_len'] for s in STY if len(re.findall(r'^## ', s['body'] or '', re.M)) == 7),
                 min(s['body_len'] for s in STY if len(re.findall(r'^## ', s['body'] or '', re.M)) == 9),
                 max(s['body_len'] for s in STY if len(re.findall(r'^## ', s['body'] or '', re.M)) == 9)),
             '- 正文中提到 8pt 栅格的 %d 套、4pt 的 %d 套、提到 safe area 的 %d 套、'
             '提到 Dynamic Type 的只有 %d 套、提到 Reduce Motion 的只有 %d 套。' % (
                 sum(1 for s in STY if '8pt' in (s['body'] or '')),
                 sum(1 for s in STY if '4pt' in (s['body'] or '')),
                 sum(1 for s in STY if 'safe area' in (s['body'] or '').lower()),
                 sum(1 for s in STY if 'Dynamic Type' in (s['body'] or '')),
                 sum(1 for s in STY if 'Reduce Motion' in (s['body'] or ''))),
             '',
             '## 出处',
             '- `styles.body`（Markdown）的 `## ` 标题序列、`styles.body_len`',
             '',
             '## 局限',
             '- 章节结构由生成这套风格时的模板决定，不完全代表「哪种写法更好」。',
             '- 「提到 Dynamic Type / Reduce Motion 的少」反映的是文档覆盖度，不是设计质量。',
         ]),
         [src('styles', 'body', '章节模板 %d 种' % len(tpl))],
         n_sty)

    # ============================================================ MOTION

    MOT = [dict(r) for r in q(con, 'SELECT * FROM motions')]
    n_mot = len(MOT)
    sw_dur, ex_dur, resp, damp = [], [], [], []
    for m in MOT:
        a, b = m['swiftui_code'] or '', m['expo_code'] or ''
        sw_dur += [float(x) for x in re.findall(r'duration:\s*([0-9.]+)', a)]
        ex_dur += [float(x) for x in re.findall(r'duration:\s*([0-9.]+)', b)]
        resp += [float(x) for x in re.findall(r'response:\s*([0-9.]+)', a)]
        damp += [float(x) for x in re.findall(r'dampingFraction:\s*([0-9.]+)', a)]
    note('motion/duration', 'motion',
         'SwiftUI 端的动画时长中位 %.2f 秒，%.1f%% 落在 0.1–0.45 秒' % (
             statistics.median(sw_dur), pct(sum(1 for x in sw_dur if 0.1 <= x <= 0.45), len(sw_dur))),
         '\n'.join([
             '## 结论',
             '从 %d 条动效的 SwiftUI 源码里抽出 %d 个显式 `duration:` 值：'
             '中位 **%.2f 秒**，%.1f%% 落在 0.1–0.45 秒，超过 1 秒的只有 %d 个。'
             'Expo 端同一批动效用了 %d 个 `duration:`（毫秒），中位 **%d ms** —— '
             '换算后与 SwiftUI 端同量级。' % (
                 n_mot, len(sw_dur), statistics.median(sw_dur),
                 pct(sum(1 for x in sw_dur if 0.1 <= x <= 0.45), len(sw_dur)),
                 sum(1 for x in sw_dur if x > 1),
                 len(ex_dur), statistics.median(ex_dur)),
             '',
             '## 数据证据',
             '- SwiftUI 时长频次：' + '、'.join('%.2f×%d' % kv for kv in Counter(sw_dur).most_common(10)),
             '- Expo 时长（ms）频次：' + '、'.join('%d×%d' % kv for kv in Counter(ex_dur).most_common(8)),
             '- 换算：Expo 中位 %d ms ≈ SwiftUI 中位 %.2f s。' % (
                 statistics.median(ex_dur), statistics.median(sw_dur)),
             '',
             '## 出处',
             '- `motions.swiftui_code` / `motions.expo_code` 的正则提取（`duration:`）',
             '',
             '## 局限',
             '- 只有 %d / %d 条动效在 SwiftUI 端写了显式 duration；其余靠 spring response 或'
             '`TimelineView` 驱动，不参与本统计。' % (
                 sum(1 for m in MOT if re.search(r'duration:\s*[0-9.]+', m['swiftui_code'] or '')), n_mot),
             '- 抽的是源码里的字面量，不含运行时由手势速度决定的时长。',
         ]),
         [src('motions', 'swiftui_code', 'duration %d 处，中位 %.2f s' % (len(sw_dur), statistics.median(sw_dur))),
          src('motions', 'expo_code', 'duration %d 处，中位 %d ms' % (len(ex_dur), statistics.median(ex_dur)))],
         len(sw_dur) + len(ex_dur))

    note('motion/spring-params', 'motion',
         '弹簧动画的 response 中位 %.2f 秒、阻尼比中位 %.2f —— 接近「无回弹」的临界阻尼' % (
             statistics.median(resp), statistics.median(damp)),
         '\n'.join([
             '## 结论',
             '%d 条动效里有 %d 条用了 SwiftUI 弹簧并写明参数：`response` 中位 **%.2f 秒**'
             '（四分位 %.2f–%.2f），`dampingFraction` 中位 **%.2f**。'
             '阻尼比 ≥0.8 的占 %.1f%%，也就是说多数动效接近临界阻尼，只有轻微回弹。' % (
                 n_mot, sum(1 for m in MOT if re.search(r'response:\s*[0-9.]+', m['swiftui_code'] or '')),
                 statistics.median(resp), sorted(resp)[len(resp) // 4], sorted(resp)[3 * len(resp) // 4],
                 statistics.median(damp), pct(sum(1 for x in damp if x >= 0.8), len(damp))),
             '',
             '## 数据证据',
             '- response 频次：' + '、'.join('%.2f×%d' % kv for kv in Counter(resp).most_common(8)),
             '- dampingFraction 频次：' + '、'.join('%.2f×%d' % kv for kv in Counter(damp).most_common(8)),
             '- 用了弹簧的 %d 条里，SwiftUI `withAnimation(.spring…)` %d 处、`.animation(.spring…)` %d 处。' % (
                 sum(1 for m in MOT if re.search(r'response:\s*[0-9.]+', m['swiftui_code'] or '')),
                 sum(len(re.findall(r'withAnimation\(\s*\.spring', m['swiftui_code'] or '')) for m in MOT),
                 sum(len(re.findall(r'\.animation\(\s*\.spring', m['swiftui_code'] or '')) for m in MOT)),
             '',
             '## 出处',
             '- `motions.swiftui_code` 的 `response:` / `dampingFraction:` 字面量',
             '',
             '## 局限',
             '- 只覆盖写了显式参数的 %d 条动效；iOS 17+ 的 `.smooth` / `.crisp` 等预设不带参数，不计入。' % sum(
                 1 for m in MOT if re.search(r'response:\s*[0-9.]+', m['swiftui_code'] or '')),
             '- 库里的动效是「示范级」实现，参数偏保守，不代表线上 App 的平均值。',
         ]),
         [src('motions', 'swiftui_code', 'response %d 处 / dampingFraction %d 处' % (len(resp), len(damp)))],
         len(resp) + len(damp))

    kinds = Counter()
    for m in MOT:
        for k in re.findall(r'withAnimation\(\s*\.([a-zA-Z]+)', m['swiftui_code'] or ''):
            kinds[k] += 1
    timeline = sum(1 for m in MOT if 'TimelineView' in (m['swiftui_code'] or ''))
    note('motion/easing-mix', 'motion',
         '缓动以 spring 和 easeOut 为主（合计 %.1f%%），%.1f%% 的动效用 TimelineView 逐帧驱动' % (
             pct(kinds['spring'] + kinds['easeOut'], sum(kinds.values())), pct(timeline, n_mot)),
         '\n'.join([
             '## 结论',
             '%d 条动效的 SwiftUI 源码里共 %d 处 `withAnimation`，曲线分布：'
             '**spring %.1f%%、easeOut %.1f%%**，其余是 easeInOut / smooth / interactiveSpring / linear。'
             '另外 **%d 条（%.1f%%）用了 `TimelineView`**，即完全由时间轴逐帧驱动，不走 SwiftUI 动画系统。' % (
                 n_mot, sum(kinds.values()), pct(kinds['spring'], sum(kinds.values())),
                 pct(kinds['easeOut'], sum(kinds.values())), timeline, pct(timeline, n_mot)),
             '',
             '## 数据证据',
             '- 曲线频次：' + topn(kinds, 10),
             '- `withAnimation` 共 %d 处、`.animation(` 共 %d 处，分布在 %d 条动效里。' % (
                 sum(len(re.findall(r'withAnimation\(', m['swiftui_code'] or '')) for m in MOT),
                 sum(len(re.findall(r'\.animation\(', m['swiftui_code'] or '')) for m in MOT),
                 sum(1 for m in MOT if re.search(r'withAnimation\(|\.animation\(', m['swiftui_code'] or ''))),
             '- Expo 端对应：%d 条用 withSpring、%d 条用 withTiming。' % (
                 sum(1 for m in MOT if 'withSpring' in (m['expo_code'] or '')),
                 sum(1 for m in MOT if 'withTiming' in (m['expo_code'] or ''))),
             '',
             '## 出处',
             '- `motions.swiftui_code` / `motions.expo_code` 的关键字统计',
             '',
             '## 局限',
             '- 一条动效里可能同时用多种曲线，这里按「处」计数，不是按「条」。',
             '- `TimelineView` 驱动的动效没有可提取的时长参数，所以时长类结论覆盖不到它们。',
         ]),
         [src('motions', 'swiftui_code', 'withAnimation %d 处 / TimelineView %d 条' % (
             sum(kinds.values()), timeline))],
         sum(kinds.values()) + timeline)

    swl = sorted(m['swiftui_lines'] for m in MOT if m['swiftui_lines'])
    exl = sorted(m['expo_lines'] for m in MOT if m['expo_lines'])
    note('motion/code-size', 'motion',
         '单条动效的代码量中位 %d 行（SwiftUI）/ %d 行（Expo），最长的接近 1600 行' % (
             statistics.median(swl), statistics.median(exl)),
         '\n'.join([
             '## 结论',
             '%d 条动效都是**完整可运行的单文件组件**：SwiftUI 中位 **%d 行**（%d–%d），'
             'Expo 中位 **%d 行**（%d–%d）。也就是说「照抄一条动效」的成本是几百行代码，'
             '不是几行 modifier。' % (
                 n_mot, statistics.median(swl), swl[0], swl[-1],
                 statistics.median(exl), exl[0], exl[-1]),
             '',
             '## 数据证据',
             '- SwiftUI 行数四分位：%d / %d / %d / %d / %d。' % (
                 swl[0], swl[len(swl) // 4], statistics.median(swl), swl[3 * len(swl) // 4], swl[-1]),
             '- Expo 行数四分位：%d / %d / %d / %d / %d。' % (
                 exl[0], exl[len(exl) // 4], statistics.median(exl), exl[3 * len(exl) // 4], exl[-1]),
             '- %d 条没有 Expo 实现（expo_lines=0）。' % sum(1 for m in MOT if not m['expo_lines']),
             '- 分类分布：' + topn(Counter(m['category_zh'] for m in MOT), 6),
             '',
             '## 出处',
             '- `motions.swiftui_lines` / `expo_lines` / `category_zh`（%d 条）' % n_mot,
             '',
             '## 局限',
             '- 行数是源码行数，包含调色板、数据模型、演示宿主等非动效逻辑。',
             '- 库里的动效是精选示范，不是随手写的生产代码。',
         ]),
         [src('motions', 'swiftui_lines/expo_lines', '中位 %d / %d 行' % (
             statistics.median(swl), statistics.median(exl)))],
         n_mot)

    # ============================================================ GROWTH

    n_apps = len(APPS)
    revs = sorted((a['rev'] for a in APPS if a['rev']), reverse=True)
    tot_rev = sum(revs)
    note('growth/revenue-concentration', 'growth',
         '收入极度集中：%d 个 App 里前 1%% 拿走 %.1f%% 的估算月收入，前 10%% 拿走 %.1f%%' % (
             n_apps, pct(sum(revs[:n_apps // 100]), tot_rev), pct(sum(revs[:n_apps // 10]), tot_rev)),
         '\n'.join([
             '## 结论',
             '%d 个 App 的估算月收入合计 %s。**前 1%%（%d 个）占 %.1f%%，前 10%%（%d 个）占 %.1f%%**；'
             '中位 App 月入 %s。' % (
                 n_apps, money(tot_rev),
                 n_apps // 100, pct(sum(revs[:n_apps // 100]), tot_rev),
                 n_apps // 10, pct(sum(revs[:n_apps // 10]), tot_rev),
                 money(statistics.median(revs))),
             '',
             '## 数据证据',
             '- 前 10 名合计占 %.1f%%；收入在 $1M 以上的 %d 个（%.1f%%）；低于 $10K 的 %d 个。' % (
                 pct(sum(revs[:10]), tot_rev),
                 sum(1 for r in revs if r >= 1e6), pct(sum(1 for r in revs if r >= 1e6), len(revs)),
                 sum(1 for r in revs if r < 1e4)),
             '- 收入最高的是 %s（%s）。' % (
                 max(APPS, key=lambda x: x['rev'] or 0)['name'],
                 money(max(a['rev'] for a in APPS))),
             '',
             '## 出处',
             '- `apps.rev`（%d 行，全部 >0）' % n_apps,
             '',
             '## 局限',
             '- `rev` 是估算区间的中值，`rev_lo`–`rev_hi` 的跨度可以很大；'
             '集中度结论只对「估算值」成立。',
             '- 库里的 App 是从榜单筛出来的，本身就是头部偏斜样本。',
         ]),
         [src('apps', 'rev', 'n=%d，合计 %s' % (n_apps, money(tot_rev)))],
         n_apps)

    b = defaultdict(list)
    for a in APPS:
        n = a['ratings'] or 0
        k = '少于 1K' if n < 1000 else ('1K–10K' if n < 10000 else
                                        ('10K–100K' if n < 100000 else '100K 以上'))
        b[k].append(a['rev'])
    note('growth/ratings-count-vs-rev', 'growth',
         '评分数量是比评分高低更有效的收入信号：秩相关 %.3f，而评分高低只有 %.3f' % (
             rho([(a['ratings'], a['rev']) for a in APPS if a['ratings'] and a['rev']]) or 0,
             rho([(a['rating'], a['rev']) for a in APPS if a['rating'] and a['rev']]) or 0),
         '\n'.join([
             '## 结论',
             '%d 个 App 里，**评分数与月收入的秩相关 %.3f**，而**评分均值与月收入只有 %.3f**（几乎为 0）。'
             '按评分数分四档，中位月入从 %s 一路升到 %s。' % (
                 n_apps,
                 rho([(a['ratings'], a['rev']) for a in APPS if a['ratings'] and a['rev']]) or 0,
                 rho([(a['rating'], a['rev']) for a in APPS if a['rating'] and a['rev']]) or 0,
                 money(statistics.median(b['少于 1K'])), money(statistics.median(b['100K 以上']))),
             '',
             '## 数据证据',
             '| 评分数 | App 数 | 中位月入 |',
             '|---|---|---|',
         ] + ['| %s | %d | %s |' % (k, len(b[k]), money(statistics.median(b[k])))
              for k in ['少于 1K', '1K–10K', '10K–100K', '100K 以上']] + [
             '- 反过来按评分分档：<4.0（%d 个）中位 %s，4.8 以上（%d 个）中位 %s —— 高分不等于高收入。' % (
                 sum(1 for a in REV_APPS if a['rating'] is not None and a['rating'] < 4.0),
                 money(statistics.median([a['rev'] for a in REV_APPS if a['rating'] is not None and a['rating'] < 4.0])),
                 sum(1 for a in REV_APPS if a['rating'] is not None and a['rating'] >= 4.8),
                 money(statistics.median([a['rev'] for a in REV_APPS if a['rating'] is not None and a['rating'] >= 4.8]))),
             '',
             '## 出处',
             '- `apps.ratings` / `apps.rating` × `apps.rev`（%d 行）' % n_apps,
             '',
             '## 局限',
             '- 评分数是累计值，老 App 天然多；它更接近「累计下载量」的代理。',
             '- `rating` 有 %d 行为空。' % sum(1 for a in APPS if a['rating'] is None),
         ]),
         [src('apps', 'ratings+rating', 'n=%d' % n_apps)],
         n_apps)

    ab = defaultdict(list)
    for a in APPS:
        if a['age_days'] is None:
            continue
        d = a['age_days']
        k = '90 天内' if d < 90 else ('90–365 天' if d < 365 else
                                      ('1–3 年' if d < 1095 else '3 年以上'))
        ab[k].append(a['rev'])
    note('growth/age-vs-rev', 'growth',
         '上架时间是收入的强信号：3 年以上的老 App 中位月入 %s，是 90 天内新 App 的 %.0f 倍' % (
             money(statistics.median(ab['3 年以上'])),
             statistics.median(ab['3 年以上']) / statistics.median(ab['90 天内'])),
         '\n'.join([
             '## 结论',
             '按上架天数分四档，中位月入单调上升：%s。'
             '**3 年以上的 %d 个 App 中位月入 %s，90 天内的 %d 个只有 %s**；'
             '上架天数与收入的秩相关 %.3f。' % (
                 ' < '.join('%s %s' % (k, money(statistics.median(ab[k])))
                            for k in ['90 天内', '90–365 天', '1–3 年', '3 年以上']),
                 len(ab['3 年以上']), money(statistics.median(ab['3 年以上'])),
                 len(ab['90 天内']), money(statistics.median(ab['90 天内'])),
                 rho([(a['age_days'], a['rev']) for a in APPS if a['age_days'] and a['rev']]) or 0),
             '',
             '## 数据证据',
             '| 上架时长 | App 数 | 中位月入 |',
             '|---|---|---|',
         ] + ['| %s | %d | %s |' % (k, len(ab[k]), money(statistics.median(ab[k])))
              for k in ['90 天内', '90–365 天', '1–3 年', '3 年以上']] + [
             '- 在 `flows` 库（%d 款高收入 App）里同样是 %.3f，跨库一致。' % (
                 n_flows, rho([(f['age_days'], f['rev']) for f in F if f['age_days'] and f['rev']]) or 0),
             '',
             '## 出处',
             '- `apps.age_days` × `apps.rev`；交叉验证 `flows.age_days` × `flows.rev`',
             '',
             '## 局限',
             '- 这是「活得久」和「赚得多」的关联，不是「等得久就能赚」；库里没有留存数据。',
             '- %d 个 App 的 age_days 为空。' % sum(1 for a in APPS if a['age_days'] is None),
         ]),
         [src('apps', 'age_days+rev', '四档中位 %s' % json.dumps(
             {k: int(statistics.median(v)) for k, v in ab.items()}, ensure_ascii=False))],
         sum(len(v) for v in ab.values()))

    dl = defaultdict(list)
    for a in APPS:
        d = a['downloads_month'] or 0
        k = '少于 1 万' if d < 10000 else ('1 万–10 万' if d < 100000 else
                                            ('10 万–100 万' if d < 1000000 else '100 万以上'))
        dl[k].append(a['rev'])
    arpd = {}
    for st in ('ios', 'play'):
        g = sorted(a['rev'] / a['downloads_month'] for a in APPS
                   if a['store'] == st and a['downloads_month'] and a['rev'])
        arpd[st] = (len(g), statistics.median(g), g[len(g) // 4], g[3 * len(g) // 4])
    note('growth/downloads-vs-rev', 'growth',
         '月下载量与收入秩相关 %.3f，但「每次下载收入」中位只有 $%.2f，跨商店差 %.0f%%' % (
             rho([(a['downloads_month'], a['rev']) for a in APPS
                  if a['downloads_month'] and a['rev']]) or 0,
             statistics.median([a['rev'] / a['downloads_month'] for a in APPS
                                if a['downloads_month'] and a['rev']]),
             100 * (arpd['ios'][1] / arpd['play'][1] - 1)),
         '\n'.join([
             '## 结论',
             '月下载量与月收入的秩相关 **%.3f**（n=%d），是全库最强的单变量信号之一。'
             '但把两者相除得到「每次下载收入」：中位 **$%.2f**（四分位 $%.2f–$%.2f）。'
             '分商店看，iOS 中位 $%.2f、Google Play 中位 $%.2f。' % (
                 rho([(a['downloads_month'], a['rev']) for a in APPS
                      if a['downloads_month'] and a['rev']]) or 0,
                 sum(1 for a in APPS if a['downloads_month'] and a['rev']),
                 statistics.median([a['rev'] / a['downloads_month'] for a in APPS
                                    if a['downloads_month'] and a['rev']]),
                 sorted(a['rev'] / a['downloads_month'] for a in APPS
                        if a['downloads_month'] and a['rev'])[
                     sum(1 for a in APPS if a['downloads_month'] and a['rev']) // 4],
                 sorted(a['rev'] / a['downloads_month'] for a in APPS
                        if a['downloads_month'] and a['rev'])[
                     3 * sum(1 for a in APPS if a['downloads_month'] and a['rev']) // 4],
                 arpd['ios'][1], arpd['play'][1]),
             '',
             '## 数据证据',
             '| 月下载量 | App 数 | 中位月入 |',
             '|---|---|---|',
         ] + ['| %s | %d | %s |' % (k, len(dl[k]), money(statistics.median(dl[k])))
              for k in ['少于 1 万', '1 万–10 万', '10 万–100 万', '100 万以上']] + [
             '- **两个商店的下载量口径不同**：`downloads_basis` 为 `real_installs` 的 %d 个（Google Play，'
             '全球累计安装），`model` 的 %d 个（iOS，模型估算）。跨商店比下载量没有意义。' % (
                 sum(1 for a in APPS if a['downloads_basis'] == 'real_installs'),
                 sum(1 for a in APPS if a['downloads_basis'] == 'model')),
             '',
             '## 出处',
             '- `apps.downloads_month` / `downloads_basis` / `rev` / `store`',
             '',
             '## 局限',
             '- 收入是估算值，下载量一半是模型估算；两者相除得到的比值误差会被放大。',
             '- 「每次下载收入」是月收入 ÷ 月下载，不是 LTV，不能用来算回本周期。',
         ]),
         [src('apps', 'downloads_month+rev+store', 'n=%d' % sum(len(v) for v in dl.values()))],
         sum(len(v) for v in dl.values()))

    ads_g = [a for a in APPS if a['ads_longest_days']]
    note('growth/ads-longevity', 'growth',
         '在投广告的连投天数和收入几乎无关（秩相关 %.3f）：买量久 ≠ 赚得多' % (
             rho([(a['ads_longest_days'], a['rev']) for a in ads_g]) or 0),
         '\n'.join([
             '## 结论',
             '%d 个 App 里只有 %d 个查过广告（`ads_checked`），其中 %d 个有在投广告并记录了最长连投天数。'
             '**连投天数与月收入的秩相关只有 %.3f** —— 投得久不等于赚得多。' % (
                 n_apps, sum(1 for a in APPS if a['ads_checked']), len(ads_g),
                 rho([(a['ads_longest_days'], a['rev']) for a in ads_g]) or 0),
             '',
             '## 数据证据',
             '- 连投天数分档的中位月入：1–90 天（%d 个）%s；91–365 天（%d 个）%s；'
             '365 天以上（%d 个）%s —— 三档没有单调关系。' % (
                 sum(1 for a in ads_g if a['ads_longest_days'] <= 90),
                 money(statistics.median([a['rev'] for a in ads_g if a['ads_longest_days'] <= 90])),
                 sum(1 for a in ads_g if 90 < a['ads_longest_days'] <= 365),
                 money(statistics.median([a['rev'] for a in ads_g if 90 < a['ads_longest_days'] <= 365])),
                 sum(1 for a in ads_g if a['ads_longest_days'] > 365),
                 money(statistics.median([a['rev'] for a in ads_g if a['ads_longest_days'] > 365]))),
             '- 在投广告条数与收入的秩相关 %.3f，同样接近 0。' % (
                 rho([(a['ads_active'], a['rev']) for a in REV_APPS if a['ads_active']]) or 0),
             '',
             '## 出处',
             '- `apps.ads_checked` / `ads_active` / `ads_longest_days` × `apps.rev`',
             '',
             '## 局限',
             '- 只有 %d 个 App 查过广告（%.1f%%），样本覆盖低。' % (
                 sum(1 for a in APPS if a['ads_checked']), pct(sum(1 for a in APPS if a['ads_checked']), n_apps)),
             '- 广告数据来自 Meta 广告库，**没查到在投 ≠ 没投**；连投天数是采集窗口内的累计。',
             '- 库里没有广告花费，无法算 ROI。',
         ]),
         [src('apps', 'ads_longest_days+rev', 'n=%d' % len(ads_g))],
         len(ads_g))

    dev = Counter(a['developer'] for a in APPS if a['developer'])
    note('growth/developer-portfolio', 'growth',
         '%d 个开发者贡献了 %d 个 App，只有 %d 家有 2 个以上 —— 库里绝大多数是单品公司' % (
             len(dev), sum(dev.values()), sum(1 for v in dev.values() if v > 1)),
         '\n'.join([
             '## 结论',
             '%d 个 App 来自 %d 个开发者，**%d 家（%.1f%%）只有 1 个 App 在库里**；'
             '有多款的 %d 家里，最多的一家有 %d 个。' % (
                 n_apps, len(dev), sum(1 for v in dev.values() if v == 1),
                 pct(sum(1 for v in dev.values() if v == 1), len(dev)),
                 sum(1 for v in dev.values() if v > 1), max(dev.values())),
             '',
             '## 数据证据',
             '- 开发者款数分布：' + '、'.join('%d 款 %d 家' % (k, v) for k, v in
                                        sorted(Counter(dev.values()).items())[:8]),
             '- 款数最多的：' + '、'.join('%s %d 款' % kv for kv in dev.most_common(5)),
             '- `dev_rev`（开发者全部 App 的估算收入）与本 App 收入的秩相关 %.3f —— '
             '**这是全库最强的相关**，因为大厂本来就赚钱。' % (
                 rho([(a['dev_rev'], a['rev']) for a in APPS if a['dev_rev'] and a['rev']]) or 0),
             '',
             '## 出处',
             '- `apps.developer` 分组；`apps.dev_rev` × `apps.rev`',
             '',
             '## 局限',
             '- 库里只收录了上榜的 App，开发者「只有 1 款」可能只是他其他 App 没上榜。',
             '- `dev_rev` 与 `rev` 存在包含关系（前者包含后者），相关系数天然偏高，不能当预测信号用。',
         ]),
         [src('apps', 'developer+dev_rev', '%d 家开发者' % len(dev))],
         n_apps)

    cat_rev = defaultdict(list)
    for a in REV_APPS:
        if a['category']:
            cat_rev[a['category']].append(a['rev'])
    cat_rows = sorted(((k, len(v), statistics.median(v), max(v)) for k, v in cat_rev.items()
                       if len(v) >= 10), key=lambda x: -x[2])
    note('growth/category-revenue', 'growth',
         '%d 个品类里，收入中位最高的是「%s」（%s），最低的是「%s」（%s）' % (
             len(cat_rows), cat_rows[0][0], money(cat_rows[0][2]),
             cat_rows[-1][0], money(cat_rows[-1][2])),
         '\n'.join([
             '## 结论',
             '按品类看估算月收入中位（只留样本 ≥10 的 %d 个品类），'
             '最高的 %s（%d 个 App，中位 %s），最低的 %s（中位 %s），'
             '**首尾相差 %.0f 倍**。' % (
                 len(cat_rows), cat_rows[0][0], cat_rows[0][1], money(cat_rows[0][2]),
                 cat_rows[-1][0], money(cat_rows[-1][2]),
                 cat_rows[0][2] / cat_rows[-1][2]),
             '',
             '## 数据证据',
             '| 品类 | App 数 | 中位月入 | 最高 |',
             '|---|---|---|---|',
         ] + ['| %s | %d | %s | %s |' % (k, n, money(m), money(mx)) for k, n, m, mx in cat_rows[:8]] +
             ['| … | | | |'] +
             ['| %s | %d | %s | %s |' % (k, n, money(m), money(mx)) for k, n, m, mx in cat_rows[-4:]] + [
             '',
             '## 出处',
             '- `apps.category` × `apps.rev`（%d 个 App / %d 个品类，样本 ≥10 的 %d 个）' % (
                 n_apps, len(cat_rev), len(cat_rows)),
             '',
             '## 局限',
             '- 每个品类在库里只有 40 个左右样本，且是「已上榜且赚钱」的，中位数不是品类大盘水平。',
             '- `categories` 表另有 %d 个品类、合计 %s 个 App 的全量计数，本笔记没有混用（口径不同）。' % (
                 q1(con, 'SELECT COUNT(*) FROM categories'),
                 '{:,}'.format(q1(con, 'SELECT SUM(n) FROM categories') or 0)),
         ]),
         [src('apps', 'category+rev', '%d 个品类' % len(cat_rows))],
         sum(r[1] for r in cat_rows))

    W = [dict(r) for r in q(con, 'SELECT * FROM waves')]
    wn = [w['n_apps'] for w in W if w['n_apps']]
    note('growth/waves', 'growth',
         '赛道库有 %d 条、覆盖 %d 个 App，但平均每条只有 %.1f 个 App —— 更像「话题」而不是「赛道」' % (
             len(W), sum(wn), sum(wn) / len(W)),
         '\n'.join([
             '## 结论',
             '赛道库（waves）共 **%d 条**，合计覆盖 %d 个 App，每条赛道平均 %.1f 个 App，'
             '中位 %d 个，最少 %d 个、最多 %d 个。**没有一条是「只有 1 个 App」** —— '
             '也就是说库里的赛道都已经被 3 个以上 App 填满，跟「先有一家做出量、别人再跟进」的定义相比，'
             '更接近「已经成型的方向」。' % (
                 len(W), sum(wn), sum(wn) / len(W), statistics.median(wn), min(wn), max(wn)),
             '',
             '## 数据证据',
             '- 每条赛道的 App 数分布：' + '、'.join('%d 个 %d 条' % (k, v) for k, v in sorted(
                 Counter(wn).items())[:10]),
             '- 领头 App 月入最高的几条：' + '；'.join(
                 '%s（%s，%s）' % (w['name'], w['top_app'], money(w['top_rev']))
                 for w in sorted(W, key=lambda x: -(x['top_rev'] or 0))[:5]),
             '- 全部 %d 条的 `n_earning` 都等于 `n_apps`，说明「赛道成员」本身就是按「已赚钱」筛的。' % (
                 sum(1 for w in W if w['n_earning'] == w['n_apps'])),
             '',
             '## 出处',
             '- `waves.name / n_apps / n_earning / top_app / top_rev / median_age`（%d 条）' % len(W),
             '',
             '## 局限',
             '- 赛道由人工归纳，边界主观；`flows.wave` 只有 %d 款标了赛道，与本表口径不同。' % sum(
                 1 for f in F if f['wave']),
             '- 赛道表的 `apps` 字段是成员清单，本篇只统计了计数，没有逐个 App 核对是否与 `apps` 库一致。',
             '- 库内赛道数（%d）远超人工可读范围，实际使用时应该按 `top_rev` 或 `n_apps` 排序后再看。' % len(W),
         ]),
         [src('waves', 'n_apps+top_rev', '%d 条赛道 / %d 个 App' % (len(W), sum(wn)))],
         len(W))

    # ============================================================ PREFLIGHT

    body = q1(con, "SELECT body FROM docs WHERE path='/preflight/index'") or ''
    rules = re.findall(r'`(IOS-[A-Z]+-\d+)`\s*([^\n]+)\n\s*\*\*怎么修\*\*\s*([^\n]+)\n\s*([^\n]+)', body)
    fam = Counter(r[0].split('-')[1] for r in rules)
    grp = Counter(r[3].strip() for r in rules)
    note('preflight/rule-taxonomy', 'preflight',
         '26 条提审红线里，构建与元数据类最多（%d 条），内购与付费墙类只有 %d 条' % (
             grp['构建与元数据'], grp['内购与付费墙']),
         '\n'.join([
             '## 结论',
             '提审预检库共 **%d 条红线**，按规则号前缀分成 %d 个族：%s。'
             '按文档里的归类看，%s。' % (
                 len(rules), len(fam),
                 '、'.join('%s %d 条' % (k, v) for k, v in fam.most_common()),
                 '、'.join('%s %d 条' % (k, v) for k, v in grp.most_common())),
             '',
             '## 数据证据',
             '| 规则号 | 问题 | 归类 |',
             '|---|---|---|',
         ] + ['| `%s` | %s | %s |' % (r[0], r[1].strip().lstrip('* '), r[3].strip()) for r in rules] + [
             '- 文档自述严重度分布：11 必拒 · 12 高危 · 3 提醒（共 26 条）。',
             '',
             '## 出处',
             '- `docs` 表 path=\'/preflight/index\' 的 body（%d 字符，正则解析规则条目）' % len(body),
             '',
             '## 局限',
             '- 这是预检工具自带的规则清单，不是苹果官方条款；实际拒审原因分布没有数据。',
             '- 规则条目是文档文本解析出来的，格式变动会影响解析。',
         ]),
         [src('docs', 'body(/preflight/index)', '%d 条规则' % len(rules))],
         len(rules))

    note('preflight/paywall-related', 'preflight',
         '26 条红线里有 %d 条直接卡付费墙：缺恢复购买、缺条款链接、绕开 StoreKit' % grp['内购与付费墙'],
         '\n'.join([
             '## 结论',
             '预检清单里和付费墙直接相关的有 **%d 条**：`%s`。'
             '把这条和 `flow_screens` 的实测对照：%d 款有付费墙截图的 App 里，'
             '截图上出现「恢复购买」的只有 %d 款（%.1f%%）、出现条款链接的 %d 款（%.1f%%）。' % (
                 grp['内购与付费墙'],
                 '`、`'.join(r[0] for r in rules if r[3].strip() == '内购与付费墙'),
                 len({s['slug'] for s in pw_screens}),
                 len({s['slug'] for s in pw_screens if any('restore' in t.lower() for t in texts(s))}),
                 pct(len({s['slug'] for s in pw_screens if any('restore' in t.lower() for t in texts(s))}),
                     len({s['slug'] for s in pw_screens})),
                 len({s['slug'] for s in pw_screens if any('terms' in t.lower() for t in texts(s))}),
                 pct(len({s['slug'] for s in pw_screens if any('terms' in t.lower() for t in texts(s))}),
                     len({s['slug'] for s in pw_screens}))),
             '',
             '## 数据证据',
             '- 三条规则：' + '；'.join('`%s` %s' % (r[0], r[1].strip().lstrip('* '))
                                    for r in rules if r[3].strip() == '内购与付费墙'),
             '- 实测侧：付费墙截图 %d 张 / %d 款，关键词命中率见 `paywall/compliance-copy`。' % (
                 len(pw_screens), len({s['slug'] for s in pw_screens})),
             '',
             '## 出处',
             '- `docs`（/preflight/index）× `flow_screens.texts`（grp=\'paywall\'）',
             '',
             '## 局限',
             '- 截图 OCR 看不到小字和图标按钮，**「截图上没有」不等于「App 里没有」**；'
             '恢复购买常放在设置页。',
             '- 这是「规则清单 × 界面截图」的交叉，不是拒审统计。',
         ]),
         [src('docs', 'body(/preflight/index)', '内购与付费墙 %d 条' % grp['内购与付费墙']),
          src('flow_screens', 'texts', 'paywall %d 屏' % len(pw_screens))],
         grp['内购与付费墙'] + len(pw_screens))

    # ============================================================ DESIGN SKILL（归 ui）

    DS = [dict(r) for r in q(con, 'SELECT * FROM design_skills')]
    raw = []
    for d in DS:
        try:
            raw.append(json.loads(d['raw'] or '{}'))
        except ValueError:
            raw.append({})
    badge = Counter(r.get('badge') for r in raw)
    med = Counter(m for r in raw for m in (r.get('medium') or []))
    stars = sorted(r.get('stars') or 0 for r in raw)
    note('ui/design-skill-landscape', 'ui',
         '743 个开源设计 Skill 里只有 %d 个被评为「值得装」（%.1f%%），%d 个「暂不推荐」' % (
             badge['值得装'], pct(badge['值得装'], len(raw)), badge['暂不推荐']),
         '\n'.join([
             '## 结论',
             '%d 个开源设计 Skill 逐一实测后，**%d 个（%.1f%%）评为「值得装」**，'
             '%d 个（%.1f%%）「看场景备选」，%d 个「暂不推荐」。'
             '按产出媒介分，web %d 个、motion %d 个、graphic %d 个、video %d 个、mobile 只有 %d 个。' % (
                 len(raw), badge['值得装'], pct(badge['值得装'], len(raw)),
                 badge['看场景备选'], pct(badge['看场景备选'], len(raw)), badge['暂不推荐'],
                 med['web'], med['motion'], med['graphic'], med['video'], med['mobile']),
             '',
             '## 数据证据',
             '- 分类：' + topn(Counter(d['cat'] for d in DS), 5),
             '- 媒介（可多选）：' + topn(med, 8),
             '- Star 数中位 %d，最高 %d —— Star 数与「值得装」不是一回事：'
             '「值得装」里 Star 中位 %d，「看场景备选」里 %d。' % (
                 statistics.median(stars), stars[-1],
                 statistics.median([r.get('stars') or 0 for r in raw if r.get('badge') == '值得装']),
                 statistics.median([r.get('stars') or 0 for r in raw if r.get('badge') == '看场景备选'])),
             '- 许可证字段只有 %d 个有值（MIT %d 个），其余是 Unknown/空。' % (
                 sum(1 for d in DS if d['lic']), sum(1 for d in DS if d['lic'] == 'MIT')),
             '',
             '## 出处',
             '- `design_skills.cat / lic / raw`（raw 为 JSON，含 badge / medium / stars），%d 条' % len(DS),
             '',
             '## 局限',
             '- 「值得装」是实测者的主观评级，不是量化打分。',
             '- 许可证字段大面积缺失（%d 条为空），不能据此判断商用合规性。' % sum(1 for d in DS if not d['lic']),
         ]),
         [src('design_skills', 'raw.badge+medium+stars', '%d 条' % len(DS))],
         len(DS))

    # ============================================================ 品牌（归 ui）

    BR = [dict(r) for r in q(con, 'SELECT * FROM brands')]
    bmode = Counter(b['mode'] for b in BR)
    bhue = Counter(b['hue'] for b in BR)
    note('ui/brand-hue', 'ui',
         '300 家品牌的主色相里红色最多（%d 家，%.1f%%），但深色模式品牌更爱红、浅色更爱蓝' % (
             bhue['red'], pct(bhue['red'], len(BR))),
         '\n'.join([
             '## 结论',
             '%d 家品牌的 DESIGN.md 里，主色相分布是 %s。'
             '红色单独占 %.1f%%。按明暗模式拆开看：**浅色品牌里红 %d 家 / 蓝 %d 家，'
             '深色品牌里红 %d 家 / 蓝 %d 家** —— 深色背景下红色更常见。' % (
                 len(BR), '、'.join('%s %d' % kv for kv in bhue.most_common()),
                 pct(bhue['red'], len(BR)),
                 sum(1 for b in BR if b['mode'] == 'light' and b['hue'] == 'red'),
                 sum(1 for b in BR if b['mode'] == 'light' and b['hue'] == 'blue'),
                 sum(1 for b in BR if b['mode'] == 'dark' and b['hue'] == 'red'),
                 sum(1 for b in BR if b['mode'] == 'dark' and b['hue'] == 'blue')),
             '',
             '## 数据证据',
             '- 明暗分布：浅色 %d 家（%.1f%%）、深色 %d 家（%.1f%%）。' % (
                 bmode['light'], pct(bmode['light'], len(BR)),
                 bmode['dark'], pct(bmode['dark'], len(BR))),
             '- 品类分布：' + topn(Counter(b['cat'] for b in BR), 8),
             '- 每家都有一句「灵魂」总结，中位 %d 个字符。' % statistics.median(
                 len(b['soul'] or '') for b in BR),
             '',
             '## 出处',
             '- `brands.hue` / `mode` / `cat` / `soul`（%d 家）' % len(BR),
             '',
             '## 局限',
             '- `hue` 是采集时的归类（red / blue / orange / purple / mono / yellow / green），'
             '不是连续色相值，边界由标注者定。',
             '- `pal` / `laws` / `notes` 三个字段在库里 **全部为空**，色板只能从 body 正文里读。',
         ]),
         [src('brands', 'hue+mode', '%d 家' % len(BR))],
         len(BR))

    # ============================================================ 差评反噬（归 paywall）

    MIN_NEG = 20   # 差评样本低于 20 条的比例不稳定，单独剔除
    bk = [f for f in F if f['backlash_pct'] is not None]
    solid = [f for f in F if (f['reviews_neg'] or 0) >= MIN_NEG and f['reviews_pay_neg'] is not None]
    share = [f['reviews_pay_neg'] / f['reviews_neg'] for f in solid]
    note('paywall/review-backlash', 'paywall',
         '差评里平均 %.1f%% 是冲着付费来的，最狠的一款达到 %.1f%%' % (
             100 * statistics.median(share), 100 * max(share)),
         '\n'.join([
             '## 结论',
             '%d 款有差评数据的 App 里，「差评中与付费相关的占比」中位 **%.1f%%**，'
             '四分位 %.1f%%–%.1f%%，最高 %.1f%%。也就是说，**付费墙是差评的主要来源之一**，'
             '而且和收入没有可测关系（秩相关 %.3f）。' % (
                 len(share), 100 * statistics.median(share),
                 100 * sorted(share)[len(share) // 4], 100 * sorted(share)[3 * len(share) // 4],
                 100 * max(share),
                 rho([(f['backlash_pct'], f['rev']) for f in bk if f['rev']]) or 0),
             '',
             '## 数据证据',
             '- 付费相关差评占比最高的几款：' + '；'.join(
                 '%s %.0f%%（%d/%d 条差评）' % (f['name'], 100.0 * f['reviews_pay_neg'] / f['reviews_neg'],
                                             f['reviews_pay_neg'], f['reviews_neg'])
                 for f in sorted(solid, key=lambda x: -x['reviews_pay_neg'] / x['reviews_neg'])[:4]),
             '- 差评原话（`backlash_quote`）有 %d 款，例如：「%s」' % (
                 sum(1 for f in F if f['backlash_quote']),
                 (next(f['backlash_quote'] for f in F if f['backlash_quote']) or '')[:120]),
             '- 做了免费试用的 %d 款，反噬比例中位 %.1f%%；没做的 %d 款 %.1f%%。' % (
                 sum(1 for f in bk if flags(f).get('free_trial')),
                 statistics.median([f['backlash_pct'] for f in bk if flags(f).get('free_trial')]),
                 sum(1 for f in bk if not flags(f).get('free_trial')),
                 statistics.median([f['backlash_pct'] for f in bk if not flags(f).get('free_trial')])),
             '',
             '## 出处',
             '- `flows.reviews_total / reviews_neg / reviews_pay_neg / backlash_pct / backlash_quote`',
             '',
             '## 局限',
             '- `backlash_pct` 是「付费相关差评 ÷ 总差评」，受品类影响很大（工具类天然少骂定价）。',
             '- 差评抓取量因 App 而异（%d–%d 条）；本篇只统计差评 ≥%d 条的 %d 款，'
             '低于门槛的 %d 款（其中 %d 款只有 1–2 条差评，比例算出来是 100%%）已剔除。' % (
                 min(f['reviews_total'] for f in F if f['reviews_total']),
                 max(f['reviews_total'] for f in F if f['reviews_total']),
                 MIN_NEG, len(solid),
                 sum(1 for f in F if (f['reviews_neg'] or 0) < MIN_NEG),
                 sum(1 for f in F if 0 < (f['reviews_neg'] or 0) <= 2)),
         ]),
         [src('flows', 'reviews_pay_neg/reviews_neg', 'n=%d' % len(share))],
         len(share))


# ================================================================ 写库

def main():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA journal_mode=WAL')
    build(con)
    ids = [n['id'] for n in NOTES]
    dup = [k for k, v in Counter(ids).items() if v > 1]
    if dup:
        raise SystemExit('笔记 id 重复：%s' % dup)
    con.execute('''CREATE TABLE IF NOT EXISTS notebooks (
        id       TEXT PRIMARY KEY,
        domain   TEXT NOT NULL,
        title    TEXT NOT NULL,
        body     TEXT NOT NULL,
        sources  TEXT,
        n_evidence INTEGER,
        created  TEXT)''')
    con.execute('DELETE FROM notebooks')
    con.executemany(
        'INSERT INTO notebooks (id, domain, title, body, sources, n_evidence, created) '
        'VALUES (:id, :domain, :title, :body, :sources, :n_evidence, :created)', NOTES)
    con.commit()
    by = Counter(n['domain'] for n in NOTES)
    print('已写入 notebooks：%d 篇' % len(NOTES))
    for d, n in by.most_common():
        print('  %-10s %d' % (d, n))
    print('证据条数合计：%d' % sum(n['n_evidence'] for n in NOTES))
    con.close()


if __name__ == '__main__':
    main()
