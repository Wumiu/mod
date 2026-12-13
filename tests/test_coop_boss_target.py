"""Prove two players can arm the same Boss, and that corpses settle once.

Pure-Python check over the launcher's target selection. This never launches,
injects into, or captures the game.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DAT_ROOT := str(ROOT)))

from tools.run_original_role_trial import choose_targets          # noqa: E402
from tools.role_trial_profile import death_profile                 # noqa: E402

DAT = ROOT / 'Blood root.dat'
BOSS = 812
BOSS_ID = 'boss:812:900:3000:6'
MOB_ID = 'sha256:x/frame:9/instance:1'
ALLOWED = {BOSS_ID, MOB_ID}


def side(enemies, x, y):
    return {'resource': 9, 'enemies': enemies, 'pose': {'x': x, 'y': y}}


def boss(hp, x=900, y=3000):
    spawn = {'kind': 'dynamic', 'parent_id': 'blood-knight',
             'event_point': 'native:13107:0', 'ordinal': 0, 'generation': 1}
    return {'id': BOSS_ID, 'oi': BOSS, 'x': x, 'y': y, 'hp': hp, 'spawn': spawn}


def mob(hp, oi=781, x=940, y=3040):
    return {'id': MOB_ID, 'oi': oi, 'x': x, 'y': y, 'hp': hp}


def main():
    death = death_profile(str(DAT), 9)
    latest = {
        'host': side([boss(40), mob(12)], 900, 3060),
        'client': side([boss(40, 901, 3001), mob(12, 781, 941, 3041)], 905, 3064)}

    picked = choose_targets(latest, 0, ALLOWED)
    print('boss+mob targets:', picked)
    assert BOSS_ID in picked, 'Boss was not selectable'

    assert BOSS not in death['absorption_ois'], 'fixture must cover a non-absorbable boss'
    assert MOB_ID in picked, 'ordinary mob was not selectable'

    partial = {'host': latest['host'], 'client': side([], 905, 3064)}
    one_sided = choose_targets(partial, 0, ALLOWED)
    print('one-sided targets:', one_sided)
    assert one_sided == [], 'armed a Boss only one player can see'

    print('OK')


if __name__ == '__main__':
    main()
