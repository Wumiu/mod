"""Offline source-bound display catalog for the M9 special-MFX blocker (read-only).

The retained M9 report (_dev/qoder/m9-display/REPORT.md) leaves "special MFX,
dynamic fonts, shader parameters and audio" un-covered. This profiler mechanically
re-derives, from the pinned DAT (build 295), the *source* population of those
display/audio writes in every gameplay resource (9-14):

* ink effects            common action 38 (SET_INK_EFFECT), code-47 W0/W1 words
* semi-transparency      common action 39 (SET_SEMI_TRANSPARENCY), all object types
* named shaders          common action 63 (code-64 UTF-16LE name) + 64/65/66 params
* dynamic fonts          common actions 50..56 on type-3 text / qualifier22
* audio                  type -2 sound events, OI42 cue bus, sound fast loops

Every row is bound to resource + source_group + side (conditions/actions) and is
tagged local_display / sync_needed / unresolved by a conservative, documented
rule. It changes no live behavior and wires no activation/replication: the co-op
ink/shader/audio replication and visual acceptance remain live-bound. It also
corrects the REPORT.md:107 claim that all 20 font writes sit on OI 2603 (18 are
qualifier22 language-switch writes; only 2 are direct OI 2603).
"""
import argparse
import json
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '_dev' / 'qoder' / 'm7-flow'))
from m7_common import (object_label, open_game, render_event, render_expression,  # noqa: E402
                       render_group, refuse_overwrite, write_json)
from tools.native_profile import DAT_SHA256  # noqa: E402

SCHEMA = 'bloodroot.display_source_catalog.v1'
GAMEPLAY_RESOURCES = range(9, 15)
BUILD = 295
GENERATED_BY = 'tools/display_source_profile.py'

INK_EFFECT = 38
SEMI_TRANSPARENCY = 39
SHADER_NAME_ACTION = 63
SHADER_PARAM_ACTIONS = (64, 65, 66)
PARAM_INKEFFECT = 47
PARAM_EFFECT_NAME = 64
PARAM_EFFECT_PARAM_NAME = 45
FONT_ACTIONS = {50: 'SET_FONT_NAME', 51: 'SET_FONT_SIZE', 52: 'SET_BOLD',
                53: 'SET_ITALIC', 54: 'SET_UNDERLINE', 55: 'SET_STRIKEOUT',
                56: 'SET_TEXT_COLOR'}
SOUND_TYPE = -2
FAST_LOOP_START = (-1, 14)
FAST_LOOP_HANDLER = (-1, -16)
CUE_BUS_OI = 42            # サウンド変数se - combat-driven sound cue bus
FONT_EMBED_TYPE = 38       # Font Embed Object
TEXT_TYPE = 3
QUALIFIER_BIT = 0x8000
FONT_QUALIFIER = 22        # oi 32790 = 0x8000|22, language-switch text qualifier
SAMPLE_CAP = 20

# Known player hit-effect OIs (tools/role_trial_profile.py:10) and the player
# effect root (tools/role_effect_profile.py:41, flag 30). Used only to note which
# ink/semi-transparency sites intersect the already-catalogued effect closure.
EFFECT_TYPES = {777, 778, 833, 834, 945, 1199, 1408, 1631, 1629}
EFFECT_ROOT_OI = 782
PLAYER_PRESENTATION_OIS = {937, 122}
# Player skill-barrage display descendants carried by the flag-30 guarded 782
# closure (role_effect_profile.py; coverage.json M9 live_status "782/1410/1411").
PLAYER_EFFECT_DESCENDANTS = {1410, 1411}
KNOWN_EFFECT_OIS = (EFFECT_TYPES | {EFFECT_ROOT_OI} | PLAYER_PRESENTATION_OIS
                    | PLAYER_EFFECT_DESCENDANTS)
# Shared combat command bus (tools/death_chain_profile.py: COMMAND_GLOBAL = 15).
COMMAND_GLOBAL = 15
COMBAT_STATE_OIS = {8, 727, 893, 122, 937} | KNOWN_EFFECT_OIS
SOUND_LOOP_HINTS = ('サウンド', '音', 'SE', 'BGM', 'sound', 'Sound')
RETAINED_MATRIX = ROOT / '_dev' / 'qoder' / 'm9-display' / 'coverage-matrix.json'


# --------------------------------------------------------------------- helpers

def _is_qualifier(oi):
    return bool(oi & QUALIFIER_BIT)


def _qualifier_no(oi):
    return oi & 0x7FFF if _is_qualifier(oi) else None


def _target(oi, objects):
    return {'oi': oi, 'qualifier': _is_qualifier(oi),
            'qualifier_no': _qualifier_no(oi),
            'label': object_label(oi, objects),
            'type': (objects.get(oi) or {}).get('type') if not _is_qualifier(oi) else None}


def _render(event, objects):
    return render_event(event, objects)


def _expr(parameter, objects):
    return render_expression(parameter, objects)


def _ink_words(parameter):
    """PARAM_INKEFFECT (code 47) stores two LE words: W0=effect, W1=param."""
    if parameter.get('code') != PARAM_INKEFFECT:
        return None
    raw = bytes.fromhex(parameter.get('raw_hex', ''))
    if len(raw) < 4:
        return {'raw_hex': parameter.get('raw_hex'), 'words': None}
    w0, w1 = struct.unpack_from('<HH', raw, 0)
    return {'raw_hex': parameter.get('raw_hex'), 'W0_effect': w0, 'W1_param': w1}


def _effect_name(parameter):
    """Action-63 parameter code 64 decodes as a UTF-16LE effect name; empty = clear."""
    if parameter.get('code') != PARAM_EFFECT_NAME:
        return None
    try:
        return bytes.fromhex(parameter.get('raw_hex', '')).decode('utf-16le').rstrip('\0') or '<none>'
    except (ValueError, UnicodeDecodeError):
        return None


def _effect_param_name(parameter):
    """Action-64/65/66 parameter name rides a code-45 string expression token."""
    if parameter.get('code') != PARAM_EFFECT_PARAM_NAME:
        return None
    for token in parameter.get('expression', {}).get('tokens', []):
        if 'string' in token:
            return token['string']
    return None


def _loop_name(event):
    params = event.get('parameters') or []
    if params:
        tokens = params[0].get('expression', {}).get('tokens', [])
        if len(tokens) == 1 and 'string' in tokens[0]:
            return tokens[0]['string']
    return None


def _references_oi(event, oi):
    if event.get('type', -99) >= 0 and event.get('oi') == oi:
        return True
    for parameter in event.get('parameters', []):
        for token in parameter.get('expression', {}).get('tokens', []):
            if token.get('oi') == oi:
                return True
    return False


def _combat_driver(group):
    """Conservative evidence that a group is driven by shared combat state."""
    hits = set()
    for side in ('conditions', 'actions'):
        for event in group[side]:
            if event.get('type', -99) >= 0 and event.get('oi') in COMBAT_STATE_OIS:
                hits.add('oi%d' % event['oi'])
            for parameter in event.get('parameters', []):
                for token in parameter.get('expression', {}).get('tokens', []):
                    if token.get('oi') in COMBAT_STATE_OIS:
                        hits.add('oi%d' % token['oi'])
                    if token.get('global_index') == COMMAND_GLOBAL:
                        hits.add('G%d' % COMMAND_GLOBAL)
    return sorted(hits)


def _qualifier_types(frame):
    out = {}
    for row in (frame.get('events') or {}).get('qualifiers', []):
        if len(row) == 2:
            out[row[0] & 0x7FFF] = row[1]
    return out


# ------------------------------------------------------------------ detection

def detect_resource(frame, objects):
    groups = frame['events']['groups']
    qtypes = _qualifier_types(frame)
    ink = []
    semi_count = 0
    semi_by_type = Counter()
    semi_per_oi = Counter()
    semi_samples = []
    shader_names = Counter()
    shader_name_sites = []
    shader_params = Counter()
    shader_param_sites = []
    font_sites = []
    font_opcodes = Counter()
    sound_opcodes = Counter()
    sound_samples = []
    cue_write_events = 0
    cue_writer_groups = set()
    cue_reader_cond_groups = set()
    cue_reader_expr_groups = set()
    cue_samples = []
    loop_starts = []
    loop_handlers = []
    instances = frame.get('instances') or []

    for number, group in enumerate(groups):
        group_combat = None
        for side in ('conditions', 'actions'):
            for event in group[side]:
                etype = event.get('type')
                opcode = event.get('opcode')
                oi = event.get('oi', 0)
                base = {'resource': frame['index'], 'source_group': number, 'side': side,
                        'offset': event.get('runtime_offset'), 'flags2': event.get('flags2', 0)}
                # --- ink effect (38) ---
                if etype is not None and etype >= 0 and opcode == INK_EFFECT:
                    words = [_ink_words(p) for p in event.get('parameters', [])]
                    words = [w for w in words if w]
                    ink.append({**base, **_target(oi, objects), 'opcode': opcode,
                                'rendered': _render(event, objects),
                                'ink_words': words,
                                'intersects_known_effect': (oi in KNOWN_EFFECT_OIS),
                                'gates': {'group_flags': group['flags'],
                                          'conditions': [_render(c, objects) for c in group['conditions']]},
                                'sync_tag': 'local_display',
                                'sync_reason': 'ink effect is a portable presentation write; '
                                               'replica rebuilds it from replicated sprite state'})
                # --- semi-transparency (39), every object type ---
                if etype is not None and etype >= 0 and opcode == SEMI_TRANSPARENCY:
                    semi_count += 1
                    semi_by_type['%d:%d' % (etype, opcode)] += 1
                    semi_per_oi[oi] += 1
                    if len(semi_samples) < SAMPLE_CAP:
                        values = [_expr(p, objects) for p in event.get('parameters', [])]
                        semi_samples.append({**base, **_target(oi, objects),
                                             'value_expressions': [v for v in values if v],
                                             'rendered': _render(event, objects),
                                             'intersects_known_effect': (oi in KNOWN_EFFECT_OIS),
                                             'sync_tag': 'local_display',
                                             'sync_reason': 'alpha is a portable presentation write'})
                # --- named shaders (63) + params (64/65/66) ---
                if etype is not None and etype >= 0 and opcode == SHADER_NAME_ACTION:
                    names = [_effect_name(p) for p in event.get('parameters', [])]
                    names = [n for n in names if n is not None]
                    for name in names:
                        shader_names[name] += 1
                    shader_name_sites.append({**base, **_target(oi, objects), 'names': names,
                                              'rendered': _render(event, objects),
                                              'sync_tag': 'local_display',
                                              'sync_reason': 'shader built locally by name from '
                                                             'container library; name is portable'})
                if etype is not None and etype >= 0 and opcode in SHADER_PARAM_ACTIONS:
                    pnames = [_effect_param_name(p) for p in event.get('parameters', [])]
                    pnames = [n for n in pnames if n is not None]
                    for name in pnames:
                        shader_params[name] += 1
                    if len(shader_param_sites) < SAMPLE_CAP:
                        values = [_expr(p, objects) for p in event.get('parameters', [])
                                  if p.get('code') != PARAM_EFFECT_PARAM_NAME]
                        shader_param_sites.append({**base, **_target(oi, objects), 'opcode': opcode,
                                                   'param_names': pnames,
                                                   'value_expressions': [v for v in values if v],
                                                   'rendered': _render(event, objects),
                                                   'sync_tag': 'local_display',
                                                   'sync_reason': 'effect parameter travels as '
                                                                  'name+value, applied to local effect'})
                # --- dynamic fonts (50..56) ---
                if etype is not None and etype >= 0 and opcode in FONT_ACTIONS:
                    qno = _qualifier_no(oi)
                    is_lang = (qno == FONT_QUALIFIER)
                    font_opcodes['%d:%d' % (etype, opcode)] += 1
                    font_sites.append({**base, **_target(oi, objects), 'opcode': opcode,
                                       'action_name': FONT_ACTIONS[opcode],
                                       'qualifier_type': qtypes.get(qno) if qno is not None else None,
                                       'class': ('qualifier22_language_switch' if is_lang
                                                 else 'qualifier' if _is_qualifier(oi)
                                                 else 'direct_oi'),
                                       'rendered': _render(event, objects),
                                       'group_conditions': [_render(c, objects) for c in group['conditions']],
                                       'sync_tag': 'local_display',
                                       'sync_reason': 'font face/size/colour rebuilt locally; '
                                                      'no host font handle travels'})
                # --- audio: type -2 sound events ---
                if etype == SOUND_TYPE:
                    sound_opcodes[opcode] += 1
                    if len(sound_samples) < SAMPLE_CAP:
                        sound_samples.append({**base, 'opcode': opcode,
                                              'rendered': _render(event, objects),
                                              'params': [_expr(p, objects) or p.get('raw_hex')
                                                         for p in event.get('parameters', [])],
                                              'sync_tag': 'local_display',
                                              'sync_reason': 'audio playback is process-local; '
                                                             'each client plays its own sample'})
                # --- OI42 cue bus writers/readers ---
                if etype == 2 and oi == CUE_BUS_OI:
                    if side == 'actions' and opcode is not None and opcode >= 0:
                        cue_write_events += 1
                        cue_writer_groups.add(number)
                        if len(cue_samples) < SAMPLE_CAP:
                            if group_combat is None:
                                group_combat = _combat_driver(group)
                            cue_samples.append({**base, 'opcode': opcode,
                                                'rendered': _render(event, objects),
                                                'combat_driver': group_combat,
                                                'sync_tag': ('sync_needed' if group_combat else 'unresolved'),
                                                'sync_reason': ('cue written by shared combat state; '
                                                                'host must commit the cue once for both players'
                                                                if group_combat else
                                                                'cue-bus write whose combat driver is not proven')})
                    if side == 'conditions':
                        cue_reader_cond_groups.add(number)
                if _references_oi(event, CUE_BUS_OI) and etype != 2:
                    cue_reader_expr_groups.add(number)
                # --- fast loops ---
                if (etype, opcode) == FAST_LOOP_START:
                    name = _loop_name(event)
                    loop_starts.append({**base, 'name': name,
                                        'iterations': (_expr(event['parameters'][1], objects)
                                                       if len(event.get('parameters', [])) > 1 else None),
                                        'sound_related': bool(name) and any(h in name for h in SOUND_LOOP_HINTS)})
                if (etype, opcode) == FAST_LOOP_HANDLER:
                    name = _loop_name(event)
                    loop_handlers.append({**base, 'name': name,
                                          'sound_related': bool(name) and any(h in name for h in SOUND_LOOP_HINTS)})
        # expression reads of the cue bus anywhere in the group (consumers)
        for side in ('conditions', 'actions'):
            for event in group[side]:
                if event.get('type') == 2 and event.get('oi') == CUE_BUS_OI:
                    continue
                for parameter in event.get('parameters', []):
                    for token in parameter.get('expression', {}).get('tokens', []):
                        if token.get('oi') == CUE_BUS_OI:
                            cue_reader_expr_groups.add(number)

    semi_top = [{'oi': oi, 'label': object_label(oi, objects), 'count': cnt}
                for oi, cnt in semi_per_oi.most_common(10)]
    font_embed_placed = sorted({inst['oi'] for inst in instances
                                if (objects.get(inst['oi']) or {}).get('type') == FONT_EMBED_TYPE})
    return {
        'resource': frame['index'], 'name': frame.get('name'),
        'ink_effect_sites': ink,
        'semi_transparency': {'count': semi_count, 'by_type': dict(semi_by_type),
                              'per_oi_top10': semi_top, 'samples': semi_samples,
                              'sample_cap': SAMPLE_CAP, 'distinct_oi': len(semi_per_oi),
                              'known_effect_oi_hits': {str(oi): cnt for oi, cnt
                                                       in sorted(semi_per_oi.items())
                                                       if oi in KNOWN_EFFECT_OIS}},
        'shader': {'name_census': dict(shader_names), 'name_sites': shader_name_sites,
                   'param_census': dict(shader_params), 'param_sites': shader_param_sites},
        'dynamic_font': {'sites': font_sites, 'opcode_census': dict(font_opcodes),
                         'qualifier_sites': [s for s in font_sites if s['qualifier']
                                             and s['qualifier_no'] == FONT_QUALIFIER],
                         'direct_sites': [s for s in font_sites if not s['qualifier']]},
        'sound': {'opcode_census': dict(sound_opcodes), 'samples': sound_samples,
                  'oi42': {'write_events': cue_write_events,
                           'writer_groups': len(cue_writer_groups),
                           'reader_groups_conditions': len(cue_reader_cond_groups),
                           'reader_groups_expression': len(cue_reader_expr_groups),
                           'cue_samples': cue_samples},
                  'fast_loops': {'starts': loop_starts, 'handlers': loop_handlers,
                                 'sound_starts': [l for l in loop_starts if l['sound_related']],
                                 'sound_handlers': [l for l in loop_handlers if l['sound_related']]}},
        'font_embed_placed': font_embed_placed,
    }


def _shader_cross_reference(rows):
    """Bind DAT-derived shader names/params to the retained m9-display artifact."""
    retained = {}
    if RETAINED_MATRIX.exists():
        data = json.loads(RETAINED_MATRIX.read_text(encoding='utf-8'))
        pop = next((r['population'] for r in data.get('rows', [])
                    if r.get('id') == 'ink_and_shader_effects'), {})
        retained = {'effect_names_referenced': pop.get('effect_names_referenced'),
                    'chunks': ['0x2243', '0x225A'],
                    'source': '_dev/qoder/m9-display/coverage-matrix.json'}
    dat_names = Counter()
    dat_params = Counter()
    for row in rows:
        dat_names.update(row['shader']['name_census'])
        dat_params.update(row['shader']['param_census'])
    ref_names = set(retained.get('effect_names_referenced') or [])
    bound = sorted(set(dat_names) & ref_names) if ref_names else sorted(dat_names)
    unbound = sorted(set(dat_names) - ref_names) if ref_names else []
    return {'retained_artifact': retained,
            'dat_bound_names': bound,
            'dat_name_census_union': dict(dat_names),
            'dat_param_census_union': dict(dat_params),
            'dat_distinct_param_names': len(dat_params),
            'names_not_in_retained': unbound,
            'binding': ('names decoded from DAT action-63 code-64 params match the retained '
                        'artifact enumeration' if ref_names else 'retained artifact absent; '
                        'DAT-only enumeration'),
            'unresolved': ([] if ref_names else
                           ['retained coverage-matrix.json absent; cross-reference is DAT-only'])}


def _sync_summary(rows):
    counts = Counter()
    for row in rows:
        for site in row['ink_effect_sites']:
            counts[site['sync_tag']] += 1
        for site in row['semi_transparency']['samples']:
            counts[site['sync_tag']] += 1
        for site in row['dynamic_font']['sites']:
            counts[site['sync_tag']] += 1
        for site in row['shader']['name_sites']:
            counts[site['sync_tag']] += 1
        for site in row['sound']['samples']:
            counts[site['sync_tag']] += 1
        for site in row['sound']['oi42']['cue_samples']:
            counts[site['sync_tag']] += 1
    return {'rule': ('local_display: portable presentation/audio writes the replica rebuilds '
                     'from replicated object state or plays process-locally. '
                     'sync_needed (candidate): an OI42 cue-bus write whose group provably '
                     'references shared combat state (combat OIs or the G15 command bus) - '
                     'the host must commit the cue once for both players. '
                     'unresolved: a cue-bus write whose combat driver is not proven. '
                     'Counts below are over the capped sample rows, not the full population.'),
            'sample_counts': dict(counts),
            'note': 'conservative: no display row is promoted to sync_needed without proof; '
                    'audio replication wiring is out of scope (profiling only)'}


def build_profile(dat_path, resources=GAMEPLAY_RESOURCES):
    resources = list(resources)
    game, sha = open_game(dat_path)
    try:
        objects = game.objects
        rows = []
        font_embed = [{'oi': oi, 'name': row['name'], 'type': row['type']}
                      for oi, row in sorted(objects.items()) if row['type'] == FONT_EMBED_TYPE]
        for frame in game.frames(resources, include_instances=True):
            rows.append(detect_resource(frame, objects))
    finally:
        game.close()
    intersections = []
    for row in rows:
        for site in row['ink_effect_sites']:
            if site['intersects_known_effect']:
                intersections.append({'resource': row['resource'], 'kind': 'ink',
                                      'source_group': site['source_group'], 'oi': site['oi']})
        for oi, cnt in row['semi_transparency']['known_effect_oi_hits'].items():
            intersections.append({'resource': row['resource'], 'kind': 'semi_transparency',
                                  'oi': int(oi), 'count': cnt,
                                  'note': 'full-population hit; individual sites are in the capped samples'})
    ink_qualifier_targets = sorted({s['qualifier_no'] for r in rows for s in r['ink_effect_sites']
                                    if s['qualifier']})
    return {'schema': SCHEMA, 'dat_sha256': sha, 'build': BUILD, 'readonly': True,
            'generated_by': GENERATED_BY,
            'activation': 'offline_profiling_only_never_mutates_no_replication_wiring',
            'resources': rows,
            'global': {'shader_cross_reference': _shader_cross_reference(rows),
                       'font_embed_objects': font_embed,
                       'effect_type_intersection': {'known_effect_ois': sorted(KNOWN_EFFECT_OIS),
                                                    'sites': intersections,
                                                    'ink_qualifier_targets': ink_qualifier_targets,
                                                    'ink_membership_note': 'ink sites target qualifiers '
                                                    '(3/4); whether those OIL groups contain known '
                                                    'effect OIs is unresolved from event data alone'},
                       'sync_classification': _sync_summary(rows),
                       'corrections_to_prior_reports': [
                           {'target': '_dev/qoder/m9-display/REPORT.md:107 (and :232)',
                            'prior_claim': 'all 20 dynamic-font writes are on OI 2603',
                            'correction': '18 of the 20 writes target qualifier22 (oi 32790, '
                                          '0x8000|22, type-3 text) in language-switch groups; '
                                          'only 2 are direct OI 2603 (r11 g30599, r14 g28963)',
                            'evidence': 'per-resource dynamic_font.qualifier_sites/direct_sites '
                                        'in this artifact, re-derived from the pinned DAT'}],
                       'unresolved': ['ink/shader/audio replication wiring and visual acceptance '
                                      'are live-bound (out of scope for this offline profiler)',
                                      'cue-bus writes without a proven combat driver remain '
                                      'unresolved rather than promoted to sync_needed']}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dat', type=Path, default=ROOT / 'Blood root.dat')
    parser.add_argument('--output', type=Path,
                        default=ROOT / '_dev' / 'qoder' / 'm9-display' / 'display-source-catalog.json')
    parser.add_argument('--force', action='store_true', help='overwrite retained evidence')
    args = parser.parse_args()
    refuse_overwrite(args.output, args.force)
    profile = build_profile(args.dat)
    write_json(args.output, profile, args.force)
    summary = {r['resource']: {
        'ink': len(r['ink_effect_sites']),
        'semi': r['semi_transparency']['count'],
        'font': len(r['dynamic_font']['sites']),
        'font_qual22': len(r['dynamic_font']['qualifier_sites']),
        'font_direct': len(r['dynamic_font']['direct_sites']),
        'shader_names': sum(r['shader']['name_census'].values()),
        'sound_ops': r['sound']['opcode_census'],
        'oi42_write_events': r['sound']['oi42']['write_events'],
        'oi42_writer_groups': r['sound']['oi42']['writer_groups'],
        'oi42_consumer_groups': r['sound']['oi42']['reader_groups_conditions'],
    } for r in profile['resources']}
    print(json.dumps({'output': str(args.output), 'dat_sha256': profile['dat_sha256'],
                      'by_resource': summary,
                      'sync': profile['global']['sync_classification']['sample_counts']},
                     ensure_ascii=True))


if __name__ == '__main__':
    main()