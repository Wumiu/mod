"""Mod-owned P2 profiles. No original save, executable or game process access."""
import hashlib
import json
import os
from pathlib import Path
import secrets
from tools.avatar_state import validate_avatar


def profile_path(root,slot):
    if slot not in ('1','2','3'):raise ValueError('联机档案必须为 1、2 或 3。')
    return Path(root)/'_mod_state'/'characters'/('player2-'+slot+'.json')


def encoded(avatar):
    return json.dumps(avatar,sort_keys=True,ensure_ascii=True,allow_nan=False,separators=(',',':')).encode('utf-8')


def load_character(path):
    path=Path(path)
    if not path.exists():return None
    document=json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(document,dict)or set(document)!={'schema','avatar','sha256'}or document['schema']!='bloodroot.character_store.v1':
        raise ValueError('二号联机档案格式不正确；已保留原文件，未重建档案。')
    avatar=validate_avatar(document['avatar'])
    if document['sha256']!=hashlib.sha256(encoded(avatar)).hexdigest():
        raise ValueError('二号联机档案校验失败；已保留原文件和上一份备份。')
    return avatar


def save_character(path,avatar):
    avatar=validate_avatar(avatar)
    if 'character'not in avatar:raise ValueError('不能用缺少角色数据的结果覆盖二号档案。')
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    document={'schema':'bloodroot.character_store.v1','avatar':avatar,'sha256':hashlib.sha256(encoded(avatar)).hexdigest()}
    temporary=path.with_name(path.name+'.'+secrets.token_hex(8)+'.pending')
    try:
        with temporary.open('x',encoding='utf-8')as stream:
            json.dump(document,stream,ensure_ascii=True,allow_nan=False);stream.flush();os.fsync(stream.fileno())
        if path.exists():
            # Never replace a damaged profile with an apparently fresh one.
            load_character(path)
            backup=path.with_name(path.name+'.previous')
            backup_temp=temporary.with_suffix('.backup.pending')
            try:
                with backup_temp.open('xb')as stream:
                    stream.write(path.read_bytes());stream.flush();os.fsync(stream.fileno())
                os.replace(backup_temp,backup)
            finally:
                if backup_temp.exists():backup_temp.unlink()
        os.replace(temporary,path)
    finally:
        if temporary.exists():temporary.unlink()
