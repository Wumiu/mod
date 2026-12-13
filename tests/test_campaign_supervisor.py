from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from tools.campaign_session import run_session
from tools.native_profile import DAT_SHA256
from tools.gameplay_frames import map_id


class SupervisorCleanupTests(unittest.TestCase):
    def args(self,folder):
        root=Path(folder)
        store=patch('tools.campaign_session.profile_path',lambda _root,_slot:root/'_mod_owned/profile.json')
        store.start();self.addCleanup(store.stop)
        return SimpleNamespace(role='client',pid=123,host='127.0.0.1',listen='0.0.0.0',port=18772,
            join_code='abcdefgh',output=root,stop_file=root/'manual.stop',profile='1')
    def completed(self,reason='cancelled'):
        return {'error':None,'events':[{'payload':{'kind':'complete','reason':reason,'updates':0,
            'owned_remaining':0,'restored_group_flags':True,'progress':{'restored':True}}}]}
    def guard(self,running=True):return SimpleNamespace(is_running=lambda:running)

    def test_external_stop_waits_for_native_cleanup_without_force_killing_helper(self):
        with tempfile.TemporaryDirectory()as folder:
            args=self.args(folder);report=self.completed();test=self
            class Child:
                returncode=None
                def __init__(self,command,**kwargs):
                    self.report=Path(command[command.index('--output')+1]);self.stop=Path(command[command.index('--stop-file')+1])
                    args.stop_file.write_text('stop')
                def poll(self):return self.returncode
                def wait(self,timeout):
                    test.assertTrue(self.stop.exists(),'native cleanup request was not delivered')
                    self.report.write_text(json.dumps(report));self.returncode=0;return 0
            with patch('tools.campaign_session.subprocess.Popen',Child),redirect_stdout(io.StringIO()):
                run_session(args,self.guard())
            final=json.loads((Path(folder)/'client-session.json').read_text())
            self.assertTrue(final['clean']);self.assertEqual(final['lifetimes'],1)
            self.assertFalse((Path(folder)/'client.lock').exists())

    def test_bad_room_code_stops_after_cleaning_and_releases_only_the_session_lock(self):
        with tempfile.TemporaryDirectory()as folder:
            args=self.args(folder);report=self.completed('transport_lost')
            report.update(error='host rejected request',handshake_rejected='wrong_code',connection_retryable=False)
            class Child:
                returncode=1
                def __init__(self,command,**kwargs):Path(command[command.index('--output')+1]).write_text(json.dumps(report))
                def poll(self):return self.returncode
            with patch('tools.campaign_session.subprocess.Popen',Child),redirect_stdout(io.StringIO()):
                with self.assertRaises(ValueError):run_session(args,self.guard())
            self.assertFalse((Path(folder)/'client.lock').exists())
            self.assertTrue(json.loads((Path(folder)/'client-session.json').read_text())['clean'])

    def test_missing_cleanup_never_starts_another_lifetime_and_retains_lock(self):
        with tempfile.TemporaryDirectory()as folder:
            args=self.args(folder);calls=[]
            class Child:
                returncode=1
                def __init__(self,command,**kwargs):
                    calls.append(command);Path(command[command.index('--output')+1]).with_suffix('.js').write_text('candidate')
                def poll(self):return self.returncode
            with patch('tools.campaign_session.subprocess.Popen',Child),redirect_stdout(io.StringIO()):
                with self.assertRaises(RuntimeError):run_session(args,self.guard())
            self.assertEqual(len(calls),1);self.assertTrue((Path(folder)/'client.lock').exists())
            self.assertFalse(json.loads((Path(folder)/'client-session.json').read_text())['clean'])

    def test_closed_game_does_not_trigger_an_endless_preflight_retry(self):
        with tempfile.TemporaryDirectory()as folder:
            with patch('tools.campaign_session.subprocess.Popen')as popen,redirect_stdout(io.StringIO()):
                with self.assertRaises(RuntimeError):run_session(self.args(folder),self.guard(False))
            popen.assert_not_called();self.assertFalse((Path(folder)/'client.lock').exists())

    def test_map_handoff_keeps_injuries_but_a_new_session_never_reuses_an_old_world_avatar(self):
        with tempfile.TemporaryDirectory()as folder:
            args=self.args(folder);args.role='host';old=Path(folder)/'avatar.json';old.write_text('another world')
            calls=[];test=self
            class Child:
                returncode=0
                def __init__(self,command,**kwargs):
                    calls.append(command);number=len(calls)
                    if number==1:test.assertNotIn('--avatar-state',command)
                    else:
                        saved=Path(command[command.index('--avatar-state')+1])
                        test.assertNotEqual(saved,old);test.assertEqual(json.loads(saved.read_text())['hp'],87)
                    final={'kind':'complete','reason':'native frame exit requested'if number==1 else'cancelled',
                        'owned_remaining':0,'native_exit':{'code':3,'parameter':0x800a},'state':{'x':100,'y':200},
                        'vitals':{'restored':True,'end_hp':87 if number==1 else 85,'initial_hp':311}}
                    report={'error':None,'config':{'dat_sha256':DAT_SHA256,'frame_resource':9,'map_id':map_id(DAT_SHA256,9)},
                        'events':[{'payload':final}]}
                    Path(command[command.index('--output')+1]).write_text(json.dumps(report))
                def poll(self):return self.returncode
            with patch('tools.campaign_session.subprocess.Popen',Child),patch('tools.campaign_session.time.sleep'),redirect_stdout(io.StringIO()):
                run_session(args,self.guard())
            self.assertEqual(len(calls),2);self.assertEqual(old.read_text(),'another world')
            self.assertFalse((Path(folder)/'host.lock').exists())

    def test_new_launch_restores_private_character_without_reusing_an_old_world_position(self):
        from tests import test_character_store as fixture
        from tools.character_store import save_character,load_character
        with tempfile.TemporaryDirectory()as folder:
            args=self.args(folder);args.role='host';path=Path(folder)/'_mod_owned/profile.json'
            saved=fixture.CharacterPersistenceTests().avatar();save_character(path,saved);test=self
            class Child:
                returncode=0
                def __init__(self,command,**kwargs):
                    checkpoint=json.loads(Path(command[command.index('--avatar-state')+1]).read_text())
                    test.assertFalse(checkpoint['resume_position']);test.assertEqual(checkpoint['character'],saved['character'])
                    final={'kind':'complete','reason':'cancelled','owned_remaining':0,'state':{'x':800,'y':400},
                        'vitals':{'restored':True,'end_hp':70,'initial_hp':311},'combat':{'character':{'character':saved['character']}}}
                    report={'error':None,'config':{'dat_sha256':DAT_SHA256,'frame_resource':9,'map_id':map_id(DAT_SHA256,9)},'events':[{'payload':final}]}
                    Path(command[command.index('--output')+1]).write_text(json.dumps(report))
                def poll(self):return self.returncode
            with patch('tools.campaign_session.subprocess.Popen',Child),redirect_stdout(io.StringIO()):run_session(args,self.guard())
            self.assertEqual(load_character(path)['hp'],70)
            self.assertEqual(load_character(path.with_name(path.name+'.previous')),saved)

    def test_periodic_character_checkpoint_survives_adapter_failure_without_unsafe_reattachment(self):
        from tests import test_character_store as fixture
        from tools.avatar_state import save_avatar
        from tools.character_store import load_character
        with tempfile.TemporaryDirectory()as folder:
            args=self.args(folder);args.role='host';saved=fixture.CharacterPersistenceTests().avatar();saved['hp']=55;calls=[]
            class Child:
                returncode=None
                def __init__(self,command,**kwargs):
                    calls.append(command);save_avatar(command[command.index('--checkpoint-file')+1],saved)
                    Path(command[command.index('--output')+1]).with_suffix('.js').write_text('candidate')
                def poll(self):return self.returncode
                def wait(self,timeout):self.returncode=1;return 1
            with patch('tools.campaign_session.subprocess.Popen',Child),redirect_stdout(io.StringIO()):
                with self.assertRaises(RuntimeError):run_session(args,self.guard())
            self.assertEqual(len(calls),1);self.assertTrue((Path(folder)/'host.lock').exists())
            self.assertEqual(load_character(Path(folder)/'_mod_owned/profile.json')['hp'],55)


if __name__=='__main__':unittest.main()
