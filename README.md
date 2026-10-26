# Blood Root 联机 Mod

给 **BLOOD ROOT**（Clickteam Fusion 2.5 编译产物）做双人联机的逆向工程与 mod 工程。

> 游戏本体（`Blood root.dat` / `.exe` / `Modules/` / `data/`）**不在本仓库内**，见 `.gitignore`。
> 按 `readme.txt` 的授权条款，游戏数据不可二次分发。

## 目标

真·共享世界联机：

- 两名玩家在同一世界、各自操作、共享敌人；
- 第二名玩家进入时，全体怪物 HP ×2；
- 两人不在同一张地图时，有位置指引图标。

## 当前状态

| 能力 | 状态 |
|---|---|
| 定位 MMF2 `RunHeader` | ✅ 自动发现，换图/重启后可用 |
| 枚举全部活对象（坐标/类型/大小） | ✅ 实测 320+ 对象 |
| 读取 alterable values（可变更量） | ✅ `OC + ocValues`，偏移已实测 |
| 键盘输入注入 | ✅ 必须用**扫描码**，虚拟键无效 |
| `.dat` 容器解包 | ✅ 分块 zlib，3835 段 / 187 MB |
| 地图标识 | 🟡 已定位关卡尺寸字段，跨图验证未完成 |
| **敌人 HP 字段** | ❌ 未确认（见「已知障碍」） |
| 联机层 | ⬜ 未开始 |

## 已知障碍

对象地址会被**对象池复用**：同一地址在短时间内可能属于不同对象（`hoNumber` 会变）。
按地址做前后差分时，比到的可能是两个不同的东西——这是目前定位敌人 HP 失败的主要原因。

下一步方向是**静态分析** `Blood root.exe` 的伤害计算路径，而不是继续扫内存：

- `rh4MoveIt` → `0x78A7E0`
- `rh4TestPosition` → `0x78A440`
- `rh4Collisions` → `0x775430`

（这些函数指针存放在 `RunHeader + 0x3E4 / +0x3F0 / +0x3EC`。）

## 关键结构（实测偏移，与官方 SDK 差 4 字节）

`headerObject`：

| 偏移 | 字段 |
|---|---|
| +0x00 | `hoNumber` (short) |
| +0x04 | `hoSize` (int) |
| +0x08 | `hoAdRunHeader`（全进程唯一，最强签名） |
| +0x44 | `hoCommon` → `OC`（首 dword = `ocDWSize`） |
| +0x4C | `hoX` |
| +0x54 | `hoY` |

`OC`：`ocValues` 在 **+0x26**（WORD 偏移），指向 `{ WORD count; long values[]; }`。

`RunHeader`：

| 偏移 | 字段 |
|---|---|
| +0xA8 / +0xAC | 关卡尺寸 |
| +0x1CC / +0x1D0 | 关卡尺寸 + 边框（+480 / +300） |
| +0xB0 / +0xB4 | 摄像机滚动 |
| +0x1D4 | `rh4KpxJumps` |
| +0x35C | `rh4KpxFunctions[0]`（连续 16 个代码指针，可用于确认） |

结构定义来源：<https://github.com/ClickteamLLC/windows> 的 `Inc/Cncf.h`、`Cncy.h`、`Cnpdll.h`。

## 工具

| 文件 | 作用 |
|---|---|
| `tools/brtool.py` | 窗口捕获、**扫描码输入注入**、进程内存读写 |
| `tools/game_state.py` | 自动定位 `RunHeader`、枚举对象、玩家位置代理 |
| `tools/baseline.py` | 对象 + alterable values 全量快照 |
| `tools/baseline_diff.py` | 两份快照的差分 |
| `tools/watch_enemy.py` | 定点对象的数值监视器 |
| `tools/oc_probe.py` | 探测 `OC` 布局 / alterable values |
| `tools/unpack.py` | `.dat` 分块 zlib 解包 |
| `tools/rea_bridge.mjs` | REA MCP 常驻桥（stdio JSON-RPC → HTTP） |

## 环境要求

- Python 3.10+，`numpy`、`Pillow`、`frida`
- REA（逆向工具链）需要 `GHIDRA_INSTALL_DIR`，Node ≥ 22.23.4
- Windows 控制台是 GBK，脚本里读写 JSON 一律用 `utf-8` / `utf-8-sig`

## 用法

```bash
# 读取当前游戏状态
python tools/game_state.py --refresh

# 快照 → 操作 → 快照 → 差分
python tools/baseline.py before.json
python tools/baseline.py after.json
python tools/baseline_diff.py before.json after.json
```

游戏需先启动；脚本会自动查找 `Blood root.exe` 进程。
