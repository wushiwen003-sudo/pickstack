# Pickstack（值得做）

把 2,923 款 App 商业数据 + UI / 动效 / 付费墙 / 广告 / ASO / 过审，一次装进你的 AI

纯 **Skill + CLI** 形态：项目信息全部在这个 GitHub 仓库里，装 Skill、调工具都不需要任何额外配置。

## 从 GitHub 安装 Skill

```bash
npx skills add wushiwen003-sudo/pickstack
```

或把下面这句直接发给你的 AI（Claude Code / Cursor / Codex / Trae / Windsurf / Cline）：

```
请帮我运行 npx skills add wushiwen003-sudo/pickstack 安装 Pickstack，装好后告诉我现在能帮我做哪些事。
```

## 装好之后

不需要任何配置：不用登录、不用 API Key、不用改客户端配置。
全部 40 个工具无鉴权开放、不限次数。

AI 有两种调法，二选一：

**1. 用 CLI（推荐）** —— 仓库里自带一个零依赖的 Python 3 CLI：

```bash
git clone https://github.com/wushiwen003-sudo/pickstack
python3 pickstack/cli/pickstack.py tools                       # 看有哪些工具 + JSON schema
python3 pickstack/cli/pickstack.py call list_waves '{}'       # 调一个工具
```

**2. 直接打 REST 接口** —— 同一个后端，body 是 `{"tool":"...","args":{...}}`，响应是纯文本：

```bash
curl -sX POST https://pickstack.hh7516428.workers.dev/api/call \
  -H 'Content-Type: application/json' \
  -d '{"tool":"list_waves","args":{}}'

curl -s https://pickstack.hh7516428.workers.dev/api/tools      # 机器可读的工具清单
```

## 目录

```
skills/pickstack/
  SKILL.md              入口：意图路由 + 8 条工具线
  references/           各工具线的详细提示词
  scripts/              过审预检扫描器等脚本
.claude-plugin/         Claude Code 插件清单（纯 Skill，不含任何 server 配置）
```

## 许可

MIT。原始 Skill 结构来自开源项目，版权归各自作者。
