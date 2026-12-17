#!/usr/bin/env python3
"""把 data/raw/md/ 里指向「不存在路径」的链接改成实际产出路径。

背景：索引页是原站抓来的底料，链接写的是原站的 URL 结构，我们只产出了其中一部分
路径。不改的话 agent 按 skill 文档 curl 就是 404（HTML 里被 md_page 降级成不可点
文本，.md 里仍是真死链）。

实测的两类（2026-12-17）：

1. **flows**：索引写 `/flows/<slug>/`（原站是目录页），我们产出的是
   `/flows/cards/<slug>.md`（166 个 slug 逐个核对完全对齐，只是路径不同）。
   改成 `/flows/cards/<slug>.md`。
   注意 `/flows/(什么值得做` 这类「来源行」不能动 —— 那是抓取时把
   `**（值得做）**` 截进了 URL 的历史脏数据，不在本次范围。

2. **brands**：索引第 22 行写「参考图（多屏示例）：`.../brands/refs-zh/<slug>.jpg`」。
   原站自己就 404（见 build_pages.py 的说明），我们也没有；skill 文档里从没提过这个
   路径。把这行整行删掉 —— 留一个明知道 404 的地址比不提更糟。

3. **motion**：索引第 10 行链到 `.../motion/catalog.json`，但 `build_indexes.py`
   只产出 `motion/index.tsv`（skill 的 motion.md 也只提 tsv，从没提 catalog.json）。
   删掉这个链接，保留 index.tsv。

4. **feed / chat / worth**：三处指向原站独有的页面 —— `/feed/`（市场动态列表）、
   `/chat/`（网页问答）、`/worth/p/<slug>.html`（单品页）。库里没有对应表：
   `mcp_tools` 只有 feed 的一段文本快照（且它引用的 8 个 appdb slug 全部不在
   `apps` 表里），chat 与 worth 连文本都没有。这三处改成指向站内实际存在的页面。

刻意不改（范围外，见 build_listing_pages.py 的说明）：
  * `/apps/<key>.md`（3904 条）、`/github/gh_*.md`（1411 条）—— 索引引用的 id 与
    库内主键基本不重叠（apps 只有 60 条在库里，github 只有 40 条），是
    `data/raw/md` 与 SQLite 两套数据源的历史矛盾，补齐要先重建索引。
  * `/tools/<slug>.md`（20 条）、`/news/<slug>.md`（279 条）—— 库里没有对应表。

幂等：改完再跑一次不会重复改。
用法：python3 scripts/fix_md_links.py [--check]
"""
import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MD = os.path.join(ROOT, 'data', 'raw', 'md')

# 只匹配「目录页形式」的 flows 链接：/flows/<slug>/ ，slug 是小写字母数字连字符。
# 必须排除 `cards` —— 否则第二次跑会把已改好的 /flows/cards/<slug>.md 再匹配一次，
# 变成 /flows/cards/cards.md<slug>.md（实测踩过这个坑）。
FLOWS_RE = re.compile(r'(/flows/)(?!cards/)([a-z0-9][a-z0-9\-]*)(/)')

# brands 的参考图链接：整行 `- [...](/brands/refs-zh/<slug>.jpg)` 或带域名的绝对地址。
# brands 的参考图：整行 `- 参考图（多屏示例）：\`...\``（反引号包着，不是 md 链接）
REFS_RE = re.compile(r'^.*brands/refs-zh/.*$\n?', re.M)

# motion 索引里的 catalog.json 链接（`[catalog.json](...)`），只删这一处
CATALOG_RE = re.compile(r'\s*·\s*\[catalog\.json\]\([^)]+\)')

# 三处指向原站独有页面的链接 → 换成站内实际存在的页面。
#   /feed/  → /today.md   市场动态的正文就在 today.md（feed 是它的列表视图）
#   /chat/  → /start.md   网页问答没做，接入说明在 start.md
#   /worth/p/<slug>.html  → 该行整行删掉（单品页没产出，库里也没有这个 slug）
REDIRECTS = (
    (re.compile(r'https?://stringers\.io/feed/'), 'https://stringers.io/today.md'),
    (re.compile(r'https?://stringers\.io/chat/\?from=[\w-]+'),
     'https://stringers.io/start.md'),
)
WORTH_RE = re.compile(r'^\|.*stringers\.io/worth/p/.*\|.*\|\s*$\n?', re.M)


def fix_flows(text):
    """`/flows/<slug>/` → `/flows/cards/<slug>.md`"""
    n = [0]

    def repl(m):
        n[0] += 1
        return '%scards/%s.md' % (m.group(1), m.group(2))

    return FLOWS_RE.sub(repl, text), n[0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true', help='只报告，不写')
    args = ap.parse_args()

    if not os.path.isdir(MD):
        print('缺 data/raw/md/，跳过。', file=sys.stderr)
        return 0

    tot_flows = tot_refs = tot_cat = 0
    for fn in sorted(os.listdir(MD)):
        if not fn.endswith('.md'):
            continue
        p = os.path.join(MD, fn)
        with open(p, encoding='utf-8') as f:
            text = f.read()
        new, n1 = fix_flows(text)
        new, n2 = REFS_RE.subn('', new)
        new, n3 = CATALOG_RE.subn('', new)
        for rx, to in REDIRECTS:
            new, k = rx.subn(to, new)
            n3 += k
        new, k = WORTH_RE.subn('', new)
        n3 += k
        if not (n1 or n2 or n3):
            continue
        tot_flows += n1
        tot_refs += n2
        tot_cat += n3
        print('%-20s flows %d 处，brands 参考图 %d 行，motion/feed/chat/worth %d 处' % (fn, n1, n2, n3))
        if not args.check:
            with open(p, 'w', encoding='utf-8') as f:
                f.write(new)

    print('合计：flows %d 处，brands 参考图 %d 行，motion catalog %d 处%s'
          % (tot_flows, tot_refs, tot_cat,
             '（--check，未写）' if args.check else '（已改）'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
