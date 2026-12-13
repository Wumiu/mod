# Kimi 交接：Blood Root 双人联机 MOD

> 交接对象是下一个 coding agent（Kimi），不是最终用户。
> 先读本文件，再按“下一步”执行；不要把离线测试说成实机通过。

## 0. 项目与硬约束

- 工作目录：`D:\game2\blood root\mod`
- 游戏：Clickteam Fusion 2.5、x86、`Blood root.exe`；DAT 为 `Blood root.dat`。
- Python：`py -3.10`；Node 测试用 `node --test`。
- 用户硬约束：
  - **AI 不启动、不注入、不操控、不截图游戏**；只能做离线实现、只读预检、编译/单元测试。
  - **禁止 Git 操作/提交/上传**。
  - **禁止修改** EXE、DAT、`Modules/`、真实 `.sav`。
  - 实机验收只能由用户手动完成；离线通过 != 实机通过。

当前目标（active）：完成七批离线交付，全部完成前不向用户汇报。
七批：统一事件/时间线、严格战斗代次、未确认操作对账、正式会合屏障、长期地图/实体账本、逐类能力/单一 HP 减半、双人持久化/地图权属。

## 1. 当前证据（先核对，不要只信叙述）

- 最新全量离线：`_dev/verification/offline-20261029-124418-429709/result.json`
  - `passed=true`
  - Python 420 项（1 跳过）
  - JS 216 项
  - 语法/启动器自检/资产哈希/自有 x86 助手通过
- 源码只编译未执行：`_dev/verification/seven-batch-final-compile-20261029.json`
  - bytecode 686,091 字节
  - `executed=false`、`game_calls=0`
- 证据约定：`game_launched=false`、`game_instrumented=false`、`game_input_sent=false`。
- 七批内部状态表：`docs/SEVEN_BATCH_OFFLINE.md`
- 验收清单：`docs/ACCEPTANCE_ROUND23.md`
- 长期记录：`docs/LOCAL_PROGRESS.md`

如果代码又改了，**必须重新跑全量**，并更新上述证据路径；不要沿用旧结果。

## 2. 运行链路

正常入口：

```text
Start-Coop.vbs  (无终端，绕过 PowerShell 执行策略)
  -> Start-Coop.ps1
  -> tools/coop_launcher.py
  -> tools/run_original_role_trial.py
  -> Frida scripts: tools/native_role_trial.js
```

- `Start-Coop.ps1` 不能直接双击；`.vbs` 才是正常入口，`.cmd` 是备用。
- 启动器自动写 `control.json`；用户无需手改。
- 启动失败看 `_dev/launcher-start.log`。
- 旧入口已闸门禁用：`Start-LocalP2*`、`Start-NativeCoopTest`、`campaign_session.py`、`native_character.py` 不要与新入口同时运行。

## 3. 七个批次的真实状态

### 1) 统一事件与时间线：离线模块 + 部分接线

- `coop/event_log.py`：`TrialEventLog`，字段 `event_index/wall_time/monotonic_time/session_id/source/role/kind/resource/local_epoch/peer_epoch/combat_generation/world_revision/payload`；普通 flush，关键事件 fsync；写失败标记 `evidence_incomplete`；`summarize_file` 生成 timeline/summary。
- `tools/run_original_role_trial.py`：preflight 前创建 `events.jsonl`，原生/协调器关键事件写入；结束写 `summary.json`。
- 测试：`tests/test_event_log.py`（3 项）。
- **缺口**：协调器所有 print 尚未全部走统一入口；launcher/Popen 卡死、子进程提前退出等边缘事件未全覆盖。

### 2) 严格战斗代次：状态机 + 运行时拆分

- `coop/combat_epoch.py`：
  - 状态：CLOSED / SYNCING / OPEN / DEGRADED。
  - 完整 key：session/resource/host_epoch/client_epoch/combat_generation；channel hit/attack；sequence 从 0。
  - `snapshot_ready -> bindings_ready -> snapshot_applied -> acknowledge -> open`；未完成不能 open；旧代次/重复/乱序拒绝。
- `tools/native_role_trial.js`：
  - 拆成 `peer_known`、`peer_visible`、`combat_open`。
  - `accept()` 只设置 known/visible，不开放战斗。
  - `presence(true)` 只恢复 known/visible；只有协调器 `combat({open,generation})` 才开放。
  - `combat_generation` 已进入 snapshot/命中/敌弹。
  - 删除了 `attackSequence=peer_ack` 回退；代次内从 0。
- **缺口**：ack 仍以整数 `enemy_attack_ack` 为主，没有全部改成带完整 key 的 receipt。

### 3) 未确认操作对账：模块 + 部分运行时

- `coop/reconciliation.py`：
  - outcomes：`awaiting_reconciliation / committed / rejected / cancelled / superseded_by_snapshot`。
  - `finalize()` 有 awaiting 就不能 complete；没有静默删除。
- `native_role_trial.js`：
  - presence 丢失/战斗关闭/新代次打开时，把 `pendingHits/attackOutbox` 移入 `reconciledHits/reconciledAttacks`。
  - `complete` 带 `reconciliation_unresolved`。
- 测试：`tests/test_reconciliation.py`（5 项）。
- **缺口**：还没有逐条 receipt 与主机世界快照对账；模块未完全替代运行时数组。

### 4) 正式会合屏障：已接一版

- `coop/rendezvous.py` 使用 `WorldLedger` + `CombatEpoch`：
  - host ledger 快照 -> checksum/world_revision/population_epoch -> binding -> apply -> ack -> open。
- `run_original_role_trial.py`：
  - 每个 resource 维护长期 `WorldLedger`（`ledgers`/`ledger_ids`）。
  - `open_combat()`：从 host latest 敌人同步 ledger，生成 entities/checksum，向两端发 `worldSnapshot`；两端在游戏线程应用并回 `trial_snapshot_applied`（含 bound slot/creation_id）；协调器收到两端 ack 才 `CombatEpoch.open()` 并发 `combat_open`。
- `native_role_trial.js`：
  - `worldSnapshot` 只缓存命令；tick 在游戏线程应用 HP/位置/phase，失败发 `trial_snapshot_failed`。
  - client 的 `combat(open)` 必须有匹配的 `snapshotApplied`。
- 测试：`tests/test_rendezvous.py`（2 项）、`tests/test_combat_epoch.py`（5 项）、`tests/test_continuous_role_session.py`（6 次切图 + barrier open）。
- **缺口**：快照目前主要是 host 敌人的 HP/位置/phase，不是完整世界对象/掉落/门/奖励；population epoch 仍是 1，雕像/原版刷新入口未接。

### 5) 长期地图/实体账本：模块 + 部分运行时

- `coop/world_ledger.py`：
  - `entity_id = world/map/population_epoch/spawn_source/spawn_generation`。
  - 静态 `placement_source`、动态 `dynamic_source`。
  - register/observe/damage/death/corpse/absorb/remove/checkpoint/restore/refresh。
  - `damage` 固定 `factor=1`；显式 refresh 才加 population epoch。
- `run_original_role_trial.py`：每个 resource 一个 ledger，跨 Frida 生命周期保留；屏障 snapshot 由 ledger 生成。
- 测试：`tests/test_world_ledger.py`（6 项）。
- **缺口**：雕像/原版刷新接线、动态出生的父实体/事件点/序号、真实地图 owner 未接。

### 6) 逐类能力/单一 HP 减半：模块 + 现有运行时

- `coop/family_policy.py`：
  - 能力表：binding/movement/damage/attacks/death/corpse/absorption/rewards/phases/snapshot_restore。
  - lethal 必须全部 required true；`settle_damage` 只允许 factor=1，伤害减半一次。
  - phase heal 绕过减半；Boss max 用有效 HP。
- 运行时仍用 `RoleTrialCore.normalize()` 做伤害减半；没有启用 `hp_plan.py` 或 `EnemyLifecycle.factor=2`。
- 测试：`tests/test_family_policy.py`（5 项）。
- **缺口**：能力表还没有逐家族驱动当前生成/致死开关；仍以 OI781 验证路径为主。

### 7) 双人持久化/地图权属：离线模块，未接真实运行时

- `coop/persistence.py`：
  - 双 Profile 字段；world_id 绑定 build/save_slot/coop_world。
  - 换槽拒绝旧 sidecar。
  - reward `reward_id+command_id+receipt`、背包指纹、reconcile。
  - journal prepare/recover；`MapOwnership` freeze/snapshot/handoff/dormant。
- 测试：`tests/test_persistence.py`（5 项）。
- **缺口（最大）**：真实原生背包/技能/装备档案、奖励 fingerprint、地图 owner 交接入口都未接；当前运行时不写真实 ProfileBundle。

## 4. 关键文件地图

### 入口/协调器
- `tools/run_original_role_trial.py`：preflight、TCP、Frida attach、每 resource lifetime、presence、ledger、barrier、events、cleanup。
- `tools/coop_launcher.py`：无终端启动器、检测 PID、start/shared/stop、启动失败日志。
- `tools/trial_launcher_model.py`：纯命令/控制/状态/清理决策。
- `tools/entry_gate.py`：旧入口闸门。
- `coop/cleanup.py`：清理门禁/故障注入。

### 原生 trial
- `tools/native_role_trial.js`：主 trial；状态拆分、worldSnapshot、combat gate、命中/敌弹、reconciliation、guide、cleanup。
- `tools/role_trial_core.js`：协议校验、EncounterAuthority、伤害 normalize；现在含 `combat_generation`。
- `tools/native_dual_target.js` / `native_enemy_targeting.js`：双目标 gate；`pause()` 用于离图。
- `tools/native_replica_guide.js` / `guide_core.js`：OI1454 箭头 + OI991 距离。

### 七个批次的模块
- `coop/event_log.py`
- `coop/combat_epoch.py`
- `coop/reconciliation.py`
- `coop/rendezvous.py`
- `coop/world_ledger.py`
- `coop/family_policy.py`
- `coop/persistence.py`

### 测试
- `tests/test_event_log.py`
- `tests/test_combat_epoch.py`
- `tests/test_reconciliation.py`
- `tests/test_rendezvous.py`
- `tests/test_world_ledger.py`
- `tests/test_family_policy.py`
- `tests/test_persistence.py`
- `tests/test_continuous_role_session.py`（真实 TCP + 合成 native adapter，6 次切图/barrier）
- `tests/test_native_presence.cjs`（三状态、snapshot apply、queue drop）
- `tests/test_native_peer_travel.cjs`（epoch/旧包/序号）

## 5. 常用命令

```powershell
cd 'D:\game2\blood root\mod'

# 全量离线（改代码后必须跑）
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Run-OfflineChecks.ps1 -VerifyAbi

# Python 单测
py -3.10 -m unittest tests.test_continuous_role_session -v

# JS 单测
node --test tests/test_native_presence.cjs tests/test_native_peer_travel.cjs

# 源码只编译（需要构造 source；参考 tools/run_original_role_trial.py 的 files 拼装）
py -3.10 tools/verify_collision_abi.py --output <out.json> --compile-source <source.js>
```

## 6. 重要坑

1. 旧 launcher 进程不会热加载 Python 代码；改完必须关闭旧窗口，重新 `Start-Coop.vbs`。
2. `Start-Coop.ps1` 不能直接双击；用 `Start-Coop.vbs`，无终端。
3. 不要同时注入 `native_role_trial` 和 `native_actor_combat.js` 的 `0x1e1a0` hook，否则伤害会二次减半。
4. 不要同时开旧入口；`entry_gate` 会拒绝。
5. `--enemy-attack-replay` 与 `--client-npc-attacks` 互斥。
6. `TRAVEL_RETRY_SECONDS=0.25`；旧文档写 2 秒，以代码为准。
7. `worldSnapshot` 若 client `recordFor` 找不到实体，会 `trial_snapshot_failed`，屏障重试；不要放宽成猜目标。
8. 测试里的 vm context 需要同时给 `combatOpen/combatGeneration/peerKnown/peerVisible/reconciledHits` 等变量，否则是测试夹具问题，不是运行时问题。
9. Windows 下事件文件/临时目录可能被打开占用；测试失败后临时目录清理报 PermissionError 时先看测试是否已失败。
10. 没有用户明确允许，不要启动/注入/截图游戏。

## 7. 建议的下一步（按优先级）

1. **先跑全量**，确认当前 124418 证据仍对应代码；任何改动后更新证据路径。
2. 完成第 7 批真实接线：从原生角色读取背包/技能/装备，填 `ProfileBundle` 或 `PersistenceCoordinator`；奖励 receipt 绑定真实背包指纹；地图 owner 交接。
3. 完成第 1 批：把 launcher/Popen/preflight 卡死/子进程提前退出全部纳入 `events.jsonl`；协调器 print 统一走 `emit_event`。
4. 第 2/3 批：把 `enemy_attack_ack`、命中 receipt 改成完整 key；`reconciliation.py` 真正接管 JS 数组，与 host snapshot 对账。
5. 第 6 批：用 `family_policy` 逐家族 gate 当前 trial；未满足能力的家族保持非致死。
6. 第 5 批：接雕像/原版刷新 -> population_epoch；动态出生父/事件/序号。
7. 最后才让用户实机验收；验收按 `docs/ACCEPTANCE_ROUND23.md`，AI 不操作游戏。

## 8. 交接验收标准

Kimi 接手后至少做到：

- 能解释 `peer_known/peer_visible/combat_open` 和 `combat_generation` 的区别。
- 能在不启动游戏的情况下跑全量离线并给出证据路径。
- 不会把“离线通过”写成“实机通过”。
- 不会为了消灭 overflow 单纯扩大队列。
- 不会在屏障未完成时开放 `combat_open`。
- 不会启用 `EnemyLifecycle.factor=2` 或 `hp_plan` 源头翻倍。
- 不会绕过 `entry_gate` 或同时跑旧入口。
