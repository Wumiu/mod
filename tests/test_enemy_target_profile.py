import unittest
from tools.enemy_target_profile import target_groups


class EnemyTargetProfileTests(unittest.TestCase):
    def group(self):
        return {'runtime_offset': 1234, 'conditions': [{'type': 2, 'oi': 781, 'opcode': -27, 'parameters': [
            {'code': 23, 'raw_hex': '', 'expression': {'tokens': [{'type': 2, 'oi': 122, 'opcode': 11}]}}]}],
            'actions': [{'type': 2, 'oi': 781, 'opcode': 31, 'parameters': []}]}

    def test_only_enemy_selected_coordinate_reads_are_eligible(self):
        self.assertEqual(target_groups([self.group()], {781: 42}, 703), [{'offset': 1234, 'selectors': [42]}])
        g=self.group();g['conditions'][0]['parameters'][0]['expression']['tokens'][0]['opcode']=16
        self.assertEqual(target_groups([g], {781:42},703), [])

    def test_original_ai_coordinate_proxy_is_supported_instead_of_a_silent_zero_group_profile(self):
        g=self.group();g['conditions'][0]['parameters'][0]['expression']['tokens'][0]['oi']=748
        self.assertEqual(target_groups([g],{781:42},703),[{'offset':1234,'selectors':[42]}])

    def test_player_health_movement_save_and_story_actions_are_never_retargeted(self):
        for kind,oi in [(-7,0),(-3,0),(35,706),(61,46),(2,122),(2,937),(32,703),(2,629)]:
            g=self.group();g['actions'][0].update(type=kind,oi=oi)
            self.assertEqual(target_groups([g],{781:42},703),[])

    def test_generic_enemy_qualifier_requires_the_native_adapter_to_disambiguate_actual_selection(self):
        g=self.group();g['conditions'][0]['oi']=0x8003
        self.assertEqual(target_groups([g],{781:42,782:47},703)[0]['selectors'],[42,47])
        g['conditions'][0]['oi']=100
        self.assertEqual(target_groups([g],{781:42},703),[])


if __name__ == '__main__': unittest.main()
