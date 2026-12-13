# 001：用户游玩，持续采集，harness 事后验证实例布局

状态：等待本地 Windows harness 执行。用户负责实际游玩，harness 负责启动/检查记录器及分析。
不要要求用户逐个动作对齐采样编号，不假定 harness 能可靠操作角色。

共享分支 `codex/coop-foundation`。先读 README、docs/RECORDING.md、docs/RUNTIME_REVIEW.md。
由主代理维护整体实现和结论；本任务以原始观测、对照与反例为产物。

## 准备与短验证

保留本地现有改动，不执行 reset/clean，不覆盖存档。更新同一共享分支；首次切换时使用
`git switch --track -c codex/coop-foundation origin/codex/coop-foundation`：

```powershell
git status --short
git fetch origin
git switch codex/coop-foundation
git pull --ff-only
python -c "import sys, struct, numpy; print(sys.version); print('pointer_bits', struct.calcsize('P')*8); print('numpy', numpy.__version__)"
python -m unittest discover -s tests -v
```

需要 Windows、64 位 Python 3.10+、NumPy。若依赖缺失，在仓库内用 `python -m venv .venv`，
运行 `.\.venv\Scripts\python.exe -m pip install "numpy>=1.26,<3"`，后续以该 python.exe 运行。
无需凭证，不上传游戏 EXE、DAT、资源、存档或整个进程转储。

加载游戏后先做十几秒短验证：

```powershell
python tools/record_session.py record
```

确认有真实样本、对象数大于零，Ctrl+C 能结束，summary/timeline 可回读。
多进程时用 `--pid` 明确目标。如果一直等待或布局不可读，先回报完整错误和版本，不把零样本当通过。
出现多个 RunHeader 时不能随便挑；只有经本地独立验证的地址才可作为 `--runheader` 初始提示。
新进程不能直接沿用旧绝对地址。

## 正式记录

重新运行 `python tools/record_session.py record`，告诉用户已开始、保存目录和有效对象数。
用户按自己节奏移动、跳跃、打怪、受伤、换图；harness 不需要控制角色。
不要倒计时、要求每次攻击同步口述、或要求用户记住样本编号。用户完成后按 Ctrl+C，
或明确告诉 harness 已结束，由 harness 使用 `stop <本次目录>` 请求停止。

每次采样逐次落盘、只保留上一轮用于差分；换图/不可读时记录缺口并继续尝试。
游戏退出时自动停止，重启后另开一次记录。强关窗口的日志仍可回放已完成的行，不手工删除活动分段。
具体行为与限制以 docs/RECORDING.md 为准。

## 事后分析

用户只需补充大致操作与顺序。先生成概览和时间轴：

```powershell
python tools/record_session.py summary _dev/sessions/本次目录
python tools/record_session.py timeline _dev/sessions/本次目录 --output _dev/本次时间轴.jsonl
```

按照时间戳、经过秒数、局部帧生命周期、对象出现/消失与数值变化缩小候选区间。
仅凭事后描述不能精确确定动作发生时刻，应标注不确定范围，不伪造事件时间。
需要二次短实验时先说明要排除哪个假说。

检验以下问题：

- 高编号对象是否完整保留；同一地址/槽位复用时 creation_id 如何变化。
- 哪个稳定实例跟随用户移动/跳跃；世界坐标与相机候选如何关联，不能只按对象大小认定玩家。
- 同一敌人多次受伤时哪些**实例值候选**变化；同时给出 OC 初始值，不能用初始值代替不可读实例值。
- 等待不受伤时的反例，排除计时器、动画、坐标等；一次下降不自动确认为 HP。
- 换图时 RunHeader/帧字段/循环计数变化，缺口持续多久，何时恢复；尺寸和指针都不是网络地图 ID。

定位候选区间后导出原始状态，并使用已有比较器；以下编号仅示意，由 harness 从时间轴选取：

```powershell
python tools/record_session.py export _dev/sessions/本次目录 --before 12 --after 18 --output _dev/候选区间.json
python tools/compare_evidence.py _dev/候选区间.json
```

跨缺口、换图的实例差分应拒绝。保留原始缺口和失败，不声称每个 game tick 都已记录。

## Git 回传

放到 `collaboration/results/001-runtime-layout/REPORT.md`：源码提交、Windows/Python/NumPy 版本、
EXE/DLL 哈希与加载基址、录制起止/有效采样数/实际间隔/缺口情况、用户事后描述原文、候选与反例。
已通过、失败、未执行分开列出。若修复采样器，记录原因并加回归测试。

本地 `_dev/` 不提交。可提交必要区间的数值观测或导出状态，gzip 后每份不超过 10 MiB，
保留来源 session、序号、筛选说明和原始文件 SHA-256。若提交完整 session 用于回放，需包含
session.json 和所有分段，不抽掉中间分段或只给出“已确认”的结论。

```powershell
git add collaboration/results/001-runtime-layout
git diff --cached --stat
git diff --cached --check
git commit -m "Report continuous Windows gameplay observations"
git push origin HEAD:codex/coop-foundation
```

仅暂存本任务文件，代码修复按具体文件名额外暂存。不强推；远端前进时保存本地工作后正常整合。
不明冲突回报提交 SHA，不丢弃任一侧修改。
