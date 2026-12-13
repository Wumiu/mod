"""Persisted source-bound catalog of the weapon-data closure + attribute pipeline.

M3 offline unification. Three retained analyses existed separately but nothing
bound them into one persisted, digest-checked artifact:

  * weapon data root 1513 (335 groups, resource 9) - the manifest compiler
    ``tools/weapon_data_profile.compile_manifest`` existed but was never
    persisted; this module persists and validates it, and additionally binds
    every scope row to the live group table of the pinned DAT.
  * attribute finalizer block 8701..8759 (39 groups) - re-extracted fresh from
    the DAT and cross-checked against attribute-domain-split.json (verdicts,
    offsets, flags) and m3-attr/admission-analysis.json (per-group admission).
  * the nine reinforcement counters (666/667/668/669/686/687/983/986/987) -
    writer summaries bound to the retained finalizer block and admission
    analysis; their forced zeroing in the replica is documented, not changed.

Every row carries runtime_offset + the structural event digest used by
tools/runtime_map.py, and ``replay_enabled`` is false everywhere. This is
detection/unification only: the 1/39 finalizer filter, the pending-counter
zeroing and the NativeEventDomain default limits are left untouched for the
main hand; activating any of it is live-bound.

Read-only on the container. Usage:
  py -3.10 -m tools.equipment_attribute_catalog [--dat PATH] [--output PATH] [--force]
"""
import argparse
import hashlib
import json
from pathlib import Path

from tools.fusion_chunks import GameFile
from tools.native_profile import DAT_SHA256
from tools.runtime_map import digest
from tools.weapon_data_profile import compile_manifest, validate_manifest
from tools.weapon_profile import DEFAULT_LIMITS

SCHEMA = 'bloodroot.equipment_attribute_catalog.v1'
ROOT = Path(__file__).resolve().parents[1]
DAT = ROOT / 'Blood root.dat'
RESOURCE = 9
SCOPE = ROOT / '_dev/verification/role-data-scope-1513-20261028.json'
BOUNDARY = ROOT / '_dev/verification/native-weapon-constructor-boundary-20261028-v2.json'
DOMAIN_SPLIT = ROOT / '_dev/qoder/attribute-domain-split.json'
FINALIZER_BLOCK = ROOT / '_dev/qoder/attribute-finalizer-block.json'
ADMISSION = ROOT / '_dev/qoder/m3-attr/admission-analysis.json'
FINALIZERS_PATCH = ROOT / '_dev/qoder/m3-attr/character-profile-finalizers.patch'
OUTPUT = ROOT / '_dev/qoder/m3-equipment/equipment-attribute-catalog.json'
COUNTER_OIS = (666, 667, 668, 669, 686, 687, 983, 986, 987)
ATTRIBUTE_GROUP_COUNT = 39


def _load(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def _file_sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _relative(path):
    try:
        return str(Path(path).resolve().relative_to(ROOT)).replace('\\', '/')
    except ValueError:
        return str(path)


def attribute_rows(groups, split, admission):
    """Bind each retained attribute group to the fresh DAT group table."""
    admissions = {row['group']: row for row in admission['groups']}
    rows = []
    for retained in split['groups']:
        number = retained['group']
        if not isinstance(number, int) or not 0 <= number < len(groups):
            raise ValueError('attribute group outside resource: %r' % number)
        fresh = groups[number]
        if fresh['runtime_offset'] != retained['runtime_offset']:
            raise ValueError('attribute runtime offset drifted: group %d' % number)
        if fresh['flags'] != retained['flags']:
            raise ValueError('attribute group flags drifted: group %d' % number)
        adm = admissions.get(number)
        if adm is None:
            raise ValueError('attribute group missing from admission analysis: %d' % number)
        if adm['domain_verdict'] != retained['verdict']:
            raise ValueError('attribute verdict sources disagree: group %d' % number)
        if adm['in_compiled_closure'] != retained['in_compiled_closure']:
            raise ValueError('attribute closure sources disagree: group %d' % number)
        if adm['group_flags'] != fresh['flags']:
            raise ValueError('admission flags disagree with DAT: group %d' % number)
        required_change = adm.get('required_change', adm.get('change'))
        if required_change is None:
            raise ValueError('admission row lacks a change verdict: group %d' % number)
        rows.append({'group': number, 'runtime_offset': fresh['runtime_offset'],
                     'size': fresh['size'], 'flags': fresh['flags'],
                     'event_digest': digest([fresh]),
                     'verdict': retained['verdict'],
                     'in_compiled_closure': retained['in_compiled_closure'],
                     'compiler_admits_today': adm['compiler_admits_group_today'],
                     'refusal': adm['refusal'], 'required_change': required_change,
                     'phase': adm['phase'], 'replay_enabled': False})
    if len(rows) != ATTRIBUTE_GROUP_COUNT:
        raise ValueError('attribute block group count changed')
    return rows


def counter_rows(admission, block):
    summaries = admission['reinforcement_counters']['summary']
    writers = block['reinforcement_counter_writers']
    names = block['pipeline_objects']
    rows = []
    for oi in COUNTER_OIS:
        key = str(oi)
        if key not in summaries or key not in writers or key not in names:
            raise ValueError('reinforcement counter missing from retained evidence: %d' % oi)
        summary = summaries[key]
        rows.append({'oi': oi, 'name': names[key],
                     'writer_sites': len(writers[key]),
                     'writer_actions': summary['writer_actions'],
                     'literal_zero_resets': summary['literal_zero_resets'],
                     'real_value_writes': summary['real_value_writes'],
                     'reset_groups': summary['reset_groups'],
                     'value_groups': summary['value_groups'],
                     'forced_zero_in_replica': True, 'replay_enabled': False})
    return rows


def catalog_digest(payload):
    body = {key: value for key, value in payload.items() if key != 'digest'}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=True).encode('utf-8')).hexdigest()


def assemble_payload(manifest, frame_events_sha256, attr_rows, counters, admission, inputs):
    verdicts = {}
    for row in attr_rows:
        verdicts[row['verdict']] = verdicts.get(row['verdict'], 0) + 1
    pure = [row for row in attr_rows if row['verdict'] == 'pure-attribute']
    payload = {
        'schema': SCHEMA, 'dat_sha256': DAT_SHA256, 'build': 295,
        'readonly': True, 'replay_enabled': False,
        'generated_by': 'tools/equipment_attribute_catalog.py',
        'inputs': inputs,
        'frame_resource': RESOURCE, 'frame_events_sha256': frame_events_sha256,
        'weapon_manifest': manifest,
        'attribute_pipeline': {
            'block_range': [8701, 8759], 'group_count': len(attr_rows),
            'verdict_counts': verdicts,
            'in_compiled_closure': [row['group'] for row in attr_rows if row['in_compiled_closure']],
            'admits_today_total': sum(row['compiler_admits_today'] for row in attr_rows),
            'admits_today_pure_attribute': sum(row['compiler_admits_today'] for row in pure),
            'rows': attr_rows},
        'reinforcement_counters': {
            'counter_ois': list(COUNTER_OIS),
            'writer_groups_total': admission['reinforcement_counters']['writer_groups_total'],
            'writer_groups_admitted_today': admission['reinforcement_counters']['writer_groups_admitted_today'],
            'rows': counters},
        'domain_capacity': {
            'native_default_limits': DEFAULT_LIMITS,
            'weapon_closure_requires': manifest['domain'],
            'note': 'native_event_domain.js enforces DEFAULT_LIMITS unless the caller passes '
                    'expanded limits; the 335-group weapon closure needs members=512/actors=64/depth=512.'},
        'live_guards': {
            'finalizer_filter': 'tools/character_profile.py:187-191 admits only the single '
                                '629.AV36=(629.AV36+681.AV30)*0.01+1 shape (group 8748); len!=1 raises',
            'finalizers_patch': {'path': _relative(FINALIZERS_PATCH), 'applied': False},
            'pending_counter_zeroing': 'tools/character_core.js:130 zeroes AV2 of all nine '
                                       'pending_counters; tools/character_profile.py:221 still lists all nine',
            'event_domain_limits': 'tools/native_event_domain.js:10 DEFAULT_LIMITS '
                                   'members=128/actors=128/depth=144'},
        'unresolved': [
            'Activating the 335-group weapon closure needs the expanded NativeEventDomain limits '
            'passed by a live adapter plus two-machine acceptance; nothing here wires it.',
            'The attribute finalizer filter still admits 1/39 groups; the retained '
            'character-profile-finalizers.patch (19 encodable, 24 with actors 607/679) is NOT applied.',
            'The nine reinforcement counters stay forced to zero in the replica; driving them from '
            'P2 upgrade commands without borrowing qualifier-93 flag0 is live-bound '
            '(m3-attr/admission-analysis.json reinforcement_counters.p2_proposal).',
            'Ordering, per-frame repetition and status-effect interaction of the attribute pipeline '
            'cannot be proven statically; they need the live trial.',
        ],
    }
    payload['digest'] = catalog_digest(payload)
    return payload


def validate_catalog(payload):
    if not isinstance(payload, dict) or set(payload) != {
            'schema', 'dat_sha256', 'build', 'readonly', 'replay_enabled', 'generated_by',
            'inputs', 'frame_resource', 'frame_events_sha256', 'weapon_manifest',
            'attribute_pipeline', 'reinforcement_counters', 'domain_capacity',
            'live_guards', 'unresolved', 'digest'}:
        raise ValueError('invalid equipment/attribute catalog')
    if payload['schema'] != SCHEMA or payload['dat_sha256'] != DAT_SHA256:
        raise ValueError('catalog belongs to another build')
    if payload['readonly'] is not True or payload['replay_enabled'] is not False:
        raise ValueError('catalog must stay read-only and replay-disabled')
    validate_manifest(payload['weapon_manifest'])
    pipeline = payload['attribute_pipeline']
    if pipeline['group_count'] != ATTRIBUTE_GROUP_COUNT or len(pipeline['rows']) != ATTRIBUTE_GROUP_COUNT:
        raise ValueError('attribute block group count changed')
    offsets = [row['runtime_offset'] for row in pipeline['rows']]
    if offsets != sorted(set(offsets)):
        raise ValueError('attribute offsets are not unique and ordered')
    counters = payload['reinforcement_counters']
    if counters['counter_ois'] != list(COUNTER_OIS) or len(counters['rows']) != len(COUNTER_OIS):
        raise ValueError('reinforcement counter set changed')
    for row in pipeline['rows'] + counters['rows']:
        if row['replay_enabled'] is not False:
            raise ValueError('catalog rows must stay replay-disabled')
    if payload['digest'] != catalog_digest(payload):
        raise ValueError('catalog digest failed')
    return payload


def build_catalog(dat_path=DAT, scope=SCOPE, boundary=BOUNDARY, domain_split=DOMAIN_SPLIT,
                  finalizer_block=FINALIZER_BLOCK, admission_path=ADMISSION):
    manifest = validate_manifest(compile_manifest(scope, boundary, dat_path))
    split = _load(domain_split)
    admission = _load(admission_path)
    block = _load(finalizer_block)
    with GameFile(Path(dat_path)) as game:
        sha = hashlib.sha256(game.data).hexdigest()
        if sha != DAT_SHA256:
            raise ValueError('unsupported DAT build: ' + sha)
        frame = next(game.frames([RESOURCE]))
    groups = frame['events']['groups']
    for row in manifest['groups']:
        number = row['group']
        if not 0 <= number < len(groups):
            raise ValueError('weapon scope group outside resource: %d' % number)
        fresh = groups[number]
        if fresh['runtime_offset'] != row['runtime_offset'] or fresh['size'] != row['size']:
            raise ValueError('weapon scope row does not bind to the DAT: group %d' % number)
    attr_rows = attribute_rows(groups, split, admission)
    counters = counter_rows(admission, block)
    inputs = [{'path': _relative(path), 'sha256': _file_sha256(path)}
              for path in (scope, boundary, domain_split, finalizer_block, admission_path)]
    return assemble_payload(manifest, frame['events_sha256'], attr_rows, counters, admission, inputs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dat', type=Path, default=DAT)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    parser.add_argument('--force', action='store_true', help='overwrite retained evidence')
    args = parser.parse_args()
    if args.output.exists() and not args.force:
        raise SystemExit('refusing to overwrite retained evidence: %s (use --force)' % args.output)
    payload = validate_catalog(build_catalog(args.dat))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('w', encoding='utf-8', newline='\n') as stream:
        json.dump(payload, stream, ensure_ascii=True, indent=1)
        stream.write('\n')
    print(json.dumps({
        'output': str(args.output),
        'weapon_groups': payload['weapon_manifest']['group_count'],
        'attribute_groups': payload['attribute_pipeline']['group_count'],
        'verdict_counts': payload['attribute_pipeline']['verdict_counts'],
        'admits_today_pure_attribute': payload['attribute_pipeline']['admits_today_pure_attribute'],
        'counters': len(payload['reinforcement_counters']['rows']),
        'digest': payload['digest'],
    }, ensure_ascii=True, indent=1))


if __name__ == '__main__':
    main()