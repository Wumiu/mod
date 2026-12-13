"""End-to-end offline flow across the new authority modules.

This is not a game test. It exercises the exact state transitions a native
adapter will call: host lifecycle, HP source plan, rewards/entitlements,
transactional travel, host profile bundle and cleanup.
"""
import json
from pathlib import Path
import tempfile
import unittest

from coop.cleanup import evaluate
from coop.hp_plan import DoublingLedger, HealthScalingPlan
from coop.lifecycle import EnemyLifecycle
from coop.profile_bundle import ProfileBundle
from coop.transition import TransitionCoordinator, TransitionGraph, TransitionRejected
from coop.world_store import WorldStore

ROOT = Path(__file__).resolve().parents[1]
FAMILY = ROOT / '_dev/qoder/r1-family/enemy-families.json'
BOSS = ROOT / '_dev/qoder/r1-bossbar/boss-bars.json'
TRANSITIONS = ROOT / '_dev/qoder/m7-flow/resource-transitions.json'
WORLD = 'sha256:' + 'a' * 64
MAP = 'sha256:' + 'b' * 64 + '/resource:9/events:c9ec00df51307354'
ENEMY = 'sha256:' + 'c' * 64 + '/frame:9/instance:1808'


def player(level=2, hp=323):
    return {'attributes': [3, 3, 3, 3, 3, 3], 'level': level, 'hp': hp, 'max_hp': 323,
            'mp': 100, 'max_mp': 120, 'equipment': list(range(14)), 'skills': [],
            'skill_rewards': [0] * 7, 'currency': 0, 'item_state': [0] * 50,
            'inventory': {'1400': 1}, 'pose': {'map_id': MAP, 'x': 944, 'y': 767},
            'flags': {}}


class OfflineFlowTests(unittest.TestCase):
    def test_shared_encounter_survives_reconnect_and_never_double_commits(self):
        host = EnemyLifecycle(WORLD)
        host.begin_epoch(MAP, 0)
        first = host.register(MAP, 0, ENEMY, 781, 0, 68, 68, 'phase:0', 944, 767, 0, factor=2)
        self.assertEqual(first['entity']['maximum'], 136)
        self.assertEqual(host.register(MAP, 0, ENEMY, 781, 0, 68, 68, 'phase:0', 944, 767, 0, factor=2)['created'], False)
        hit = host.damage(MAP, 0, ENEMY, 'hit:1', 40)
        self.assertEqual(hit['after'], 96)
        checkpoint = host.checkpoint()
        reconnect = EnemyLifecycle.restore_checkpoint(checkpoint)
        self.assertEqual(reconnect.view(MAP)['entities'][0]['hp'], 96)
        self.assertEqual(reconnect.damage(MAP, 0, ENEMY, 'hit:1', 40), hit)
        self.assertEqual(reconnect.view(MAP)['entities'][0]['hp'], 96)
        killed = reconnect.damage(MAP, 0, ENEMY, 'hit:2', 96)
        self.assertTrue(killed['killed'])
        reconnect.mark_corpse(MAP, 0, ENEMY, 'corpse:1')
        absorbed = reconnect.absorb(MAP, 0, ENEMY, 'absorb:p1', 'p1')
        self.assertTrue(absorbed['applied'])
        self.assertFalse(reconnect.absorb(MAP, 0, ENEMY, 'absorb:p2', 'p2')['applied'])

    def test_source_hp_plan_scales_boss_bar_max_once_per_phase(self):
        plan = HealthScalingPlan.from_reports(FAMILY, BOSS)
        ledger = DoublingLedger()
        bars = plan.bars.opcode84_plan(9, 0, 'phase:0', ledger)
        self.assertEqual(len(bars), 11)
        self.assertEqual(plan.bars.opcode84_plan(9, 0, 'phase:0', ledger), [])
        self.assertEqual(len(plan.bars.opcode84_plan(9, 0, 'phase:1', ledger)), 11)
        self.assertFalse(any(row['av'] == 7 for row in plan.bars.source_scale_plan(9, 0, ledger)))

    def test_unique_reward_and_late_join_share_entitlements_without_reopening(self):
        with tempfile.TemporaryDirectory() as folder:
            with WorldStore(Path(folder) / 'coop.sqlite3', WORLD, 'build') as store:
                first = store.open_unique('frame9/chest/491', 'skill:high-jump', ['p1'], 'open:1')
                self.assertTrue(first['opened']['opened_now'])
                late = store.open_unique('frame9/chest/491', 'skill:high-jump', ['p1', 'p2'], 'open:2')
                self.assertFalse(late['opened']['opened_now'])
                self.assertTrue(store.has_right('frame9/chest/491', 'p2'))
                self.assertTrue(store.unlock_access('frame9/door/boss', ['p1', 'p2'], 'door:1')['opened']['opened_now'])

    def test_joint_travel_commits_only_after_both_players_and_rejects_dangling(self):
        graph = TransitionGraph.from_path(TRANSITIONS)
        coordinator = TransitionCoordinator(graph, lambda: 100.0)
        plan = coordinator.begin('travel:1', 9, 10, 1680, 1204, 0)
        coordinator.confirm('p1', plan['target_map'], 1680, 1204, 0)
        status = coordinator.confirm('p2', plan['target_map'], 1680, 1204, 0)
        self.assertTrue(status['committed'])
        self.assertEqual(coordinator.finish()['target_resource'], 10)
        with self.assertRaises(TransitionRejected):
            coordinator.begin('travel:2', 9, 22, 0, 0, 0)

    def test_host_bundle_keeps_original_save_and_restores_both_players(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            save = root / 'save.sav'
            payload = b'original-encrypted-save'
            save.write_bytes(payload)
            bundle = ProfileBundle(root, WORLD, '1')
            bundle.create({'p1': player(), 'p2': player(level=4, hp=300)}, {'map_id': MAP, 'epoch': 0,
                          'revision': 1, 'facts': []}, save, '2',
                          rights={'p1': ['chest:1'], 'p2': ['chest:1']})
            self.assertEqual(save.read_bytes(), payload)
            self.assertTrue(bundle.assert_original_untouched(save))
            result = bundle.commit({'p1': player(hp=200), 'p2': player(level=5, hp=280)},
                                   {'map_id': MAP, 'epoch': 0, 'revision': 2, 'facts': []},
                                   expected_revision=0, original_save=save)
            self.assertTrue(result['save_untouched'])
            self.assertEqual(save.read_bytes(), payload)
            self.assertTrue(bundle.begin_session('session-1', ('p1', 'p2')))
            self.assertTrue(bundle.join('p2', 'session-1')['pose_resume'])
            self.assertFalse(bundle.join('p2', 'session-2')['pose_resume'])
            self.assertIn('chest:1', bundle.join('p2', 'session-2')['rights'])

    def test_cleanup_fault_injection_blocks_a_restart(self):
        report = {'error': None, 'detached': {},
                  'completions': {
                      'host': {'owned_remaining': 0, 'restored_groups': True, 'restored_health': True},
                      'client': {'owned_remaining': 0, 'restored_groups': True, 'restored_health': True}}}
        self.assertTrue(evaluate(report)['clean'])
        report['completions']['client']['owned_remaining'] = 1
        with self.assertRaises(Exception):
            evaluate(report)


if __name__ == '__main__':
    unittest.main()
