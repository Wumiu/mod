"""Per-resource P1 death/GameOver chain detector (offline, source-bound).

The native death path is ordinary compiled events on ``Lives <= 0`` for player
slot 0; there is no GameOver screen and no ``NoMoreLives`` hook. The "retry" is a
checkpoint reload: ``GO_TO_LEVEL(G95)`` after restoring ``自機`` to ``G93/G94``.
``_dev/qoder/m7-flow/build_death_flow.py`` enumerated that closure for resource 9
only and explicitly left resources 10-14 unasserted.

This module detects the same semantic signatures in EVERY gameplay resource
(9-14) by their action/condition shape, not by hardcoded group numbers, so the
co-op death adaptation has a per-resource, source-bound menu. It reproduces the
resource-9 anchors (down latch 9581, action strip 9580, grace counter 9575, retry
reload 729, checkpoint writer 741) and reports the analogues elsewhere.

It changes no live behavior. The co-op-critical invariant — two players must not
each start an independent reload of the shared resource — and the host-committed
GameOver/reload are design- and live-bound; every row here is detection only.
"""
from tools.fusion_chunks import GameFile, global_write
from tools.native_profile import DAT_SHA256

SCHEMA = 'bloodroot.death_chain_profile.v1'
GAMEPLAY_RESOURCES = range(9, 15)
P_HIT_OI = 8          # p喰らい判定左 - player hit/down controller
P1_FLAG_OI = 727      # フラグP1
P2_FLAG_OI = 893      # フラグP２
PLAYER_OI = 122       # 自機
DOWN_FLAG = 2
P1_DOWN_FLAG = 21
RETRY_ARM_FLAG = 13
COMMAND_GLOBAL = 15   # G15 cross-context command bus
CHECKPOINT_GLOBALS = (93, 94, 95)  # G93 x, G94 y, G95 area level
ACTION_STRIP_LOOP = '行動全解除'
HANDOFF_LOOP = '引き継ぎフラグ'
NO_GOOD_FLAG = 0x8000


def _actions(group):
    return group['actions']


def _conditions(group):
    return group['conditions']


def _flag_expression(event):
    for parameter in event['parameters']:
        tokens = parameter.get('expression', {}).get('tokens', [])
        if len(tokens) == 1 and 'integer' in tokens[0]:
            return tokens[0]['integer']
    return None


def _lives_le0(event):
    if event['type'] != -7 or event['opcode'] != -3 or not event['parameters']:
        return False
    expression = event['parameters'][0].get('expression')
    if not expression or expression.get('comparison') != 2:
        return False
    tokens = expression.get('tokens', [])
    return len(tokens) == 1 and tokens[0].get('integer') == 0


def _has_lives_le0(group):
    return any(_lives_le0(event) for event in _conditions(group))


def _object_event(event, opcode, oi):
    return event['type'] == 2 and event['opcode'] == opcode and (event['oi'] & 0x7FFF) == oi


def _sets_flag(group, oi, flag):
    return any(_object_event(e, 35, oi) and _flag_expression(e) == flag for e in _actions(group))


def _flag_condition(group, oi, flag, opcode):
    return any(_object_event(e, opcode, oi) and _flag_expression(e) == flag for e in _conditions(group))


def _writes_global(group, index):
    return any((global_write(e) or {}).get('index') == index for e in _actions(group))


def _starts_loop(group, name):
    for event in _actions(group):
        if event['type'] == -1 and event['opcode'] == 14 and event['parameters']:
            tokens = event['parameters'][0].get('expression', {}).get('tokens', [])
            if len(tokens) == 1 and tokens[0].get('string') == name:
                return True
    return False


def _calls_sub_event(group):
    return any(e['type'] == -1 and e['opcode'] == 43 for e in _actions(group))


def _goto_level(group):
    return any(e['type'] == -3 and e['opcode'] == 2 for e in _actions(group))


def _set_reads_global(group, oi, opcode, index):
    for event in _actions(group):
        if _object_event(event, opcode, oi):
            for parameter in event['parameters']:
                for token in parameter.get('expression', {}).get('tokens', []):
                    if token.get('global_index') == index:
                        return True
    return False


def _group_spec(group, number):
    return {'source_group': number, 'offset': group['runtime_offset'], 'size': group['size'],
            'flags': group['flags'],
            'action_offset': group['actions'][0]['runtime_offset'] if group['actions'] else None,
            'conditions': [{'offset': c['runtime_offset'], 'size': c['size']}
                           for c in group['conditions']]}


def _is_down_latch(group):
    return (_sets_flag(group, P_HIT_OI, DOWN_FLAG)
            and _sets_flag(group, P1_FLAG_OI, P1_DOWN_FLAG)
            and _writes_global(group, COMMAND_GLOBAL))


def _is_action_strip(group):
    return _has_lives_le0(group) and _starts_loop(group, ACTION_STRIP_LOOP)


def _is_grace_counter(group):
    return (_has_lives_le0(group)
            and _flag_condition(group, P_HIT_OI, DOWN_FLAG, -24)
            and _calls_sub_event(group))


def _is_retry_reload(group):
    return (_goto_level(group)
            and _set_reads_global(group, PLAYER_OI, 2, 93)
            and _set_reads_global(group, PLAYER_OI, 3, 94)
            and _starts_loop(group, HANDOFF_LOOP)
            and _flag_condition(group, P2_FLAG_OI, RETRY_ARM_FLAG, -25))


SIGNATURES = {'down_latch': _is_down_latch, 'action_strip': _is_action_strip,
              'grace_counter': _is_grace_counter, 'retry_reload': _is_retry_reload}


def _is_statue_save(group):
    # The statue accept path compares the alterable string "セーブカウント"; a
    # story-flag area checkpoint also writes G93/G94/G95 but lacks this marker.
    for event in _conditions(group):
        if event['type'] == 2 and event['opcode'] in (-36, -41):
            for parameter in event['parameters']:
                for token in parameter.get('expression', {}).get('tokens', []):
                    if token.get('string') == 'セーブカウント':
                        return True
    return False


def _checkpoint_candidates(groups):
    rows = []
    for number, group in enumerate(groups):
        if not all(_writes_global(group, index) for index in CHECKPOINT_GLOBALS):
            continue
        never = any(c['type'] == -1 and c['opcode'] == -2 for c in group['conditions'])
        no_good = bool(group['flags'] & NO_GOOD_FLAG)
        kind = 'never_twin' if never else 'no_good' if no_good else 'live'
        rows.append({**_group_spec(group, number), 'kind': kind, 'never_gated': never,
                     'no_good': no_good, 'statue_save': _is_statue_save(group)})
    return rows


def detect_resource(frame):
    groups = frame['events']['groups']
    result = {}
    for name, predicate in SIGNATURES.items():
        matches = [number for number, group in enumerate(groups) if predicate(group)]
        row = {'groups': matches, 'present': bool(matches), 'unique': len(matches) == 1}
        if len(matches) == 1:
            row['spec'] = _group_spec(groups[matches[0]], matches[0])
        result[name] = row
    candidates = _checkpoint_candidates(groups)
    live = [row['source_group'] for row in candidates if row['kind'] == 'live']
    statue = [row['source_group'] for row in candidates if row['statue_save']]
    result['checkpoint_writer'] = {'groups': [row['source_group'] for row in candidates],
                                   'candidates': candidates, 'live_groups': live,
                                   'statue_save_groups': statue, 'present': bool(candidates),
                                   'unique_live': len(live) == 1, 'unique_statue': len(statue) == 1}
    return result


def build_profile(dat_path, resources=GAMEPLAY_RESOURCES):
    resources = list(resources)
    rows = []
    with GameFile(dat_path) as game:
        for resource in resources:
            frame = next(game.frames([resource], include_instances=True))
            rows.append({'resource': resource, **detect_resource(frame)})
    return {'schema': SCHEMA, 'dat_sha256': DAT_SHA256,
            'activation': 'offline_detection_only_never_mutates',
            'player_slot': 'slot 0 only; the original program never references slot 1',
            'game_over': 'no screen/continue counter; retry is a checkpoint reload of the same resource',
            'resources': rows}


def main():
    import argparse
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dat', type=Path, default=root / 'Blood root.dat')
    parser.add_argument('--output', type=Path,
                        default=root / '_dev' / 'qoder' / 'm25-death' / 'death-chain-profile.json')
    args = parser.parse_args()
    profile = build_profile(args.dat)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(profile, ensure_ascii=True, allow_nan=False, indent=1),
                           encoding='utf-8')
    summary = {r['resource']: {name: r[name]['groups'] for name in SIGNATURES}
               | {'checkpoint_statue': r['checkpoint_writer']['statue_save_groups']}
               for r in profile['resources']}
    print(json.dumps({'output': str(args.output), 'by_resource': summary}, ensure_ascii=True))


if __name__ == '__main__':
    main()