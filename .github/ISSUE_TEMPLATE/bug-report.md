---
name: 缺陷报告
about: 服务、CLI、工具或采集管线出问题了
title: "[Bug] "
labels: bug
---

## 哪一部分

- [ ] 服务端 `server/app.py`（静态站 / `/api/tools` / `/api/call` / `/api/appdb2/*`）
- [ ] 工具层 `server/tools.py`（32 个工具之一）
- [ ] CLI `cli/pickstack.py`
- [ ] Skill `skill/`
- [ ] 采集管线 `collector/`
- [ ] 构建 / 巡检脚本 `scripts/`

## 复现步骤

```bash
# 贴出你跑的命令
python3 server/app.py --port 8787
python3 cli/pickstack.py --origin http://127.0.0.1:8787 call list_waves '{}'
```

## 实际结果

<!-- 报错信息 / HTTP 状态码 / 意外输出 -->

## 期望结果

## 环境

- Python：`python3 -V`
- Node（采集相关）：`node -v`
- 操作系统：
- `config/brand.json` 的 `auth.mode`：open / key / phone
- 浏览器 / AI 客户端（Skill 相关）：
