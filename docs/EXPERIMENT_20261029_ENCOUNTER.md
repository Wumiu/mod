# 2026-10-29 多目标共享战斗闭环（Round 1）

状态：**实机通过（2 目标，单物种，资源 9），已由用户确认。** 本文既是改动说明，也是验收记录。

## 1. 本轮做了什么

把 Qoder 停在半成品状态的第一轮战斗闭环补完，从「单只怪」扩到「一组同图怪」，其余机制全部复用既有实现，没有新写战斗栈。

| 文件 | 改动 |
|---|---|
| `tools/role_trial_core.js` | 新增 `EncounterAuthority`：一条全局命中序列 + 一条 ack，跨多目标；每目标独立统计。新增 `reject()`：不属于本次战斗的怪**永不掉血**，但仍消费序号，避免客户端的单一 FIFO 被卡死。`validate` 用 `active_keys` 数组替代 `active_key` 标量；吸收提交改为数组，且目标必须在该数组内。 |
| `tools/native_role_trial.js` | 12 处标量迁移完成：`target`/`targetRecord()` → `targets`/`armedRecords()`；伤害钩子改为**观测全部 armed 活体**（一次原生结算可能同时命中多只）；快照输出 `active_keys`；`control` 接受 `{targets:[...]}`；`status` 输出 `targets`。 |
| `tools/native_absorption_trial.js` | `commit` 标量 → 按目标的 `Map`；客户端 `applied` 闩改为**每具尸体一个**；快照返回数组；移除检测按尸体逐个上报。 |
| `tools/run_original_role_trial.py` | `choose_target` → `choose_targets`（按双方距离和排序，最多 `--max-targets` 只）；下发 `{'targets':[...]}`；`status`/`result` 字段迁移；counts 增加 `rejects/deaths/corpses/absorption_commits/absorption_applied`。新增 `--max-targets`、`--client-npc-attacks`。 |
| `tests/test_role_trial_core.cjs` | 迁到新 schema，补 4 条多目标用例（全局序列去重、未 arm 拒绝、每只只死一次、每尸一次吸收）。 |
| `tests/test_native_absorption_trial.cjs` | 迁到新 API，补「两具尸体各结算一次、各自上报移除」。 |

### 顺带修正的一处判断

Qoder 在 `2026-10-29-SESSION-SUMMARY.md` §3 写「敌人能伤害二号：试炼路径下无需实现，敌人原生就会打它」。这与代码不符：`native_role_trial.js` 的 `maskNPC()` 会在共享阶段把客户端 6 个 NPC 开火组全部掩掉，二号在共享阶段**根本不会被打**。

处理方式：默认仍保持掩码（不产生主机未授权的世界状态），新增 `--client-npc-attacks` 显式放行，让客户端本地怪按原生方式攻击二号本人。这是「本地敌人打本地玩家」，不是「主机权威敌人打二号」——后者需要 OI748 坐标重路由（`_dev/qoder/r1-targeting/REPORT.md`，589 组），不在本轮范围。

## 2. 验收命令

前置：两端各自启动原版游戏并停在同一张图（资源 9）。AI 不启动、不操控、不截图。

```
py -3.10 tools/run_original_role_trial.py ^
  --host-pid <主机PID> --client-pid <二号PID> ^
  --rediscover --seconds 900 ^
  --allow-death --absorption-proof --client-npc-attacks --max-targets 4 ^
  --output _dev/role-trial/20261029-encounter-live-01
```

- 先出 `preflight_ready`；确认无误后把 `<output>/control.json` 的 `phase` 从 `original` 改成 `shared`，两端会收到同一批 targets（双方都绑定、距离双方都 ≤1200、彼此坐标差 ≤2 的活怪，最多 4 只）。
- 结束：把 `phase` 改成 `stop`，或等时长到。两端按提示回到地图触发原生清理。

## 3. 用户需要判断的六条（全部由你目视确认）

| # | 操作 | 应看到 | 判定依据 |
|---|---|---|---|
| 1 | 两人同时打同一只怪 | 两端该怪血条同步下降 | `counts.commits` 增长；`client_hits`/`host_hits` 均 >0 |
| 2 | 看掉血速度 | 比单人慢一半（有效 HP ×2） | 结算点减半，血条本身不改 |
| 3 | 让怪打二号 | 二号掉血、动作正常 | 需 `--client-npc-attacks` |
| 4 | 打死一只 | 两端同时消失，不复活、不二次死亡 | `counts.deaths` == 实际击杀数 |
| 5 | P1 站尸体上按原版吸收 | 二号立刻拿到该技能并能施放 | `counts.absorption_commits`/`absorption_applied` 各 +1 |
| 6 | 再打死第二只、吸收第二具 | 两具各结算一次，同一具不能吸第二次 | `corpses`、`absorbed_corpse_removed` 逐具出现 |

清理后核对：`complete` 里 `owned_remaining=0`、`restored_groups=true`、`restored_health=true`、`error=null`。

## 4. 明确不在本轮范围

- 多物种（不同 OI 共用 781 的怪）、动态生成的怪（E2 键 `spawn_generation` 未落地）、跨图、存档。
- 主机权威敌人攻击二号（需要 OI748 坐标重路由）。
- 吸收的持久去重与重连恢复：本轮只是单次交付。
- contact_damage 类敌人（原生精灵遮罩碰撞）的完整覆盖。

## 5. 风险与回退

- 二号可能被打死（`--client-npc-attacks` 的真实代价）。若不希望承担，去掉该开关，但第 3 条就验不了。二号死亡会走原版死亡流程，可能回菜单并让试炼提前清理。
- `--client-npc-attacks` 会重新放出客户端 6 个 NPC 开火组，这是本轮**首次**在共享阶段跑通的路径。要盯的一处：敌方 782/899 弹体不应被当成玩家技能导出到主机。若主机上出现多余的敌方弹幕副本，说明 `native_role_effects.js` 的 782 归属判定（按来源 + 父实例）需要收紧，请立刻记录现象并停止。
- 已知红线：`native_role_trial.js` 与 `native_actor_combat.js` 同钩 `0x1e1a0`，**不可同时注入**（伤害减半两次 = ×4）。本入口不会加载后者。
- 回退：本次改动全在 `tools/` 四个文件与 `tests/` 两个文件；`_dev/qoder/round1-combat-loop/proposed/` 保留的是叫停时快照，**不要混用**。

## 6. 离线证据（实机之前）

| 项目 | 结果 |
|---|---|
| `Run-OfflineChecks.ps1` | passed=true：Python 242 项、JS 157 项、PowerShell 语法、启动器自检、资产哈希 |
| `tests/test_role_trial_core.cjs` | 7 项，含 4 项多目标新用例 |
| `tests/test_native_absorption_trial.cjs` | 3 项，含两尸各结算一次 |
| `_dev/role-trial/20261029-encounter-prepare-01/compile-check.json` | 两端脚本在隐藏 x86 助手中编译通过（124845 字节字节码，未执行，game_calls=0） |

以上只证明离线一致性，**不构成实机通过**。

## 7. 实机结果（2026-10-29，两轮）

### 轮 1：`_dev/role-trial/20261029-encounter-live-01`（单目标，N=1 打通新代码路径）

arm 1 只（`instance:1808`，HP 68）。用户四步全部确认正常。

| 机器证据 | 值 |
|---|---|
| `counts` | `host_hits=2, client_hits=2, commits=2, rejects=0, deaths=2, corpses=2, absorption_commits=1, absorption_applied=1` |
| 主机 `encounter` | `ack=2, commits=2, duplicates=0, rejects=0, armed=1` |
| 清理 | 两端 `owned_remaining=0`、`restored_groups=true`、`restored_health=true`、`error=null` |

（`deaths`/`corpses` 各 2 = 两端各观测同一只，不是两只怪。）

### 轮 2：`_dev/role-trial/20261029-encounter-live-02`（多目标，2 只交叉打）

arm 2 只：`instance:1804`（右上，1232,447）与 `instance:1808`（左下，944,767），两端名单一致、`skipped=[]`。

| 机器证据 | 值 |
|---|---|
| `counts` | `host_hits=4, client_hits=12, commits=12, rejects=0, deaths=4, corpses=4, absorption_commits=2, absorption_applied=2` |
| 主机 `encounter` | `ack=12, commits=12, duplicates=11, rejects=0`；`perTarget`：1804 提交 8 次、1808 提交 4 次 |
| 每目标隔离 | 两只各自累计、互不串；11 次重复意图全部被全局 ack 拦下，未造成二次伤害 |
| 吸收 | 主机 `commits=2`、客户端 `applied=2`、`removed=2` → 两具尸体**各结算一次** |
| 清理 | 两端 `owned_remaining=0`、`restored_groups=true`、`restored_health=true`、`error=null` |

用户确认：交叉打各自同步、单只死亡不影响另一只、两具尸体先后都能吸、对已吸过的尸体再吸无反应。

**一处需要后续 AI 不要误判的事实**：用户补充「吸收过后便不会再重复拿技能」。这与机器数据不矛盾——
尸体层面每具各结算一次（原生仍走吸收流程、仍给 +20 奖励），**技能层面原版只授予一次**，重复吸收不会重复获得同一技能。
后者是原版行为，不是本 MOD 的去重缺口。证据见 `_dev/role-trial/20261029-encounter-live-02/user-feedback-01.json`。

### 本轮之后仍然欠着的

1. **拘束/束缚特效不跨端显示**：用户在本轮 original 阶段报告「彼此间被攻击后造成的拘束效果特效看不见」。属远端效果同步缺口，
   与 782/1410/1411 同类；需先定位该特效 OI 与来源组，再按玩家归属 + 父实例链扩展 `EFFECT_TYPES`。**未修。**
2. 主机权威敌人攻击二号（需 OI748 坐标重路由，589 组）。
3. 多物种、动态生成怪、>2 只同时、跨图、存档、重连去重。


