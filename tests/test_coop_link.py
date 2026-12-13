import json
import socket
import time
import unittest
from coop.link import (InputServer, InputClient, StateReassembler, PROTOCOL, decode, encode,
                       input_packet, state_lines, MAX_STATE_PAYLOAD)


class InputLinkTests(unittest.TestCase):
    def test_character_intents_are_bounded_semantics_and_cannot_send_native_writes(self):
        base={'kind':'input','sequence':1,'axis':0,'jump':False,'attack':False,'menu':True,
              'commands':[{'type':'upgrade','id':'stat-1','attribute':'vitality','points':1}]}
        self.assertEqual(input_packet(base)['commands'],base['commands'])
        for change in [{'points':100},{'points':True},{'attribute':'p1'},{'address':123},{'type':'set_hp'}]:
            bad={**base,'commands':[{**base['commands'][0],**change}]}
            with self.assertRaises(ValueError):input_packet(bad)
        with self.assertRaises(ValueError):input_packet({**base,'menu':1})
        self.assertIs(input_packet({**base,'purify':True})['purify'],True)
        for bad in [1,'yes',None,[]]:
            with self.assertRaises(ValueError):input_packet({**base,'purify':bad})
    def setUp(self):
        self.server=InputServer('127.0.0.1',0,'exe-hash','dat-hash','test-code')
        self.clients=[]

    def tearDown(self):
        for client in self.clients:client.close()
        self.server.close()

    def pump(self,condition,steps=200):
        packets=[]
        for _ in range(steps):
            packets.extend(self.server.poll())
            if condition():return packets
            time.sleep(0.001)
        self.fail('bounded loopback exchange did not complete')

    def client(self,code='test-code',exe='exe-hash'):
        c=InputClient(*self.server.address,exe,'dat-hash',code)
        self.clients.append(c)
        self.pump(lambda:(c.poll(),bool(c.welcome or c.closed))[1])
        return c

    def test_real_socket_handshake_input_and_authority_snapshot(self):
        c=self.client();self.assertEqual(c.welcome['player'],'p2')
        c.send_input(4,axis=-1,jump=True,attack=True);c.poll()
        packets=self.pump(lambda:self.server.inputs==1)
        self.assertEqual(packets,[{'sequence':0,'axis':-1,'jump':True,'attack':True}])
        self.server.publish({'p2_vitals':{'hp':287},'tick':60})
        states=[]
        self.pump(lambda:(states.extend(c.poll()),bool(states))[1])
        self.assertEqual(states[0]['data']['p2_vitals']['hp'],287)

    def test_late_join_and_reconnect_receive_last_full_progress_even_without_a_new_game_tick(self):
        from tools.progress_wire import pack,unpack
        from tests.test_progress_wire import fixture
        original=fixture();data={'tick':60,'progress':pack(original)}
        self.server.publish(data);data['tick']=999
        for _ in range(2):
            c=InputClient(*self.server.address,'exe-hash','dat-hash','test-code');self.clients.append(c);states=[]
            self.pump(lambda:(states.extend(c.poll()),bool(states))[1])
            self.assertEqual(states[0]['data']['tick'],60)
            self.assertEqual(unpack(states[0]['data']['progress']),original)
            c.close();self.pump(lambda:self.server.owner is None)
        self.assertEqual(self.server.connected,2)

    def test_duplicate_and_old_inputs_cannot_repeat_an_attack(self):
        c=self.client()
        for seq in [5,5,4,6]:c.send_input(seq,attack=True)
        c.poll();packets=self.pump(lambda:self.server.inputs==2 and self.server.duplicates==2)
        self.assertEqual([p['sequence'] for p in packets],[0,1])

    def test_larger_world_state_arrives_fragmented_without_enlarging_input_limit(self):
        c=self.client();models=[{'id':i,'data':'m'*220} for i in range(2000)]
        self.server.publish({'world':models});states=[]
        self.pump(lambda:(states.extend(c.poll()),bool(states))[1])
        self.assertEqual(states[0]['data']['world'],models)
        self.assertEqual(c.received,1)
        c.socket.sendall(b'x'*4097)
        self.pump(lambda:self.server.owner is None)
        self.assertEqual(self.server.rejected,1)

    def test_state_chunks_require_complete_matching_pages_and_ignore_older_revisions(self):
        state={'world':[{'id':i,'data':'m'*220} for i in range(2000)]}
        rows=[decode(line.rstrip(),256*1024) for line in state_lines('session',7,state)]
        self.assertGreater(len(rows),2)
        partial=StateReassembler()
        for row in rows[:-1]:
            self.assertIsNone(partial.push(row,-1))
        self.assertIsNone(partial.push(rows[0],-1))
        with self.assertRaisesRegex(ValueError,'conflicting'):
            partial.push({**rows[0],'data':rows[1]['data']},-1)
        complete=StateReassembler()
        for row in rows:
            result=complete.push(row,-1)
        self.assertEqual(result['data'],state)
        newer=[decode(line.rstrip(),256*1024) for line in state_lines('session',8,state)]
        ordered=StateReassembler()
        self.assertIsNone(ordered.push(newer[0],-1))
        self.assertIsNone(ordered.push(rows[1],-1))
        self.assertEqual(ordered.revision,8)
        for row in newer[1:]:
            result=ordered.push(row,-1)
        self.assertEqual(result['revision'],8)

    def test_state_chunk_checksum_and_shape_are_verified_before_delivery(self):
        rows=[decode(line.rstrip(),256*1024) for line in state_lines('session',1,{'world':'x'*300000})]
        assembler=StateReassembler()
        for row in rows[:-1]:
            assembler.push(row,-1)
        with self.assertRaisesRegex(ValueError,'checksum'):
            assembler.push({**rows[-1],'data':rows[-2]['data']},-1)
        with self.assertRaises(ValueError):
            StateReassembler().push({**rows[0],'chunk_count':1},-1)

    def test_oversized_host_state_is_bounded_before_queueing(self):
        self.client()
        with self.assertRaises(ValueError):self.server.publish({'world':'x'*MAX_STATE_PAYLOAD})
        self.assertEqual(self.server.states,0)

    def test_native_host_end_is_delivered_as_a_normal_termination(self):
        c=self.client();self.server.finish('native experiment finished');self.server.close()
        self.pump(lambda:(c.poll(),c.closed)[1])
        self.assertEqual(c.remote_end,'native experiment finished')

    def test_disconnect_releases_buttons_and_reconnect_keeps_bridge_sequence(self):
        c=self.client();c.send_input(8,axis=1,attack=True);c.poll()
        self.pump(lambda:self.server.inputs==1);c.close()
        packets=self.pump(lambda:self.server.owner is None)
        self.assertEqual(packets,[{'sequence':1,'axis':0,'jump':False,'attack':False}])
        other=self.client();other.send_input(0,axis=-1);other.poll()
        packets=self.pump(lambda:self.server.inputs==2)
        self.assertEqual(packets[0]['sequence'],2)

    def test_wrong_code_and_build_never_claim_a_native_player(self):
        for code,exe in [('wrong-code','exe-hash'),('test-code','other-exe')]:
            c=self.client(code,exe)
            self.assertIsNone(c.welcome);self.assertIsNone(self.server.owner)
            self.assertEqual(c.rejection,'wrong_code'if code=='wrong-code'else'incompatible_build')
        self.assertEqual(self.server.rejected,2)

    def test_second_client_cannot_steal_existing_owner(self):
        first=self.client();second=self.client()
        self.assertIsNotNone(first.welcome);self.assertIsNone(second.welcome)
        self.assertEqual(second.rejection,'owner_busy')
        self.assertEqual(self.server.connected,1)

    def test_fragmented_handshake_is_not_an_input(self):
        stream=socket.create_connection(self.server.address);self.addCleanup(stream.close)
        hello=encode({'kind':'hello','protocol':PROTOCOL,'build':self.server.build,'join_code':'test-code'})
        stream.sendall(hello[:20]);self.server.poll()
        self.assertIsNone(self.server.owner)
        stream.sendall(hello[20:]);self.pump(lambda:self.server.owner is not None)
        self.assertEqual(self.server.inputs,0)

    def test_client_hp_or_position_spoof_is_rejected_and_neutralized(self):
        c=self.client()
        c.socket.sendall(encode({'kind':'input','sequence':0,'axis':1,'jump':False,'attack':False,'hp':9999}))
        packets=self.pump(lambda:self.server.owner is None)
        self.assertEqual(self.server.inputs,0)
        self.assertEqual(packets[-1]['axis'],0)

    def test_unterminated_oversize_message_is_disconnected(self):
        c=self.client();c.socket.sendall(b'x'*4097)
        self.pump(lambda:self.server.owner is None)
        self.assertEqual(self.server.rejected,1)

    def test_handshake_timeout_without_game_calls(self):
        now=[0];self.server.clock=lambda:now[0]
        stream=socket.create_connection(self.server.address);self.addCleanup(stream.close)
        self.server.poll();now[0]=6;self.server.poll()
        self.assertFalse(self.server.peers);self.assertEqual(self.server.rejected,1)

    def test_input_rate_limit_drops_owner_with_a_neutral_packet(self):
        c=self.client()
        for seq in range(241):c.socket.sendall(encode({'kind':'input','sequence':seq,'axis':1,'jump':False,'attack':True}))
        packets=self.pump(lambda:self.server.owner is None)
        self.assertEqual(self.server.inputs,240);self.assertEqual(packets[-1]['axis'],0)

    def test_strict_json_and_button_types(self):
        for data in [b'{"kind":"input","kind":"hello"}',b'{"x":NaN}',b'[]']:
            with self.subTest(data=data),self.assertRaises(ValueError):decode(data)
        valid={'kind':'input','sequence':0,'axis':0,'jump':False,'attack':False}
        for field,value in [('sequence',True),('axis',True),('jump',1),('attack','false'),('axis',2)]:
            with self.subTest(field=field,value=value),self.assertRaises(ValueError):input_packet({**valid,field:value})


if __name__=='__main__':unittest.main()
