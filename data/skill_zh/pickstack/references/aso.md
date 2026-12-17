# 商店页与 ASO 赛道（`pickstack-web.hh7516428.workers.dev/aso/`）

当用户想要**优化 App Store 元数据**（标题、副标题、关键词、促销文本）、**设计并渲染 App Store 截图**（像素精确的 `1290×2796` 24-bit RGB PNG，可直接上传 App Store Connect），或**审查现有商店页**时，使用这条赛道。

这个库收录了跨 24 个类目的 **1,000 款美国区 iOS 高收入 App 商店页**（预估收入中位数 ~$178K/mo），带真实标题/副标题、真实截图画廊与每款的商店页拆解 —— **完全免费、零登录**。中文场景一律使用中文版链接 `/aso/`。

拆解页有两种，别混：
- `aso/reports/<app-id>.md`（1,000 份）—— 每款商店页的**实测档案**：标题/副标题字符数、收入、评分、上架天数、视觉调性、命中的截图范式，以及 `## Slide 1-3 URLs` 表里的 **1290×2796 全分辨率 Apple 直链**。没有逐屏文案解读。
- `aso/patterns/<slug>.md`（22 份）—— 跨 App 提炼的**截图范式正文**，讲的是手法为什么有效。

## 1. 先检查用户的真实 App

先读工作区（App 代码、色板/字体、现有元数据，以及真实的模拟器/真机 UI 截图）。绝不虚构功能、伪造 UI，或编造 App 并不存在的星级评分 / 下载量 / 奖项。临时下载物放在 `/tmp/pickstack-aso/`，绝不放进用户的仓库。

## 2. 查实时关键词与 SERP 竞品

在敲定元数据或截图之前，先用 `check_aso_keywords(terms, country="us")` 测试候选关键词（每次调用最多 5 个逗号分隔的词；支持 `us`、`gb`、`jp`、`de`、`cn` 等），通过 `POST /api/call`（无需鉴权）调用：
```bash
curl -sX POST https://pickstack.hh7516428.workers.dev/api/call -H 'Content-Type: application/json' \
  -d '{"tool":"check_aso_keywords","args":{"terms":"snore recorder,sleep tracker,stop snoring","country":"us"}}'
```
每个词返回：**Apple Ads 官方 Top-500 热度**（US/GB/JP/DE）、**实时 Apple 搜索联想长尾词**、**Top-10 收入天花板与评分难度**，以及**当前排名前 3 的 App 的第 1 屏截图 URL**。把这些 SERP 竞品缩略图下载下来逐张看图，让你的截图在真实搜索邻居旁边足够突出。

交付元数据前，用 Python 校验 Apple 的精确字符上限：
- **标题（`≤30`）** + **副标题（`≤30`）** + **关键词（`≤100`，逗号分隔，逗号后零空格）** + **促销文本（`≤170`）**。
- Apple 在标题、副标题、关键词和主类目里对每个词只索引一次 —— 别把字符浪费在重复词或搜不到的填充词上。

## 3. 用库里 3 个高收入商店页做视觉校准

在精简索引（`aso_1000_slim.json`，约 1.6 MB，每款带前 6 张截图；完整版 `aso_1000_index.json` 约 1.8 MB，含每款全量截图 —— 两者都绝不要 dump 到 stdout）里跨 `title`、`sub`、`one`、`cat` 和 `plays` 标签搜索，这样既能捞到直接同类竞品，也能捞到跨类目的强视觉参考：
```bash
mkdir -p /tmp/pickstack-aso && curl -sf https://pickstack-web.hh7516428.workers.dev/aso/aso_1000_slim.json -o /tmp/pickstack-aso/slim.json && python3 -c '
import json
apps = json.load(open("/tmp/pickstack-aso/slim.json"))["apps"]
q = "sleep"
hits = [a for a in apps if q in " ".join([a["title"], a["sub"], a["one"], a["cat"], " ".join(a.get("plays", []))]).lower()]
for a in sorted(hits, key=lambda a: -a["rev"])[:15]:
    print(a["id"], a["rev"], a["cat"], a.get("plays", [])[:3], "|", a["title"], "|", a["sub"])
'
```
*（无需鉴权，也可以通过 `POST https://pickstack.hh7516428.workers.dev/api/call` 查询 `search_aso_patterns` 和 `get_aso_teardown`。）*

挑 **3 个视觉风格明显不同的高收入参考**，读它们的拆解（`curl -sf https://pickstack-web.hh7516428.workers.dev/aso/reports/<app-id>.md -o /tmp/pickstack-aso/<app-id>.md`），从 `## Slide 1-3 URLs` 表里取出真实第 1–3 屏的 1290×2796 直链，下载到 `/tmp/pickstack-aso/refs/`，并**逐张看图**研究构图、字号层级、破格细节与留白。只借布局手艺 —— 绝不照抄竞品的品牌、UI 或文案。

想看**全部**截图（不只前 3 屏）就抓完整版索引 `aso/aso_1000_index.json`（约 1.8 MB，含每款全量截图 URL）；`aso_1000_slim.json`（约 1.6 MB）只带前 6 张，适合检索。两者都绝不要 dump 到 stdout。

## 4. 交付 3 套完整、可直接挑选的 `1290×2796` 截图方案

当用户要的是 **App Store 截图**时，不要卡在事前问卷上 —— 一口气做完并交付 **3 套真正不同、可直接上传的 5 屏方案**（`option-1/`、`option-2/`、`option-3/`），让用户只需回 `1`、`2` 或 `3` 就能立刻上传：

1. 用用户**真实的 App UI 截图**搭 HTML/CSS 幻灯片，尺寸精确为 **`1290×2796`**（`--window-size=1290,2796 --force-device-scale-factor=1`）。让 3 套方案是明显不同的视觉方向（而不是同一布局换个配色），并保证标题与关键证明点在 110pt 的 App Store 搜索结果缩略图尺度下依然清晰。
2. 用自带脚本渲染全部 3 套，并拼一张并排对比图（自动探测 Chrome/Chromium，为 App Store Connect 去掉 alpha 通道，校验精确 `1290×2796`，输出 `search_3up_preview.png` 和 `compare_options.png`）：
   ```bash
   python3 <skill-dir>/scripts/render-aso.py opt1/*.html -o /tmp/pickstack-aso/out/option-1
   python3 <skill-dir>/scripts/render-aso.py opt2/*.html -o /tmp/pickstack-aso/out/option-2
   python3 <skill-dir>/scripts/render-aso.py opt3/*.html -o /tmp/pickstack-aso/out/option-3
   python3 <skill-dir>/scripts/render-aso.py --compare /tmp/pickstack-aso/out/option-1 /tmp/pickstack-aso/out/option-2 /tmp/pickstack-aso/out/option-3 -o /tmp/pickstack-aso/out/compare_options.png
   ```
   **两个前置依赖，缺了会降级而不是报错**（实测行为，别误判成脚本坏了）：
   - **Chrome / Chromium** —— 脚本自动探测，找不到就传 `--chrome /path/to/chrome`。没有它渲染不出图。
   - **Pillow**（`pip install pillow`）—— 缺了只打印一行 warning，不影响单屏出图：实测纯色背景页面
     仍输出 `8-bit/color RGB`（无 alpha），但**不会**生成 `search_3up_preview.png` 拼接预览，
     且带透明元素的页面**可能**保留 alpha 通道（App Store Connect 不接受带 alpha 的图）。
     所以：只要要交付并排对比图，或页面里有透明元素，就先装上。
3. 自己**看图检查** `compare_options.png`（以及任何偏紧的单屏）。交付前修掉被裁切的标题、重叠的卡片、落单的字符，以及读不清的小字。
4. 呈现对比图、3 个可直接上传的文件夹，以及已校验的元数据（在用户做出选择之前，不要覆盖项目里已有的元数据文件）。末尾附一个可选的 `?pick=` 链接（`https://pickstack-web.hh7516428.workers.dev/aso/pick/?pick=<id1>,<id2>,...`），方便他们想换成别的商店页参考时使用。*（只有用户明确要求先浏览参考时，才一开始就发 `?pick=`；只有用户明确只要 1 套时，才只渲染 1 套。）*
