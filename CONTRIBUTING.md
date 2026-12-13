# 开发速查

欢迎自行维护、修改或二次开发。下面只列主要模块位置和常用命令，方便快速上手。

## 目录速查

- `tools/coop_launcher.py` / `tools/trial_launcher_model.py`：图形启动器（4 种模式）与命令组装
- `tools/run_original_role_trial.py`：房主端主循环（状态同步、切图、重连、存档持久化）
- `tools/remote_role_agent.py` + `coop/remote_agent.py` + `coop/tunnel_tls.py`：远程 TCP/TLS 通信、心跳与客机代理
- `tools/native_role_trial.js` / `tools/native_replica_guide.js` / `tools/native_absorption_trial.js` / `tools/native_boss_encounter.js`：Frida 注入端脚本
- `tools/role_trial_profile.py` / `tools/target_profile.py` / `tools/normal_boss_profile.py`：从 `Blood root.dat` 编译各帧对象与同步配置
- `coop/coop_save.py` / `coop/role_persistence.py` / `coop/profile_bundle.py` / `tools/save_sandbox.py`：三分联机存档与独立沙盒目录
- `tools/collect_logs.py`：日志脱敏打包（收集 `_dev/role-trial`、`_dev/remote-client`、`_dev/save-launch` 与启动器日志）
- `docs/`：Fusion 运行时结构与敌人/对象清单参考

## 常用命令

```powershell
# JS 离线测试（Node.js）
node --test tests/*.cjs

# Python 单元测试
python -m unittest discover -s tests -p "test_*.py"

# 构建玩家发布包 -> _dist/BloodRoot-Coop-ModPatch.zip
python -B tools/package_friend_bundle.py

# 启动器静默自检
python -B tools/coop_launcher.py --self-check
```

## 打包注意

- 本仓库与发布包均不包含游戏本体（`Blood root.exe`、`Blood root.dat`、`Modules/`）及存档（`*.sav`）。
- 联机测试可用启动器里的「本地模拟异地」模式，单机走完房主 + 远程代理整条 TCP/TLS 链路。
