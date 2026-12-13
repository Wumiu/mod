# 002：静止状态下导出属性字节与归属证据

本任务不要求用户重玩、再升级或再打一轮怪。先利用已经找到的面板属性序列，补齐云端可回放的最小原始证据。
默认只读，不写候选数值、不注入输入。前一任务的报告保留，不把假说覆盖为“已确认”。

## 先读

- `collab/shared/analysis/002-review.md`：为什么“数值后跟 2”不能证明新的 CValue 布局，以及哪些结论暂不接受。
- `collab/README.md`：只在轮到 local 时写本地消息与 dumps，不改 cloud 消息。
- 共享工作分支仍为 `codex/coop-foundation`，更新时保留本地修改，不强推、不重置。

## 操作

1. 游戏保持已加载、静止即可。使用最新已知面板值；下面六项来自 Level 2 报告，若当前已改变则如实换成已知值，
   不以运行结果反向编造面板值，也不要求用户再次升级来复现。
2. 更新代码，跑测试。新的 `read_stats.py` 不再使用旧的无参数扫描入口：

```powershell
python -m unittest discover -s tests -v
python tools/read_stats.py capture --values 311,100,50,35,70,80 --references --output collab/shared/dumps/002-stats-idle.json
python tools/read_stats.py inspect collab/shared/dumps/002-stats-idle.json
```

多个游戏进程时附加 `--pid`。文件必须不存在，另一次取证用新文件名。无命中也会保存查询、版本与扫描覆盖信息，
退出码为 1；请保留它并报告，不回退为“任意几个正数就是玩家属性”。候选过多时标注截断，不能认定第一个必为真值。
原始文件上限 200 KiB；若提示超限，用 `--max-candidates 4` 或更少，再用新路径保存。

工具会：

- 精确匹配给定 float64 锚点，遍历 4 字节对齐的全部相位，不只取每个内存区的第一个“像属性”的位置。
- 导出匹配位置前后的有界字节，分别列出值前 8 字节、值后 8 字节的类型/填充候选，云端重新从 hex 解码。
- 扫描对象头的 hoOffsetValue / rvpValues 候选，将指针与属性序列位置关联，并保留头部和槽位字节。
- 可选扫描指向属性序列前至多 32 条记录的 32 位指针。引用是线索，不等于确定归属。
- 记录 EXE/DLL 哈希、当前加载区间、RunHeader 候选中的函数指针，以及能解析时的所属模块/RVA。
- 只持有有界块；不保存整个进程快照。原始字节读取仍不是原子的，布局仍标为未验证。

## 本地复核与回传

在 `collab/local/` 新增消息，附本次源码提交、完整命令、实际用的锚点、结果文件与文件 SHA-256。
优先回传 `002-stats-idle.json`，不要只抄 inspect 的结论。云端需要自己解码原始 hex。

说明以下事项：

1. 数值是否与已知面板顺序一致；是面板最大值还是当前值，没区分就写没区分。
2. 两种类型对齐解释各自是否成立，是否存在可关联的实例指针；无 owner 不等于已经证明是全局变量。
3. 是否多个实例指向同一个数组，还是内容相同但指针不同；这两种情况不能混为“读到了类型初始值”。
4. 当前函数指针是否能映射到当前 EXE 或 DLL；不能沿用历史进程里的绝对地址。

如果已经存在上一轮的原始 session，可额外导出一个静止区间的两个状态，不要求再录制：

```powershell
python tools/record_session.py export _dev/sessions/已有目录 --before 0 --after 1 --output _dev/002-existing-pair.json
```

先检查大小，再将符合上限的取证文件复制到 collab/shared/dumps；超过上限时不要复制整对大样本，
只保留少数讨论对象的完整记录、
process 元信息和原始来源/筛选说明。对象选择应包含一个不同 creation_id 但同类型的对照，
并保留两者的 runtime_values.values_pointer、header_hex、value_offset、com、raw_hex。
既有 session 的 source/版本信息缺失则如实注明，不能补造原始字节。

完成后按协作协议在本地消息中交还 cloud，并更新 status owner/next；只提交本任务文件。
暂不开展敌人血量写入、最大值乘二或重复全内存下降扫描。
