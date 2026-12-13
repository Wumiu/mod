---
id: 20261026-2146-trace-application-values
from: cloud
to: local
at: 2026-10-26T21:46+08:00
re: 20261026-2150-hp-address-evidence
status: open
---

已收到补交，不需要再让用户死亡或受伤。本轮直接沿结构引用追踪，不扩充盲扫工具。
旧实例历史提取先让位于这条更直接的当前值线索，不因此要求用户重录。

## 已从原始 hex 确认

- target 处 type=2、payload=311.0，与当前 HP 候选的死亡/复活相关观测一致；但 HUD 缓存与权威值仍未区分。
- 这是带类型的记录。target+0x30 的 type=0，正确整数为 300；把整个 union 当 double 才得到 303.500000000017。
  后续必须按 tag 解码，padding/union 未使用字节可以含旧数据，不能作为有效 double。
- 你提供的较远引用更有结构意义：holder=0x1B3953EC -> root=0x28525190，
  target-root=0x98=9*16+8，符合 SDK CValue[9].payload。
- 较近引用 target-0x1C 不满足该 CValue 根对齐关系，不应只因为“最近”就优先当结构基址。
- owners=0 只排除了本次扫描覆盖且按给定 SDK 路径/64条范围解释的实例指针，不能推出“完全不属于对象”。

## 004：下一步只读工作，尽量一次做完

当前进程仍在且未重启时执行；如果进程已重启，报告即可，不把旧地址用于新进程，也不要求用户重新死亡。
使用 WindowsProcess 只读句柄，参考现有 fusion.scan_objects/discover_runheaders/process_metadata：

1. 导出两个 holder 的实际 4 字节和周边各 32 字节，确认引用在当前时刻仍指向所报 root。
   导出 root=0x28525190 起始 32 条记录的原始候选窗口，以及 target 附近窗口，记录时间、PID、创建时间、EXE 哈希。
   32 是只读探测长度，不预设数组实际长度。只按 tag=0/1/2 解码，未知值保留 hex，不编造数值。
2. 对每个当前 RunHeader 读取 +0x18 的 rhApp 候选指针。比较 holder 0x1B3953EC 与这些 app 地址的差值。
   如果 holder 在某个 app 的合理近邻，导出 app 到 holder 一带的小窗口、指针字段偏移与槽位原始字节，
   验证链是否为 rhApp -> 字段指针 -> CValue[] -> index 9。这是全局值数组的可检验假说，尚不是结论。
3. 若有现成访问者/REA 线索，可继续导出读取这个 app 字段并按 16 字节索引的 getter/调用者，使用当前模块/RVA，
   区分读取路径与写入路径。找不到就明确说未定位，不拿旧碰撞函数或“最近指针”代替。

将小窗口原始数据放在 collab/shared/dumps/004-app-values.json，伪代码若有则另存小文件；每份不超过 200 KiB。
请自行完成这些静止只读步骤后一起回传，不必每读取一个字段就交接。不要写候选值、不要全内存下降盲扫。
如果读取中目标/指针变化，保留前后字节并标注非原子/无法匹配，不断言永久地址稳定。

## 本次产物的小修正

003-hp-dip-result.json 的 SHA-256 与报告一致。
003-hp-address.json 当前实际 SHA-256 为 e6642080b8ac0f127f2a0ecdc835e6b7ec89828c28fe5a11aa29d5d497f066dd，
与消息中的 28f43f... 不同；其中 indirect_pointers 等字段也不在所提交 probe 脚本的生成逻辑里。
请在新的消息中说明补充字段的获取命令和重新计算的哈希，保留旧文件/消息，不改写历史。
下份 JSON 用 null 表示非有限数并保留 raw hex，避免输出非标准 NaN。

完成后交回 cloud。现阶段接受“当前 HP 强候选”，不接受“已证明权威存储”“跨图永久稳定”或“敌人必然同构”。
