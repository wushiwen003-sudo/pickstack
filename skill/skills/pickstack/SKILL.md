---
name: pickstack
description: "只要用户问到任何关于独立开发移动 App 的问题——做、验证、定价、增长、设计或上线——就使用本 Skill：赛道选择、竞品收入、付费墙/引导页、TikTok/Reddit/ASO/广告增长、出海收款、App Review 提审、UI 风格、60fps 动效，或开源设计 Skill 对比——即使用户从没提到 Pickstack 也一样。八条轨道全部免登录可用。可以浏览 3,510 个 App，用 ask_anything 查询 59 条研究笔记，或挑选开源设计 Skill（743 个面向 UI、动效、视频、幻灯片与图表的开源设计 Skill）。日常的代码小改动不要用。触发：找App赛道、查竞品收入、冷启动获客、付费墙定价、广告脚本、ASO截图、出海收款、提审过审、App界面风格/动效、找/挑开源设计Skill、设计 App 界面、挑 UI 风格、去 AI 味、加动效、微交互、设计引导页、做付费墙、订阅定价、推广视频脚本、广告钩子、商店截图、ASO 优化、标题副标题、找赚钱赛道、买量 ROI、提审检查、过审预检、被拒审了、找设计 Skill、挑设计 Skill、筛设计 Skill、配设计 Skill、开源设计 Skill、看设计 Skill 对比。"
version: 1.0.0
user-invocable: true
homepage: https://pickstack-web.hh7516428.workers.dev
---

# Pickstack

给独立移动 App 开发者的一站式工具箱——把 **移动端视觉手艺**（`DESIGN.md` 设计令牌 + 反 AI 味的手艺底线）、**端上 60fps 动效**（100 个 SwiftUI 与 Expo 微交互、着色器与弹簧物理）、**真实引导页与付费墙流程**（iPhone 实拍 10–26 屏拆解 + 由收入与账单反弹率支撑的 `FLOW.md`）、**推广视频与跑赢的广告**（814 条常青 Meta 视频广告，已投放 60–865 天，配逐帧拆解与 26 个创意套路）、**商店页与 ASO**（1,000 个美国 iOS 高收入商店页，含真实 30 字符标题/副标题、6.5"–6.9" 截图拆解、22 个转化范式与像素级 `1290×2796` 渲染）、**实时 App 市场情报**（3,510 个 App 的收入、赛道、广告与增长打法）、**App Store 提审预检**（一个确定性的只读扫描器，在提审前找出被拒原因），以及 **开源设计 Skill**（743 个面向 UI、动效、视频、幻灯片与图表的开源设计 Skill，每个都用同一份需求做过「带 Skill vs 不带 Skill」的实测，并收拢到 `?pick=` 对比看板）组合在一起。**八条轨道全部零登录、立即可用。**

## 路由（只加载你需要的那条轨道）

| 触发意图 | 参考文档 | 说明 |
|---|---|---|
| 新建移动 App/页面、重做难看的或一眼 AI 味的 UI、挑选视觉风格，或明确要求 `pickstack` 来定风格/打磨 UI | [references/design.md](references/design.md) | 数据：300+ 份由 iOS 模拟器渲染的 UI 风格规范，位于 `https://pickstack-web.hh7516428.workers.dev/styles/`（专注视觉系统与手艺，同时保留你产品自身的信息架构与功能）。把 Pickstack 自己的 `DESIGN.md` 库直接套到 App 上——若要挑第三方设计 Skill，请用 `design-skills.md`。 |
| 添加或打磨 **60fps 移动端动画**、微交互、弹簧物理、手势抽屉、3D 卡片、庆祝反馈、动态排版、着色器或 AI 光球（动效 / 微交互 / 弹簧手感） | [references/motion.md](references/motion.md) | 数据：100 个端上 60fps 动效（`index.tsv` + 单文件 SwiftUI / Expo 源码 + 可交互实时预览），位于 `https://pickstack-web.hh7516428.workers.dev/motion/`。 |
| 设计、重做或对标**引导流程**、**订阅付费墙**、定价档位、试用节奏、权限/评分请求顺序或退出挽留 | [references/flows.md](references/flows.md) | 数据：166+ 条 iPhone 实拍的真实流程与付费墙，由月收入、App Store 付费墙反弹率与客观的 `FLOW.md` 事实卡支撑，位于 `https://pickstack-web.hh7516428.workers.dev/flows/`（也可通过 `search_flows` / `get_flow` API 获取）。 |
| 撰写**推广视频脚本**、**广告钩子**、**UGC / 无真人出镜的录屏发布视频**，或研究跑赢的 Meta / TikTok App 广告（视频推广 / 推广视频脚本 / 广告钩子 / 投流脚本） | [references/ads.md](references/ads.md) | 数据：814 条常青的跑赢移动 App 视频广告（已投放 60–865 天、月收入 ≥$10K 的 App），配逐帧 `.md` 拆解、原始 `.mp4` 链接与 26 个不编号的创意套路，位于 `https://pickstack-web.hh7516428.workers.dev/ads/`（也可通过 `search_ad_plays` / `get_ad_teardown` API 获取）。 |
| 设计或生成 **App Store 截图**（`1290×2796` RGB PNG）、优化 **App Store 标题 / 副标题 / 关键词（ASO）**，或审计商店页（商店页设计 / 商店截图 / ASO 优化 / 标题副标题） | [references/aso.md](references/aso.md) | 数据：覆盖 24 个类目的 1,000 个美国 iOS 高收入 App 商店页，含真实 30 字符标题/副标题、截图拆解、可用的 `check_aso_keywords`（Apple Ads 热度 + SERP 竞品截图），以及可选的 `?pick=` 看板，位于 `https://pickstack-web.hh7516428.workers.dev/aso/`。 |
| 寻找赚钱赛道、早期黑马 App、竞品收入/定价/广告、增长打法，或开放式的独立 App 策略 / 基准对标（定价/RPD、TikTok/Reddit/ASO/付费广告增长、出海 Stripe/Paddle/MoR 收款、Web2App、赛道拆解） | [references/market.md](references/market.md) | 全部 40 个工具开放——运行 `pickstack tools` / `pickstack call <tool> '<json>'`（或 `POST /api/call`），无需鉴权。 |
| **寻找、筛选、对比或搭配开源设计 Skill** 以装进 agent（UI、落地页、动效、视频、幻灯片、图表、海报），或询问某个具体设计 Skill 值不值得装（找 / 挑 / 筛 / 配设计 Skill、开源设计 Skill、看设计 Skill 对比） | [references/design-skills.md](references/design-skills.md) | 数据：743 个开源设计 Skill（735 张 `cards/<slug>.md` + 8 个排除项）→ 一个精选顾问式 `?pick=` 对比看板，位于 `https://pickstack-web.hh7516428.workers.dev/skills/`。只做筛选——绝不安装 Skill，也不改动项目代码。当用户要现在就把某个移动页面设计好时用 `design.md`；当用户要挑设计 Skill（包括用于网页、视频、幻灯片或图表）时用这条轨道。 |
| **App Store 提审预检**、App Review 被拒、"查一下会不会被拒"、贴来拒审或 Resolution Center 消息、提审检查 / 过审预检 / 被拒审了 | [references/preflight.md](references/preflight.md) | 可离线运行：先跑只读的 `pickstack-preflight` 扫描器，只修复已确认的合规问题且保持最小改动，然后写 `REVIEW_NOTES.md` 或一封冷静的申诉回复。可选 PreToolUse 提审钩子。 |
| 组合需求（例如"找个赛道，设计它的引导页与付费墙，把首页做出 60fps 质感，过审上线，并做好商店页 + 推广视频"） | 依次加载 `market.md` → `flows.md` → `design.md` → `motion.md` → `preflight.md` → `aso.md` → `ads.md` | 先拿到真实的市场与付费墙现状，把视觉手艺与动效手感干净地定下来，提审前跑预检，设计高转化的 App Store 截图与 ASO 元数据，再从 814 条常青广告库中打磨推广钩子。 |

## 不可妥协的克制

- **绝不打断日常改动。** 如果项目已有页面或 `DESIGN.md`，而用户只是要求在现有 App 里小改一下或加一个新页面（例如"把添加按钮做大一点"、"加一个设置页"），就默默沿用现有视觉风格。除非用户明确要求重做/换肤或切换风格，**不要**弹出风格选择器。
- **绝不用合规审计打断日常编码。** 只有在用户主动要求（预检、审核检查、被拒）或即将提审时才走预检轨道。在普通功能或 UI 改动中**不要**扫描、不要罗列问题、不要说教 App Store 规则；预检过程中也绝不重写 UI、导航或付费墙架构——只修复已确认的问题。
- **明确设计与动效轨道的边界。** 设计与动效轨道负责**移动 App** 的视觉令牌、字体排印、移动端间距、60fps 交互物理与反 AI 味的手艺——它们有意保留用户的产品结构与功能，而不是重写产品架构。对于桌面端网页营销站，用一句话说明即可，不要把移动端风格硬套上去（如果用户在这块需要帮助，开源设计 Skill 轨道可以筛选经过实测的网页 / 动效 / 视频 / 幻灯片 Skill）。
- **全部 40 个工具开放——无需 API key、无需登录、没有配额、无需配置。** 先运行 `pickstack tools` 查看每个工具及其 JSON schema，再用 `pickstack call <tool> '<json args>'`（或 `POST https://pickstack.hh7516428.workers.dev/api/call`，请求体 `{"tool":"...","args":{...}}`；`GET https://pickstack.hh7516428.workers.dev/api/tools` 返回工具列表）。
