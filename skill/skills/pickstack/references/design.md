# 移动端 UI 设计线（`pickstack-web.hh7516428.workers.dev/styles/`）

为任何移动 App（SwiftUI、Expo / React Native、Flutter）打造一套有意为之、没有 AI 味的视觉识别，基于 iOS 模拟器渲染的 `DESIGN.md` 风格规范与 4 屏演示长图。

## Step 0 — 动手之前先给任务分类

先检查工作区（`DESIGN.md`、已有的视图/页面、主题文件）。

| 工作区与需求 | 模式 | 该做什么 |
|---|---|---|
| 已存在 `DESIGN.md`，且用户没有要求重做/换肤 | **继续（Continue）** | 静默沿用 `DESIGN.md` + 现有 token。跳过 Step 1。 |
| 已有 App 页面本身已形成统一风格（即使没有 `DESIGN.md`），且用户只要求小改或加一个页面 | **延展 / 精修（Extend / Refine）** | 静默继承现有视觉世界。**绝不**弹出风格选择器。跳过 Step 1。 |
| 全新移动 App/页面（没有 `DESIGN.md`，也没有真实页面） | **新建（New，0→1）** | 执行一次 **Step 1（视觉挑选）**。 |
| 用户明确说 UI 很丑 / 像 AI 生成的 / 要求换肤，或明确要求 `pickstack` 来挑风格、重做风格 | **重做（Redesign）** | 冻结所有已有功能、导航与用户数据（绝不删除真实功能！）。执行一次 **Step 1（视觉挑选）**。 |

## Step 1 — 视觉挑选（每个项目一次）

**不要**把「你想挑个风格吗？」当成一次空洞的额外轮次来问。直接交付价值：

1. 把精简的 Visual-DNA 索引抓到本地文件（避免终端输出被截断）：
   ```bash
   curl -fsS https://pickstack-web.hh7516428.workers.dev/styles/index.tsv -o /tmp/pickstack-index.tsv
   ```
   *（列：`slug`、`tier`、`mode`、`variants`、`accent`、`skeleton`、`mood`、`material`、`typeface`、`reskin_fits`。`variants` 取值为 `light+dark`、`light` 或 `dark` —— 表示该 `DESIGN.md` 定义了哪些配色方案。每一行都是一套由 iOS 模拟器渲染的演示风格，带完整的数值化 `DESIGN.md` 卡片与 4 屏参考长图。行在 `S` / `A` / `B` 工艺档位内部是打乱的 —— 绝不要依赖行顺序。）*

2. **把用户的 App 映射到 1–2 个 UI 布局骨架**（按视觉结构匹配，而不是按狭窄的行业关键词 —— 比如一套利落的睡眠或音乐风格，只要布局骨架合适，同样能把理财或习惯类 App 换肤得很出彩）：
   - `hero-metric` —— KPI 环 / 仪表 / 大数字主视觉 + 指标卡片
   - `editorial-list` —— 疏朗的阅读、笔记、日记、信息流，或干净的列表层级
   - `visual-grid` —— 照片 / 封面 / 专辑 / 灵感卡片，2–3 列网格
   - `tactile-tool` —— 计算器、换算器、计时器、录音机，带实体硬件手感
   - `atmosphere-media` —— 满版画面、氛围播放器、疗愈 / 音频情绪
   - `timeline-tracker` —— 日历、连续打卡、日程、每日记录、习惯 / 健康时间线
   - `playful-guide` —— 友好陪伴、游戏化教练、插画卡片
   - `data-console` —— 高密度多指标仪表盘、交易 / 分析 / 专业工具

3. **目视检查 1–2 张匹配骨架的联络表（只要你能看图）：**
   ```bash
   curl -fsS https://pickstack-web.hh7516428.workers.dev/styles/sheets/<skeleton>.jpg -o /tmp/pickstack-sheet-<skeleton>.jpg
   ```
   打开下载的 1–2 张联络表（每张展示该骨架最多 20 个有代表性的 iOS 模拟器渲染首页，每块上都印着 `<slug>`，并已预先打乱以消除位置偏差 —— 每个骨架的完整池子在 `/tmp/pickstack-index.tsv` 里）。交叉核对 `/tmp/pickstack-index.tsv`，筛出 **10 套多样、高工艺的风格**，它们放在一起要确实适合这份需求：
   - 优先 `S` 与 `A` 档；跳过 `native`（用户已有 `skip` 走原生默认）。
   - **同时覆盖 `light` 与 `dark`**（除非用户明确只要一种模式），并混合情绪与材质 —— 绝不要返回 10 套近乎一样的克隆，在重做（Redesign）模式下也绝不要把 10 套全锁死在 App 当前的模式上。
   - 把你最强的 3 套有反差感的推荐放在前面（`#1` 最自然的高工艺契合、`#2` 强反差的另一模式备选、`#3` 大胆/出人意料的方向），其后是 7 套视觉上彼此拉开的高工艺候选（`#4–#10`）。
   - *（如果你的运行环境无法看图，就跳过下载 `.jpg` 联络表，直接用 `/tmp/pickstack-index.tsv` 里的 `skeleton`、`tier`、`mode`、`mood`、`material` 与 `reskin_fits` 筛出 10 套风格。）*

4. 发一条简洁的消息，把 **10 套风格视觉看板**和**完整风格库**放在最前面，接着用纯文本给出你的 Top 3 亮点：
   - 10 套风格看板：`https://pickstack-web.hh7516428.workers.dev/styles/?pick=<s1>,<s2>,<s3>,<s4>,<s5>,<s6>,<s7>,<s8>,<s9>,<s10>`
   - 完整风格库（300+ 套风格）：`https://pickstack-web.hh7516428.workers.dev/styles/`
   - 消息形态（用中文写，使用上面这一对链接）：
     ```
     我为这个 App 筛了 10 套风格（每套 4 张 iOS 演示屏 —— 点一套即可复制，也可以勾选多套对比预览）：
     https://pickstack-web.hh7516428.workers.dev/styles/?pick=<s1>,<s2>,<s3>,<s4>,<s5>,<s6>,<s7>,<s8>,<s9>,<s10>
     或者浏览全部 300+ 套风格：https://pickstack-web.hh7516428.workers.dev/styles/

     Top 3 亮点：
     1. <名称>（light）—— <这套的气质，以及为什么适合这个 App>
     2. <名称>（dark）—— <……>
     3. <名称>（dark · 大胆尝试）—— <……>

     回复 1 / 2 / 3，粘贴页面里的提示词（1 套风格或多套对比均可），发风格库里的任意 slug，或回复 `skip` 使用干净的原生默认。
     ```
   - **单选或多选的后续处理：** 如果用户回发 1 套风格（或风格库里的任意 slug —— 小写加连字符，例如 `Oat Margin` → `oat-margin`），就在 Step 2 锁定它。如果用户选了多套风格来对比，就抓取每套被选风格的 `cards/<slug>.md` 与 `refs/<slug>.jpg`，并为每套生成视觉预览，让他们对比后挑一套锁定为 `DESIGN.md`。

5. **无人值守 / 基准测试运行**（没有人能回复时）：给出 10 套风格的 `?pick=` URL + 完整风格库 URL + Top 3，自动选中 `#1`，并直接进入 Step 2。

## Step 2 — 锁定 `DESIGN.md` + 查看 4 屏参考长图

卡片（`DESIGN.md`）是精确的数值规范，4 屏参考图则提供比例、密度与视觉权重的视觉校准。一旦锁定某套风格（`<slug>`）：

1. 先把该风格的卡片抓到一个临时文件，这样 404 绝不会覆盖或删掉已有的 `DESIGN.md`：
   ```bash
   curl -fsS https://pickstack-web.hh7516428.workers.dev/styles/cards/<slug>.md -o /tmp/pickstack-card.md && mv /tmp/pickstack-card.md DESIGN.md || { rm -f /tmp/pickstack-card.md; echo "STYLE_NOT_FOUND"; }
   ```
   如果打印出 `STYLE_NOT_FOUND`，就向用户询问风格库里显示的准确 slug，而不是继续往下做。否则在写代码前完整读一遍 `DESIGN.md`。
2. **查看 4 屏参考图（只要你能看图，默认都要做）：**
   ```bash
   curl -fsS https://pickstack-web.hh7516428.workers.dev/styles/refs/<slug>.jpg -o /tmp/pickstack-ref-<slug>.jpg
   ```
   写代码前打开并查看 `/tmp/pickstack-ref-<slug>.jpg`，以校准视觉权重、间距密度与组件比例。
   - 精确的颜色、字号、圆角与间距始终来自 `DESIGN.md`，而不是靠目测图片。
   - 图片里的题材、文案与品牌属于参考 App —— 绝不要照抄其内容。
   - 如果你的运行环境无法看图，就优雅地跳过这一步；只靠 `DESIGN.md` 也已验证可用。
3. 如果用户要求了任何定制（例如「把琥珀色强调色换成浓缩咖啡棕」），或者你解决了卡片与产品需求之间的冲突（例如加标签栏），就在 `DESIGN.md` 顶部、**紧跟 YAML front matter（`---`）之后**记录一小段 `## Project overrides` —— **用户的需求永远优先**。如果 App 确实需要表单、输入面板、标签栏或用户照片这些卡片未覆盖（或不鼓励）的内容，保留这些产品控件，并用卡片的表面、字体、间距与描边 token 来包装它们。
4. 在写页面代码之前，先从 `DESIGN.md` 生成**一个集中的主题/tokens 文件**（`Theme.swift`、`src/theme/tokens.ts` 等）。

## Step 3 — 按 Craft Floor 构建

1. 编辑 UI 代码前静默阅读 [craft-floor.md](craft-floor.md)（绝不要把检查清单打印给用户）。
2. 只读 [mobile-stacks.md](mobile-stacks.md) 中相匹配的小节：
   - SwiftUI → SwiftUI 小节
   - Expo / React Native → Expo / RN 小节
   - 中文 / 日文 / 韩文 UI → CJK Typography 小节
   - 付费墙 / 定价页 → Paywall 小节
3. 在**重做（Redesign）**模式下：保留每一个已有功能、状态、控件与数据字段 —— 干净地替换视觉层，而不是把产品削成一个演示壳。
4. **可选的商业检查（在构建付费墙或新 App 时）：** 如果用户还没敲定定价或定位，你可以可选地通过 [market.md](market.md) 快速查一次 `search_apps` 或 `list_waves`（无需鉴权），用同赛道真实赚钱的 App 来锚定付费墙档位与价值表达。

## Step 4 — 视觉自检（当预览可用时）

- 如果当前环境里有 iOS 模拟器、Android 模拟器或移动端视口预览：构建、截图、**打开并目视检查**它们，对照 `DESIGN.md` + `craft-floor.md`，修掉你发现的每一个缺陷，然后重新截一次图。
- 如果没有模拟器/预览：就对 token、对比度、安全区以及卡片的 `Never` 清单做一次快速静态检查 —— 不要因为缺少模拟器工具而阻塞或失败。
