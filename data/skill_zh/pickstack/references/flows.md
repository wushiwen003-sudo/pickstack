# 引导与付费墙拆解赛道（`pickstack-web.hh7516428.workers.dev/flows/`）

当用户想要设计、重设计、对标或实现某个移动 App 的**引导流程**、**订阅付费墙**、**价格档位**、**试用时间线**、**退出意图优惠**，或**付费墙前的权限 / 评分序列**时，使用这条赛道。

这个库里的所有参考（166+ 款高收入 App、1,757+ 张真实 iPhone 截图）都把**真机抓取的完整序列**与**已验证的月收入**、**广告投放情况**和 **App Store 付费墙反感度 %**（`backlash_pct`：1–2★ App Store 评论中抱怨付费墙、强制试用或意外扣费的比例）配对 —— 以**客观的 `FLOW.md` 事实表**交付（逐字 UI 文案 + 全分辨率截图 URL，零主观填充）。

## Step 1 — 拉取 2–3 个真实收入与反感度对标样本（无需鉴权）

1. **最快路径：** 拉紧凑索引（~20KB，含 `mrr_usd`、`main_paywall`、`backlash_pct`、`flags` 和 `pricing`）：
   ```bash
   curl -s https://pickstack-web.hh7516428.workers.dev/flows/index.tsv
   ```
   然后拉取与你的 App 最接近的 2–3 款的精确 `FLOW.md` 卡片（零登录）：
   ```bash
   curl -s https://pickstack-web.hh7516428.workers.dev/flows/cards/<slug>.md
   ```
2. **或通过 API 查询（`search_flows` / `get_flow`）：** 调用 `POST https://pickstack.hh7516428.workers.dev/api/call`，参数 `{"tool":"search_flows","args":{"q":"..."}}`。

### 如何挑对标样本（收入 × 反感度纪律）
- 绝不只看收入挑对标。务必查 `index.tsv` 里的 **`backlash_pct`**（以及 `get_flow` 里能拿到的 1★ 评论原文）：
  - **干净变现（`backlash_pct <= 25%`）**：研究它如何在*不*触发 1★ 差评潮的前提下赚钱（例如透明的周付/年付/买断锚点、诚实的试用条款、先讲清价值再开口要钱）。
  - **高反感度警示（`backlash_pct >= 45%`）**：当作*反面教材*来拆 —— 找出到底什么惹怒了用户（例如 20 多步问答最后撞上一堵意料之外的硬墙、误导性的"免费"承诺，或不透明的周付自动续费），并在你的设计里明确避开这些坑。
- 当用户要的是**退出意图优惠**（`flags` 含 `exit_offer`）时，拿真实抓到过退出优惠的 App 做对标（例如 `bookly`、`biblewatch` 等），并让折扣保持诚实、不掠夺。

## Step 2 — 只检查你真正需要的关键截图 URL

每份 `FLOW.md` 都给出一张每屏一行的客观表格，附带直接可访问的全分辨率截图 URL（`https://pickstack-web.hh7516428.workers.dev/flows/img/<slug>/NN.jpg`）。

- 先读完整张表，这样你就能在不烧上下文 token 的前提下搞清步数、节奏、权限/评分的位置、价格档位和退出优惠。
- 当你**在写 UI 代码**（而不只是写一份文字规格）时，下载并逐张看 **1–2 张关键付费墙截图**，校准层级、间距和方案卡片密度：
  ```bash
  curl -s https://pickstack-web.hh7516428.workers.dev/flows/img/<slug>/<NN>.jpg -o /tmp/pickstack-flow-<slug>-<NN>.jpg
  ```
- 绝不照抄参考 App 的品牌、逐字文案或暗黑模式 —— 提炼结构性模式，再适配到用户真实的产品与价值主张上。

## Step 3 — 让你的流程与定价规格建立在真实数字上

务必引用你拉到的 2–3 个真实对标样本（App 名、预估月收入、付费墙所在屏序号、价格档位，以及能拿到时的 `backlash_pct`），并给出一份覆盖以下内容的精简规格：
- **步骤序列**：聚焦的步数（通常 5–12 屏，除非深度个性化确实值得更多）、哪些问题真的在定制 App、价值证明放在哪、权限/评分预热放在哪。
- **付费墙与定价架构**：硬墙还是软墙、价格档位与年付省钱锚点、试用时长与可选的试用时间线，以及关闭后是否值得给一个退出优惠。
- **反反感度与 App Store 合规底线**：
  - 在把用户挡在外面之前，先清楚说明哪些免费、哪些付费；绝不能暗示"免费"却在第 1 屏就强制绑卡。
  - 在 CTA 旁边直接展示完整续费价格、计费周期、Apple ID 扣费提示，以及"除非在周期结束前至少 24 小时取消，否则自动续费"（App Store 审核指南 3.1.2）。
  - 始终提供可见的 **Restore Purchases** 按钮、**Terms of Use**、**Privacy Policy**，以及清晰的 **Cancel anytime** 文案；绝不伪造倒计时、虚假社会认同，也不要在 UI 里承诺"第 5 天试用提醒通知"，除非你真的排了这个本地通知。

## Step 4 — 干净地实现（当用户要求写代码时）

- 如果用户只要**设计/规格**，在 Step 3 后停下，写文件前先确认。
- 如果用户明确要求**实现或重写代码**（例如 `PaywallView.swift`、React Native / Flutter 页面），在呈现完有据可依的规格后直接动手：
  - 继承项目已有的 `DESIGN.md` 或本地设计 token（如果还没有任何风格，就加载 [design.md](design.md)）+ [craft-floor.md](craft-floor.md)，以及 [mobile-stacks.md](mobile-stacks.md) 的 Paywall 章节。
  - **写生产级计费代码，绝不用假的 alert 桩**：在 iOS/SwiftUI 上，用真正的 **StoreKit 2**（`Product.products(for:)`、`product.displayPrice`、`subscription.isEligibleForIntroOffer` —— 只有在符合资格时才展示"Free Trial" / 试用时间线！、`Transaction.updates`、用于 Restore Purchases 的 `AppStore.sync()`、完整的 loading/重试/pending 状态），产品 ID 可配置；绝不在真实购买 CTA 里硬编码静态价格，也绝不用 dummy alert 桩替换 `purchase()`/`restore()`。在 Expo/RN/Flutter 上，接入真实的 RevenueCat / Superwall SDK 调用，并保持产品 ID 配置干净。
