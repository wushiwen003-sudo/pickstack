#!/usr/bin/env python3
"""把 data/raw/md/ 里写死的「32 个工具」改成实际工具数。

背景：raw/md 是原站残留的底料，里面写「全部 32 个工具开放」。本库实际是
40 个（fb7aefe 加了 4 个榜单工具）。这句话会被渲染进 HTML 页，也会进
dist/*.md 喂给 agent —— agent 读到 32 会以为少了 8 个能力。

为什么不在 build_site 的 truthify 里做
------------------------------------
truthify 改的是「宣称数字 -> 库内实际」，靠 data/health/real_stats.json。
工具数不是库里的统计值，是代码里的 TOOL_NAMES 长度，来源不同。而且 md
是源文件（imp_md / build_db 都读它），改产物会让重建链跑一次就退回旧值 --
所以必须在源上改，且要进 rebuild_all 的固定步骤。

做法：只替换「N 个工具」这个数字，不动其余字节。数字取 server/mcp_tools.py
的 TOOL_NAMES 长度，所以以后加工具不用再改这里。

幂等：数字已正确的文件跳过。
用法：python3 scripts/fix_md_tool_count.py [--check]
"""
import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MD = os.path.join(ROOT, 'data', 'raw', 'md')

sys.path.insert(0, os.path.join(ROOT, 'server'))
from mcp_tools import TOOL_NAMES  # noqa: E402

TOTAL = len(TOOL_NAMES)
# 「32 个工具」-- 数字 + 可选空格 + 个工具
PAT = re.compile(r'(\d+)(\s*个工具)')


def scan():
    """返回 [(文件名, [写错的数字...])]，只列数字不等于实际工具数的。"""
    out = []
    for fn in sorted(os.listdir(MD)):
        if not fn.endswith('.md'):
            continue
        with open(os.path.join(MD, fn), encoding='utf-8') as f:
            s = f.read()
        bad = sorted({m.group(1) for m in PAT.finditer(s)
                      if int(m.group(1)) != TOTAL})
        if bad:
            out.append((fn, bad))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true',
                    help='只报告不改文件；有残留时退出码 1')
    args = ap.parse_args()

    if not os.path.isdir(MD):
        print('缺 data/raw/md/，跳过。', file=sys.stderr)
        return 0

    print('实际工具数：%d' % TOTAL)
    wrong = scan()

    if args.check:
        for fn, vals in wrong:
            print('  残留 %s：%s' % (fn, '、'.join(vals)), file=sys.stderr)
        if wrong:
            return 1
        print('全部已是 %d 个工具。' % TOTAL)
        return 0

    if not wrong:
        print('全库已统一为 %d 个工具，无需改动。' % TOTAL)
        return 0

    for fn, vals in wrong:
        p = os.path.join(MD, fn)
        with open(p, encoding='utf-8') as f:
            s = f.read()
        new = PAT.sub(lambda m: ('%d%s' % (TOTAL, m.group(2))
                                 if int(m.group(1)) != TOTAL else m.group(0)), s)
        with open(p, 'w', encoding='utf-8') as f:
            f.write(new)
        print('  %s：%s -> %d' % (fn, '、'.join(vals), TOTAL))

    left = scan()
    if left:
        print('仍有残留：%s' % '、'.join('%s:%s' % (f, '/'.join(v))
                                        for f, v in left), file=sys.stderr)
        return 1
    print('全库已统一为 %d 个工具。' % TOTAL)
    return 0


if __name__ == '__main__':
    sys.exit(main())
