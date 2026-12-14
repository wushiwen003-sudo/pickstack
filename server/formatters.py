#!/usr/bin/env python3
"""格式化工具：把 App 档案转成给 AI 读的文本。"""


def fmt_num(n):
    if n is None:
        return '–'
    n = float(n)
    if abs(n) >= 1e8:
        return ('%.1f' % (n / 1e8)).rstrip('0').rstrip('.') + '亿'
    if abs(n) >= 1e4:
        return ('%.1f' % (n / 1e4)).rstrip('0').rstrip('.') + '万'
    return '{:,}'.format(int(n))


def fmt_money(n):
    if n is None:
        return '–'
    n = float(n)
    if abs(n) >= 1e6:
        return '$%.1fM' % (n / 1e6)
    if abs(n) >= 1e3:
        return '$%.1fK' % (n / 1e3)
    return '$%d' % n


def fmt_pct(n):
    if n is None:
        return '–'
    return ('%+.1f%%' % n) if n else '0%'


def fmt_app_line(d, origin=''):
    """一行摘要：名字 · 品类 · 商店 · 月入 · key。"""
    parts = [d.get('name') or d.get('key', '')]
    if d.get('category'):
        parts.append(d['category'])
    parts.append('App Store' if d.get('store') == 'ios' else 'Google Play')
    parts.append('月入 %s' % fmt_money(d.get('rev')))
    parts.append('key=%s' % d.get('key', ''))
    s = ' · '.join(parts)
    if origin and d.get('key'):
        s += ' · 详情 %s/appdb/#app/%s' % (origin, d['key'])
    return s


def fmt_app(d, origin='', full=False, research=False):
    out = ['# %s' % (d.get('name') or d.get('key')), '']
    if d.get('what'):
        out.append('定位：%s' % d['what'])
    out.append('')
    out.append('## 关键数字')
    out.append('- 估算月收入：%s（区间 %s – %s）'
               % (fmt_money(d.get('rev')), fmt_money(d.get('rev_lo')), fmt_money(d.get('rev_hi'))))
    out.append('- 月下载：%s（口径 %s）' % (fmt_num(d.get('downloads_month')), d.get('downloads_basis') or '模型估算'))
    out.append('- 评分：%s（%s 条，近 30 天新增 %s）'
               % (d.get('rating'), fmt_num(d.get('ratings')), fmt_num(d.get('ratings_new_30d'))))
    out.append('- 上架：%s（%s 天）' % (d.get('release_date') or '–', d.get('age_days')))
    out.append('- 增速：近 7 天新增评分比同店大盘 %s' % fmt_pct(d.get('growth_pct')))
    if d.get('us_grossing_overall') or d.get('us_grossing_cat'):
        out.append('- 美区畅销榜：总榜 %s / 品类榜 %s（%s 个国家在榜）'
                   % (d.get('us_grossing_overall') or '–', d.get('us_grossing_cat') or '–',
                      d.get('grossing_countries') or '–'))
    out.append('- 开发者：%s（名下 %s 个 App，合计月入 %s）'
               % (d.get('developer') or '–', d.get('dev_apps') or '–', fmt_money(d.get('dev_rev'))))
    if d.get('ads_checked'):
        out.append('- 广告：在投 %s 条，近 7 天新增 %s 条，最长投放 %s 天'
                   % (d.get('ads_active') or 0, d.get('ads_new_7d') or 0, d.get('ads_longest_days') or '–'))
    if d.get('grade'):
        out.append('- 评级：%s' % d['grade'])
    if d.get('why'):
        out.append('- 调研结论：%s' % d['why'])

    spark = d.get('spark')
    if spark:
        vals = [v for v in spark if v]
        if len(vals) >= 3:
            out.append('- 评分走势：%s → %s → %s'
                       % (fmt_num(vals[0]), fmt_num(vals[len(vals) // 2]), fmt_num(vals[-1])))

    if full:
        comps = d.get('competitors') or []
        if comps:
            out.append('')
            out.append('## 同品类竞品')
            for c in comps:
                out.append('- ' + fmt_app_line(c))
        sib = d.get('dev_other') or []
        if sib:
            out.append('')
            out.append('## 同开发者其他 App')
            for s in sib:
                out.append('- ' + fmt_app_line(s))

    if research:
        out.append('')
        out.append('## 切入建议')
        out.append('1. 先看 1★ 差评里最集中的那一类，那是最短的差异化路径。')
        out.append('2. 不要做第 N 个同款：这个品类已有 %s 个在榜产品。'
                   % fmt_num(len(d.get('competitors') or []) + 1))
        out.append('3. 收入区间跨度 %s – %s，说明头部和长尾差距大，'
                   '小团队从长尾未被满足的需求切入更现实。'
                   % (fmt_money(d.get('rev_lo')), fmt_money(d.get('rev_hi'))))

    if d.get('url'):
        out.append('')
        out.append('商店页：%s' % d['url'])
    if origin and d.get('key'):
        out.append('详情页：%s/appdb/#app/%s' % (origin, d['key']))
    return '\n'.join(out)


def wave_summary(items, origin=''):
    lines = []
    for i, d in enumerate(items, 1):
        lines.append('%d. %s' % (i, fmt_app_line(d, origin)))
    return '\n'.join(lines)
