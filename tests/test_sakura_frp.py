"""TCP relay integration for Sakura mode. All sockets stay on localhost."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import select
import socket
import socketserver
import tempfile
import threading
import time
import unittest
import zipfile
from unittest.mock import patch

from coop import remote_agent as net, tunnel_tls
from coop.local_agent import LocalFridaOperations
from tools import frp_tunnel, invite_code, trial_launcher_model as model

LOCAL = '127.0.0.1'
BUILD = {'exe':'test-exe', 'dat':'test-dat'}
CODE = 'test-only-room-code'


def free_port():
    with socket.socket() as probe:
        probe.bind((LOCAL, 0))
        return probe.getsockname()[1]


@contextmanager
def relay(local_port, public_port=0, limit=None):
    traffic = bytearray()

    class Forward(socketserver.BaseRequestHandler):
        def handle(self):
            try:
                with socket.create_connection((LOCAL, local_port), timeout=2) as other:
                    pair = {self.request:other, other:self.request}
                    while True:
                        incoming, _, _ = select.select(list(pair), [], [], 5)
                        if not incoming:
                            return
                        for stream in incoming:
                            chunk = stream.recv(16384)
                            if not chunk:
                                return
                            traffic.extend(chunk)
                            if limit:
                                time.sleep(len(chunk) / limit)
                            pair[stream].sendall(chunk)
            except OSError:
                return

    with socketserver.ThreadingTCPServer((LOCAL, public_port), Forward) as server:
        server.daemon_threads = True
        worker = threading.Thread(target=server.serve_forever, args=(.02,), daemon=True)
        worker.start()
        try:
            yield server.server_address[1], traffic
        finally:
            server.shutdown()
            worker.join(2)


class SakuraTests(unittest.TestCase):
    def test_friend_bundle_contains_only_the_explicit_public_preset(self):
        from tools.package_friend_bundle import build_patch_zip
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'patch.zip'
            build_patch_zip(path)
            with zipfile.ZipFile(path) as archive:
                self.assertNotIn('SakuraFRP.txt', archive.namelist())
            build_patch_zip(path, frp_endpoint='example.org:17318')
            with zipfile.ZipFile(path) as archive:
                self.assertEqual(archive.read('SakuraFRP.txt').strip(),b'example.org:17318')
                for name in ('启动联机.vbs','tools/start_coop.ps1','coop/tunnel_tls.py','tools/frp_tunnel.py'):
                    self.assertIn(name,archive.namelist())
                self.assertFalse(any(n.startswith(('_mod_state/', '_dev/')) for n in archive.namelist()))
            with self.assertRaises(ValueError):
                build_patch_zip(path, frp_endpoint='BR2:example.org:17318#secret')

    @unittest.skipUnless(os.name=='nt', 'Windows launcher')
    def test_hidden_launcher_only_advertises_a_ready_room_and_never_saves_secrets(self):
        import tkinter as tk
        from tools import coop_launcher
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as folder, patch.object(coop_launcher,'ROOT',Path(folder)):
            base=Path(folder)
            (base/'SakuraFRP.txt').write_text('example.org:17318',encoding='ascii')
            ui=coop_launcher.Launcher(root,self_check=True,initial_mode='remote_host',sakura=True)
            self.assertEqual(ui.public_endpoint.get(),'example.org:17318')
            self.assertFalse(ui.invite_preview.get())
            self.assertTrue(ui.copy_invite_button.instate(['disabled']))
            ui.folder=base
            ui.join_code.set(CODE)
            pin='b'*64
            (base/'frp-ready.json').write_text(json.dumps({'pin':pin,'port':18773}),encoding='utf-8')
            ui._read_room_pin()
            self.assertFalse(ui.copy_invite_button.instate(['disabled']))
            token=ui.invite_preview.get()
            self.assertEqual(token,invite_code.format_tunnel_invite('example.org:17318',CODE,pin))
            with patch.object(root,'clipboard_get',return_value=token):
                ui.paste_invite()
            self.assertEqual(ui.client_pin,pin)
            self.assertEqual(ui.client_target_port.get(),'17318')
            self.assertEqual(ui.remote_port.get(),'18773')
            ui.self_check=False
            ui._save_prefs()
            saved=ui._prefs_path().read_text(encoding='utf8')
            for value in (pin,CODE,'join_code'):
                self.assertNotIn(value,saved)
            ui._fill_invite(invite_code.parse_invite('BR1:localhost:18773#lan-test-123'))
            self.assertIsNone(ui.client_pin)

    def test_extract_only_domain_not_log_or_backup_ip(self):
        sample = ('Service 登录成功\nTunnel/test 使用 >>example.org:17318<< 连接你的隧道\n'
                  'Tunnel/test 或使用节点 IP 连接 (不推荐) >>192.0.2.5:17318<<')
        self.assertEqual(frp_tunnel.extract_address(sample), 'example.org:17318')
        self.assertEqual(frp_tunnel.extract_address('tcp://Example.org:8888'), 'example.org:8888')
        with self.assertRaises(ValueError):
            frp_tunnel.extract_address(sample + '\n >>other.example.org:17318<<')
        for invalid in ('', 'oops', 'localhost', 'http://test:9', 'x:y@host:8',
                        'x:0', 'x:65536', '0.0.0.0:1', 'domain:123/path', 'a b:77'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                frp_tunnel.public_address(invalid)

    def test_invite_and_cli_route_both_ends_independently(self):
        pin = 'a' * 64
        token = invite_code.format_tunnel_invite('example.org:17318', CODE, pin)
        parsed = invite_code.parse_invite('加入 ' + token + '。')
        self.assertEqual(parsed, {'host':'example.org','port':17318,'join_code':CODE,'tls_pin':pin})
        remote = {'listen':LOCAL, 'port':18773, 'join_code':CODE}
        args = model.build_trial_command('python', 12, 0, 'tmp', 0, remote=remote, frp=True)
        self.assertEqual(args[args.index('--remote-listen')+1], LOCAL)
        self.assertEqual(args[args.index('--remote-port')+1], '18773')
        self.assertIn('--frp-tls', args)
        self.assertNotIn(CODE, ' '.join(args))
        cli = model.build_remote_client_command('python', 42, **parsed, stop_file='stop',output_dir='out')
        self.assertEqual(cli[cli.index('--host')+1], 'example.org')
        self.assertEqual(cli[cli.index('--port')+1], '17318')
        self.assertEqual(cli[cli.index('--tls-pin')+1], pin)
        self.assertNotIn(CODE, ' '.join(cli))
        for invalid in [token.replace(pin,'abc'), token + ' ' + token, 'BR2:unknown ' + CODE]:
            with self.assertRaises(ValueError):
                invite_code.parse_invite(invalid)
        with self.assertRaises(ValueError):
            model.build_trial_command('py',1,0,'tmp',0,remote=dict(remote,listen='0.0.0.0'),frp=True)

    def test_route_probe_needs_real_forwarding_and_releases_the_game_port(self):
        port = free_port()
        with relay(port) as (public, traffic):
            self.assertNotEqual(public, port)
            self.assertIn('通过',frp_tunnel.check_tunnel(port, f'{LOCAL}:{public}', timeout=1))
            self.assertEqual(len(traffic), 64)
        with socket.socket() as wrong:
            wrong.bind((LOCAL, 0))
            wrong.listen(1)
            with self.assertRaisesRegex(ValueError, '未验证'):
                frp_tunnel.check_tunnel(port, f'{LOCAL}:{wrong.getsockname()[1]}', timeout=.2)
            with self.assertRaisesRegex(ValueError, '监听'):
                frp_tunnel.check_tunnel(wrong.getsockname()[1], '127.0.0.1:1', timeout=.2)

    def test_encrypted_prepare_events_wrong_pin_and_reconnect(self):
        ctx,pin=tunnel_tls.new_room()
        seen=[]
        port=free_port()
        host=net.RemoteAgentHost(LOCAL,port,CODE,'test-session',BUILD,
            on_message=lambda m,d:seen.append(m),tls_context=ctx)
        self.addCleanup(host.close)
        with relay(port, limit=10*1024*1024//8) as (public,traffic), ThreadPoolExecutor(2) as pool:
            waiting=pool.submit(host.accept,4,None,False,True)
            with self.assertRaisesRegex(ValueError, '指纹'):
                net.worker_connect(LOCAL,public,CODE,BUILD,tls_pin='0'*64)
            with self.assertRaisesRegex(ValueError, 'wrong_code'):
                net.worker_connect(LOCAL,public,'different-code',BUILD,tls_pin=pin)
            client,sid=net.worker_connect(LOCAL,public,CODE,BUILD,tls_pin=pin)
            self.assertFalse(waiting.result(timeout=4)['resumed'])
            self.assertEqual(host.rejected_handshakes,2)
            ops=LocalFridaOperations(12, None)
            worker=net.RemoteAgentWorker(client,sid,ops,
                lambda opts,epoch,prev: {'epoch': epoch,'payload':'m'*400000})
            serving=pool.submit(worker.serve)
            try:
                self.assertEqual(len(host.prepare({},1)['payload']),400000)
                worker.on_native({'payload':{'kind':'test_trial_message'}})
                self.assertEqual(host.prepare({},2)['epoch'],2)
                self.assertEqual(seen[0]['payload']['kind'],'test_trial_message')
                client.shutdown(socket.SHUT_RDWR)
                serving.result(timeout=3)
                self.assertTrue(host.closed.wait(3))
                waiting=pool.submit(host.accept,4,None,True,True)
                client,resume_id=net.worker_connect(LOCAL,public,CODE,BUILD,resume_session_id=sid,tls_pin=pin)
                self.assertTrue(waiting.result(timeout=4)['resumed'])
                self.assertEqual(resume_id,sid)
                worker.rebind_stream(client)
                serving=pool.submit(worker.serve)
                self.assertEqual(host.prepare({},3)['epoch'],3)
                self.assertNotIn(CODE.encode(),traffic)
                self.assertNotIn(b'test_trial_message',traffic)
                self.assertNotIn(b'm'*60,traffic)
            finally:
                host.close()
                serving.result(timeout=3)

    def test_coordinator_publishes_only_pin_and_port_then_prepares(self):
        from tools import run_original_role_trial as runner
        from tools.remote_role_agent import OPTION_KEYS
        port = free_port()
        with tempfile.TemporaryDirectory() as temp, relay(port) as (public, _):
            folder = Path(temp)/'trial'
            remote = {'listen':LOCAL, 'port':port, 'join_code':CODE}
            args = model.build_trial_command('python', 12, 0, folder, 0, remote=remote,
                                             sync_mode='coop', enemy_hp_scale=2, frp=True)
            def prepare(role,*args):
                return {'role':role,'frame_resource':9,'epoch':1}, {}, {}
            def client_prepare(options, epoch, previous):
                self.assertEqual(set(options),OPTION_KEYS)
                self.assertEqual(options['sync_mode'],'coop')
                self.assertEqual(options['enemy_hp_scale'],2)
                return {'config':{'role':'client','frame_resource':9,'epoch':epoch},
                        'process':{'pid':91},'profile':{},'source':'// local test fixture'}
            with patch.dict(os.environ,BR_COOP_ROOM_CODE=CODE), patch.object(runner,'prepare',prepare), \
                 patch('sys.argv', [str(model.TRIAL), *args[3:], '--prepare-only']), ThreadPoolExecutor(2) as pool:
                task=pool.submit(runner.main)
                try:
                    ready=folder/'frp-ready.json'
                    deadline=time.monotonic()+5
                    while not ready.is_file() and time.monotonic()<deadline and not task.done():
                        time.sleep(.01)
                    if task.done():
                        task.result()
                    notice=json.loads(ready.read_text(encoding='utf-8'))
                    self.assertEqual(set(notice),{'port','pin'})
                    self.assertEqual(notice['port'],port)
                    ticket=invite_code.format_tunnel_invite(f'{LOCAL}:{public}', CODE, notice['pin'])
                    stream,sid=net.worker_connect(**invite_code.parse_invite(ticket),
                        build={'exe':runner.EXE_SHA256,'dat':runner.DAT_SHA256})
                    worker=net.RemoteAgentWorker(stream,sid,LocalFridaOperations(91,None),client_prepare)
                    serving=pool.submit(worker.serve)
                    task.result(timeout=8)
                    serving.result(timeout=3)
                    self.assertEqual(json.loads((folder/'startup.json').read_bytes())['stage'],'prepared')
                finally:
                    if folder.exists() and not task.done():
                        (folder/'control.json').write_text('{"phase":"stop"}',encoding='utf-8')


if __name__ == '__main__':
    unittest.main()
