"""Source-bound save-loop hooks and story-global manifest for dual sync modes.

Identifies every native `Start loop` (`0x40ab0`) save invocation per resource
(`リストセーブ` and legacy `セーブ`) directly from Blood root.dat, plus the audited
story/Boss globals shared only in `shared` (shared campaign) mode.
"""
from tools.character_profile import literal

SCHEMA = 'bloodroot.save_guard.v1'
START_LOOP_RVA = 0x40ab0
SAVE_LOOP_NAMES = frozenset({'リストセーブ', 'セーブ'})

# Audited world-story, Boss state, mini-boss arena, and NPC progression globals
# (0-based CValue indexes in global_owner). Never includes personal character
# stats, shop counters, currency, rings, skills, inventory, or permanent map items.
SHARED_STORY_GLOBALS = (
    496, 499, 500, 501, 504, 509, 511, 512, 519, 520, 521, 524, 526, 527, 529,
    532, 533, 534, 535, 536, 537, 539, 540, 541, 559, 560, 564, 565, 569, 570,
    571, 572, 573, 574, 575, 576, 577, 578, 579, 580, 599,
)

# Intermediate cutscene-step and active-arena value ranges that must NEVER be
# pushed raw from Host to Client (syncing mid-cutscene values freezes Client via
# シーン開始 / G13348 input locks or triggers premature mini-boss reward spawns).
# Only settled milestones outside these inclusive [lo, hi] ranges cross the wire.
CUTSCENE_BLOCKED_RANGES = {
    509: ((5, 7),),              # R9 Rapier post-defeat cutscene (G15648..G15665)
    512: ((1, 7),),              # R9 Rapier intro cutscene (G13217..G13256 -> settled 8)
    526: ((1, 4), (6, 10)),      # R13 Yuris intro (settled 5) & post-defeat (settled 11)
    532: ((1, 6), (8, 49)),      # R14 Yuris Final intro (settled 7) & ending/credits (settled 50)
    536: ((1, 9),),              # R9 Mage intro cutscene (G13306..G13348 -> settled 10)
    540: ((1, 1),),              # R14 Queen Shadow intro cutscene (G13294..G13305 -> settled 2)
    570: ((1, 1),),              # R14 OI 1812 mini-boss arena (active=1, cleared>=2)
    571: ((1, 1),),              # R14 OI 1812 mini-boss arena
    572: ((1, 1),),              # R14 OI 1812 mini-boss arena
    576: ((1, 1),),              # R11 OI 1812 mini-boss arena
    577: ((1, 1),),              # R9 OI 1812 mini-boss arena
    578: ((1, 1),),              # R11 OI 1812 mini-boss arena
    579: ((1, 1),),              # R12 OI 1812 mini-boss arena (血根の魔人)
    580: ((1, 1),),              # R13 OI 1812 mini-boss arena
    599: ((-2, 4),),             # R10 Hub opening cutscene (G13051..G13094 -> settled 5)
}

# DAT-verified movement/traversal artifact OIs -> OI 152 AV index (OC AV[0]).
# Used on Client to promote a temporarily borrowed ability to permanently owned
# the moment Client legitimately picks up the artifact in their own world.
MOVEMENT_ARTIFACT_OI_TO_AV = {
    623: 3,    # スキル落下攻撃 (Plunge Attack, Rapier post-defeat)
    624: 9,    # スキルハイジャンプ
    637: 21,   # 625スキルチェーンロリ
    1244: 9,   # スキルハイジャンプキャンセル
    1245: 6,   # 413バックステップ
    1246: 15,  # スキル座バクステ
    1247: 13,  # 414スキルローリング
    1604: 33,  # 679 スキルホバリング
    1710: 5,   # 672スキル空ダッシュ
    1739: 15,  # 419座バックステップ
    1774: 34,  # 793スキル空中ハイジャンプ (Double Jump)
    1840: 32,  # 677潜水 (Dive)
    1985: 7,   # スキルスライド
    2076: 35,  # 767空中バクステ 2
    2424: 20,  # 964スキル空ローリング
    2437: 4,   # 671スキルダッシュ
    2732: 0,   # 747空中バクステ
}

PERSONAL_EXCLUDED_GLOBALS = frozenset(
    set(range(0, 100))
    | set(range(350, 371))
    | set(range(489, 495))
    | {497, 498, 503, 530}
    | set(range(1399, 1600))
    | set(range(1799, 1851))
)

if set(SHARED_STORY_GLOBALS) & PERSONAL_EXCLUDED_GLOBALS:
    raise ValueError('SHARED_STORY_GLOBALS overlaps PERSONAL_EXCLUDED_GLOBALS')


def _loop_name(action):
    if action.get('type') != -1 or action.get('opcode') != 14:
        return None
    params = action.get('parameters') or ()
    if not params:
        return None
    try:
        value = literal(params[0])
    except Exception:
        return None
    return value if isinstance(value, str) else None


def save_loop_actions(groups):
    """Return every verified Start-loop save action on this gameplay resource."""
    rows = []
    seen_offsets = set()
    for gid, group in enumerate(groups):
        actions = group.get('actions') or ()
        for action in actions:
            name = _loop_name(action)
            if name not in SAVE_LOOP_NAMES:
                continue
            has_encrypt = any(
                (other.get('type'), other.get('oi'), other.get('opcode')) == (52, 128, 80)
                for other in actions
            )
            if not has_encrypt:
                raise ValueError('save loop group lacks cypher encrypt: %d' % gid)
            if name == 'リストセーブ':
                has_grid_save = any(
                    other.get('type') == 61 and other.get('opcode') == 120
                    for other in actions
                )
                if not has_grid_save:
                    raise ValueError('list save loop group lacks DataGrid save: %d' % gid)
            offset = action['runtime_offset']
            if offset in seen_offsets:
                raise ValueError('duplicate save loop action offset: %d' % offset)
            seen_offsets.add(offset)
            rows.append({
                'source_group': gid,
                'action_offset': offset,
                'loop_name': name,
            })
    if not any(row['loop_name'] == 'リストセーブ' for row in rows):
        raise ValueError('resource lacks native リストセーブ action')
    rows.sort(key=lambda row: row['action_offset'])
    return rows


def compile_save_guard_frame(frame):
    """Build the static save-guard profile for one parsed gameplay frame."""
    actions = save_loop_actions(frame['events']['groups'])
    return {
        'schema': SCHEMA,
        'resource': frame['index'],
        'entry': START_LOOP_RVA,
        'save_actions': actions,
        'save_loop_offsets': [row['action_offset'] for row in actions],
        'story_globals': list(SHARED_STORY_GLOBALS),
    }


def compile_save_guard_profile(path, resource, game=None):
    from tools.fusion_chunks import frame_source
    with frame_source(path, resource, game) as frame:
        return compile_save_guard_frame(frame)
