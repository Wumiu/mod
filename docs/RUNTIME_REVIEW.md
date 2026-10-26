# 运行时观测独立复核

本轮目标是找出可以支撑真实联机的事实，先纠正观测，再选择注入与同步路径。
本文没有把 SDK 布局等同于游戏当前二进制的布局。Windows 真机复核待本地 harness 回传。

## 源码证据

来源为 Clickteam 官方 Windows SDK，固定到提交
[`484e4a5be1864df60767b9062c68b1ad5f48e7ad`](https://github.com/ClickteamLLC/windows/blob/484e4a5be1864df60767b9062c68b1ad5f48e7ad/Inc/Cncf.h)。
没有将第三方 SDK 源码或游戏文件复制进本仓库。

| 项目 | SDK 可证实的内容 | 对工程的影响 |
|---|---|---|
| OC / OCValues | OC 存放公共配置，ocValues 是其内部偏移；OCValues 含初始化整数数组 | 旧 baseline 中的 vals 不能作为运行时 HP 证据 |
| rVal | build >=243 的 rVal 首字段是 CValue* rvpValues；旧版内联 long 数组已标为 obsolete | 应定位实例的 rVal，不能把值区当作无类型 long 数组 |
| hoOffsetValue | headerObject 含指向实例数值结构的偏移 | 无需通过对象总长度猜 rVal 位置，但仍需本地验证该字段 |
| CValue | UINT type、UINT paddle、8 字节 union；整数 0、字符串 1、double 2 | 32 位候选步长 16；需要类型解码并拒绝损坏记录 |
| hoCreationId | headerObject 含 16 位创建编号 | 地址和槽位都不足以识别对象生命周期；创建编号也可能回绕 |
| hoHFII / hoOi | 都是 short，headerObject 使用 pack(2) | 按该 SDK 的 32 位指针计算，hoCommon=0x44、hoX=0x4C，与历史观测一致；没有“整体差 4 字节”的依据 |

候选字段偏移：`hoNumber=0`、`hoAdRunHeader=8`、`hoOi=0x12`、`hoType=0x18`、
`hoCreationId=0x1A`、`hoCommon=0x44`、`hoX=0x4C`、`hoY=0x54`、
`hoFlags=0x7C`、`hoOffsetValue=0x80`。这些候选不构成可部署的写入地址。

## 现有脚本中的问题

1. `game_state.py` 限制 `hoNumber <300`、候选组最多 400 个，甚至根据连续稠密编号评分。
   这与历史记录“2126 个对象，编号覆盖 0..2109”相矛盾。新扫描器允许非负 signed-short 槽位，
   不要求编号连续，且对多个 RunHeader 候选拒绝擅自择一。
2. 旧扫描器把坐标视为 uint32 后再与负数比较，且排除 2 GiB 以上指针。新扫描器不靠坐标范围
   认定对象，解析坐标时使用 signed int32，覆盖完整 32 位用户地址范围内的合理指针。
3. 旧 `baseline_diff.py` 按地址匹配；同槽位、同类型被复用也能制造假“受伤”。新比较器同时检查
   地址、槽位、创建编号、OI、RunHeader，并拒绝可观测到的帧切换或循环计数重置。
4. 旧地图指纹包含对象数量、尺寸、分配槽位，会随生成/销毁发生变化；关卡尺寸也不唯一。
   两者都不能直接作为跨机器的网络地图 ID。
5. 旧 `player_proxy` 混合特定大小的对象求中位数，不能证明找到了可独立控制的玩家实体。
6. 旧 WinAPI 包装未声明 HANDLE/指针返回类型，且读取时同时请求写权限。新采样器独立使用
   显式签名与只读句柄，不依赖这些旧调用。

旧脚本保留作为历史实验入口。新开发不从旧 vals、玩家代理或地图指纹直接推导同步状态。

## 新工具输出的含义

`capture_evidence.py` 只读取目标进程，记录 EXE/DLL 哈希、加载基址、进程创建时间、
RunHeader 候选、帧字段、对象头和实例值候选。每次对象读取前后检查身份、销毁标志、数值区指针，
发现变化则丢弃。OC 初始值单独保存，绝不回退为实例值。字符串仅记录指针，不解引用。

这些检查只能拒绝部分竞态，**不是原子快照**。运行中的对象值仍可能在两个读取之间改变。
扫描是当前可读页上的启发式观测，不保证枚举所有对象。尚未验证的布局输出
`layout_verified_in_game=false`；无法解释的数据保留为 unavailable，不强行当作零。

同一采样序列记录局部 frame_epoch：帧指针/尺寸变化或循环计数倒退会切分 epoch。
循环计数偏移本身也是 SDK 候选；采样间发生后又恢复的变化不一定能检测到。
局部帧指针不是地图身份，16 位创建编号不是永久实体 ID。
未来联网层必须使用受控生命周期钩子分配的单调网络 ID，而不能发送内存地址作为对象 ID。

## 当前验证范围

跨平台合成内存与 CLI 回放测试覆盖：高编号/负坐标/高地址、块边界、不可读页、OC 与实例值分离、
CValue 类型与损坏数据、销毁/复用竞态、同尺寸异帧与循环重置。
这些测试验证工具逻辑，不证明游戏中的偏移正确，不证明血量定位，不证明多人玩法可用。

下一份证据须来自 [本地任务 001](../collaboration/tasks/001-runtime-layout.md)。
