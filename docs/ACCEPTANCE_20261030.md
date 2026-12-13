# 2026-10-30 本候选实机验收清单

对象：`Start-Coop.vbs` 启动的本机双窗口离线候选。所有操作由用户完成。下列项目当前均为“待实机验收”，不是已通过。

## 前置

1. 主机打开 `Blood root.exe`，二号打开 `_dev/native-client-game/Blood root.exe`，分别进入实际地图并关闭菜单。
2. 不运行旧联机入口。双击 `Start-Coop.vbs`，检测两个 PID，保持默认选项并启动。
3. 每轮记录最新 `_dev/role-trial/ui-*` 目录。出现 `probe_error`、`cleanup_error`、`blocked-safe` 时先停止，不继续污染后续流程。

## 一轮完成：启动、双向切图与分图显示

1. 两端先在 resource 9 同图，确认能看见并操作各自原版角色。
2. 主机进入 10，二号暂时停留 9：二号不应在 10 出现主机幽灵；主机回到 9 后应恢复显示。
3. 两端都到 10，再让二号先回 9、主机随后回 9，检查反向顺序。
4. 连续执行 9 → 10 → 11 → 9，包含一端快速连续切图。无需逐次重新配对。
5. 记录是否仍有 `dual-target candidate is currently restricted to resource 9`、长时间等待、旧图角色残留或旧攻击重放。

主客预期：持续 TCP 配对；切图端只重建自己的原生地图对象；同图后尽快显示真实新姿态；不同图不共享战斗。

自动证据：`events.jsonl` 中 `travel_detected`、`old_context_released`、`new_context_validated`、`runtime_bind`、`peer_state_received`、`trial_snapshot_applied`、`combat_open`；`result.json` 中 `travels`、生命周期和清理记录。代理应用日志不等于画面验收。

## 第二轮：普通怪、双方受击、唯一死亡与吸收

1. 回 resource 9，保持默认“敌人可索敌两位玩家”和“主机统一敌弹”。
2. 两人用不同武器攻击同一只已验证普通怪，再让二号单独在另一侧引怪。
3. 击杀一只，确认两端只出现一次死亡／尸体结果，另一只怪不被误伤或重置。
4. 二号吸收一具尸体，再尝试重复吸收；检查技能／奖励只结算一次，P2 能实际使用已验证吸收技能。
5. 若出现两端各打各的、重复尸体、重复奖励、血条分叉，立即停止后续 Boss 测试。

自动证据：命中／敌弹完整 key 与 receipt、死亡／尸体／吸收事件、`absorption_applied`、世界 ledger revision；不能只看提交计数判断画面一致。

## 第三轮：停止、清理与再次连接

1. 点“停止并恢复”，保持两个游戏在实际地图中运行。
2. 等启动器明确显示清理确认，再启动一次新会话，确认可以重连。
3. 若清理失败，不重复启动，不强制关闭助手，保留完整输出目录。

自动证据：`result.json` 的 `cleanup_state.state=clean`、`owned_remaining=0`、事件位／血量／阶段恢复和无 `cleanup_error`。

## 暂不作为本候选通过项

- 鲜血骑士完整开战、门禁、战败回血、对话解锁及其他 Boss。
- 全武器、全魔法、光球四种组合、resource 9 以外致死／吸收。
- 宝箱／雕像／升级／保存退出后完整恢复。
- 自由分图世界继续模拟与会合一致性。
- 两台真实电脑的 Host／Join、断线恢复和干净部署。

这些功能可以单独做诊断，但无论现象是否正常，都不能据此把完整 Mod 标为完成。
