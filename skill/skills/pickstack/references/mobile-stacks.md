# 移动端技术栈备注（只读你需要的那几节）

## SwiftUI (iOS 18–26)

- **系统外观优先**：使用原生 `NavigationStack`、`TabView`、`.sheet`、`.searchable`，以及 `.safeAreaInset(edge: .bottom)` 来固定主要操作（并配上相应的滚动底部留白）。让 `DESIGN.md` 去给系统外观上色，而不是重建脆弱的假导航栏 —— 除非风格明确要求自定义外观。
- **现代 API**：使用 `@Observable`（Observation 框架）、`ForegroundStyle`、`Theme.swift` 里的语义色，在实时计数器/价格/计时器上用 `monospacedDigit()`，并让 `SF Symbols` 保持一致的 `.fontWeight` / `.symbolRenderingMode`。
- **iOS 26 Liquid Glass**：系统栏、工具栏和 sheet 会自动获得 Liquid Glass —— 绝不要在系统外观之上再叠一层 CSS 风格的假模糊卡片。
- **不要滥用 `GeometryReader`**：日常布局优先用 `VStack`/`HStack`/`Grid`/`.containerRelativeFrame`，而不是 `GeometryReader`。

## Expo / React Native (SDK 54–58)

- **版本闸门**：永远先读 `package.json`，按已安装的 Expo / RN / Expo Router API 来写，不要靠猜，也不要顺手升级依赖包。
- **原生手感，而不是套壳网页**：
  - 把颜色、间距、圆角和排版集中到 `src/theme/tokens.ts`（用 `StyleSheet.create`，避免零散的行内 hex 样式）。
  - 安全区：使用 `react-native-safe-area-context` 的 `useSafeAreaInsets()`（不要用已废弃的核心 `SafeAreaView`，也不要写死刘海高度）。
  - 导航与外观：优先用 `expo-router` 的原生 stack / tabs（SDK 58 上用 `expo-router/native-tabs`）以及真正的原生 sheet/modal，而不是 `useState` 假浮层。
  - 图标：`expo-symbols`（`SymbolView`）或 `@expo/vector-icons` / `lucide-react-native` —— 全 App 统一一套描边风格，绝不用 emoji。
  - 按压态：用 `Pressable` 配克制的透明度/缩放/背景反馈（不要有导致布局跳动的按压位移），并用 `hitSlop` 保证每个点击热区 ≥ 44×44pt。
  - 数字：价格、计时器、计数器上用 `fontVariant: ['tabular-nums']`；在风格需要衬线/圆体展示气质时，iOS 上用 `fontFamily: 'ui-serif'` / `'ui-rounded'`（并给 Android 准备干净的降级字体）。
  - 细线：用 `StyleSheet.hairlineWidth` 做清晰的 1px 分隔线，而不是厚重的 `1` 或 `2` 边框。

## CJK 排版（中文 / 日文 / 韩文）

- SF Rounded、SF Mono、压缩/加宽字宽，以及拉丁展示字体都不含 CJK 字形 —— 中文会回退到 PingFang SC。
- 在有数字和拉丁字符的地方，用**数字与拉丁字母**来表达卡片的展示气质，并用 PingFang SC 里**清晰的字重与字号对比**把这份气质转译到 CJK（例如 Heavy 对 Regular、充裕的行高、克制的字距）。
- 绝不要让标题或副标题的最后一行只剩 1–2 个孤零零的 CJK 字符 —— 缩短措辞或干净地跨行拆分。标题控制在 ≤ 2 行。

## 付费墙与订阅页

- 套用与 App 其余部分完全一致的 `DESIGN.md` 皮肤（绝不要往深色 App 里塞一个突兀的强制浅色模板）。
- 让实际扣费的价格成为最大、最清晰的数字；把试用条款和续订周期紧挨着主 CTA 放置；让「关闭」和「恢复购买」清晰可见。
- 绝不编造评分、用户数或假倒计时。
