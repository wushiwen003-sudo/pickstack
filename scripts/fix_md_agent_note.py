#!/usr/bin/env python3
"""把 data/raw/md/ 里 12 个文件第 5 行的过时接入话术，统一成 start.md 已修好的版本。

背景：open 模式下没有登录、没有 API Key、没有额度，但这 12 个 md 的 agent 提示块
还在说「通过 Stringers Skill + 免费 API Key 实时查……用户在 stringers.io 登录 →
『安装 skill』拿专属地址」。这句话会被渲染进 HTML 页，也会进 dist/*.md 喂给 agent。

做法：整行替换成 start.md 第 5 行的措辞（源文件里保持原站品牌 stringers /
stringers.io，brand_apply 在构建时会换成新品牌）。只动这一行，其余字节不变。

幂等：已经是新措辞的文件跳过。
用法：python3 scripts/fix_md_agent_note.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MD = os.path.join(ROOT, 'data', 'raw', 'md')

# 旧措辞的判据（只认这一句，避免误伤正文里别的「API Key」）
OLD_MARK = '免费 API Key'
NEW_MARK = '无需登录、无需 API Key'


def main():
    ref = os.path.join(MD, 'start.md')
    with open(ref, encoding='utf-8') as f:
        new_line = f.read().split('\n')[4]   # 第 5 行（0-based 4）
    if OLD_MARK in new_line or NEW_MARK not in new_line:
        print('start.md 第 5 行不是预期的已修版本，中止：\n  %s' % new_line[:120],
              file=sys.stderr)
        return 1

    changed, skipped, missing = [], [], []
    for fn in sorted(os.listdir(MD)):
        if not fn.endswith('.md') or fn == 'start.md':
            continue
        p = os.path.join(MD, fn)
        with open(p, encoding='utf-8') as f:
            lines = f.read().split('\n')
        if len(lines) < 5 or OLD_MARK not in lines[4]:
            skipped.append(fn)
            continue
        lines[4] = new_line
        with open(p, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines))
        changed.append(fn)

    print('已改 %d 个：%s' % (len(changed), '、'.join(changed)))
    print('跳过 %d 个（无过时话术）：%s' % (len(skipped), '、'.join(skipped)))
    left = [fn for fn in os.listdir(MD)
            if fn.endswith('.md') and OLD_MARK in open(
                os.path.join(MD, fn), encoding='utf-8').read()]
    if left:
        print('仍有残留：%s' % '、'.join(left), file=sys.stderr)
        return 1
    print('全库已无「免费 API Key」话术。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
