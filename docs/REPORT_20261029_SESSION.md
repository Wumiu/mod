# 2026-10-29 会话报告：多目标战斗闭环、出招同频、分图

本文是当天全部产出的汇总，按「已验证 / 未完成 / 已排除」三档归类。所有实机结论都标注了证据目录，离线结论单独注明。

---

## 一、多目标共享战斗闭环：✅ 实机通过（2 目标、单物种、资源 9）

### 做了什么

| 文件 | 改动 |
|---|---|
| `tools/role_trial_core.js` | 新增 `EncounterAuthority`：一条全局命中序列 + 一条 ack 跨多目标，每目标独立统计；新增 `reject()`——不属于本次战斗的怪**永不掉血**但序号照常消费，避免客户端单一 FIFO 被卡死。`active_key` 标量 → `active_keys` 数组；吸收提交改数组且目标必须在该数组内。 |
| `tools/native_role_trial.js` | 12 处标量迁移（`target`/`targetRecord()` → `targets`/`armedRecords()`）；伤害钩子改为观测**全部 armed 活体**（一次原生结算可能同时命中多只）；`control` 接受 `{targets:[...]}`；`snapshot` 输出 `active_keys`。 |
| `tools/native_absorption_trial.js` | `commit` 标量 → 按目标的 `Map`；客户端 `applied` 闩改成**每具尸体一个**；移除检测逐尸上报。 |
| `tools/run_original_role_trial.py` | `choose_targets` 按双方距离和排序下发最多 N 只；counts 增加 `rejects/deaths/corpses/absorption_*/enemy_attacks_replayed`；新增 `--max-targets`、`--client-npc-attacks`、`--enemy-attack-replay`。 |
| `tests/test_role_trial_core.cjs` | 迁到新 schema，补多目标用例（全局序列去重、未 arm 拒绝、每只只死一次、每尸一次吸收）。共 8 项。 |
| `tests/test_native_absorption_trial.cjs` | 迁到新 API，补「两具尸体各结算一次、各自上报移除」。共 3 项。 |

### 实机证据

**轮 1**（`_dev/role-trial/20261029-encounter-live-01`，1 只怪）：`commits=2, rejects=0`，吸收 1 次，两端 `owned_remaining=0`、`restored_groups/health=true`、`error=null`。

**轮 2**（`_dev/role-trial/20261029-encounter-live-02`，2 只交叉打）：

| 指标 | 值 | 含义 |
|---|---|---|
| `ack / commits / duplicates / rejects` | 12 / 12 / 11 / 0 | 11 次重传意图全被全局 ack 拦下，无二次伤害 |
| `perTarget` | 1804→8 次，1808→4 次 | 两只各自累计、互不串 |
| 死亡 / 尸体 | 各 4（两端各观测 2 只） | 两只都只死一次 |
| 吸收 | `commits=2 / applied=2 / removed=2` | 两具尸体各结算一次 |
| 清理 | `owned_remaining=0`、`restored_* = true`、`error=null` | 干净卸载 |

用户确认：交叉打各自同步、单只死亡不影响另一只、两具尸体先后都能吸、对已吸过的尸体再吸无反应。

**一处必须记住的事实**：用户澄清「吸收过后便不会再重复拿技能」。尸体层每具各结算一次（原生流程照走、仍给 +20 奖励），**技能层原版只授予一次**——属原版行为，不是去重缺口。

### 离线证据

- `Run-OfflineChecks.ps1` → passed=true：Python 242 项、JS 158 项、PowerShell 语法、启动器自检、资产哈希
- `_dev/role-trial/20261029-encounter-prepare-01/compile-check.json`：两端脚本在隐藏 x86 助手中编译通过（124845 字节，未执行，game_calls=0）

报告：`docs/EXPERIMENT_20261029_ENCOUNTER.md`

---

## 二、拘束特效跨端显示：⏸ 导出通、渲染不通

- 敌人束缚链：`782 → OI 899 束縛魔法 → OI 900 束縛魔法グラ`；玩家技能链：`782(flag30) → 1410 → 1411`
- `EFFECT_TYPES` 原本只收 1410/1411，已加 **900**（899 是逻辑对象、无图形，故意不加）
- 实机第三轮 `20261029-bind-live-01`：**两端都导出过 oi=900** → 同步链路成功；但用户目视「角色身上无特效」→ 问题在**显示副本的渲染**（900 可能依赖父对象 899 的动画状态）
- 用户决定暂时跳过

---

## 三、敌人出招同频：⏸ 捕获与协议成立，重放被组形态挡住

完整证据链见 `docs/EXPERIMENT_20261029_ENEMY_ATTACK_SYNC.md`，要点：

- **成立**：`rh+0xe0` 事件游标取组偏移 + 创建钩子取模板 → 快照 `attacks` 下发；48 次出招被准确捕获，用户确认「同频出招是出了」
- **失败**：事件域执行器只接受「1 条件叶子组」（`host_attack_trial_profile.py:64-76` 判据为 `len(conditions)==1 and oi==703 and opcode in (-24,-25)`），而敌人攻击组是 `[(65535,-43),(782,-8),(782,-24)]` + 8 动作——**形态不兼容**
- **已排除**：绑定不足（绑全 781/782/122/937/748 仍失败）、客机上下文差异（主机同套域同样失败）、屏蔽越界（只喂 6 个组仍失败）
- **失败非致命**：只上报 `trial_enemy_attack_failed` 并退役重放，不再中止试炼
- 功能在 `--enemy-attack-replay` 后，**默认关闭**

---

## 四、分图：🟡 机制打通，实机未完成

### 做了什么

| 改动 | 说明 |
|---|---|
| `run_original_role_trial.py` | 删掉「两端必须同资源」的硬性报错，改为打印 `resource_relation` |
| `role_trial_core.js` | `resource` 从「必须等于本端」放宽为合法帧号；**跨图包只校验身份/姿态/角色，其余视为不透明**并由 `syncPeer` 丢弃 |
| `native_role_trial.js` | `syncPeer` 在 `peer.resource!==CONFIG.frame_resource` 时直接返回（不摆幽灵、不结算） |
| `tools/run_trial_sessions.py`（新增） | 会话循环：切图结束一局后自动用新地图重开；对「地图还在加载」的瞬态错误重试 25 次 × 2 秒 |

### 已验证

- **分图预检成功**：`resource_relation shared=false, host=10, client=9`，两端各自 `preflight_ready`
- **切图跟随验证**：`session_end(travel) → travel_followed → session_start(attempt 2)` 链路成立（`20261029-travel-follow-01/02/03`）
- **分图判据**：`choose_targets` 要求双方都绑定同一只怪，分图时自然返回空 → 不 arm，各自独立玩

### 未完成

1. **分图实机稳定运行未确认**：多次尝试都停在「一端在过场/加载中，`current()` 不成立、静默无状态」；`20261029-split-live-*` 均未取得两端同时有心跳的完整会话
2. **合流**：设计上不需要额外逻辑（切图即重开一局，同图时自然恢复共享战斗），但**未实测**
3. **死亡/吸收仍只在资源 9**：`death_profile()` 里 `if resource!=9: raise`，那 4 个组在每张图编号不同，需改成按签名搜索（如「往全局 351 加 20 的组」）并逐图实机验证
4. **资源 14 出生标记为 0**，该图无法 arm 任何怪

---

## 五、环境教训（会坑到下一个接手的人）

1. **上一轮没停就开新一轮** → `verify_native_profile` 报 `live native function differs from pinned image: create`。不是资产损坏，是 Frida 钩子还在。必须先 `{"phase":"stop"}`、等 `result.json` 出现，再开下一轮。
2. **不要在启动命令后接 `| head`**：管道提前关闭会杀掉试炼进程（本次因此损失一局）。
3. 共享阶段只能 arm 一次（`control` 拒绝二次下发），多目标必须在切共享前就位。
4. `deaths`/`corpses` 计数是「两端各观测一次」，一只怪记 2 次。
5. 分图时预检要扫两张图，耗时可达 1–2 分钟，不要误判为卡死。

---

## 六、当前代码状态

- 已验证功能不受任何未完成项影响；`--enemy-attack-replay` 默认关闭
- 分图改动已生效且向后兼容（同图时的行为与之前一致）
- 离线：`Run-OfflineChecks.ps1` 全绿；`tests/test_role_trial_core.cjs` 8 项、`test_native_absorption_trial.cjs` 3 项
