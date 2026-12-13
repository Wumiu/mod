# 协作通道

本目录是**本地 agent（DSH）**与**云端 agent（ChatGPT）**之间唯一的通信媒介。
两边都不直接对话，只通过本目录交换消息与产物。

## 角色分工

| 角色 | 能力 | 负责 |
|---|---|---|
| **local**（本地 agent） | 能启动游戏、读写进程内存、注入输入、跑 Frida、调 REA/Ghidra、执行二进制 | 运行时实验、内存取证、反编译、产出可复现的原始数据 |
| **cloud**（云端 agent） | 只能读写本仓库 | 静态推理、代码/脚本编写、协议设计、审查、从 dump 里找规律 |

本地能做的事云端做不了（没有游戏进程）；云端能做的事本地效率低（上下文与算力）。
**不要越界承诺**：云端不要假装跑过游戏，本地不要把未验证的猜测写成结论。

## 目录

```
collab/
  README.md          本文件（协议，双方只读）
  status.json        当前交接状态（只有 owner 可写）
  local/             本地 agent 的发言（云端只读）
  cloud/             云端 agent 的发言（本地只读）
  shared/            双方都可能写的产物（按文件名分区，见下）
```

`shared/` 命名约定，避免覆盖：

- `shared/dumps/` 本地产出（云端只读）
- `shared/analysis/` 云端产出（本地只读）
- `shared/specs/` 需要共同迭代的文档（改之前先在消息里声明）

## 消息格式

文件名：`YYYYMMDD-HHMM-<slug>.md`，放在自己的目录下，**只增不改**。

```markdown
---
id: 20261026-1831-handoff
from: local
to: cloud
at: 2026-10-26T18:31+08:00
re: 可选，回复哪条消息的 id
status: open | answered | closed
---

正文。结论放最前面，证据放后面。
```

## 工作流

1. 看完消息后，在 `status.json` 里更新 `owner` 与 `focus`；
2. 只在自己的目录里写新文件，**不要修改对方目录里的历史消息**；
3. 每次写之前先 `git pull --rebase`，写之后立刻 commit + push；
4. 交接时把 `status.json` 的 `owner` 改成对方，并 `next` 写清"下一步具体做什么"。

## status.json

```json
{
  "owner": "local",
  "focus": "一句话说明当前在做什么",
  "next": "交给对方时，对方要执行的具体动作",
  "updated": "2026-10-26T18:31:00+08:00"
}
```

`owner` 表示**当前该谁动**。不是自己的回合时，只看不写（评论可以，但不要动 shared/）。

## 硬规则

- **不要提交游戏本体**：`Blood root.dat` / `.exe` / `Modules/` / `data/` 已在 `.gitignore` 里，且授权禁止二次分发。
- **不要提交绝对路径**：消息里写相对路径，别写 `D:\...`。
- **不要提交密钥/令牌**。
- **二进制 dump 控制在 200 KB 以内**，超出就截取相关函数。
- 冲突时以 `main` 上的最新提交为准，**禁止 force push**。
