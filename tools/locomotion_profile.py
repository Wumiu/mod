"""Prove the game's ordinary jump/gravity equations, independently of the MFX.

The Platform extension is used as a variable/flag bank by this build. Its
SetObject action is never called, so its editor movement defaults are not a
valid source of player velocity. This profile deliberately covers ordinary
locomotion only; ability impulses and special movement still need role state.
"""
import math
import struct


def expression(parameter):
    out = []
    for token in parameter.get('expression', {}).get('tokens', []):
        pair = (token['type'], token['opcode'])
        if pair == (-1, 0): out.append(('number', token['integer']))
        elif pair == (-1, 23):
            raw = bytes.fromhex(token['raw_hex'])
            if len(raw) != 12: raise ValueError('unexpected floating literal layout')
            value = struct.unpack_from('<d', raw)[0]
            if not math.isfinite(value): raise ValueError('nonfinite locomotion literal')
            out.append(('number', value))
        elif pair == (2, 16): out.append(('value', token['oi'], token['alterable_index']))
        else: out.append(pair)
    return out


def profile(frame, platform_oi):
    groups = frame['events']['groups']
    # Action 82 would attach the MFX's movement engine to the player. There is
    # no such action in the supported original resources.
    if any(a['oi'] == platform_oi and a['opcode'] in range(80, 86)
           for g in groups for a in g['actions']):
        raise ValueError('movement extension ownership contract changed')
    jump = []; gravity = []; displacement = []
    for g in groups:
        for a in g['actions']:
            if a['oi'] != 741 or a['type'] != 2 or len(a['parameters']) != 2: continue
            index = a['parameters'][0].get('index'); rhs = expression(a['parameters'][1])
            if a['opcode'] == 33 and index == 1 and rhs == [('value', 741, 10)]:
                def assigns(field, expected):
                    return any(other['type'] == 2 and other['oi'] == 741 and other['opcode'] == 31
                               and len(other['parameters']) == 2 and other['parameters'][0].get('index') == field
                               and expression(other['parameters'][1]) == expected for other in g['actions'])
                if not assigns(1, [('number', 0)]) or not assigns(8, [('value', 741, 9)]):
                    raise ValueError('ordinary jump no longer initializes base velocity/gravity')
                jump.append(a['runtime_offset'])
            if a['opcode'] == 32 and index == 1 and rhs == [('value', 741, 8), (0, 6), ('value', 741, 22)]:
                gravity.append(a['runtime_offset'])
            if a['opcode'] == 31 and index == 12 and rhs == [(-1, -1), ('value', 741, 1), (0, 8),
                    ('number', 100), (-1, -2), (0, 6), ('value', 741, 22)]:
                displacement.append(a['runtime_offset'])
    if len(jump) != 4 or len(gravity) != 1 or len(displacement) != 1:
        raise ValueError('original locomotion equations are ambiguous or changed')
    return {'controller_oi': 741, 'units_per_pixel': 100,
            'fields': {'gravity': 9, 'jump_strength': 10},
            'source_actions': {'jump': jump, 'gravity': gravity, 'displacement': displacement},
            'scope': 'ordinary jump and base gravity; special ability impulses are separate'}
