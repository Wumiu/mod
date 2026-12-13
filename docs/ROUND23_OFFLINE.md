# 第三批离线交付：战斗闭环、内容流程、持久化与交付

日期：2026-10-29（Asia/Shanghai）。本轮**没有启动、注入、操控或截图游戏**，
也没有写入原版 EXE/DAT/Modules/真实存档。以下全部是离线实现、静态数据核对和
自有测试；**不是实机验收**，不能把本文当作“完整联机已通过”。

## 1. 本轮落地了什么

### 1.1 战斗闭环（主机权威状态层）

| 文件 | 内容 |
|---|---|
| `coop/lifecycle.py` | 敌人生命周期：生成、位置、HP、阶段、死亡、尸体、吸收、过期；每个变化带 revision；damage/corpse/absorb/expire/scale 全部按 command_id 幂等；阶段切换保留受伤比例；按 factor=2 在注册/阶段/加入点只放大一次；checkpoint 保存命令账本，重连重放不二次扣血。 |
| `coop/hp_plan.py` | 从 Qoder 的 539 个 AV7 写入站点、47 个敌人家族、13 条 Boss 血条生成“源头翻倍”计划：init=187 apply、phase=33 scale_with_max、106 个禁止点、82 个继承点、131 个待复核点；Boss 血条 opcode 84 最大值按 bar/phase 只写一次；OI718 玩家血条明确排除；OI781 的原生 G19>14 倍率门被标记为“已原生翻倍，禁止再乘”。 |
| `tools/enemy_lifecycle_core.js` | 客户端镜像：校验主机快照、拒绝过期/倒退 revision、输出 spawn/death/corpse/absorbed/expire/update 动作；不自行发明 HP、阶段或死亡。 |
| `tools/hp_scaling_core.js` | 源头 HP×2 的运行时契约：`enemyPlan`/`phasePlan` 按 entity+phase 只生成一次写入，保留受伤比例；`barPlan` 按 bar+phase 只生成一次 opcode 84 最大值；resource/epoch 隔离。 |
| `tools/role_trial_core.js` + `tools/native_role_trial.js` | 可选 `--enemy-lifecycle`：主机快照增加 phase/flags/absorbed/state，客户端镜像 HP 与阶段；阶段写入有备份并在清理时恢复。默认关闭，兼容上一轮已验证路径。 |
| `tools/native_role_trial.js` + `native_counter_presentation.js` | 可选 `--boss-bars`：主机读取当前资源存在的 Boss 条 OI，客户端创建/更新私有 Counter、隐藏原件，清理恢复；协议 host-only `bars`。只覆盖同 OI 条对象，未实机验证。 |
| `tools/role_trial_profile.py` + `tools/enemy_binding_core.js` | 新增 `--all-enemy-families` 候选：从字面 `敵生成` 循环提取 256 个正坐标标记、18 个敌人 OI；按 `enemy_oi + 坐标 + 图层` 唯一绑定，拒绝重复/未知几何。默认仍只绑定 OI781 的 15 个标记。 |

已有并保留：多目标 EncounterAuthority、全局 ack/reject、每目标独立结算、
每具尸体一次吸收提交、死亡/尸体观察。

### 1.2 内容与流程

| 文件 | 内容 |
|---|---|
| `tools/weapon_profile.py` | 读取固定的武器构造边界：40 组/9 个创建族/5 个运行锚点（703/777/778/833/834），从 DAT 提取每个锚点的编辑期模板；335 组武器数据闭包需要扩容到 512 成员/64 actor/512 深度。 |
| `tools/weapon_anchor_core.js` | 五锚点计划校验、绑定完整性、逆序清理；默认域容量与扩容域容量分别固定，拒绝超界。 |
| `tools/weapon_data_profile.py` | 335 组武器数据闭包的 manifest：唯一有序 runtime offsets、335/16/335 域需求、512/64/512 扩容上限、5 锚点/9 构造族；只生成成员表和校验，不执行整棵树。 |
| `tools/native_event_domain.js` | 域上限改为显式 `limits`（默认仍 128/128/144，扩容候选 512/64/512）；越界仍拒绝。 |
| `coop/world_store.py` | 新增 `entitlements`：唯一宝箱世界只开一次，p1/p2 各得永久使用资格；晚加入补发缺失资格、不重开；钥匙/门/探索事实用同一 `shared_unlock` + 双人资格；命令幂等与冲突拒绝。 |
| `coop/statue.py` | 雕像菜单已知选项（恢复/强化、存档/菜单、升级、休息、离开）、光标、六属性升级、99 上限、树血消耗、命令幂等；休息走 `MapCoordinator.begin_rest`，队友仍在活动图时延后刷新。 |
| `coop/transition.py` | 共同切图事务：目标资源存在性/事件程序/落点边界校验、悬空目标（22/20/4/15）拒绝、warp 分派歧义拒绝、屏障、双人确认、超时中止、提交结果。 |
| `coop/travel.py` | 事务化共同切图：在 transition 双人确认前只操作 fork；确认后一次性把两人 presence 移入目标图并 adopt，失败/中止不改 live map；返回目标图的 reset plans。 |
| `tools/target_profile.py` + `tools/native_dual_target.js` | 双目标索敌候选：66 个 qualifier-3 敌人 OI → 241 个已审计事件组；`role_trial_profile` 提取唯一 OI748 代理模板；`--dual-target` 在主机创建私有 122 身体 + 748 代理并启动 `NativeEnemyTargeting`，客户端不启动。**未实机验证，且未把代理受到的伤害转发给真实二号。** |

### 1.3 持久化与交付

| 文件 | 内容 |
|---|---|
| `coop/profile_bundle.py` | 主机双人伴随档案：p1/p2 角色、世界游标、资格、原版 .sav 只读绑定与哈希、原子提交、`.previous` 备份、校验和、槽位 1—3、原版槽位 1—4；重连恢复位置，新会话按晚加入处理；换档只读目标档案；不会写原版 .sav。 |
| `coop/cleanup.py` | 清理判定与故障注入：缺失完成、owned 泄漏、事件位/血量/标志未恢复、原生错误、进程消失、部分加载、角色错误；未通过时禁止重开。 |
| `tools/entry_gate.py` | 旧复制体入口闸门：识别 Start-LocalP2*、Start-NativeCoopTest、campaign_session.py、native_character.py、local_player_probe.py、run_native_coop_test.py 及其进程；旧入口 main() 直接拒绝。 |
| `tools/coop_launcher.py` | 新启动器：自动检测两个游戏窗口、启动本轮 trial、自动写 `control.json`（用户不编辑）、共享/停止按钮、清理结论门禁；隐藏自检不启动窗口/助手/游戏。 |
| `tools/round23_acceptance.py` | 交付审计：检查候选文件、五个开关、启动器自检、旧入口闸门、最新离线结果与双目标/世界事实/Boss 条编译证据；输出机器可读 manifest 和实机验收清单。 |
| `tools/world_visual_core.js` | HUD/Boss 展示通道：layer 7—11 单独进入 HUD，不做世界层裁剪，最多 64 个模型；排除 OI718 本地玩家血条。 |
| `native_world_visuals.js` + `replica_core.js` + `native_replica_probe.js` | HUD/Boss 显示候选：主机按 `hudLayerMax` 采样 7—11 层 Counter/Text/Active（独立 ID，最多 64），副本校验并创建/绘制私有 HUD 对象、隐藏原件、清理回收；`--hud-layer-max` 显式开启。**只在旧副本显示路径接通，新 trial 尚未使用；未实机验证。** |
| `world_facts_core.js` + `native_switch_facts.js` | 世界开关库镜像候选：主机读取 `イベントスイッチ用` 的 0—1104 整数值，客户端按批次写入并保留本机备份/恢复；只传整数，不传指针/字符串。`--world-facts` 默认关闭；客户端只掩 13—14 个 `world_unique` 组，消耗品/商店/门等仍按本地流程。 |
| `coop/world_facts.py` | 主机世界事实账本：1105 个整数槽、map+epoch 隔离、tick/revision 推进、旧快照/同 tick 冲突拒绝、diff、checksum checkpoint/restore；供重连/晚加入快照使用。 |
| `tools/world_fact_guard.py` | 客户端唯一奖励组闸门：每个资源只选 13—14 个已审计 `world_unique` 组，按 DAT 解析 runtime offset/flags；`--world-facts` 时客户端只掩这些组，主机照常开启并由开关库同步。 |

## 2. 可运行候选与边界

**可以实机试的**：
- 新启动器（`Start-Coop.ps1`）启动现有双原版 trial；自动检测/写控制文件；停止后按 `coop/cleanup.py` 判定是否允许重开。
- `--enemy-lifecycle`：共享阶段主机快照带 phase/state/flags/absorbed，客户端镜像 HP 和阶段；清理还原阶段。默认绑定资源 9 的 OI781 标记；加 `--all-enemy-families`（启动器“所有生成点敌人家族（候选）”）可绑定 18 个生成循环 OI/256 个标记，但不覆盖不在该循环里的静态敌人。
  **注意**：客户端死亡/奖励组目前只为 OI781 家族屏蔽；多家族候选先用非致死、非吸收流程验证，避免客机本地掉落/奖励重复。
- `--world-facts`（启动器“世界开关库同步（候选）”）可把主机开关库 0—1104 的整数值镜像到客户端；客户端已掩 13—14 个 `world_unique` 唯一奖励组，但门/消耗品/商店等未逐类屏蔽，先验证显示/开门状态，不要据此验收全部奖励发放。
- `--boss-bars`（启动器“Boss 血条显示（候选）”）把主机现有 Boss 条 OI 的 Counter 值镜像到客户端私有 Counter；清理恢复原件。只在两端都存在同 OI 条对象时生效，未实机验证。
- 旧入口被拒绝：运行 `Start-LocalP2*`、`campaign_session.py` 等会得到停用提示（测试可用 `BLOODROOT_ALLOW_RETIRED=1` 放行，仅用于回归）。

**仍是离线计划/契约，尚未接原生**：
- 敌人索敌扩到两个目标：`--dual-target` 已接成候选（主机私有 122 + 748 代理 + gate），但**未实机验证**；代理受伤不会转发给真实二号，客户端本地敌人仍可能按 `--client-npc-attacks` 打本地二号。先用非致死、非吸收流程测试。
- 源头 HP×2 的运行时写入（init/phase/召唤/治疗）与 Boss 血条 opcode 84 的实际写入没有接进 native；`coop/hp_plan.py` 只给出精确站点计划与幂等账本。
- 全武器族/技能的重放没有接进 native；本轮完成的是域扩容配置、五锚点模板/绑定计划和边界校验。
- 唯一宝箱/门/钥匙的原生开关库写入、雕像原生菜单、切图同帧拦截、HUD/Boss 血条副本创建、原版 .sav 身旁档案的运行时接线仍未完成。
- 显示补齐已在旧副本路径接通 HUD 采样/校验/创建/绘制/隐藏原件/清理（`--hud-layer-max`），但**新 trial 尚未使用**，也未实机验证 Boss 条绑定与层序。

## 3. 离线验证

- 新增 Python 测试：生命周期、HP 计划、奖励资格、切图、雕像、档案、清理、启动器模型、武器 profile、跨模块离线流程。
- 新增 JS 测试：敌人生命周期镜像、HUD 通道、五锚点、域上限、协议生命周期字段。
- 全量入口：`powershell -ExecutionPolicy Bypass -File .\Run-OfflineChecks.ps1 -VerifyAbi`。
- 本轮结果：`_dev/verification/offline-20261029-121024-274352/result.json`，`passed=true`。
  Python 389 项（1 跳过）、JS 215 项；Python/JS/PowerShell 语法、启动器隐藏自检、
  资产哈希与三项自有 x86 助手检查均通过。所有阶段均 `game_launched=false`、
  `game_instrumented=false`、`game_input_sent=false`。
- 交付审计：`_dev/verification/round23-acceptance-20261029.json`，28 项检查通过（含启动器 `Start-Coop.vbs/.cmd/.ps1`）。
  但审计只证明文件/开关/证据存在，不证明游戏行为。
- 实机清单：[ACCEPTANCE_ROUND23.md](ACCEPTANCE_ROUND23.md)。
- 分图 presence/队列/暖启动专项：[EXPERIMENT_20261029_PRESENCE_QUEUE.md](EXPERIMENT_20261029_PRESENCE_QUEUE.md)。
- 双目标候选源码另在自有隐藏 x86 助手中只编译未执行：
  `_dev/verification/dual-target-compile-20261029-v2.json`，bytecode 150,830 字节，
  `executed=false`、`game_calls=0`。这是编译证据，不是游戏内行为验收。
- 全特性组合源码（enemy lifecycle + 双目标 + 世界事实 + Boss 条）只编译未执行：
  `_dev/verification/round23-combined-compile-20261029.json`，bytecode 191,922 字节，
  `executed=false`、`game_calls=0`，用于证明各开关的全局/源依赖可同时装配。
- Boss 条候选源码只编译未执行：
  `_dev/verification/boss-bars-compile-20261029.json`，bytecode 155,768 字节，
  `executed=false`、`game_calls=0`。
- 世界开关库候选源码同样只编译未执行：
  `_dev/verification/world-facts-compile-20261029-v2.json`，bytecode 145,835 字节，
  `executed=false`、`game_calls=0`（含客户端唯一奖励组闸门）。

## 4. 用户实机验收建议（准备后执行）

1. 先手动打开主机本体与 `_dev/native-client-game/Blood root.exe`，各自读档进入同一张实际地图，关闭菜单。
2. 双击 `Start-Coop.vbs`（无终端；`.cmd` 备用）。不要直接双击 `.ps1`。
   点“检测两个窗口”，确认主机/二号 PID；点“启动联机”。
3. 等状态显示“已进入 original 阶段”，再点“开始共享战斗”。
4. 现有已验证项回归：两人打同一只怪、血条同步、单只死亡不影响另一只、两具尸体各吸一次、二号技能可用。
5. 本轮新增可观察项（`--enemy-lifecycle` 默认勾选）：怪死亡后两端阶段/死亡/尸体状态是否一致；停止后日志里 `restored_phase` 是否等于备份数。
6. 点“停止并恢复”。保持地图运行，等窗口显示“清理已确认”。只有清理通过才能再次启动。
7. 旧入口：不要同时开 `Start-LocalP2*`、`Start-NativeCoopTest`、`Start-CoopSession.ps1`；新启动器会拒绝检测到的旧进程。

**验收记录请写具体现象/数字**（例如 HP 68→136、目标 2 只、提交 3 次、尸体 2 具、清理 owned_remaining=0）。
“正常/没问题”不足以定位问题。

## 5. 下一批必须补的原生接线

1. `native_enemy_authority.js`：把 `coop/lifecycle.py` 的注册/阶段/死亡/尸体/吸收状态接入主机快照与客机镜像，覆盖多家族；敌人索敌扩到两个真实目标。
2. `native_enemy_health.js`：按 `hp_plan` 的站点在 init/phase/召唤/治疗写入点施加一次翻倍；Boss 血条 opcode 84 同步最大值；移除“减半伤害”模式或明确二选一。
3. 武器域：把 `weapon_anchor_core` 的五锚点实例接到 `native_event_domain` 扩容域，逐族验证构造子树。
4. 奖励/雕像/切图：把 `WorldStore`、`StatueCoordinator`、`TransitionCoordinator` 接到开关库、OI18 菜单和 GO_TO_LEVEL 同帧拦截。
5. 显示：把 HUD channel 接到副本 Counter/Text 创建；Boss 血条按主机最大值/当前值显示。
6. 档案：把 `ProfileBundle` 接到主机保存/读档/重连流程，客户端保存副作用重定向，原版 `.sav` 保持只读。

## 6. 诚实结论

本轮把三组需求的**离线状态机、数据计划、协议校验、启动与清理闸门**补齐并测试；
但没有把全部功能接进游戏线程，也没有用户画面验收。因此：

> **项目仍未完成，当前是可供下一轮原生接线与实机验收的离线候选。**
