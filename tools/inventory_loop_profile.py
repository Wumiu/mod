"""M5 inventory save-loop proof: mechanical re-extraction of G1400..G1549 semantics.

Offline, read-only, source-bound. Scans ALL resources of the pinned build-295
DAT for every event group that touches the inventory global window through the
detection channels below, renders the touching groups, extracts the fast-loop
structure (start sites / handlers / iteration counts), and answers the M5
blocker "库存保存循环 1400+index / 1500+index 的完整语义未证明" with per-site raw
expressions plus decoded indexes instead of the hand-written prose currently
hardcoded in _dev/qoder/m8-save/build_deliverables.py (inventory_1400_1500).

Detection channels (a group is reported with the channels that fired):
  a  global_write       - system action opcodes 3/4/5/27..38 whose target
                          (code 49 direct short, or code 52 expression decoded
                          value-1) lands in the detection window.
  b  global_compare     - system condition opcodes -8/-28, parameter code 49
                          (direct) or code 52 (expression, value-1).
  c  expression_token   - any {'global_index': N} token with N in 1400..1549
                          anywhere in any parameter expression (static read).
  d  dynamic_index      - code-52 global-index expression that is not a single
                          integer: contains an integer literal in 1400..1550
                          (base + LoopIndex) or dereferences ドロップアイテム
                          AV0 (the drop record key). Decoded index is the
                          runtime rule "expression value - 1", never a guess.
  e  loop_association   - start/handler groups of the inventory fast loops
                          (手持ちアイテム / アイテム開始処理 / アイテム最大数 /
                          アイテム補充) and handlers of loops they start
                          (データ取得), even when no global site fires.

Detection window: decoded 1400..1549 for direct/static-token sites; decoded
1399..1549 for code-52 expression sites (raw literals 1400..1550), because the
proven value-1 rule shifts the loop's raw 1400/1500 bases to runtime 1399/1499.

Index-base evidence (proven from the pinned EXE; code 52 is one-based on EVERY
channel, code 49 and static G tokens are direct 0-based):
  * shared resolver VA 0x442150 used by opcode 3 (0x442350) and opcode 5
    (0x4425f0): cmp word[rec+0x10],0x34 -> evaluate -> dec eax (all CValue
    branches); else movsx eax,word[rec+0x12] (direct short).
  * opcode 28 handler VA 0x442260 and opcode 32 handler VA 0x4424e0: inline
    "value + -1" before the CValue array store
    (_dev/rea/extended-global-actions.json).
  * condition -8 handler VA 0x441b60: code==0x34 branch evaluates then
    "lea edx,[eax-1]"; condition -28 handler VA 0x4416c0: direct short only.
  * dynamic global READ expression function (token -1,2) handler VA 0x442880:
    evaluate argument -> dec edx -> getter; static G token (-1,24) handler
    VA 0x442900: embedded short index, no decrement.
  * fast-loop counter is 0-based: interpreter 0x440ab0 initializes [rec+6]=0
    (0x440c58), runs the handler, then increments (0x440e22) and compares
    against N; LoopIndex getter VA 0x441180 returns [rec+6].
  * tools/fusion_chunks.py GLOBAL_WRITES/global_write encodes the value-1 rule
    for even opcodes 27..38; this module additionally applies it to opcodes
    3/4/5 carrying code 52, per the shared-resolver evidence above.

Consequence: the 手持ちアイテム loop (LoopIndex 0..49) operates at RUNTIME on
G1399..G1448 (quantity) and G1499..G1548 (snapshot), not G1400..G1449 /
G1500..G1549 as the old prose assumed. Both the write and the compare/read sides
use the same value-1 rule, so the original is internally consistent; the old
"unresolved off-by-one" caveat compared a decoded write against an undecoded
condition. The live co-op observe/restore window has since been aligned to these
runtime banks (base 1399, 150 cells 1399..1548); see role_persistence_alignment.

This module is detection only: no writes to the DAT/EXE/Modules/save and no game
automation. The co-op alignment itself lives in coop/* and tools/native_role_trial.js.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / '_dev' / 'qoder' / 'm7-flow'))

from tools.fusion_chunks import GameFile, GLOBAL_WRITES, global_write  # noqa: E402
from m7_common import render_event, render_group, render_expression, open_game  # noqa: E402

SCHEMA = 'bloodroot.inventory_loop_proof.v1'
BUILD = 295
BANK_LO, BANK_HI = 1400, 1549
EXPR_LO = 1399                 # decoded window floor for code-52 sites (raw 1400 - 1)
RAW_LITERAL_LO, RAW_LITERAL_HI = 1400, 1550
NO_GOOD = 0x8000
INACTIVE = 0x4000
ITEM_VAR_OI = 961              # アイテム変数 (live working register)
DROP_ITEM_OI = 1132            # ドロップアイテム
LOOP_POSSESSION = '手持ちアイテム'
LOOP_START = 'アイテム開始処理'
LOOP_MAX = 'アイテム最大数'
LOOP_REPLENISH = 'アイテム補充'
LOOP_FETCH = 'データ取得'
INVENTORY_LOOPS = (LOOP_POSSESSION, LOOP_START, LOOP_MAX, LOOP_REPLENISH)

INDEX_CONVENTION = {
    'code_49': 'direct: parameter short is the 0-based runtime global index',
    'code_52': 'one_based_expression: runtime global index = expression value - 1; '
               'applies to action opcodes 3/4/5 AND 27..38 (shared resolver / inline '
               'dec) and to condition -8; condition -28 has no expression branch',
    'expression_read': 'dynamic global read function (token -1,2) also decodes '
                       'argument value - 1 (VA 0x442880 dec edx); static G token '
                       '(-1,24) uses its embedded 0-based index directly (VA 0x442900)',
    'loop_index_base': '0-based: fast-loop interpreter 0x440ab0 sets counter 0 '
                       '(0x440c58), runs handlers, then increments (0x440e22); '
                       'LoopIndex getter VA 0x441180 returns the counter',
    'evidence': [
        'pinned EXE disassembly: shared resolver VA 0x442150 (called by opcode 3 '
        'VA 0x442350 and opcode 5 VA 0x4425f0): cmp word[rec+0x10],0x34 -> '
        'evaluate -> dec eax; non-52 branch movsx direct short',
        '_dev/rea/extended-global-actions.json: opcode 28 VA 0x442260 "iVar5 = '
        'iVar5 + -1"; opcode 32 VA 0x4424e0 getter called with "iVar4 + -1"',
        'pinned EXE disassembly: condition -8 VA 0x441b60 code-52 branch '
        'lea edx,[eax-1]; condition -28 VA 0x4416c0 direct short only',
        'pinned EXE disassembly: expression system-function table 0x48bf9c; '
        'opcode 2 (dynamic global read) VA 0x442880 dec edx before getter '
        '0x4048f0; opcode 24 (static G) VA 0x442900 no decrement',
        'pinned EXE disassembly: fast-loop interpreter 0x440ab0 counter init 0 / '
        'post-handler increment; getter VA 0x441180',
        'tools/fusion_chunks.py GLOBAL_WRITES / global_write (even-opcode subset)',
    ],
    'verdict': 'raw code-52 "1400+LoopIndex" and "1500+LoopIndex" decode to runtime '
               '1399+slot / 1499+slot on write, compare AND read sides alike; the '
               'original loop is internally consistent and its runtime banks are '
               'G1399..G1448 (quantity) and G1499..G1548 (snapshot)',
}


def _in_window(number, expression_site):
    if type(number) is not int:
        return False
    return (EXPR_LO if expression_site else BANK_LO) <= number <= BANK_HI


def _tokens(parameter):
    return parameter.get('expression', {}).get('tokens', [])


def _integer_literals(parameter):
    return [t['integer'] for t in _tokens(parameter) if type(t.get('integer')) is int]


def _loop_names(parameter):
    names = []
    tokens = _tokens(parameter)
    for index, token in enumerate(tokens):
        if token.get('type') == -1 and token.get('opcode') == 46:
            for follower in tokens[index + 1:]:
                if type(follower.get('string')) is str:
                    names.append(follower['string'])
                    break
    return names


def _drop_key_reference(parameter):
    return any(t.get('oi') == DROP_ITEM_OI and t.get('alterable_index') == 0
               for t in _tokens(parameter))


def _dynamic_bank_literal(parameter):
    if len(_tokens(parameter)) == 1:
        return None
    for value in _integer_literals(parameter):
        if RAW_LITERAL_LO <= value <= RAW_LITERAL_HI:
            return value
    return None


def decode_code52(parameter, objects, loop_iterations=None):
    """Decode a code-52 global-index expression under the proven value-1 rule."""
    tokens = _tokens(parameter)
    rendered = render_expression(parameter, objects)
    row = {'index_mode': 'one_based_expression', 'raw_expression': rendered,
           'raw_hex': parameter.get('raw_hex')}
    if len(tokens) == 1 and type(tokens[0].get('integer')) is int:
        number = tokens[0]['integer']
        row['source_index_number'] = number
        row['decoded'] = number - 1 if 1 <= number <= 65536 else None
        if row['decoded'] is None:
            row['engine_special_or_invalid_index'] = True
        return row
    row['index_mode'] = 'dynamic_expression'
    row['decoded'] = None
    row['decode_rule'] = 'runtime index = expression value - 1'
    row['bank_base_literal'] = _dynamic_bank_literal(parameter)
    if _drop_key_reference(parameter):
        row['index_source'] = 'ドロップアイテム.AV0 (drop record key, raw 1400..1499)'
    literals = _integer_literals(parameter)
    names = _loop_names(parameter)
    if len(literals) == 1 and len(names) == 1 and ' + ' in (rendered or '') \
            and loop_iterations and isinstance(loop_iterations.get(names[0]), int):
        base, count = literals[0], loop_iterations[names[0]]
        row['decoded_range'] = [base - 1, base - 1 + count - 1]
        row['range_derivation'] = 'raw %d + LoopIndex(%s) with LoopIndex 0..%d, ' \
                                  'code-52 value-1' % (base, names[0], count - 1)
    return row


def _compare_site(event, objects, loop_iterations):
    if event['type'] != -1 or event['opcode'] not in (-8, -28) or not event['parameters']:
        return None
    parameter = event['parameters'][0]
    code = parameter.get('code')
    if code == 49 and 'index' in parameter:
        if not _in_window(parameter['index'], False):
            return None
        return {'channel': 'global_compare', 'index_mode': 'direct',
                'decoded': parameter['index'], 'raw_expression': None,
                'raw_hex': parameter.get('raw_hex')}
    if code == 52:
        row = decode_code52(parameter, objects, loop_iterations)
        if _in_window(row.get('decoded'), True):
            return {'channel': 'global_compare', **row}
        if row.get('bank_base_literal') is not None or row.get('index_source'):
            return {'channel': 'dynamic_index', **row}
    return None


def _write_site(event, objects, loop_iterations):
    if event['type'] != -1 or event['opcode'] not in GLOBAL_WRITES or not event['parameters']:
        return None
    parameter = event['parameters'][0]
    operation = GLOBAL_WRITES[event['opcode']][0]
    code = parameter.get('code')
    if code == 49 and 'index' in parameter:
        if not _in_window(parameter['index'], False):
            return None
        return {'channel': 'global_write', 'operation': operation, 'index_mode': 'direct',
                'decoded': parameter['index'], 'raw_expression': None,
                'raw_hex': parameter.get('raw_hex')}
    if code == 52:
        row = decode_code52(parameter, objects, loop_iterations)
        if _in_window(row.get('decoded'), True):
            return {'channel': 'global_write', 'operation': operation, **row}
        if row.get('bank_base_literal') is not None or row.get('index_source'):
            return {'channel': 'dynamic_index', 'operation': operation, **row}
    return None


def event_sites(event, side, objects, loop_iterations=None):
    sites = []
    if side == 'action':
        site = _write_site(event, objects, loop_iterations)
        if site is not None:
            sites.append({'opcode': event['opcode'], **site})
    else:
        site = _compare_site(event, objects, loop_iterations)
        if site is not None:
            sites.append({'opcode': event['opcode'], **site})
    for parameter in event['parameters']:
        for token in _tokens(parameter):
            if _in_window(token.get('global_index'), False):
                sites.append({'channel': 'expression_token', 'opcode': event['opcode'],
                              'index_mode': 'token_read', 'decoded': token['global_index'],
                              'raw_expression': render_expression(parameter, objects),
                              'raw_hex': parameter.get('raw_hex')})
    for site in sites:
        site['side'] = side
        site['rendered'] = render_event(event, objects)
        site['oi'] = event['oi']
        site['event_type'] = event['type']
    return sites


def _loop_name(event):
    if not event['parameters']:
        return None
    tokens = _tokens(event['parameters'][0])
    if len(tokens) == 1 and type(tokens[0].get('string')) is str:
        return tokens[0]['string']
    return None


def _loop_iterations(event):
    if len(event['parameters']) < 2:
        return None
    parameter = event['parameters'][1]
    tokens = _tokens(parameter)
    if len(tokens) == 1 and type(tokens[0].get('integer')) is int:
        return tokens[0]['integer']
    if 'short' in parameter:
        return parameter['short']
    return None


def extract_loops(groups):
    starts, handlers = {}, {}
    for number, group in enumerate(groups):
        for event in group['actions']:
            if event['type'] == -1 and event['opcode'] == 14:
                name = _loop_name(event)
                if name is not None:
                    starts.setdefault(name, []).append(
                        {'group': number, 'iterations': _loop_iterations(event)})
        for event in group['conditions']:
            if event['type'] == -1 and event['opcode'] == -16:
                name = _loop_name(event)
                if name is not None:
                    handlers.setdefault(name, []).append(number)
    loops = {}
    for name in sorted(set(starts) | set(handlers)):
        iterations = sorted({s['iterations'] for s in starts.get(name, [])
                             if type(s['iterations']) is int})
        loops[name] = {'iterations': iterations,
                       'start_groups': [s['group'] for s in starts.get(name, [])],
                       'start_sites': starts.get(name, []),
                       'handler_groups': handlers.get(name, [])}
    return loops


def _creates_drop(group):
    for event in group['actions']:
        if event['type'] == -5 and (event['oi'] & 0x7FFF) == DROP_ITEM_OI:
            return True
        for parameter in event['parameters']:
            if parameter.get('created_object', {}).get('oi') == DROP_ITEM_OI:
                return True
    return False


def _always_only(group):
    return all(c['type'] == -1 and c['opcode'] == -1 for c in group['conditions'])


def _snapshot_site(sites):
    return any(s['side'] == 'action' and (s.get('bank_base_literal') in (1500, 1501)
                                         or (s.get('decoded_range')
                                             and s['decoded_range'][0] >= 1499))
               for s in sites)


def classify(group, sites, handler_of):
    """Shape-based classification; 'other' when no signature is provable."""
    if group['flags'] & NO_GOOD:
        return 'debug'
    if _always_only(group) and any(s['side'] == 'action' and s.get('decoded') in (1399, 1499)
                                   for s in sites):
        return 'activation'
    if LOOP_REPLENISH in handler_of:
        return 'replenish'
    if LOOP_START in handler_of:
        return 'load'
    if LOOP_POSSESSION in handler_of:
        if _creates_drop(group):
            return 'spill'
        if _snapshot_site(sites):
            return 'snapshot'
        return 'quantity_bank'
    return 'other'


def _activation_details(group, objects):
    rows = []
    for event in group['actions']:
        if event['type'] != -1 or event['opcode'] not in GLOBAL_WRITES:
            continue
        parameters = event['parameters']
        if not parameters or parameters[0].get('code') != 52:
            continue
        target = decode_code52(parameters[0], objects)
        if target.get('decoded') not in (1399, 1499):
            continue
        row = {'raw_target': target.get('source_index_number'), 'decoded_target': target['decoded'],
               'value_rendered': render_event(event, objects), 'value_source': None}
        for parameter in parameters[1:]:
            for token in _tokens(parameter):
                if 'oi' in token and token.get('alterable_index') == 1:
                    row['value_source'] = {'oi': token['oi'],
                                           'name': objects.get(token['oi'], {}).get('name'),
                                           'alterable_index': 1}
        rows.append(row)
    return rows


def scan_resource(frame, objects):
    groups = (frame.get('events') or {}).get('groups', [])
    loops = extract_loops(groups)
    loop_iterations = {name: loop['iterations'][0] for name, loop in loops.items()
                       if len(loop['iterations']) == 1}
    handler_of = {}
    for name, loop in loops.items():
        for number in loop['handler_groups']:
            handler_of.setdefault(number, []).append(name)
    associated = {}
    for name in INVENTORY_LOOPS:
        loop = loops.get(name)
        if not loop:
            continue
        for number in loop['start_groups'] + loop['handler_groups']:
            associated.setdefault(number, []).append(name)
    inventory_numbers = set(associated)
    for name, loop in loops.items():
        if name != LOOP_FETCH:
            continue
        if inventory_numbers.intersection(loop['start_groups']):
            for number in loop['handler_groups']:
                associated.setdefault(number, []).append(name + ' (transitive handler)')
    rows = []
    for number, group in enumerate(groups):
        sites = []
        for side in ('conditions', 'actions'):
            for event in group[side]:
                sites.extend(event_sites(event, 'condition' if side == 'conditions' else 'action',
                                           objects, loop_iterations))
        if not sites and number not in associated:
            continue
        channels = sorted({s['channel'] for s in sites})
        if not sites:
            channels = ['loop_association']
        elif number in associated:
            channels.append('loop_association')
        transitive = any('(transitive handler)' in n for n in associated.get(number, []))
        row = {'index': number, 'flags': group['flags'],
               'no_good': bool(group['flags'] & NO_GOOD),
               'inactive': bool(group['flags'] & INACTIVE),
               'channels': channels,
               'associated_loops': associated.get(number, []),
               'handler_of_loops': handler_of.get(number, []),
               'classification': classify(group, sites, handler_of.get(number, [])),
               'rendered': render_group(group, objects, limit=8 if transitive else None),
               'render_truncated': transitive,
               'global_sites': sites}
        if row['classification'] == 'activation':
            row['activation_details'] = _activation_details(group, objects)
        rows.append(row)
    touched = {row['index'] for row in rows}
    relevant_loops = {name: loop for name, loop in loops.items()
                      if name in INVENTORY_LOOPS or name == LOOP_FETCH
                      or touched.intersection(loop['handler_groups'])
                      or touched.intersection(loop['start_groups'])}
    return {'resource': frame['index'], 'frame_name': frame['name'],
            'group_count': len(groups), 'groups': rows, 'loops': relevant_loops}


def build_scan(dat_path):
    game, sha = open_game(dat_path)
    try:
        if game.build != BUILD:
            raise SystemExit('unsupported build: %s' % game.build)
        resources = [scan_resource(frame, game.objects) for frame in game.frames()]
        objects = {str(oi): obj for oi, obj in game.objects.items()
                   if oi in (ITEM_VAR_OI, DROP_ITEM_OI)
                   or 'データ取得' in obj['name'] or 'アイテム' in obj['name']}
        build = game.build
    finally:
        game.close()
    return {'dat_sha256': sha, 'build': build, 'objects': objects, 'resources': resources}


def _r9(scan):
    return next((r for r in scan['resources'] if r['resource'] == 9), {'groups': [], 'loops': {}})


def prose_discrepancies(scan, prose_path):
    """Mechanically compare the hand-written prose key against the fresh scan."""
    rows = []
    if not prose_path.exists():
        return [{'topic': 'prose_source', 'finding': 'save-payload-sources.json absent'}]
    prose = json.loads(prose_path.read_text(encoding='utf-8')).get('inventory_1400_1500') or {}
    r9 = _r9(scan)
    loops9 = r9.get('loops', {})
    possession = loops9.get(LOOP_POSSESSION, {})
    claimed = prose.get('start_sites_frame_9')
    actual = possession.get('start_groups')
    if claimed is not None and actual is not None and sorted(claimed) != sorted(actual):
        rows.append({'topic': 'start_sites_frame_9', 'prose': sorted(claimed), 'scan': sorted(actual),
                     'note': 'extra start site is the NO_GOOD debug group 25994'
                             if 25994 in actual and 25994 not in claimed else None})
    replenish = loops9.get(LOOP_REPLENISH)
    if replenish and replenish.get('handler_groups'):
        rows.append({'topic': 'replenish_loop_absent_from_prose',
                     'prose': 'no mention of アイテム補充',
                     'scan': {'handler_groups': replenish['handler_groups'],
                              'start_groups': replenish['start_groups'],
                              'iterations': replenish['iterations']}})
    rows.append({'topic': 'index_base_convention',
                 'prose': 'opcodes 3/5 code-52 expression value used as the 0-based index; '
                          'g79 write 1399+slot vs condition 1400+slot recorded as an '
                          'unresolved off-by-one',
                 'scan': 'shared resolver VA 0x442150 decrements code-52 values for opcodes '
                         '3/5 too; condition -8 and the dynamic global read function also '
                         'decrement; LoopIndex is 0-based. Both sides of g79 address '
                         '1399+slot: no internal off-by-one, but the whole loop runs one '
                         'cell BELOW the prose/co-op numbering',
                 'evidence': INDEX_CONVENTION['evidence']})
    rows.append({'topic': 'runtime_bank_ranges',
                 'prose': 'G(1400+slot) quantity 1400..1449; G(1500+slot) snapshot '
                          '1500..1549; 1450..1499 second drop bank',
                 'scan': 'runtime quantity G1399..G1448; runtime snapshot G1499..G1548; '
                         'drop/valuables keys raw 1450..1499 decode to G1449..G1498 '
                         '(贵重品開放 loop in resource 17 and pickup groups write them)'})
    activations = [g for g in r9.get('groups', []) if g['classification'] == 'activation']
    if activations:
        rows.append({'topic': 'activation_targets',
                     'prose': 'g6415 ALWAYS G1400=AV1; g13020 ALWAYS G1500=AV1 (lead numbers)',
                     'scan': [{'group': g['index'], 'details': g.get('activation_details')}
                              for g in activations],
                     'note': 'raw code-52 targets 1400/1500 decode to runtime G1399/G1499'})
    return rows


def slot_item_identity(scan):
    """Provable parts of the slot->item mapping; the rest stays unresolved."""
    r9 = _r9(scan)
    loops9 = r9.get('loops', {})
    fetch = loops9.get(LOOP_FETCH, {})
    max_handlers = loops9.get(LOOP_MAX, {}).get('handler_groups', [])
    spill_groups = [g['index'] for g in r9.get('groups', []) if g['classification'] == 'spill']
    key_sites = []
    for group in r9.get('groups', []):
        for event_render in group['rendered']['actions']:
            if 'データ取得' in event_render and ('AV0' in event_render or 'alterable(AV0)' in event_render):
                key_sites.append({'group': group['index'], 'rendered': event_render})
    provable = []
    if max_handlers:
        provable.append('アイテム最大数 handlers (r9 groups %s) set '
                        'dデータ取得オブジェ.AV0 := raw 1400+LoopIndex, run データ取得 x1, '
                        'then アイテム変数.AV(100+slot) := dデータ取得オブジェ.AV6: raw '
                        '1400..1449 is the record-key space of the data-fetch object and '
                        'AV6 holds the per-slot maximum' % max_handlers)
    if spill_groups:
        provable.append('spill groups (r9 %s) also key the fetch object with raw 1400+slot '
                        'and copy dデータ取得オブジェ.alterable_string into the created drop '
                        'name: the item identity (name) comes from the fetched record, not '
                        'from the global cell' % spill_groups)
    return {
        'provable': provable,
        'key_assignment_sites': key_sites,
        'fetch_loop': {'name': LOOP_FETCH, 'iterations': fetch.get('iterations'),
                       'handler_groups': fetch.get('handler_groups')},
        'unresolved': [
            'which storage (datagrid/INI) the データ取得 handlers read and the actual '
            'key->item/max/name table contents are not proven by the event source alone',
            'whether slot order has any meaning beyond the fetch record key is unresolved',
        ],
    }


def build_artifact(scan, prose_path):
    resources = scan['resources']
    activation = []
    for row in resources:
        for group in row['groups']:
            if group['classification'] == 'activation':
                activation.append({'resource': row['resource'], 'group': group['index'],
                                   'flags': group['flags'],
                                   'details': group.get('activation_details'),
                                   'sites': [s['rendered'] for s in group['global_sites']]})
    targets = {}
    for entry in activation:
        for detail in entry.get('details') or []:
            targets.setdefault((entry['resource'], detail['decoded_target']), []).append(entry['group'])
    same_target = [{'resource': resource, 'decoded_target': target, 'groups': numbers,
                    'note': 'multiple ALWAYS writers; static source order listed, net '
                            'per-frame value is live-bound'}
                   for (resource, target), numbers in sorted(targets.items()) if len(numbers) > 1]
    return {
        'schema': SCHEMA, 'dat_sha256': scan['dat_sha256'], 'build': BUILD,
        'readonly': True, 'generated_by': 'tools/inventory_loop_profile.py',
        'index_convention': INDEX_CONVENTION,
        'detection_channels': ['global_write', 'global_compare', 'expression_token',
                               'dynamic_index', 'loop_association'],
        'bank_range': [BANK_LO, BANK_HI],
        'detection_window': {'direct_and_static_tokens': [BANK_LO, BANK_HI],
                             'code52_decoded': [EXPR_LO, BANK_HI],
                             'code52_raw_literals': [RAW_LITERAL_LO, RAW_LITERAL_HI]},
        'runtime_loop_banks': {'quantity': [1399, 1448], 'snapshot': [1499, 1548],
                               'drop_valuables': [1449, 1498]},
        'objects': scan['objects'],
        'resources': resources,
        'activation': activation,
        'activation_same_target_writers': same_target,
        'slot_item_identity': slot_item_identity(scan),
        'old_prose_discrepancies': prose_discrepancies(scan, prose_path),
        'role_persistence_alignment': {
            'status': 'aligned_offline',
            'inventory_keys': '1399..1548 (150 cells, coop/role_persistence.py observe path, base 1399)',
            'item_state_keys': '1499..1548 observed (tools/native_role_trial.js g(1499+i)x50); '
                               'the same cells as inventory[100:150], so restoration adds no '
                               'separate item_state operations',
            'restore_coverage': 'single coverage: inventory keys 1399..1548 span quantity '
                                '1399..1448, drop/valuables 1449..1498 and snapshot 1499..1548',
            'native_trial': 'tools/native_role_trial.js inventory g(1399+i)x150 AND '
                            'item_state g(1499+i)x50',
            'grant_allow': 'tools/shared_grant_profile.py ALLOW=range(1399,1549)',
            'bundle_validation': 'coop/profile_bundle.py inventory keys 1399..1548; a pre-fix '
                                 'bundle (keys up to 1549) is refused on load and must be '
                                 'recreated from live observation',
            'live_acceptance': 'two-machine item save/load correctness is live-bound and pending',
        },
        'unresolved': [
            'slot->item table contents and the データ取得 storage backend (see slot_item_identity); '
            'both r9 fetch handlers are CALL_SUB_EVENT stubs, the fetch body is in sub-events',
            'net per-frame value of cells with multiple ALWAYS writers '
            '(see activation_same_target_writers) and their interleaving with loop writes '
            'is live-bound',
            'アイテム補充 handler calls CALL_SUB_EVENT on アイテム変数; the sub-event body '
            '(what "replenish" actually grants) is not expanded by this scan',
            'two-machine live acceptance of the aligned inventory window (item save/load '
            'correctness) is live-bound and out of scope for this static deliverable',
        ],
        'group_flags_reference': 'm7_common.GROUP_FLAGS (SDK-derived): 0x2000 GROUPED and '
                                 '0x0040 UNDO_MARK are editor marks, not runtime disables; '
                                 '0x8000 NO_GOOD and 0x4000 INACTIVE disable execution',
    }


def main():
    parser = argparse.ArgumentParser(description='M5 inventory loop proof (offline, read-only)')
    parser.add_argument('--dat', type=Path, default=ROOT / 'Blood root.dat')
    parser.add_argument('--output', type=Path,
                        default=ROOT / '_dev' / 'qoder' / 'm5-inventory' / 'inventory-loop-proof.json')
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--cache', type=Path,
                        default=ROOT / '_dev' / 'qoder' / 'm5-inventory' / 'scan-cache.json')
    args = parser.parse_args()
    if args.output.exists() and not args.force:
        raise SystemExit('refuse to overwrite %s (use --force)' % args.output)
    scan = build_scan(args.dat)
    args.cache.parent.mkdir(parents=True, exist_ok=True)
    args.cache.write_text(json.dumps(scan, ensure_ascii=True, allow_nan=False, indent=1),
                          encoding='utf-8')
    artifact = build_artifact(scan, ROOT / '_dev' / 'qoder' / 'm8-save' / 'save-payload-sources.json')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(artifact, ensure_ascii=True, allow_nan=False, indent=1),
                           encoding='utf-8')
    summary = {r['resource']: {'touch_groups': [g['index'] for g in r['groups']],
                               'classifications': sorted({g['classification'] for g in r['groups']})}
               for r in scan['resources'] if r['groups']}
    print(json.dumps({'output': str(args.output), 'cache': str(args.cache),
                      'dat_sha256': scan['dat_sha256'], 'by_resource': summary}, ensure_ascii=True))


if __name__ == '__main__':
    main()