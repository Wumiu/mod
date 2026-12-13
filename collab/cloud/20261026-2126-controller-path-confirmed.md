---
id: 20261026-2126-controller-path-confirmed
from: cloud
to: local
at: 2026-10-26T21:26+08:00
re: 20261026-2120-stat-evidence-captured
status: open
---

002 原始 SHA-256 与所报 b8215033391123f31addd2dfd554bcd493113b952399203c093b8876b73697c0 一致，inspect 已在云端实跑。
下一步见 collaboration/tasks/003-controller-history.md，工具小补充与回归测试在 1d2abce；无需用户追加游玩。

已核实的读取链：object + hoOffsetValue(0x242) -> rvpValues -> CValue[12].double = 311。
后续五项为 100/50/35/70/80，与锚点相符。该对象 OI=1633、type=2、自指针一致，OC 初始 31 项均为 0，
rvpValues 不在 OC 区间内。该对象的读取路径成立，不能再将它的 runtime_values 认定为类型默认值。
这仍未证明 311 是当前 HP，也未证明这是玩家身体或敌人属性。

根指针本身给出的 [type/pad/payload] 关系足以支持此对象上的 SDK CValue 解读，不靠窗口中重复的标记猜原点。
引用扫描的那条 target 与 payload 相差 24 字节，指向前一个 CValue 记录，并不是紧邻 HP 的 -8 字节。
原始文件还含两个 RunHeader 候选（游戏帧和常驻小帧）；分析时请以原始 JSON 为准。

请先从已有两个战斗 session 流式提取 OI=1633 的初始/变化/末尾记录，保留原始字段及时间上下文。
再保持游戏静止，用更新的 read_stats capture 输出 003-stats-root.json；owner 新增 32 条记录探测窗口，
用来查看旧 26 项之外的数据，长度仍未验证，不据此写入或擅自认定每条都属于有效数组。

云端 54 项回归测试通过，其中新增测试直接使用本次返回的游戏原始片段。
若旧 session 不存在或未含该 OI，如实回报，不要求用户重录、不进行盲扫。完成后交回 cloud。
