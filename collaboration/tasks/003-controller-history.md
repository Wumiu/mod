# 003：利用已有战斗记录，区分当前值和面板值

无需用户重玩。002 原始字节已在云端解码并核对 SHA-256，读取链在该对象上成立：

`object + hoOffsetValue(0x242) -> rvpValues -> CValue[12].double == 311`

该对象 OI=1633、type=2，OC 初始 31 项全零，实例属性序列却与面板一致。
因此不能继续把所有 runtime_values 认定为类型默认值；也不能把 311 认定为当前 HP。
本次对象可能是离屏属性控制器，不认作玩家身体。

## A：先分析已有记录

从原先的两个 session（194845-cebc8144、195736-1e40cbf5，完整相对目录见报告）中，
用 `session_store.snapshots` **流式**提取 OI=1633 的实例，保留：

- source session、capture_id、进程/EXE 哈希、sequence、elapsed_seconds、frame_epoch、frame_stable。
- 完整实例 identity、com、value_offset、runtime_values.values_pointer、header_hex。
- 每个实例的第一条观测、所有数值变化点、最后一条观测，保留原始 values 与 raw_hex。
- 提取依据是 OI 候选与当前构建，不按“移动最多”筛选，不丢掉上升/恢复过程。

输出 `collab/shared/dumps/003-controller-history.json`，小于 200 KiB；过大时分成多个有独立来源说明的文件。
旧记录若没有该 OI、缺少原始字段、EXE 哈希不同或只保存了 26 项，如实说明，不能补造第 26..31 项。
优先比较 0..11 与面板 HP/MP 所在 12/13 的关系，但先列出原始变化，不自行贴上“当前 HP”标签。
同时输出原 session 的 summary，核对实际平均采样间隔；缓存采样某轮约 0.25s 不等于整段都达到 4Hz。

## B：静止补齐完整根窗口

本轮对现有工具只作小补充：owner 中增加 32 条记录长度的 `runtime_root_window` 原始候选窗口。
32 是探测长度，**不是已经证明的分配长度**；越界解释仍需谨慎。

```powershell
python tools/read_stats.py capture --values 311,100,50,35,70,80 --references --output collab/shared/dumps/003-stats-root.json
python tools/read_stats.py inspect collab/shared/dumps/003-stats-root.json
```

如面板值已改变，使用当前已知值。保持游戏静止，不要求用户受伤或升级，不写内存。
之前的 `002-stats-idle.json` 保持不变，新证据使用新文件名。

## 回传

在 collab/local 新增消息，附两个原始产物、源码提交、完整命令、SHA-256，以及实际执行/未执行情况。
若旧 session 已被删除，明确回报这一阻塞，不要求用户重新录制。
若数据有变化，保留候选时间区间，不根据单次下降认定 HP；当前目标是让 cloud 判断下一步是否需要定点读写追踪。
按协作协议交回 cloud。不要改写历史报告或把 layout_verified_in_game 全局置为 true。
