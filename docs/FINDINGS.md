# BLOOD ROOT 联机 mod —— 逆向进展

> 历史调查记录，以下“实测”尚未在本轮开发中复现。独立复核发现 OC 初始值与运行时值混淆、
> 扫描器截断高编号对象等问题。以 [RUNTIME_REVIEW.md](RUNTIME_REVIEW.md) 的证据分级为准。

## 目标

真·共享世界联机：两名玩家在同一世界、各自操作、共享敌人；
第二人进入时全体怪物 HP ×2；两人不同地图时有位置指引图标。

## 已确认的硬事实

| 项 | 结论 |
|---|---|
| 引擎 | Clickteam Fusion 2.5，`mmfs2.dll`(512KB, PE32) + `mmf2d3d9.dll` |
| 数据 | `Blood root.dat` 是**分块 zlib 容器**（每条记录 `78 da`），3835 段，解压后 187 MB |
| 存档 | `data/save.sav` 被 `cypher.mfx` 加密（熵 8.0），无法直接读 |
| 输入 | **DInput8**，虚拟键 `SendInput` 无效，必须用**扫描码**注入（`KEYEVENTF_SCANCODE`） |
| 渲染 | D3D9 |
| 共享世界 | 旧判断称“架构上不可行”，缺少可复现实验证据；现阶段不作为结论，需验证事件选择与控制路径 |

## 关键突破：官方 SDK 结构定义

来源：<https://github.com/ClickteamLLC/windows>（`Inc/Cncf.h`、`Cncy.h`、`Cnpdll.h`，已下载到本目录）

- `headerObject` = 运行时对象实例
- `RunHeader` = 全局运行头，末尾字段 `rhObjectList` 指向 `{headerObject*, OBLROUTINE}` 数组
- `OC` + `ocValues` = alterable values（敌人 HP 应在此层）
- `GAME_MAXOBJECTS = 266`

## 实测偏移（比 SDK 少 4 字节，以实测为准）

```
headerObject:
  +0x00  short  hoNumber         对象序号 0..265
  +0x04  int    hoSize           结构大小（实测 752 / 200 等）
  +0x08  uint   hoAdRunHeader    → RunHeader，全进程唯一
  +0x44  uint   hoCommon         → OC，首个 dword = ocDWSize
  +0x4C  int    hoX
  +0x54  int    hoY
```

## 定位 RunHeader 的方法（可重放）

1. Frida 解析 `mmfs2.dll` PE 导出表（`enumerateExports()` 对该 DLL 返回空，必须手解）；
2. 钩住全部导出（1043 个），统计**第一个参数**的指针值分布；
3. 取高频候选，检查首 0x2000 字节内是否存在连续 ≥16 个指向 `mmfs2/.exe` 代码段的指针
   （即 `rh4KpxFunctions[]`，位于 `rh4 + 0x188`）；
4. 命中者即为 `RunHeader`；
5. 扫描堆中 `+0x08 == RunHeader` 的 4 字节对齐地址，即为全部活对象。

本次实测：`RunHeader = 0x0501AA50`，对象 142 个，`hoCommon` 有效率 138/142。

## 工具

| 文件 | 作用 |
|---|---|
| `rea_bridge.mjs` | REA MCP 常驻桥（stdio JSON-RPC → HTTP :18771） |
| `brtool.py` | 窗口捕获 / 扫描码输入注入 / 进程内存读写 |
| `unpack.py` | `.dat` 容器解包 |
| `argprobe.js` | 钩全部 mmfs2 导出、统计指针参数 |
| `enum_objects.py` | 枚举活对象并落盘 `objects_snapshot.json` |

## 环境注意

- REA 需要 `GHIDRA_INSTALL_DIR=D:\tools\ghidra\ghidra_12.1.4_PUBLIC`
- REA 的 Frida provider 缺 `frida_binding.node`，暂用本机 Python Frida
- 默认 `node` v20 不满足 REA，用 Codex 自带 `node v24.22.1`
- `node -v` / Python 控制台是 GBK，读写 JSON 要用 `utf-8-sig`

## 进游戏后的实测（读档 → 阶层都市下层）

- 当前 `RunHeader = 0x1d6f8968`，其下 **2126 个对象**，`hoNumber` 覆盖 0..2109
- 对象 `hoSize` 多为 752/764（含扩展数据）；`hoCommon` 指向的 OC 各自带合法 `ocDWSize`(172–374)
- **走 0.45 秒**：257 个对象 `hoX +140`（说明滚动是通过平移对象实现的，`hoX` 不是纯世界坐标）
- **跳跃**：30 个对象 `hoY -71` 后回 `+71`（玩家本体 + 武器/特效等挂件，整体刚性跟随）
- 这 30 个的 `hoX` 在 1477–1811、`hoY` 在 1022–1248 → 摄像机偏移 ≈ (917, 448)
- 在 `RunHeader` 前 0x8000 字节内**没有** -140/+140 的变化 → 摄像机不在 RunHeader 里
- `+0x1C`/`+0x20` 读不到 `objInfoList` 的对象名（该结构偏移与本 build 也不符）

## RunHeader 字段（本 build 实测偏移）

| 偏移 | 字段 | 说明 |
|---|---|---|
| +0xA8 / +0xAC | 关卡尺寸 (w, h) | 本次 19200 × 5120，走动时不变 → **地图 ID 基础** |
| +0x1CC / +0x1D0 | 关卡尺寸+边框 | 19680×5420 = (w+480, h+300)，对上 SDK 的 `GAME_XBORDER/YBORDER` |
| +0xB0 / +0xB4 | 摄像机滚动 | 走动时 x 变化，y 小幅跟随 |
| +0x18C | 累计值 | 走动时大幅跳变（17224），用途未定 |
| +0x1D4 | `rh4KpxJumps` | 指向 kpj 跳转表 |
| +0x35C | `rh4KpxFunctions[0]` | 连续 16 个代码指针 |
| +0x3E4 | `rh4MoveIt` | 指向 **exe** 内 `0x78A7E0`（不在 mmfs2） |
| +0x3F0 | `rh4TestPosition` | → exe `0x78A440` |

运行时的这些函数指针都落在 `Blood root.exe`（0x74xxxx 段），不是 `mmfs2.dll`。

## 可复用的状态读取器

`game_state.py`：自动定位 `RunHeader`（判据：候选对象表须有密集的 `hoNumber` 序列 + 合法 `hoCommon`），
枚举全部对象，输出玩家位置代理与地图指纹。实测可用（322 个对象）。

## 下一步

1. **敌人 HP**：对象 `hoCommon` → `OC` → `ocValues` 的 alterable values（`OC` 布局偏移本 build 也有 4 字节差异，需实测）
2. 地图 ID 落地：关卡尺寸 + 对象类型直方图，跨图验证
3. 玩家本体精确化：30 个刚性跟随对象中挑一个身份稳定的
4. 写 `game_state` 读取器 → 注入式第二角色
