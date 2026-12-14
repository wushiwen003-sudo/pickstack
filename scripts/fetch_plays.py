#!/usr/bin/env python3
"""打法库抓取器：把原站 52 篇打法详情抓到 data/raw/lib/。

索引页 /plays/index.md 已含每条打法的标题、摘要、验证产品数、最近验证日、分类；
详情页 /plays/pNN.md 含「怎么做」步骤、「谁验证过」案例（带因果判定）、「局限」。

落盘：
  plays_index.json   索引页解析结果（52 条元信息）
  plays_detail.json  {slug: 详情页原文}

增量落盘，中断可续跑。
用法：python3 scripts/fetch_plays.py
"""
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
from fetch_libs import fetch, ensure, LIB  # noqa: E402

# 索引页条目：[N **标题** 摘要 N 个产品验证 · 最近验证 X 月 X 日 分类](url)
ITEM_RE = re.compile(
    r'\[(\d+)\s+\*\*(.+?)\*\*\s+(.*?)\s+(\d+)\s*个产品验证\s*·\s*'
    r'(?:最近验证\s*)?(\d+\s*月\s*\d+\s*日|近期没有新证据)\s*(\S+?)\]'
    r'\(https://stringers\.io/plays/(p\d+)\.md\)')


def save_json(name, obj):
    ensure()
    p = os.path.join(LIB, name)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    return p


def load_json(name, default=None):
    p = os.path.join(LIB, name)
    if not os.path.exists(p):
        return default
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def parse_index(md):
    items = []
    for rank, title, essence, n, last, cat, slug in ITEM_RE.findall(md):
        items.append({
            'slug': slug,
            'rank': int(rank),
            'title': title.strip(),
            'essence': essence.strip(),
            'n_products': int(n),
            'last_verified': last.strip(),
            'category': cat.strip(),
        })
    return items


def main():
    md = fetch('/plays/index.md').decode('utf-8', 'replace')
    items = parse_index(md)
    save_json('plays_index.json', items)
    print('[plays] 索引 %d 条' % len(items))
    if len(items) != 52:
        print('  ⚠ 预期 52 条，实际 %d 条 —— 索引页格式可能变了' % len(items))

    detail = load_json('plays_detail.json', {}) or {}
    todo = [it['slug'] for it in items if it['slug'] not in detail]
    print('[plays] 待抓详情 %d 篇（已有 %d）' % (len(todo), len(detail)))
    for i, slug in enumerate(todo, 1):
        try:
            detail[slug] = fetch('/plays/%s.md' % slug).decode('utf-8', 'replace')
        except Exception as e:  # noqa: BLE001
            print('  %s ✗ %s' % (slug, e))
            continue
        if i % 10 == 0 or i == len(todo):
            save_json('plays_detail.json', detail)
            print('  %d/%d' % (i, len(todo)))
        time.sleep(0.25)
    save_json('plays_detail.json', detail)
    print('[done] 打法详情 %d 篇 → data/raw/lib/plays_detail.json' % len(detail))


if __name__ == '__main__':
    main()
