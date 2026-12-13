"""Approve camera-independent original near-border conditions for two views."""
def camera_independent(condition):
    if condition['type'] != 2 or condition['opcode'] != -22 or len(condition['parameters']) != 1: return False
    tokens = condition['parameters'][0].get('expression', {}).get('tokens', [])
    if not tokens: return False
    for token in tokens:
        if 'oi' in token:
            if token['type'] != 2 or token['oi'] != condition['oi'] or token['opcode'] not in (40, 41): return False
        elif token['type'] == 0: continue
        elif token['type'] != -1 or token['opcode'] not in (-2, -1, 0, 23, 24): return False
    return True


def interest_conditions(groups, types):
    eligible = set(types) | {0x8003, 0x801f, 0x8006, 0x802e}
    return sorted(c['runtime_offset'] for g in groups for c in g['conditions']
        if c['oi'] in eligible and camera_independent(c))
