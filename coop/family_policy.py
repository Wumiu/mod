"""Per-family capability gates and the one approved HP policy.

Current runtime already halves damage at host settlement. The source-side
double (hp_plan/EnemyLifecycle factor=2) must stay disconnected.
"""
import math


CAPABILITIES = ('binding', 'movement', 'damage', 'attacks', 'death', 'corpse',
                'absorption', 'rewards', 'phases', 'snapshot_restore')
SHARED_REQUIRED = ('binding', 'movement', 'damage', 'attacks', 'snapshot_restore')
# Lethal means the family can be killed and leave a corpse: death and corpse are
# the gate. Absorption and rewards are a separate reward-commitment concern (the
# absorption module only fires for families with a source-audited chain), so a
# family with a native death guard but no absorption chain may still be shared
# and killed without granting an absorption reward.
LETHAL_REQUIRED = SHARED_REQUIRED + ('death', 'corpse')


def validate_capabilities(row):
    if not isinstance(row, dict) or set(row) != set(CAPABILITIES):
        raise ValueError('capability row must contain every capability')
    if any(type(row[name]) is not bool for name in CAPABILITIES):
        raise ValueError('capabilities must be booleans')
    return row


def shared_allowed(row, *, lifecycle=False):
    validate_capabilities(row)
    required = SHARED_REQUIRED + (('phases',) if lifecycle else ())
    return all(row[name] for name in required)


def lethal_allowed(row):
    validate_capabilities(row)
    return all(row[name] for name in LETHAL_REQUIRED)


def promote_family(families, family, capabilities):
    """Promote one family only after all required capabilities are true."""
    if family not in families:
        raise ValueError('unknown family')
    validate_capabilities(capabilities)
    if not lethal_allowed(capabilities):
        raise ValueError('family is not ready for lethal mode')
    families[family] = dict(capabilities)
    return families


def settle_damage(original_damage, *, factor=1):
    """Original damage -> host settlement -> halved damage.

    factor is the source-side multiplier and is intentionally fixed to 1 for
    this delivery. A source doubling would multiply durability again.
    """
    if type(factor) is not int or factor != 1:
        raise ValueError('source HP factor must be 1; runtime uses damage halving')
    if type(original_damage) not in (int, float) or not math.isfinite(original_damage) or original_damage < 0:
        raise ValueError('invalid damage')
    effective = original_damage / 2
    return {'original': original_damage, 'factor': 1, 'settled_damage': effective,
            'effective_durability_multiplier': 2}


def phase_health(current, maximum, value):
    """Phase assignment/heal bypasses damage settlement; cap at maximum."""
    if type(current) is not int or type(maximum) is not int or current < 0 or maximum < 1:
        raise ValueError('invalid phase health')
    if type(value) is not int or value < 0:
        raise ValueError('invalid phase value')
    return min(maximum, value)


def boss_bar_maximum(effective_maximum):
    if type(effective_maximum) is not int or effective_maximum < 1:
        raise ValueError('invalid boss maximum')
    return effective_maximum
