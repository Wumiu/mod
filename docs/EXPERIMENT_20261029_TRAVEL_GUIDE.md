# 2026-10-29 切图续接与光标队友指引

## 当前实现：持续会话，不再自动重启一轮

旧方案是 clean + native travel 后由启动器重启 child，会重建 TCP 并重新配对；该方案已替换。
现在整个用户会话只创建一次网络与配对身份。单端切图时先证明 owned=0 和原生恢复通过，再只重挂该端；
另一端保持运行，新图 preflight 失败每 2 秒重试，shared 阶段不回 original。

快照固定字段形状解决资源 9/10 功能开关不同导致的 identity mismatch。每次原生生命周期使用递增 epoch，
旧地图包不能进入新生命周期；命中与敌弹确认序号继续保留。两端重新同 resource 后，首份状态包立即创建 ghost，
并记录 `trial_peer_present`；不等待共享目标 arm。旧目标 ID、技能呈现和 Boss 条不带入新地图。

批量模拟执行六次切图（9→10、二号随后到 10、11、回到 9）和一次加载重试，两条 TCP 均只认证一次。
完整离线报告 `_dev/verification/offline-20261029-113547-743015/result.json`：Python 389、JS 215，passed=true。
以上均为离线证据，实际画面和战斗仍待用户验收。下文自动续接内容保留为旧方案历史。

本轮依据最新实机日志 _dev/role-trial/ui-20261029-082732-749366/trial/result.json：
trial 在 31.3 秒以 duration or native travel 结束，两端清理均为 owned_remaining=0、
error=null，不是崩溃。问题在入口：启动器直接跑 run_original_role_trial.py，
而该 trial 的契约是一检测到原生切图就结束本次生命周期；run_trial_sessions.py
虽然能重启跟随，但没有被启动器使用，且时长到期与切图共用同一个 reason，导致无法只对切图续接。

## 0. 最新日志判读（ui-20261029-091545-315882）

- 不是崩溃/报错：host 在 34.1 秒收到 `native travel` 并清理，client 以 `cancelled` 跟随清理；
  两端 `owned_remaining=0`、`restored_*` 全部 true、`error=null`。
- 该轮启动器是 16:05 启动的旧进程，尚未加载自动续接代码，所以只显示 `finished`，没有续接。
- `guide.available=true` 但 `updates=0`：因为 guide 只在共享目标 arm 后启动，而该轮 client 两只怪 HP=0、
  host HP=68，`choose_targets` 找不到双方共同存活目标，`active_keys=[]`，guide 没有启动。
- 这属于上一轮战斗遗留的世界分叉（client 怪已死、host 仍活），不是本轮切图代码异常。
  重新测试前请让两个游戏从同一存档/同一次加载进入活怪地图，或双方重新加载到怪未死的状态。

另一次 `ui-20261029-092146-657095` 的 client `probe_error` 是：
`Error: invalid guide coordinates`。根因是 `guide.draw({target, focus})` 用了参数名作 key，
而 guide 按创建时的 `target:'peer', focus:'local'` 取 `poses['peer']/poses['local']`，
两者都是 undefined。已改为 `guide.draw({peer, local})`；同时加 try/catch，坐标/视口异常只发
`trial_guide_error` 并隐藏指引，不再把整个 trial 变成 `adapter error`。

## 1. 切图修复

- native_role_trial.js 拆分结束原因：
  - duration elapsed：到达本轮时长；
  - native travel：检测到 rh+0x30 的原生切图；
  - cancelled：操作者停止/取消。
- coop_launcher.py：
  - 只有 coop.cleanup 判定为 clean 且完成原因是 native travel 才自动续接；
  - 默认不限续接次数；新地图加载/preflight 失败时每 2 秒持续重试，操作者可随时停止；
  - 续接继续使用同一对 PID 和本轮全部开关，状态回到 original 后自动开始共享战斗；
  - 用户点“停止并恢复”或关闭窗口会取消续接计时器；
  - 默认时长为 0（不限）；设置了有限时长时，到期、运行错误或清理未通过都不会自动续接。
- run_trial_sessions.py 同步支持 0=不限时长、不限切图生命周期，并传播 --dual-target。
- 两端地图不同仍可启动：preflight 接受不同 gameplay resource；只有同图时才 arm 共享目标。
- 双目标 gate 按资源 9—14 各自的事件表编译，禁止跨图复用偏移；资源 9 以外自动关闭死亡与吸收，保留非致死共享战斗。

限制：续接是“结束旧生命周期 → 清理 → 新生命周期”，不是同帧内保持对象。
切换瞬间会有一小段清理/重连；新图加载会持续重试，直到就绪或操作者停止。

## 2. 光标队友指引

- 复用 GuideCore.layout：按当前相机 origin/视口把离屏队友位置投到内缩边界。
- native_replica_guide.js 在 trial 中启用：
  - 箭头模板：资源内唯一的 OI1454（编辑器 handle 4618，layer 6）；
  - 距离数字：资源内唯一的 OI991 Counter 模板；
  - 主机显示指向二号，二号显示指向主机；仅同 resource 时显示；
  - 队友进入视口后隐藏；跨图时隐藏并等待下一次同图；
  - 清理时隐藏并回收私有箭头/数字对象。
- native_role_trial.js 在 trial_started 时启动 guide（不再等共享目标 arm），在 syncPeer 中更新，跨图立即隐藏；
  因此即使双方暂时没有共同存活目标，离屏指引也能显示。
- prepare() 把 guide_template 与 guide_counter 写进 preflight；缺少模板时 guide 为 null，不影响 trial。

限制：未实机确认箭头层序/朝向/数字字体；跨地图时只有隐藏、没有跨图方向指引；
OI991 必须是唯一模板，否则 guide 不启用。

## 3. 离线验证

- 全量：_dev/verification/offline-20261029-113547-743015/result.json，passed=true。
- Python 389 项（1 跳过）、JS 215 项；语法/启动器自检/资产哈希/自有 x86 助手通过。
- 新增/更新：
  - coop_launcher：travel_follow 只接受 clean+native travel；续接重试上限；
  - native_role_trial：拆分 duration/travel reason；guide 接入；
  - guide_core 既有 3 项测试；test_trial_launcher_model 14 项。
- 当前 host preflight 源码（含 guide）在自有隐藏 x86 助手只编译未执行：
  _dev/verification/guide-compile-20261029.json，bytecode 630,385 字节，executed=false、game_calls=0。
- 实际默认 host 源（guide + 双目标 gate）只编译未执行：
  _dev/verification/full-trial-compile-20261029.json，bytecode 662,541 字节，executed=false、game_calls=0。
- 没有启动、注入、操控或截图游戏。

## 4. 实机验收重点

1. 两角色在同一图、相距较远时，各自屏幕边缘应出现指向对方的箭头和距离；
2. 走近到同屏后箭头/数字消失；
3. 一人切图：旧 trial 结束并清理，启动器应显示“检测到切图，自动续接”，新图加载后自动回到 original/shared；
4. 另一人未切图：两端可处于不同图，不 arm 共享目标；同图后恢复；
5. 时长到期或点停止时不应自动续接；
6. 若失败，保留 _dev/role-trial/ui-*/launcher.log、trial/result.json、status.json。

## 5. 风险

- 箭头层序/朝向未实机验证；如箭头被世界层遮挡，需要补 presentation order。
- 续接期间会短暂失去共享战斗；不是无缝同帧切图。
- 新图 preflight 未就绪会持续重试；若长期无法恢复，点停止并查看 _dev/launcher-start.log 和 session 目录。
