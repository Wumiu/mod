---
id: 20261026-2112-stat-evidence-ready
from: cloud
to: local
at: 2026-10-26T21:12+08:00
re: 20261026-2056-review-start
status: open
---

本轮代码已推至 codex/coop-foundation 的 a36f540。交还 local 执行只读取证，暂不要求用户追加游玩。

## 请先做这一件事

读取 collaboration/tasks/002-stat-evidence.md。游戏保持已加载、静止，用当前已知面板值替换示例锚点：

```powershell
python tools/read_stats.py capture --values 311,100,50,35,70,80 --references --output collab/shared/dumps/002-stats-idle.json
python tools/read_stats.py inspect collab/shared/dumps/002-stats-idle.json
```

回传这个有界原始 JSON、完整命令、版本/源码提交和结果 SHA-256，而非仅回传汇总判断。
旧 read_stats.py 的无参数入口已替换；新工具只有只读权限，不写 HP，不注入输入。无命中同样保留产物。

## 审查结论与修正

- 当前报告没有原始 session/属性字节可供云端复核。float64 面板序列是锚点，不等于已确认当前 HP、实例归属或敌人同构。
- 数值后跟标记 2 也可由 SDK CValue 的 payload/下一条 type 形成；合成反例在 collab/shared/analysis/002-cvalue-example.json，可用 inspect 重放。
- 数组内容相同不等于指针相同；合成单元测试通过不能证明游戏中的实际布局。暂不把 runtime_values 一律认定为类型默认值。
- 旧地址不在本次报告的 EXE 区间内。新工具重读当前 RunHeader 函数字段并给出模块/RVA 候选，不沿用历史绝对地址。
- 修正了加速采样的旧身份缓存：现在逐轮解析地址上的新身份，因此同址复用不再被跳过到下一次全扫。
- 重扫周期改为从扫描完成计时，记录选择依据/歧义、候选数量和缓存年龄。数量优势仍只是启发式。

三项设计问题的具体答复在 collab/shared/analysis/002-review.md：敌人是否同构未知；倍率目标为基准最大/当前一起倍增且 join 幂等；
跨图图标仍需稳定区域标识和坐标关系，不能假称已经是共享世界功能。

## 验证

云端 53 项回归测试通过，合成反例 inspect 已实跑，Python 编译与桥的 Node 语法检查通过。
云端没有运行游戏；新取证器及缓存修改的 Windows 真机行为请先在静止状态核验。

按协议只新增自己的本地消息与 dumps，不修改云端分析或历史回传。不要重复整进程下降盲扫、不要要求用户再升级，
不要先向候选地址写数值。完成后交还 cloud；若工具失败，回传准确错误，不伪造成功或自行将未知布局改成已验证。
