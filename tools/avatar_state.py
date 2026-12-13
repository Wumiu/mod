"""Portable P2 continuity across cleaned native resource lifetimes.

This file contains coordinates, health and optional private numerical character
state, never native addresses. A new resource uses its own entrance; a same-resource reconnect may reuse
its last safe pose after the native collision check.
"""
import json
import math
import re
from pathlib import Path

from .gameplay_frames import GAMEPLAY_FRAMES, map_id
from .native_profile import DAT_SHA256


def validate_character(c,maximum):
    if not isinstance(c,dict)or set(c)!={'schema','frame_resource','state','requests'}or c['schema']!='bloodroot.character.v1' or c['frame_resource']not in GAMEPLAY_FRAMES:
        raise ValueError('invalid portable character continuation')
    state=c['state'];finite=lambda n:type(n)in(int,float)and math.isfinite(n)
    if not isinstance(state,dict)or set(state)!={'globals','values','flags','maximum_hp','revision'}:
        raise ValueError('invalid portable character fields')
    if type(state['maximum_hp'])is not int or state['maximum_hp']!=maximum or type(state['revision'])is not int or state['revision']<0:
        raise ValueError('character and health continuation disagree')
    globals_=state['globals']
    if not isinstance(globals_,list)or not 1500<=len(globals_)<=8192 or not all(finite(n)for n in globals_):
        raise ValueError('invalid portable character globals')
    if any(type(globals_[i])is not int or not 1<=globals_[i]<=99 for i in range(63,69))or globals_[62]!=sum(globals_[63:69])-5:
        raise ValueError('invalid portable character attributes')
    if not 0<=globals_[61]<=2147483647 or not 0<=globals_[3]<=globals_[4]<=10000000 or globals_[4]<1:
        raise ValueError('invalid portable character resources')
    from .character_profile import ACTORS
    values,flags=state['values'],state['flags'];special={(605,24),(646,13),(647,13),(650,13),(672,13)}
    if not isinstance(values,dict)or not isinstance(flags,dict)or set(values)!=set(flags)or not values:
        raise ValueError('invalid portable character actor bindings')
    for key,items in values.items():
        if not isinstance(key,str)or not key.isascii()or not key.isdigit()or int(key)not in ACTORS or str(int(key))!=key:
            raise ValueError('unbound portable character actor')
        if not isinstance(items,list)or len(items)>4096 or type(flags[key])is not int or not 0<=flags[key]<=0xffffffff:
            raise ValueError('invalid portable character actor')
        for i,n in enumerate(items):
            if not finite(n)and not((int(key),i)in special and isinstance(n,dict)and set(n)=={'infinity'}and type(n['infinity'])is int and n['infinity']in(-1,1)):
                raise ValueError('unadmitted portable character special value')
    requests=c['requests']
    if not isinstance(requests,list)or len(requests)>256:raise ValueError('invalid portable command receipts')
    for row in requests:
        if not isinstance(row,list)or len(row)!=2 or not isinstance(row[0],str)or not re.fullmatch(r'[A-Za-z0-9_-]{1,96}',row[0]):
            raise ValueError('invalid portable command identity')
        receipt=row[1]
        if not isinstance(receipt,dict)or type(receipt.get('ok'))is not bool or set(receipt)-{'ok','reason','spent','attribute','points','revision'}:
            raise ValueError('invalid portable command receipt')
        if not receipt['ok']and receipt.get('reason')not in ('requires_statue','attribute_limit','insufficient_blood'):
            raise ValueError('invalid portable command refusal')
        if receipt['ok']and(set(receipt)!={'ok','spent','attribute','points','revision'}or receipt['attribute']not in ('vitality','spirit','technique','endurance','blood','root')or
                type(receipt['spent'])is not int or receipt['spent']<1 or type(receipt['points'])is not int or not 1<=receipt['points']<=99 or type(receipt['revision'])is not int or not 1<=receipt['revision']<=state['revision']):
            raise ValueError('invalid portable successful upgrade')
    if len(json.dumps(c,allow_nan=False))>256*1024:raise ValueError('portable character continuation exceeds bound')


def validate_avatar(data):
    required={'schema', 'dat', 'map_id', 'frame_resource', 'x', 'y', 'hp', 'max_hp'}
    if not isinstance(data, dict) or not required<=set(data) or set(data)-required-{'character','resume_position'}:
        raise ValueError('invalid portable avatar state')
    if data['schema'] != 'bloodroot.avatar.v1' or data['dat'] != DAT_SHA256:
        raise ValueError('avatar belongs to another native build')
    if 'resume_position'in data and type(data['resume_position'])is not bool:raise ValueError('invalid avatar placement option')
    if data['map_id'] != map_id(data['dat'], data['frame_resource']): raise ValueError('avatar resource identity differs')
    for key in ('x', 'y', 'hp', 'max_hp'):
        if type(data[key]) is not int: raise ValueError('invalid avatar ' + key)
    if not 0 <= data['x'] <= 50000 or not 0 <= data['y'] <= 20000 or not 0 <= data['hp'] <= data['max_hp'] <= 10000000 or data['max_hp'] < 1:
        raise ValueError('avatar exceeds native bounds')
    if 'character'in data:
        validate_character(data['character'],data['max_hp'])
    return dict(data)


def load_avatar(path):
    return validate_avatar(json.loads(Path(path).read_text(encoding='utf-8')))


def capture_avatar(report):
    config = report['config']
    completed = [m['payload'] for m in report['events'] if m.get('payload', {}).get('kind') == 'complete']
    if not completed or completed[-1].get('owned_remaining') != 0:
        raise ValueError('cannot checkpoint an unclean native avatar')
    final = completed[-1]; vitals = final.get('vitals'); pose = final.get('state')
    if not vitals or not pose or not vitals.get('restored'): raise ValueError('native Lives reservation was not restored')
    character=((final.get('combat')or{}).get('character')or{}).get('character')
    return validate_avatar({'schema': 'bloodroot.avatar.v1', 'dat': config['dat_sha256'],
        'map_id': config['map_id'], 'frame_resource': config['frame_resource'],
        'x': pose['x'], 'y': pose['y'], 'hp': max(0, vitals['end_hp']), 'max_hp': vitals['initial_hp'],
        **({'character':character}if character is not None else{})})


def save_avatar(path, data):
    data = validate_avatar(data); target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + '.pending')
    temporary.write_text(json.dumps(data, ensure_ascii=True), encoding='utf-8')
    temporary.replace(target)
