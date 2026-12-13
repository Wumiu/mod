import unittest
from tools.native_sources import build_host_source, build_replica_source


class NativeSourceBuildTests(unittest.TestCase):
    def test_host_includes_verified_abi_and_durability_before_any_consumer(self):
        source = build_host_source({'syntax_only': True}, combat=True, vitals=True)
        self.assertLess(source.index('root.NativeCollisionAbi=api'), source.index('const nativeQuery=NativeCollisionAbi.entry'))
        self.assertLess(source.index('root.NativeEnemyDurability='), source.index('const durability=NativeEnemyDurability.create'))
        self.assertIn('const ACTOR_SCOPE_GATE_SOURCE = ', source)
        self.assertIn("if(CONFIG.syntax_only)throw", source)

    def test_receiver_contains_native_hp_and_guide_definitions_before_main(self):
        source = build_replica_source({'syntax_only': True})
        self.assertLess(source.index('root.NativeReplicaHealthDisplay='), source.index('const healthDisplay=NativeReplicaHealthDisplay.create'))
        self.assertLess(source.index('root.NativeReplicaGuide='), source.index('const guide=NativeReplicaGuide.create'))
        self.assertNotIn('root.NativeEnemyDurability=', source)

    def test_movement_only_build_does_not_enable_combat_or_vitals(self):
        source = build_host_source({})
        self.assertNotIn('root.NativeActorCombat =', source)
        self.assertNotIn('root.NativePlayerVitals=', source)
        with self.assertRaises(ValueError): build_host_source({}, vitals=True)


if __name__ == '__main__': unittest.main()
