# 移动端动效线（`pickstack-web.hh7516428.workers.dev/motion/`）

当用户想在 **SwiftUI** 或 **Expo / React Native** 里新增、升级或做原型：**端侧 60fps 移动端动画、微交互、弹簧物理、手势抽屉、庆祝反馈、3D 卡片倾斜、动态排版、着色器材质，或有生命感的 AI 光球**时，使用这条线。

本库全部 100 条动效均为品牌中立、单文件、端侧 60fps 实现（**82 条 signature + 18 条 essential**；**100 条 SwiftUI + 97 条 Expo**；**66 条可交互试玩**），已在真机上验证，且**100% 免费、零登录**。

## 第 1 步 — 拉取精简版动效索引（零登录）

把完整的 100 条动效目录（约 21KB TSV）下载到临时文件，避免终端输出被截断：

```bash
curl -fsS https://pickstack-web.hh7516428.workers.dev/motion/index.tsv -o /tmp/pickstack-motion-index.tsv
```

*列：`slug`、`tier`（`signature` | `essential`）、`category`、`interactive`（`1` | `0`）、`gesture`（`tap` | `drag` | `hold` | `ambient`）、`title`（中文）、`en`（英文）、`stacks`（`swiftui,expo` | `swiftui`）、`swiftui_code`、`expo_code`。*

### `index.tsv` 中的 13 个分类
- `card_3d_physics` (13) — 3D 倾斜、翻转、层叠卡组、有触感的实体卡片
- `kinetic_typography` (11) — 变形时钟、滚动数字、富有表现力的文字揭示
- `shader_material` (11) — Metal / Skia 液态玻璃、金属反射、折射表面
- `fluid_matrix_micro` (10) — 流体变形、点阵、细微的微状态
- `gesture_drawer_nav` (10) — 弹簧抽屉、拖拽关闭的 sheet、弹性导航栏
- `feedback_celebration` (10) — 彩纸、连击爆发、配合触觉反馈的完成瞬间
- `ai_orb_living` (9) — 语音 / 思考光球、星云脉动、有生命感的 AI 存在
- `narrative_onboarding` (8) — 编排过的引导步骤与主视觉转场
- `menus_sheets` (5) — 变形上下文菜单、可展开的操作面板
- `numbers_pricing` (4) — 3D 滚筒计数器、付费墙价格翻转、指标滚动条
- `card_layout` (4) — 主卡片展开、bento 布局重排
- `action_buttons` (3) — 弹簧 CTA、长按确认、变形提交按钮
- `controls_nav` (2) — 有触感的开关、分段胶囊弹簧

## 第 2 步 — 挑出 1–3 条匹配的动效（不要从零猜物理参数）

1. 按 **`category`**、**`gesture`**（`tap` / `drag` / `hold` / `ambient`）以及目标 **`stacks`**（`swiftui` 或 `expo`）匹配用户需求。
   - 核心 UI 基础件（计数器、按钮、菜单、sheet、导航）优先选 `essential`；主视觉时刻（AI 光球、着色器、3D 卡片、引导流程的视觉中心）优先选 `signature`。
   - 当用户只是在探索选项（没有点名具体 slug）时，给出 **3 个彼此不同的候选**，并附上可点开的实时交互预览链接，让他们立刻就能在浏览器里试手感：
     - 预览：`https://pickstack-web.hh7516428.workers.dev/motion/?m=<slug>`（单条）
     - 对比看板：`https://pickstack-web.hh7516428.workers.dev/motion/pick/?pick=<s1>,<s2>,<s3>&q=<标题>&s=<结论>&w=<理由1>|<理由2>|<理由3>&tags=<标签>`（每条都带可交互演示页与封面）
     - 完整画廊：`https://pickstack-web.hh7516428.workers.dev/motion/`
2. 一旦用户选定某条动效 —— 或者如果他们一上来就要求你直接实现某个具体效果 —— 就拉取对应的单文件源码：
   - **SwiftUI:**
     ```bash
     curl -fsS https://pickstack-web.hh7516428.workers.dev/motion/code/swiftui/<slug>.swift -o /tmp/pickstack-motion-<slug>.swift
     ```
   - **Expo / React Native:**
     ```bash
     curl -fsS https://pickstack-web.hh7516428.workers.dev/motion/code/expo/<slug>.tsx -o /tmp/pickstack-motion-<slug>.tsx
     ```
   *（先核对 `stacks` 列 —— 100 条里有 97 条同时提供 `swiftui` 和 `expo`；有 3 条仅支持 SwiftUI，这种情况下应把弹簧参数与动画曲线干净地移植到 `react-native-reanimated`，而不是直接失败。）*

## 第 3 步 — 干净地集成进用户的 App

下载到的源码是一个自包含的演示文件，方便任何人单独预览。**绝不要把这段独立 App 外壳原样贴进真实项目。** 遵循以下规则：

1. **抽出可复用组件，丢掉演示脚手架：**
   - 在 SwiftUI 上，删掉 `@main struct MotionDemoApp`，抽出核心场景/组件视图，并给出干净的 props（取值、动作回调、触发状态）。
   - 在 Expo / React Native 上，抽出可复用组件，删掉独立的演示定时器/自动循环装置（除非用户要求保留），并先查 `package.json` 确认所需依赖库（`react-native-reanimated`、`react-native-gesture-handler`、`@shopify/react-native-skia`、`expo-haptics`）。如果某条动效用到 Skia 着色器而项目里没有 `@shopify/react-native-skia`，要在新增原生依赖之前告知用户 —— 或者从 `index.tsv` 里换一条纯 Reanimated 的替代方案。
2. **继承项目的视觉识别：**
   - 把演示文件里写死的 `Palette` / 颜色、字体、圆角替换为项目已有的 `DESIGN.md` 或主题 token。
   - 保留所有既有的产品功能、导航与数据绑定。
3. **守住 60fps 纪律与无障碍：**
   - 让动画跑在 UI 线程 / GPU 上（RN 用 `withSpring` / `withTiming` worklet；SwiftUI 上克制使用 `.drawingGroup()` / `TimelineView` / Metal 着色器）。绝不要用 React state（`useState`）驱动逐帧布局抖动。
   - 尊重「减少动态效果」（SwiftUI 用 `@Environment(\.accessibilityReduceMotion)`；Reanimated 用 `useReducedMotion()`），并提供干脆的淡入或直接切换的降级方案。
   - 关键触感时刻（吸附档位、阈值触发、完成爆发）搭配克制的原生触觉反馈（`UIImpactFeedbackGenerator` / `sensoryFeedback` / `expo-haptics`），而不是每次点击都过度震动。
