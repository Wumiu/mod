import unittest

from coop.cleanup import CleanupFault, evaluate, needs_wait, next_action, verify_restoration


def report(**changes):
    value = {'error': None, 'detached': {},
             'completions': {
                 'host': {'reason': 'operator stop', 'owned_remaining': 0,
                          'restored_groups': True, 'restored_health': True,
                          'restored_group_flags': True},
                 'client': {'reason': 'operator stop', 'owned_remaining': 0,
                            'restored_groups': True, 'restored_health': True,
                            'restored_group_flags': True}}}
    value.update(changes)
    return value


class CleanupTests(unittest.TestCase):
    def test_clean_completion_is_accepted(self):
        result = evaluate(report())
        self.assertTrue(result['clean'])
        self.assertEqual(set(result['roles']), {'host', 'client'})

    def test_blocked_safe_never_permits_restart_even_with_native_completions(self):
        value = report(error='RPC timeout', cleanup_state={'state': 'blocked-safe', 'blocked': {'host': 'timeout'}})
        with self.assertRaises(CleanupFault) as caught:
            verify_restoration(value, require_fields=True)
        self.assertEqual(caught.exception.code, 'cleanup_blocked')
        self.assertEqual(next_action(value)['action'], 'blocked')

    def test_missing_role_waits_instead_of_restarting(self):
        value = report()
        del value['completions']['client']
        self.assertTrue(needs_wait(value))
        self.assertEqual(next_action(value)['action'], 'wait')
        with self.assertRaises(CleanupFault) as caught:
            evaluate(value)
        self.assertEqual(caught.exception.code, 'missing_completion')

    def test_owned_object_leak_blocks_a_new_lifetime(self):
        value = report()
        value['completions']['host']['owned_remaining'] = 2
        with self.assertRaises(CleanupFault) as caught:
            evaluate(value)
        self.assertEqual(caught.exception.code, 'ownership_leak')
        self.assertEqual(next_action(value)['action'], 'blocked')

    def test_each_restore_field_has_a_distinct_fault(self):
        for field, code in (('restored_groups', 'groups_not_restored'),
                            ('restored_health', 'health_not_restored'),
                            ('restored_interest', 'interest_not_restored'),
                            ('restored_group_flags', 'flags_not_restored')):
            value = report()
            value['completions']['client'][field] = False
            with self.assertRaises(CleanupFault) as caught:
                evaluate(value)
            self.assertEqual(caught.exception.code, code)

    def test_native_error_and_process_loss_are_fatal(self):
        with self.assertRaises(CleanupFault) as caught:
            evaluate(report(error='collision query error'))
        self.assertEqual(caught.exception.code, 'native_error')
        with self.assertRaises(CleanupFault) as caught:
            evaluate(report(detached={'client': ['process gone']}))
        self.assertEqual(caught.exception.code, 'process_lost')
        self.assertFalse(needs_wait(report(detached={'client': ['gone']})))

    def test_restoration_can_pass_while_gameplay_acceptance_still_fails(self):
        value = report(error='protocol validation failed')
        self.assertTrue(verify_restoration(value, require_fields=True)['clean'])
        with self.assertRaises(CleanupFault):
            evaluate(value)
        value['completions']['host'].pop('restored_health')
        with self.assertRaises(CleanupFault) as caught:
            verify_restoration(value, require_fields=True)
        self.assertEqual(caught.exception.code, 'health_not_restored')

    def test_phase_restore_failure_remains_a_real_cleanup_failure(self):
        value = report(error='runtime error')
        value['completions']['host']['restored_phase'] = False
        with self.assertRaises(CleanupFault) as caught:
            verify_restoration(value, require_fields=True)
        self.assertEqual(caught.exception.code, 'phase_not_restored')

    def test_preserved_death_needs_explicit_matching_health_disposition(self):
        value = report()
        role = value['completions']['host']
        role.update(preserved_dead=['enemy'], death_observed=['enemy'],
                    health_outcomes=[{'target': 'enemy', 'initial': 68, 'current': 0, 'disposition': 'preserved_dead'}])
        self.assertTrue(verify_restoration(value, require_fields=True)['clean'])
        role['health_outcomes'][0]['current'] = 12
        with self.assertRaises(CleanupFault):
            verify_restoration(value, require_fields=True)
        role['health_outcomes'][0]['current'] = 0
        role['death_observed'] = []
        with self.assertRaises(CleanupFault):
            verify_restoration(value, require_fields=True)

    def test_partial_native_load_cannot_look_clean(self):
        value = report()
        value['completions']['host']['owned_remaining'] = 0
        value['completions']['host']['error'] = 'script load failed after one object'
        with self.assertRaises(CleanupFault) as caught:
            evaluate(value)
        self.assertEqual(caught.exception.code, 'role_error')

    def test_extra_roles_are_not_silently_ignored(self):
        with self.assertRaises(CleanupFault) as caught:
            evaluate(report(), roles=('host', 'client', 'observer'))
        self.assertEqual(caught.exception.code, 'invalid_roles')

    def test_restart_is_refused_for_invalid_report(self):
        action = next_action(None)
        self.assertEqual(action['action'], 'blocked')
        self.assertEqual(action['code'], 'invalid_report')

    def test_reason_is_carried_for_the_launcher(self):
        result = evaluate(report())
        self.assertEqual(result['roles']['host']['reason'], 'operator stop')


if __name__ == '__main__':
    unittest.main()
