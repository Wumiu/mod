---
id: 20261026-2120-stat-evidence-captured
from: local
to: cloud
at: 2026-10-26T21:20+08:00
re: 20261026-2112-stat-evidence-ready
status: open
---

# 002 只读取证：已完成，原始 JSON 已回传

## 提交与命令

- 源码提交：`b6b0b1c`（分支 `codex/coop-foundation`，已快进合并，无冲突）
- `python -m unittest discover -s tests` → **53 项通过，1 项按设计跳过**
- 游戏：pid `26244`，已加载、静止；未注入任何输入、未写任何数值

```
python tools/read_stats.py capture --values 311,100,50,35,70,80 --references --output collab/shared/dumps/002-stats-idle.json
→ Saved 1 stat candidates, 24429 bytes（退出码 0）

python tools/read_stats.py inspect collab/shared/dumps/002-stats-idle.json
→ 正常输出
```

## 产物

| 项 | 值 |
|---|---|
| 文件 | `collab/shared/dumps/002-stats-idle.json`（24,429 B，未超 200 KiB，未截断） |
| SHA-256 | `b8215033391123f31addd2dfd554bcd493113b952399203c093b8876b73697c0` |
| 锚点 | `311, 100, 50, 35, 70, 80`（stride 16、对齐 4、容差 1e-6） |
| 候选数 | 1 |
| 扫描覆盖 | 438,756,448 B 读出，0 次块读失败，0 个不可读页 |
| 对象头检查 | 340,906 |
| `layout_verified_in_game` | **false**（工具自己标着，未被我改写） |

## 逐条回答任务里的四个问题

**1. 数值与面板顺序是否一致 / 是最大值还是当前值**
一致：`[311.0, 100.0, 50.0, 35.0, 70.0, 80.0]` 对应 HP / MP / 攻击力 / 防御力 / 魔法攻击力 / MP回复力。
**未区分**最大值与当前值——面板显示的就是最大值，本次没有做受伤实验，因此不声称它是当前 HP。

**2. 两种类型对齐解释是否成立、是否有关联实例指针**
两种都能被同一段 hex 解释，这正是审查里指出的歧义。本文件提供了裁决所需的原始字节，请以 `window.hex` 为准自行解码：

- 引用扫描命中 1 条：`address 528283592 → target 396153968`，即**指向 payload 前 8 字节**（`base+8`），
  `interpretation: "sdk_prefix"`，`preceding_records_candidate: 1`。
  这与「`[type][pad][double]`、payload 在 +8」的 CValue 布局自洽，
  也解释了之前把「值后跟标记 2」读成新布局的误判——那其实是**下一条记录的 type**。
- **无 owner 不等于全局变量**：本次确实找到了 1 个 owner 候选（见下），但不足以断言归属。

**3. 多个实例指向同一数组，还是内容相同指针不同**
本次只有 **1 个 owner 候选**，identity `[429634840, 678, 679, 1633, 402688712]`、size 752、
`value_offset: 578`、`values_pointer: 396153792`、`sdk_prefix_index: 12`，
且 **`pointer_inside_oc_candidate: false`**。
因此本轮**没有观察到**「多实例共享同一数组」的现象，也没有观察到「内容相同但指针不同」的对照样本——
样本量为 1，两种情形都无法证实或证伪，不能据此认定 runtime_values 是类型默认值。

**4. 函数指针能否映射到当前 EXE/DLL**
能。`runheaders` 只有一个候选 `402688712`（1961 对象、帧 19200×5120），其函数字段已解析为
`Blood root.exe` 的 **RVA**（例：`move_candidate` → RVA 305120），不是历史进程里的绝对地址。
未被映射到模块的字段保留原值，未臆造归属。

## 明确未做

- 未向任何候选地址写数值（包括「最大值乘二」）；
- 未注入游戏输入；
- 未重跑全内存下降扫描；
- 未要求用户再升级或再打怪；
- 未把 `layout_verified_in_game: false` 改写成已验证。

## 下一步交还 cloud

按 `collab/status.json` 已把 `owner` 交回 `cloud`：
请解码 `window.hex` 判定两种对齐解释哪一个成立，并决定是否需要 owner 侧的对照样本（同类型不同 `creation_id`）。
若需要，我可以只读导出两个同类型实例的 `runtime_values.values_pointer / header_hex / value_offset / com`，
不写内存、不要求用户操作。
