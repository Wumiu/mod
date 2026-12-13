from copy import deepcopy
import unittest
from coop.campaign import next_action


class CampaignContinuationTests(unittest.TestCase):
    def host(self):
        return {'error': None, 'events': [{'payload': {'kind': 'complete', 'reason': 'native frame exit requested',
            'owned_remaining': 0, 'native_exit': {'code': 3, 'parameter': 0x800a}, 'vitals': {'restored': True}}}]}
    def client(self):
        return {'error': None, 'events': [{'payload': {'kind': 'replica_started'}},
            {'payload': {'kind': 'complete', 'reason': 'remote_end', 'owned_remaining': 0, 'restored_group_flags': True}}]}

    def test_clean_host_region_exit_and_receiver_transport_end_continue(self):
        self.assertEqual(next_action('host', self.host()), 'wait_for_map')
        self.assertEqual(next_action('client', self.client()), 'reconnect')

    def test_user_cancellation_stops_the_campaign_instead_of_reattaching(self):
        for role, report in [('host', self.host()), ('client', self.client())]:
            report['events'][-1]['payload']['reason'] = 'cancelled'
            self.assertEqual(next_action(role, report), 'stop')

    def test_every_cleanup_failure_prevents_a_new_native_lifetime(self):
        for role, factory in [('host', self.host), ('client', self.client)]:
            for change in [{'owned_remaining': 1}, {'restored_group_flags': False}, {'vitals': {'restored': False}},
                           {'progress': {'restored': False}}]:
                report = factory(); report['events'][-1]['payload'].update(change)
                with self.assertRaises(ValueError): next_action(role, report)
            report = factory(); report['events'].append({'type': 'error'})
            with self.assertRaises(ValueError): next_action(role, report)

    def test_connection_refused_between_maps_can_retry_only_after_acknowledged_cleanup(self):
        report = self.client(); report['events'].pop(0); report['error'] = 'connection refused'
        self.assertEqual(next_action('client', report), 'reconnect')
        report['events'].pop()
        with self.assertRaises(ValueError): next_action('client', report)

    def test_unexpected_simulation_failure_does_not_become_a_reconnect_loop(self):
        report = self.client(); report['error'] = 'invalid host state'
        with self.assertRaises(ValueError): next_action('client', report)
        report = self.host(); report['events'][-1]['payload']['native_exit'] = None
        with self.assertRaises(ValueError): next_action('host', report)

    def test_compacted_old_start_event_cannot_hide_a_started_receiver_failure(self):
        report=self.client();report['events'].pop(0);report['native_started']=True;report['error']='bad state'
        with self.assertRaises(ValueError):next_action('client',report)

    def test_wrong_code_build_or_invalid_state_cannot_create_an_infinite_reconnect_loop(self):
        for fields in [{'handshake_rejected':'wrong_code'},{'handshake_rejected':'incompatible_build'},
                       {'connection_retryable':False}]:
            report=self.client();report['events'].pop(0);report['error']='join failed';report.update(fields)
            with self.assertRaises(ValueError):next_action('client',report)


if __name__ == '__main__': unittest.main()
