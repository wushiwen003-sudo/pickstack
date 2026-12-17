# App Store 提审预检线（`pickstack-preflight`）

当用户要求在提交前检查一个 iOS / Expo / React Native / Flutter 应用、想知道某个构建为什么可能被拒、或者贴出一份 App Review 拒审通知时，使用这条线。**100% 免费、零登录、不发任何网络请求。**

共三步，按顺序执行。由扫描器判定哪里有问题；你不要猜，也不要「顺手把一切都修了」。

## 第 1 步 — 先做确定性扫描（只读）

`pickstack-preflight` 是一个单文件 Python 3 标准库扫描器。它从不修改文件，也从不访问网络。它**随本 skill 一起**放在 `scripts/pickstack-preflight`，所以无需下载或安装。按以下顺序找到它：

1. 随包附带的副本：`<skill-dir>/scripts/pickstack-preflight`，其中 `<skill-dir>` 是存放本 skill 的 `SKILL.md` 的目录（本文件即 `<skill-dir>/references/preflight.md`）。在 Claude Code 插件安装中，它是 `${CLAUDE_PLUGIN_ROOT}/skills/pickstack/scripts/pickstack-preflight`。
2. 已经在 `PATH` 上的 `pickstack-preflight`（用户自己安装的）。

**不要下载扫描器。** 绝不要从某个分支 URL 用 `curl` / `wget` 拉它，绝不要把下载内容管道进 shell，也绝不要替用户把它装到 `~/.local/bin` 或改动文件权限。如果两份都不存在（说明你运行在未安装 skill 的环境里），就停下来，请用户安装该 skill（`npx skills add wushiwen003-sudo/pickstack`）或 `git clone https://github.com/wushiwen003-sudo/pickstack` 并审查这份检出 —— 最好是带 tag 的 release 或锁定 commit —— 然后运行 `python3 <clone>/skill/skills/pickstack/scripts/pickstack-preflight`。

在应用根目录下用 `python3` 运行（不需要可执行位，也不需要安装）：

```bash
python3 <skill-dir>/scripts/pickstack-preflight .                       # human-readable report
python3 <skill-dir>/scripts/pickstack-preflight . --json                # same findings, machine-readable
python3 <skill-dir>/scripts/pickstack-preflight . --metadata fastlane/metadata   # also audit name / subtitle / keywords / description / URLs
python3 <skill-dir>/scripts/pickstack-preflight . --strict              # exit 2 on HIGH as well as CRITICAL
```

（如果它已在 `PATH` 上，直接 `pickstack-preflight . …` 等价。）

退出码 `0` = `CLEAR`（或只有 `HIGH` / `WARN`），`2` = `BLOCKED`（至少一条 `CRITICAL`），`1` = 用法错误或扫描器错误。

然后在不修改任何东西的前提下，向用户报告：

- 原样照抄判定行与扫描行（`Verdict: BLOCKED - 2 critical, 1 high, 1 warn`、`Scanned 142 files in 85ms`）。
- 按 `CRITICAL` → `HIGH` → `WARN` 分组列出每一条发现：规则 id、Apple 审核条款、`file:line`，以及扫描器给出的修复建议。不要丢弃、合并或重排发现，也不要往列表里加你自己发现的条目。
- 如果某条发现对这个应用来说看起来不对（例如 `IOS-IAP-003` 下把 Stripe 用于实物商品），就说出来并说明理由。由用户决定；确认是误报的，用该行上的注释（`// preflight-ignore: IOS-IAP-003`）或在 `.pickstack-preflight.json`（`{"ignore_rules": [...], "ignore_paths": [...]}`）里静默，绝不要靠删代码。
- **静态扫描器无法证明的 5 项人工检查** —— 即使结果是 `CLEAR` 也必须列出：
  1. 在真机上用一个全新的沙盒 Apple ID，完成一次沙盒购买**以及**一次恢复购买。
  2. App Store Connect 里的演示账号仍能登录，并能到达每一个受限界面。
  3. 应用提供了足够的原创且持久的价值（4.2），且不是另一个应用的换皮（4.3）。
  4. 截图与预览展示的就是这个构建，没有只在效果图里存在的功能。
  5. 隐私政策与支持 URL 能在隐私浏览器窗口中无需登录打开。

到此停下，询问用户要修哪些发现。

## 第 2 步 — 最小化定向修复（仅在用户批准后）

**只**修用户批准的那些发现，用满足规则的最小 diff：

- 配置类发现（`IOS-PLIST-*`、`IOS-PRIV-*`）：在 `Info.plist`、`PrivacyInfo.xcprivacy`、`app.json` 或构建设置里补上或改正对应的键。用途说明要写清这份数据在本应用里被用来做什么；不知道就问用户。
- 能力缺失类发现（`IOS-IAP-001` 恢复购买、`IOS-IAP-002` 条款 / 隐私链接、`IOS-AUTH-002` 账号删除、`IOS-AUTH-001` Sign in with Apple、`IOS-AI-001` AI 数据披露）：在现有界面里、沿用现有风格，补上缺的那一个控件或那一次调用。
- 泄露类发现（`IOS-BUILD-*`）：把开发主机或绕过逻辑挪到 `#if DEBUG` / `__DEV__` / `kDebugMode` 之后，或直接删掉。硬编码的线上密钥（`IOS-BUILD-002`）必须**先由用户吊销**；把它从源码里删掉并不等于它没泄露过。

预检过程中**绝不**重写 UI、导航或付费墙架构，绝不重构无关代码，也绝不顺手「改进」文案或排版。如果正确的修法需要一个产品决策（删除流程如何处理用户数据、提供哪种登录方式），就去问，而不是自己编一个。

修完后重新运行扫描器，把新的判定和旧的并排展示给用户。

## 第 3 步 — 提审材料包或拒审申诉

**准备提交** —— 在项目根目录写 `REVIEW_NOTES.md`，供用户粘贴到 App Store Connect → App Review Information。保持简短、只讲事实：

```markdown
# Review Notes — <App name> <version> (<build>)
## What the app does            (2–3 sentences, no marketing)
## Test account                 (exactly "Username: <DEMO_ACCOUNT_EMAIL>" / "Password: <DEMO_ACCOUNT_PASSWORD>", or "no login required")
## How to reach each feature    (numbered taps from launch to every gated or paid screen)
## Permissions                  (each permission requested, where it is asked, why)
## Purchases & subscriptions    (product ids, prices, trial terms, where Restore Purchases is)
## AI & third-party data        (which provider receives what, where the user consents; or "none")
## Anything unusual             (hardware needed, region limits, content behind a server flag)
```

只填代码和用户都确认过的内容；缺事实的地方留一个显眼的 `TODO`，不要猜。

**演示凭据绝不经过你。** 在 Test account 一节里，永远写字面占位符 `<DEMO_ACCOUNT_EMAIL>` 和 `<DEMO_ACCOUNT_PASSWORD>` —— 每次都如此，即使代码里、`.env` 文件里或聊天前面已经出现了真实的演示登录信息：

- 不要向用户索要演示邮箱或密码，也不要从项目里把它们读出来填进去。
- 如果用户主动给出或粘贴了真实凭据，不要把它们复制进 `REVIEW_NOTES.md` 或任何其他文件，也不要复述出来；保留占位符，并告诉用户他们本来不需要分享这些。
- 告诉用户把真实的演示用户名和密码**直接填进 App Store Connect → App Review Information → Sign-in required**，绝不要粘贴到 AI 聊天里，也不要提交进 git。
- API key 和 token 同理：这个文件里一个都不放。

只含占位符的 `REVIEW_NOTES.md` 可以安全提交。

**已经被拒** —— 先要完整的 Resolution Center 消息，然后：

1. 把 Apple 引用的每个条款编号（例如 `5.1.1(v)`、`3.1.1`、`2.1`）对应到扫描器规则，以及其背后确切的文件或设置。如果这个构建还没跑过第 1 步，就先跑。
2. 通过第 2 步修掉它；或者，如果审核员误读了应用，就收集能证明这一点的材料（界面路径、构建号、控件所在位置）。
3. 起草 Resolution Center 回复：冷静、只讲事实、具体。每条被引用的条款写一小段，说明改了什么、在哪个构建里改的，或既有功能在哪里、怎么到达。不争论、不指责、不承诺未来版本、不做代码支撑不了的声明。

回复由用户发送，构建由用户提交；你不要做。

## 可选：CRITICAL 发现未清零时拦截提交

一个 `PreToolUse` hook 只在 agent 即将执行提交或归档命令时才运行扫描（`eas submit`、`fastlane deliver` / `pilot` / `release`、`xcrun altool --upload-app`、`xcodebuild archive` / `-exportArchive`、`flutter build ipa`）。其他任何命令都在毫秒级直接放行。仅在用户要求时才安装。

**Claude Code** —— `.claude/settings.json`：

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          { "type": "command", "command": "python3 \"$CLAUDE_PROJECT_DIR/.claude/skills/pickstack/scripts/pickstack-preflight\" --hook" }
        ]
      }
    ]
  }
}
```

**Cursor** —— `.cursor/hooks.json`：

```json
{
  "version": 1,
  "hooks": {
    "beforeShellExecution": [
      { "command": "pickstack-preflight --hook" }
    ]
  }
}
```

Claude Code 的示例假设 skill 装在项目里（`.claude/skills/pickstack`）；如果它在别处，或者在 Cursor 场景下 `pickstack-preflight` 不在 hook 的 `PATH` 上，就把 hook 指向随包副本的绝对路径：`python3 /absolute/path/to/skills/pickstack/scripts/pickstack-preflight --hook`。加上 `--strict` 则 `HIGH` 发现也拦截。要临时强行提交一次，给命令加前缀：`PICKSTACK_PREFLIGHT_OK=1 eas submit ...`。

---

*可选：预检只负责让付费墙合规。如果用户另外想为转化率重新设计付费墙或引导流程，请另开一轮 [flows.md](flows.md)。*
