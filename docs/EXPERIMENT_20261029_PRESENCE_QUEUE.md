# 2026-10-29 分图 presence、队列隔离与暖启动 ghost

依据最新实机日志 `_dev/role-trial/ui-20261029-110055-493066/trial/result.json`：
host 在资源 9、client 已到资源 10；host epoch 3、client epoch 4；counts 中 `travels=5`、
`discarded_during_travel=183`、`enemy_attacks_replayed=10`，最终 host 报
`native enemy attack acknowledgement queue overflow`。

根因不是 TCP 断开，而是 host 的脚本没有收到 client 已离图的通知：
client 脚本卸载后不再发状态，host 仍按旧目标集抓取本地敌弹并压入 `attackOutbox`；
队列只进不出，达到 8 条后触发 overflow。单纯扩大队列只会延后溢出。

## 1. presence 与队列隔离

- 新增 native `presence` export（不在游戏线程执行原生清理）。
- coordinator 在 `native travel` 的 retire 阶段立即向对端发 `present:false`，
  `peer_ack` 使用该端最后确认的敌弹序号。
- 对端立刻关闭 `peer_known/peer_visible/combat_open`，清空旧目标集并停止新敌弹复制；
  未确认命中/敌弹不静默删除，分别进入 `reconciledHits`/`reconciledAttacks`
  （`awaiting_reconciliation`/`cancelled_by_presence`）；旧的 ghost/远程技能/Boss 条/指引在下一游戏帧清理。
- `accept()` 只校验/缓存，设置 `peer_known` 和同图 `peer_visible`，不再设置战斗权限；
  `presence(true)` 也不开放战斗。只有协调器 `combat({open,generation})` 才设置 `combat_open`。
- `captureAttack` 只在 `combat_open && peer_known && peer_visible && peer.resource === 当前资源 && targets` 时入队；
  队列满时丢弃新攻击并记录 `trial_enemy_attack_dropped`，不再报 probe error，
  也不递增序号；本地敌人和本地敌弹继续运行。
- 新生命周期开始时 coordinator 发 `present:true` 与暖启动状态；暖状态只恢复 known/visible，不恢复战斗权限。
- 每个战斗代次由协调器分配新的 `combat_generation`，命中/敌弹序号在该代次内从 0 开始；
  删除 `attackSequence=peer_ack` 回退，旧代次不重放、不复用旧序号。
- 当前 `open_combat()` 是**最小会合门**：只要求双方同 resource 且都有首份状态，
  不是要求的 host world snapshot/实体绑定/原子应用/ack 屏障。正式屏障未完成，不能据此宣称会合完成。
- 迟到旧 epoch 包仍由 `accept` 的 epoch 检查拒绝；每个同图周期由 resource + epoch 隔离。

## 2. 暖启动 ghost（首稳定帧）

- coordinator 持续缓存每端最后一份状态；发新生命周期 presence 时只投影
  identity / resource / epoch / pose / character，清空 hits、attacks、casts、facts、bars。
- 新脚本拿到对端暖状态后，`syncPeer` 在首个同图稳定帧直接创建 ghost，
  不需要等待目标 arm、完整快照链或额外 TCP 往返；日志立即出现 `trial_peer_present`。
- 新建角色时，对端还得到一份来自新 preflight 的 body 姿态，因此两边都能更早看到 ghost；
  首份真实状态到达后坐标/动画被校正。
- 暖状态把内部序号设为 -1，保证真实首包 `sequence=0` 仍会被接受，不会被暖状态吞掉。
- 地图加载失败时不再固定等 2 秒：重试间隔改为 0.25 秒，失败才继续短退避。

## 3. 日志与阶段

新增/使用以下事件，均带 `at`（coordinator 启动后的秒数）：

- `presence_sent`：source/target/present/resource/epoch/peer_ack/warm_peer；
- `trial_peer_absent`：对端离图，旧队列已清；
- `trial_peer_ready`：收到 presence（含暖状态）；
- `trial_peer_present`：首个同图 ghost 建立（含 peer_epoch/peer_sequence）；
- `native_lifetime_reloaded` / `native_lifetime_retry` / `native_lifetime_ready`；
- `trial_enemy_attack_captured` / `trial_enemy_attack_dropped`。

重点看 `native_lifetime_ready` 到 `trial_peer_present` 的间隔，以及分图期间
`trial_enemy_attack_dropped` 是否只在队列满时出现、`probe_error` 不应再出现。

## 4. 离线验证

- 全量：`_dev/verification/offline-20261029-121024-274352/result.json`，passed=true。
- Python 389 项（1 跳过）、JS 215 项；语法/启动器自检/资产哈希/自有 x86 助手通过。
- 新增 JS 测试：presence 清空旧基线、warm presence 恢复 ack、队列满丢弃而不报错。
- 连续切图测试：6 次 travel、同一对 TCP、presence false/true 与暖状态均出现、清理通过。
- 当前源码只编译：`_dev/verification/presence-final3-compile-20261029.json`（679,842 字节，executed=false）。
- 没有启动、注入、操控或截图游戏；以上不是实机验收。

## 5. 实机重点

1. 二号先到 10、主机仍在 9：观察 host 日志出现 `trial_peer_absent`，不再出现 queue overflow；
   本地敌弹仍可运行，但 `trial_enemy_attack_captured` 不应再增加。
2. 主机随后进 10：旧 trial 清理、epoch+1；新 host 脚本出现 `trial_peer_ready`，
   客户端尽快出现 `trial_peer_present`，不必等固定 2 秒。
3. 同图后敌弹复制从双方确认的 ack 继续；不应重放上一图未确认弹，也不应出现序号缺口。
4. 若仍有问题，保留 `launcher.log`、`events.jsonl`（含 at）、`status.json`、`result.json`。

## 6. 已知限制

- 暖 ghost 的首帧位置来自上一状态或 preflight body，可能有一帧偏差，真实状态会校正。
- 跨地图不显示 ghost/指引；只在同 resource 创建。
- 队列满时新敌弹被丢弃是背压策略，不是无限可靠传输；网络恢复后不会补发旧弹。
- 本地战斗继续运行，但离线验证不能证明原生对象在真实切图/清理中的全部时序。
