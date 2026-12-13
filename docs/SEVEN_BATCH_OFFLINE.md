# 七批离线交付状态（内部，不对外汇报）

## 1. 统一事件与时间线
- coop/event_log.py：TrialEventLog + summarize_file；coordinator 在 preflight 前创建 events.jsonl，原生/协调器关键事件写入、key fsync、失败标记 evidence_incomplete。
- run_original_role_trial 结束写 summary.json。
- tests/test_event_log.py 3 项。

## 2. 严格战斗代次
- coop/combat_epoch.py：CLOSED/SYNCING/OPEN/DEGRADED，完整 key，snapshot/bind/apply/ack 后才 open，旧代次拒绝，序号从 0。
- native_role_trial：peer_known/peer_visible/combat_open 拆分；combat_generation 进入 state/命中/敌弹；删除 attackSequence=peer_ack 回退。
- tests/test_combat_epoch.py 5 项。

## 3. 未确认操作对账
- coop/reconciliation.py：awaiting/committed/rejected/cancelled/superseded；finalize 不完整。
- native_role_trial：presence 丢失/战斗关闭/新代次打开时把 pending 移入 reconciled，不静默清空；complete 带 reconciliation。
- tests/test_reconciliation.py 5 项。

## 4. 正式会合屏障
- coop/rendezvous.py：WorldLedger snapshot -> checksum/revision -> binding -> apply -> ack -> open。
- run_original_role_trial：host ledger snapshot 发给两端；client/game-thread apply；两端 ack 后 CombatEpoch open 才发 combat_open。
- tests/test_rendezvous.py 2 项；continuous 测试 6 次切图。

## 5. 长期地图/实体账本
- coop/world_ledger.py：稳定 entity_id、移动重绑、死亡/尸体/吸收、checkpoint/restore、显式 refresh、factor=1。
- run_original_role_trial：每个 resource 一个长期 WorldLedger，跨 Frida 生命周期保存，屏障 snapshot 由 ledger 生成。
- tests/test_world_ledger.py 6 项。

## 6. 逐类能力与 HP
- coop/family_policy.py：能力表、lethal gate、单一伤害减半、禁止 factor=2、phase heal bypass、Boss max。
- 现有运行时继续 RoleTrialCore.normalize 减半；未启用 hp_plan/EnemyLifecycle.factor=2。
- tests/test_family_policy.py 5 项。

## 7. 持久化与地图权属
- coop/persistence.py：双 Profile、world binding、slot switch 拒绝旧 sidecar、reward receipt/fingerprint、journal commit/recover、MapOwnership freeze/snapshot/handoff/dormant。
- tests/test_persistence.py 5 项。
- 尚未把真实原生背包/技能填入运行档案；这是剩余原生接线。

## 验证
- 最新全量：_dev/verification/offline-20261029-124418-429709/result.json，passed=true。
- Python 420 项（1 跳过）、JS 216 项。
- 当前源码只编译：_dev/verification/seven-batch-final-compile-20261029.json（686,091 字节，executed=false）。
- 没有启动/注入/操控游戏。

## 仍需原生/实机
- 真实背包/技能档案、奖励 fingerprint、地图 owner 交接的原生入口；
- 家族能力表逐类接线；
- 事件日志覆盖 launcher/Popen 卡死等所有边缘；
- 端到端实机验收。
