"""Bind a sidecar character restore to this map's REAL native child lists.

Only reads the game. Source nesting depth is not a native child-call table;
the original interpreter's relocated lists are required on every resource.
"""
import hashlib
import json
from pathlib import Path

from coop.role_world import map_id
from coop.static_profile import get_static_game
from tools.character_profile import compile_profile
from tools.event_scopes import read_scopes
from tools.gameplay_frames import GAMEPLAY_FRAMES, match_live_frame
from tools.native_profile import DAT_SHA256
from tools.object_table import enumerate_table
from tools.windows_process import WindowsProcess

ROOT=Path(__file__).resolve().parents[1]


def source_profile(frame, graph):
    if frame['index']not in GAMEPLAY_FRAMES:
        raise ValueError('character restoration requires a gameplay resource')
    return compile_profile(frame, graph)


def bind_plan(pid, plan, cfg, cache):
    resource=cfg['frame_resource']
    if resource not in GAMEPLAY_FRAMES:
        raise ValueError('native character rebuild is unavailable for this resource')
    game=get_static_game(ROOT/'Blood root.dat', DAT_SHA256)
    with WindowsProcess(pid)as process:
        frame,_,program=match_live_frame(process,cfg['runheader'],game)
        if frame['index']!=resource or program!=cfg['program']:
            raise ValueError('native character map changed during restoration binding')
        graph=read_scopes(process,cfg['runheader'],frame,program)
        fingerprint=hashlib.sha256(json.dumps(graph,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        profile=cache.load_or_build('character_restore',resource,{'native_graph_sha256':fingerprint},
            lambda:source_profile(frame,graph))
        pool=enumerate_table(process,cfg['runheader'])
        if not pool['context_stable']or pool['before']['frame']!=cfg['frame']:
            raise ValueError('native character context changed during restoration binding')
        actors=[]
        for oi in profile['actors']:
            rows=[row for row in pool['objects']if row['oi']==oi]
            if len(rows)!=1:raise ValueError('native restoration actor is absent or ambiguous: '+str(oi))
            actors.append(rows[0])
    return {'plan':plan,'profile':profile,'actors':actors,'map_id':map_id(resource)}
