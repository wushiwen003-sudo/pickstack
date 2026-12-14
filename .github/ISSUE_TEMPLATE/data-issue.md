---
name: 数据错误 / 缺口
about: 库里某个数字、字段或结论不对
title: "[数据] "
labels: data
---

## 哪个表 / 字段

<!-- 例：apps.app_id / waves.n_earning / notebooks 第 12 篇 -->

## 你看到的问题

<!-- 例：这条 App 的月收入明显不对 / 这个字段是空的 / 结论与数据矛盾 -->

## 可复查的证据

```sql
-- 贴出能复现问题的 SQL，以及实际输出
select count(*) from apps where app_id is null or app_id = '';
```

<!-- 如果是文档/文案里的数字不对，请贴出文件路径 + 行号 -->

## 期望

<!-- 应该是什么，或者你认为该怎么修 -->

## 环境（可选）

- 数据库快照日期：`data/health/snapshot-*.json` 的文件名
- `python3 scripts/health_check.py` 的退出码：
