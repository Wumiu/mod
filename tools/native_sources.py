"""One dependency-ordered source builder for both native adapters."""
import json
from pathlib import Path

TOOLS = Path(__file__).resolve().parent


def read(name):
    return (TOOLS / name).read_text(encoding='utf-8')


def prefix(config):
    return 'const CONFIG = ' + json.dumps(config, allow_nan=False) + ';\n' + (
        "if(CONFIG.syntax_only)throw new Error('compile-only candidate: use a fresh native preflight');\n")


def build_host_source(config, combat=False, vitals=False):
    if vitals and not combat: raise ValueError('native vitals require the combat actor context')
    files = ['native_detached_objects.js', 'counter_visual_core.js','native_counter_presentation.js',
             'string_visual_core.js','native_string_presentation.js','world_visual_core.js', 'native_world_visuals.js',
             'collision_scope_core.js', 'native_collision_abi.js', 'native_collision_query.js',
             'platform_core.js', 'native_flat_platforms.js', 'platform_profile_core.js',
             'native_platform_profile.js', 'native_locomotion_profile.js', 'local_player_core.js', 'guide_core.js', 'native_replica_guide.js',
             'progress_core.js', 'native_progress.js']
    source = prefix(config) + '\n'.join(read(name) for name in files)
    if combat:
        source += '\nconst ACTOR_SCOPE_GATE_SOURCE = ' + json.dumps(read('actor_scope_gate.c')) + ';\n'
        source += '\nconst ENEMY_TARGET_GATE_SOURCE = ' + json.dumps(read('enemy_target_gate.c')) + ';\n'
        source += '\nconst INTEREST_GATE_SOURCE = ' + json.dumps(read('interest_gate.c')) + ';\n'
        source += '\nconst ROLE_GLOBALS_GATE_SOURCE = ' + json.dumps(read('role_globals_gate.c')) + ';\n'
        source += '\n'.join(read(name) for name in ['actor_scope_core.js', 'actor_scope_gate.js',
            'native_expression_context.js', 'enemy_durability_core.js', 'native_enemy_durability.js',
            'native_enemy_targeting.js', 'native_world_interest.js', 'enemy_binding_core.js', 'native_loop_domain.js', 'native_event_domain.js',
            'native_role_globals.js','character_core.js','native_character.js','purification_core.js','native_purification.js','native_weapon_replay.js', 'native_actor_combat.js'])
    if vitals: source += '\n' + '\n'.join(read(name) for name in ['native_event_core.js', 'player_vitals_core.js',
        'recovery_core.js', 'native_rest_observer.js', 'native_player_vitals.js'])
    return source + '\n' + read('local_player_probe.js')


def build_replica_source(config):
    files = ['native_event_core.js', 'native_detached_objects.js', 'counter_visual_core.js','native_counter_presentation.js',
             'string_visual_core.js','native_string_presentation.js','character_view_core.js','native_character_menu.js','world_visual_core.js', 'replica_core.js',
             'native_sprite_presentation.js', 'native_replica_health_display.js',
             'guide_core.js', 'native_replica_guide.js', 'progress_core.js', 'native_progress.js', 'native_replica_probe.js']
    return prefix(config) + '\n'.join(read(name) for name in files)
