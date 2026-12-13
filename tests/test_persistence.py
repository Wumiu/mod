import tempfile
import unittest
from pathlib import Path
from coop.persistence import MapOwnership, PersistenceCoordinator


def profile(n=1):
    return {'attributes': [n] * 6, 'hp': 100, 'mp': 10, 'equipment': [0] * 14,
            'skills': [], 'inventory': {'x': n}, 'pose': {'x': 1, 'y': 2}, 'state': 'idle'}


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.p = PersistenceCoordinator('world', 'build', 'slot1', 'coop')
        self.p.set_profile('p1', profile(1)); self.p.set_profile('p2', profile(2))

    def test_commit_and_recover(self):
        with tempfile.TemporaryDirectory() as base:
            journal = Path(base) / 'journal.json'
            receipt = self.p.commit(journal)
            other = PersistenceCoordinator('world', 'build', 'slot1', 'coop')
            self.assertEqual(other.recover(journal), 'prepared')
            self.assertEqual(other.revision, receipt['revision'])

    def test_slot_switch_rejects_old_sidecar(self):
        with self.assertRaises(ValueError):
            self.p.switch_slot('slot2', 'coop2', sidecar_world_id='world')
        self.p.switch_slot('slot2', 'coop2', sidecar_world_id='other')
        self.assertEqual(self.p.profiles, {})

    def test_reward_is_idempotent(self):
        first = self.p.grant_reward('r', 'c', 'receipt', {'a': 1}, {'a': 1})
        second = self.p.grant_reward('r', 'c', 'receipt2', {'a': 1}, {'a': 1})
        self.assertFalse(first['duplicate']); self.assertTrue(second['duplicate'])

    def test_mid_commit_checksum_detects_tamper(self):
        with tempfile.TemporaryDirectory() as base:
            journal = Path(base) / 'journal.json'
            self.p.commit(journal)
            data = __import__('json').loads(journal.read_text())
            data['payload']['profiles']['p1']['hp'] = 1
            journal.write_text(__import__('json').dumps(data))
            with self.assertRaises(ValueError):
                PersistenceCoordinator('world', 'build', 'slot1', 'coop').recover(journal)

    def test_ownership_handoff_and_double_owner(self):
        own = MapOwnership(['a', 'b'])
        own.acquire('a'); own.freeze('a'); own.snapshot('a', {'hp': 1}); own.handoff('a', 'p2')
        self.assertEqual(own.owner['a'], 'p2')
        with self.assertRaises(ValueError):
            own.acquire('a')
        own.release('a'); self.assertTrue(own.dormant('a'))


if __name__ == '__main__':
    unittest.main()
