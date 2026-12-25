import io
import os
import sys
import json
import time
import socket
import base64
import zipfile
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "master"))

from fastapi.testclient import TestClient
from core.database import DatabaseManager
from services.discovery import DeviceRegistry
from services.remote_tunnel_service import RemoteTunnelService
from listener import RackListener
from server import create_app


class TestV142RemoteTunnel(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = DatabaseManager(self.tmp.name)
        self.registry = DeviceRegistry(db=self.db, strict_pairing=True)
        self.svc = RemoteTunnelService(self.db, self.registry)

    def tearDown(self):
        self.tmp.cleanup()

    def test_01_create_list_rotate_and_package_zip(self):
        node = self.svc.create_node(
            {
                "name": "學校實驗室電腦",
                "public_url": "https://rack.example.com",
                "auto_join_compute": True,
                "extra_ports": [{"name": "RDP", "remote_port": 3389}],
                "cf_client_id": "abc123.access",
                "cf_client_secret": "super-secret-value",
            }
        )
        nid = node["node_id"]
        self.assertGreaterEqual(node["agent_proxy_port"], 19100)
        self.assertGreaterEqual(node["ollama_proxy_port"], 19400)
        self.assertEqual(len(node["extra_ports"]), 1)
        self.assertTrue(node["has_cf_access"])

        # Raw DB meta must NOT contain plaintext tunnel token or cf secret
        raw_meta = self.db.get_meta("rack_remote_tunnels_v1")
        self.assertNotIn("super-secret-value", raw_meta)

        # Download client zip package
        raw_zip, filename = self.svc.build_client_package_zip(nid)
        self.assertTrue(filename.endswith(".zip"))
        with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
            names = set(zf.namelist())
            for req_file in ("agent.py", "tunnel_config.json", "requirements.txt", "啟動遠端節點.bat", "背景常駐開機自啟.ps1", "start-remote.sh", "README.txt"):
                self.assertIn(req_file, names)
            tcfg = json.loads(zf.read("tunnel_config.json").decode("utf-8"))
            self.assertEqual(tcfg["node_id"], nid)
            self.assertEqual(tcfg["master_ws_url"], "wss://rack.example.com/api/tunnel/ws")
            self.assertEqual(tcfg["cf_access_client_id"], "abc123.access")
            self.assertEqual(tcfg["cf_access_client_secret"], "super-secret-value")
            self.assertIn(9100, tcfg["allowed_forward_ports"])
            self.assertIn(11434, tcfg["allowed_forward_ports"])
            self.assertIn(3389, tcfg["allowed_forward_ports"])
            old_token = tcfg["tunnel_token"]

        # Verify auth works with old token, fails after rotate
        self.assertIsNotNone(self.svc.verify_tunnel_auth(nid, old_token))
        self.svc.rotate_token(nid)
        self.assertIsNone(self.svc.verify_tunnel_auth(nid, old_token))

    def test_02_ws_tunnel_handshake_and_tcp_multiplex(self):
        listener = RackListener(data_dir=self.tmp.name, strict_pairing=True)
        app = create_app(listener)
        with TestClient(app) as client:
            node = listener.remote_tunnel.create_node(
                {"name": "測試遠端算力節點", "public_url": "https://rack.example.com"}
            )
            nid = node["node_id"]
            raw_zip, _ = listener.remote_tunnel.build_client_package_zip(nid)
            with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
                token = json.loads(zf.read("tunnel_config.json").decode("utf-8"))["tunnel_token"]

            with client.websocket_connect("/api/tunnel/ws") as ws:
                ws.send_text(json.dumps({"t": "auth", "node_id": nid, "token": token, "hostname": "SCHOOL-PC"}))
                ack = json.loads(ws.receive_text())
                self.assertEqual(ack["t"], "auth_ok")
                agent_proxy_port = int(ack["agent_proxy_port"])

                # Connect a local TCP client to the mapped loopback proxy port in background thread
                received_by_local = []

                def _local_client():
                    with socket.create_connection(("127.0.0.1", agent_proxy_port), timeout=5.0) as s:
                        s.sendall(b"PING_FROM_MASTER")
                        received_by_local.append(s.recv(1024))

                th = threading.Thread(target=_local_client, daemon=True)
                th.start()

                # Server should send "open" then "data" over WebSocket
                open_msg = json.loads(ws.receive_text())
                self.assertEqual(open_msg["t"], "open")
                self.assertEqual(open_msg["port"], 9100)
                sid = open_msg["sid"]
                ws.send_text(json.dumps({"t": "opened", "sid": sid}))

                data_msg = json.loads(ws.receive_text())
                self.assertEqual(data_msg["t"], "data")
                self.assertEqual(base64.b64decode(data_msg["b"]), b"PING_FROM_MASTER")

                # Reply back through the tunnel
                ws.send_text(json.dumps({"t": "data", "sid": sid, "b": base64.b64encode(b"PONG_FROM_SCHOOL").decode("ascii")}))
                ws.send_text(json.dumps({"t": "close", "sid": sid}))
                th.join(timeout=5.0)
                self.assertEqual(received_by_local, [b"PONG_FROM_SCHOOL"])

            # Verify OKX arbitrage & dynamic grid calculation
            arb = listener.quant.get_arbitrage_and_grid_overview(capital_usdt=1000.0)
            self.assertEqual(arb["capital_usdt"], 1000.0)
            self.assertGreaterEqual(len(arb["items"]), 1)
            self.assertIn("grid", arb["items"][0])

            # Verify kiosk role is blocked from /ws/rack and /ws/ssh
            kiosk_tok = listener.db.security.issue_jwt("iphone6", role="kiosk")
            with self.assertRaises(Exception):
                with client.websocket_connect(f"/ws/rack?token={kiosk_tok}"):
                    pass
            with self.assertRaises(Exception):
                with client.websocket_connect(f"/ws/ssh/master_pi?token={kiosk_tok}"):
                    pass


if __name__ == "__main__":
    unittest.main()
