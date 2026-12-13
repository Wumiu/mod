"""Profile compilers must borrow the catalog's single parse without changing output.

The travel window (host arrives, client follows, both see each other again) is
dominated by prepare. These tests pin two guarantees: a borrowed compile is
byte-identical to the plain GameFile compile, and a warm catalog adds zero frame
parses across every compiler in one prepare. The absorption-chain index is proven
equal to the full scan for every carrier, so the speedup cannot alter promotion.
"""
import json
from pathlib import Path
import unittest

from coop.static_profile import get_static_game
from tools.family_evidence_profile import absorption_chain, _defeated_index
from tools.native_profile import DAT_SHA256
from tools.progress_profile import save_columns
from tools.role_trial_profile import compile_profile, death_profile
from tools.shared_grant_profile import compile_grants
from tools.target_profile import compile_target_config
from tools.world_fact_guard import compile_guard

ROOT = Path(__file__).resolve().parents[1]
DAT = ROOT / 'Blood root.dat'
REPORT = ROOT / '_dev/qoder/m45-rewards/reward-inventory.json'
RESOURCE = 11


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'))


class StaticBorrowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = get_static_game(DAT, DAT_SHA256)
        # Warm the resource once, exactly as the live match would.
        cls.frame = next(cls.game.frames([RESOURCE], include_instances=True, copy=False))
        cls.groups = cls.frame['events']['groups']
        cls.switch_oi = save_columns(cls.groups)['switches']

    def test_absorption_index_equals_full_scan_for_every_carrier(self):
        index = _defeated_index(self.groups)
        carriers = sorted({oi for oi in index if 0 < oi < 0x8000})
        self.assertTrue(carriers)
        for oi in carriers:
            full = absorption_chain(self.groups, oi, self.switch_oi)
            indexed = absorption_chain(self.groups, oi, self.switch_oi, defeated=index)
            self.assertEqual(_canonical(full), _canonical(indexed), 'carrier %d' % oi)
        # An index that names no groups for an absent carrier yields no chain,
        # matching a full scan that finds no defeated guard.
        self.assertEqual(absorption_chain(self.groups, 0x7FFF, self.switch_oi),
                         absorption_chain(self.groups, 0x7FFF, self.switch_oi, defeated=index))

    def test_compilers_borrow_identically_and_add_no_parses(self):
        before = self.game.stats['frames_parsed']
        pairs = [
            ('role_trial', lambda g: compile_profile(DAT, RESOURCE, True, game=g)),
            ('death', lambda g: death_profile(DAT, RESOURCE, game=g)),
            ('target', lambda g: compile_target_config(DAT, RESOURCE, game=g)),
            ('guard', lambda g: compile_guard(DAT, REPORT, RESOURCE, game=g)),
            ('grants', lambda g: compile_grants(DAT, RESOURCE, game=g)),
        ]
        for name, fn in pairs:
            self.assertEqual(_canonical(fn(None)), _canonical(fn(self.game)), name)
        self.assertEqual(self.game.stats['frames_parsed'], before,
                         'a warm catalog must not reparse for any compiler')

    def test_plain_path_still_opens_the_dat_itself(self):
        # Without a catalog the compilers keep their original self-contained API.
        profile = compile_grants(DAT, RESOURCE)
        self.assertEqual(profile['resource'], RESOURCE)
        self.assertEqual(profile, compile_grants(DAT, RESOURCE, game=self.game))


if __name__ == '__main__':
    unittest.main()