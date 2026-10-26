# 001：验证真实实例数值与对象身份

状态：等待本地 Windows harness 执行。依赖：合法 BLOOD ROOT、64 位 Python 3.10+、NumPy、
能在游戏正常玩法中移动/攻击的本地操作能力。无需提供密码/令牌，不上传游戏 EXE、DAT、资源或存档。

共享分支：`codex/coop-foundation`。请先读取 README、docs/RUNTIME_REVIEW.md 和 docs/COOP_PLAN.md。
由主代理选择后续实现方案，本任务以证据为产物，不要求代写联机架构。

## 获取代码与准备

在现有本地 checkout 中先检查工作区，保留已有修改；不要 reset/clean 或覆盖本地存档。
若工作区不干净，先保存自己的工作再切换。远端名假定为 origin：

```powershell
git status --short
git fetch origin
git switch codex/coop-foundation
git pull --ff-only
python -c "import sys, struct, numpy; print(sys.version); print('pointer_bits', struct.calcsize('P')*8); print('numpy', numpy.__version__)"
python -m unittest discover -s tests -v
```

首次切换时若本地尚无该分支，使用
`git switch --track -c codex/coop-foundation origin/codex/coop-foundation`。
若缺 NumPy，先在仓库内建立隔离环境 `python -m venv .venv`，运行
`.\.venv\Scripts\python.exe -m pip install "numpy>=1.26,<3"`，之后将本任务的 `python` 命令
替换为 `.\.venv\Scripts\python.exe`。不要为修复依赖修改系统 Python 或全局包。
若有多个 Blood root.exe，使用 `--pid` 明确选择，不同时扫描其他程序。
采样代码目前未经 Windows 真机运行；任何启动/布局错误都应回传完整命令、堆栈及工具版本，不能改为随机猜测数值。

## 实验 A：静止、移动与相机

加载一张能稳定停留的地图，先采样静止场景：

```powershell
python tools/capture_evidence.py --samples 40 --interval 0.25 --output _dev/evidence/001-idle.json
```

第二次采样时，先静止约两秒，再沿地面移动三秒，停下，跳跃一次，再停下。记录操作对应的采样编号或
相对时间；若 harness 无法操作游戏，则明确报缺少该能力，不编造输入已执行：

```powershell
python tools/capture_evidence.py --samples 64 --interval 0.25 --output _dev/evidence/001-move.json
```

回传：对象总数是否仍被截到 300；高编号对象样本；可重复跟随玩家的同一实例身份；
`x/y` 与 camera 字段的关联。不要根据对象大小或一张截图直接认定玩家。
若出现多个 RunHeader 候选，保留报错，不任意选择。若已有本地独立验证的 RunHeader，可用
`--runheader 0x...`，并记录验证步骤。每次重启游戏都重新确认，不复用旧绝对地址。

## 实验 B：同一敌人的受伤与死亡

优先选择能被单次攻击分离命中的普通敌人。记录出生/存活、至少两次独立受击和死亡，各事件的时间或
采样编号；中间不要换图。正常游玩攻击，不通过猜测地址写入数值：

```powershell
python tools/capture_evidence.py --samples 120 --interval 0.25 --output _dev/evidence/001-damage.json
python tools/compare_evidence.py _dev/evidence/001-damage.json --before 0 --after 20
```

`--before/--after` 应改成实际事件前后的编号，上例仅说明语法。
至少提供一个同地址被复用时创建编号变化的样本，或明确记录此次没有观察到复用。
对每个 HP 候选提供：地址、槽位、creation_id、OI、值索引、类型、连续观测值、控制动作与时间；
同时给出 OC 初始值与实例值候选。若 rVal 读取 unavailable，保留原因与 header_hex，不能拿 OC 初始值顶替。
可增加“未受伤等待”的对照，以排除计时器、动画、坐标等候选。

本轮只能形成 HP 假说；不把某个下降整数自动认定为生命值，不声称已经确认最大 HP。

## 实验 C：帧与重启

在独立短采样中尝试一次正常换图；另采一次重启后的同一地图。回传实际行为和失败。
当前采样器可能在 RunHeader 更换时停止，这本身是需要记录的结果，不代表跨图逻辑已完成。
确认进程启动时间/哈希变化是否被正确记录；区分局部帧指针、帧生命周期与可跨机器匹配的地图资源 ID。
若没有发现稳定地图资源 ID，明确写“未定位”。

## Git 回传

结果放在 `collaboration/results/001-runtime-layout/REPORT.md`，至少包含：

- 执行到的源码提交、Windows/Python/NumPy 版本、EXE 与 mmfs2.dll 的 SHA-256 和模块加载基址。
- 每个实验的完整命令、时间、实际输入、样本编号、候选与反例；已通过、失败、未执行分别列出。
- 新采样器在 Windows 上的实际测试结果；若修复代码，说明原因并增加回归测试。
- 待主代理判断的问题，尤其是实例控制/伤害调用链的下一条可证伪线索。

原始采样保存在本地 `_dev/evidence/`。可提交 gzip 压缩后的数值/对象头观测，
文件名如 `collaboration/results/001-runtime-layout/001-damage.json.gz`，每份不超过 10 MiB。
若太大，提取所讨论对象在所讨论样本中的完整记录，并保留捕获元信息、筛选说明、原始文件 SHA-256；
不能只回传“已确认”一句结论。不要提交游戏二进制、解包资源、存档、凭证或整个进程转储。

```powershell
git add collaboration/results/001-runtime-layout
git diff --cached --stat
git diff --cached --check
git commit -m "Report Windows runtime layout experiments"
git push origin HEAD:codex/coop-foundation
```

提交前只暂存本任务产生的文件，检查不要夹带其他本地改动。不强推；若远端已前进，先保存本地工作、
fetch，并正常合并/变基后再推送。如有冲突无法确认，回报提交 SHA，不自行丢弃任一侧修改。
如同时修复采样器代码，按具体文件名额外暂存修改，不要整目录暂存已有本地工作。
