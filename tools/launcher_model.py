"""Non-UI launcher decisions. No window, process creation or game mutation."""
import csv
from pathlib import Path
import secrets

ROOT=Path(__file__).resolve().parents[1]


def candidate_pids(tasklist_csv):
    return [int(row[1]) for row in csv.reader(tasklist_csv.splitlines())
            if len(row)>1 and row[0].casefold()=='blood root.exe' and row[1].isdigit()]


def expected_game(role):
    if role not in ('host','client'):raise ValueError('unknown role')
    return ROOT/('Blood root.exe' if role=='host' else '_dev/native-client-game/Blood root.exe')


def select_game(role, processes):
    expected=expected_game(role).resolve()
    matches=[pid for pid,path in processes if Path(path).resolve()==expected]
    if len(matches)!=1:raise ValueError('请先手动打开对应的游戏，读取存档并进入实际地图；每种角色只保留一个窗口。')
    return matches[0]


def command(python,role,pid,host,port,join_code,folder,stop,profile='1'):
    expected_game(role)
    if profile not in ('1','2','3'):raise ValueError('联机档案必须为 1、2 或 3。')
    if type(pid)is not int or pid<1:raise ValueError('未找到对应的游戏窗口。')
    if type(port)is not int or not 1<=port<=65535:raise ValueError('端口必须为 1 至 65535。')
    if not isinstance(host,str) or len(host)>253 or not host.strip() or any(c.isspace()for c in host):
        raise ValueError('请填写主机地址。')
    code=join_code if role=='client' else join_code or secrets.token_urlsafe(24)
    if not isinstance(code,str) or not 8<=len(code)<=256 or not code.isascii() or any(c.isspace()for c in code):
        raise ValueError('请填写主机提供的完整房间码。')
    return [str(python),'-B',str(ROOT/'tools/campaign_session.py'),'--role',role,'--pid',str(pid),
            '--host',host,'--port',str(port),'--join-code',code,'--output',str(folder),'--stop-file',str(stop),'--profile',profile]
