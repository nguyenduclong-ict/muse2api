"""Tests for WSS handshake resilience, stream_rpc disconnect, and in-flight pool balancing."""
from __future__ import annotations

import concurrent.futures
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

import websocket

_BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from config import Config
from db import Database
from muse_wss import MuseAuthError, MuseWSSClient, MuseWSSError
from services.wss_pool import WSSPool


def _make_cfg(tmpdir: str) -> Config:
    return Config(
        project_root=tmpdir,
        data_dir=tmpdir,
        initial_api_key="m2a_test_resilience_key",
        reset_wait_timeout_seconds=2.0,
    )


class _DummyClient:
    """Thread-safe fake WSS client supporting concurrent generate_media tests."""

    def __init__(self, account_id: str, *, hold_barrier: threading.Barrier | None = None):
        self.account_id = account_id
        self.hold_barrier = hold_barrier

    def request(self, method: str, path: str, payload=None, timeout: float = 30.0):
        if path == "/chat/stream":
            if self.hold_barrier is not None:
                self.hold_barrier.wait(timeout=3.0)
            return 200, b"{}"
        if path.startswith("/chat/history"):
            return 200, json.dumps({
                "result": {
                    "chat_events": [
                        {
                            "role": "assistant",
                            "event_name": "message.assistant",
                            "resources": [
                                {
                                    "kind": "image",
                                    "mime_type": "image/png",
                                    "metadata": {"path": "/workspace/your_files/out.png"},
                                }
                            ],
                        }
                    ]
                }
            }).encode()
        if path.startswith("/media/raw/"):
            return 200, b"PNG_BYTES"
        return 200, b"{}"

    def stream_rpc(self, method: str, path: str, payload=None, timeout: float = 30.0, idle_timeout=None):
        yield 200, json.dumps({"event": "task.status", "payload": {"status": "completed"}}).encode()


class TestWSSPoolResilience(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.cfg = _make_cfg(self._tmp.name)
        os.makedirs(self.cfg.media_dir, exist_ok=True)
        self.db = Database(self.cfg)
        self.pool = WSSPool(self.cfg, self.db)

    def tearDown(self):
        self.pool.close_all()
        self.db.close()
        self._tmp.cleanup()

    def _add_account(self, aid: str, *, last_used_at: float = 0.0, status: str = "healthy") -> None:
        self.db.create_account(
            account_id=aid,
            label=aid,
            cookies={"hatch_sess": f"s_{aid}"},
            enabled=True,
            status=status,
            supported_models=["chat", "image", "video", "speech"],
        )
        if last_used_at:
            self.db.update_account(aid, last_used_at=last_used_at)

    def test_candidate_accounts_prefers_idle_over_busy_even_with_older_last_used(self):
        self._add_account("acc_busy", last_used_at=100.0)
        self._add_account("acc_idle", last_used_at=500.0)
        with self.pool._lock:
            self.pool._in_flight["acc_busy"] = 1

        ordered = [a["id"] for a in self.pool._candidate_accounts("image")]
        self.assertEqual(ordered, ["acc_idle", "acc_busy"])

    def test_concurrent_generate_media_spreads_across_healthy_accounts(self):
        for aid in ("acc_1", "acc_2", "acc_3"):
            self._add_account(aid, last_used_at=100.0)

        barrier = threading.Barrier(3)
        selected: list[str] = []
        sel_lock = threading.Lock()

        def fake_get_client(aid: str):
            with sel_lock:
                selected.append(aid)
            return _DummyClient(aid, hold_barrier=barrier)

        with patch.object(self.pool, "get_client", side_effect=fake_get_client):
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
                futs = [
                    ex.submit(self.pool.generate_media, f"prompt {i}", expect_kind="image", timeout=5.0)
                    for i in range(3)
                ]
                results = [f.result(timeout=5.0) for f in futs]

        self.assertEqual(len(results), 3)
        self.assertEqual(set(selected), {"acc_1", "acc_2", "acc_3"})

    def test_timeout_with_sibling_in_flight_does_not_close_or_cooldown(self):
        self._add_account("acc_shared", last_used_at=100.0)

        sibling_started = threading.Event()
        release_sibling = threading.Event()

        class _SharedClient:
            def __init__(self):
                self.calls = 0
                self.lock = threading.Lock()

            def request(self, method: str, path: str, payload=None, timeout: float = 30.0):
                if path == "/chat/stream":
                    with self.lock:
                        self.calls += 1
                        idx = self.calls
                    return 200, json.dumps({"idx": idx}).encode()
                if path.startswith("/chat/history"):
                    return 200, json.dumps({
                        "result": {
                            "chat_events": [
                                {
                                    "role": "assistant",
                                    "event_name": "message.assistant",
                                    "resources": [
                                        {
                                            "kind": "image",
                                            "mime_type": "image/png",
                                            "metadata": {"path": "/workspace/your_files/ok.png"},
                                        }
                                    ],
                                }
                            ]
                        }
                    }).encode()
                if path.startswith("/media/raw/"):
                    return 200, b"PNG_OK"
                return 200, b"{}"

            def stream_rpc(self, method: str, path: str, payload=None, timeout: float = 30.0, idle_timeout=None):
                if not sibling_started.is_set():
                    sibling_started.set()
                    assert release_sibling.wait(timeout=3.0)
                    yield 200, json.dumps({"event": "task.status", "payload": {"status": "completed"}}).encode()
                else:
                    raise TimeoutError("Stream POST /chat/subscribe idle for 120s with no events")

        shared_client = _SharedClient()
        close_mock = MagicMock()

        with (
            patch.object(self.pool, "get_client", return_value=shared_client),
            patch.object(self.pool, "close_account", close_mock),
        ):
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
                fut_ok = ex.submit(self.pool.generate_media, "sibling ok", expect_kind="image", timeout=5.0)
                self.assertTrue(sibling_started.wait(timeout=2.0))
                fut_to = ex.submit(self.pool.generate_media, "timeout one", expect_kind="image", timeout=5.0)

                with self.assertRaises(MuseWSSError):
                    fut_to.result(timeout=5.0)
                close_mock.assert_not_called()
                acc_mid = self.db.get_account("acc_shared")
                self.assertEqual(acc_mid["status"], "healthy")

                release_sibling.set()
                res_ok = fut_ok.result(timeout=5.0)
                self.assertEqual(res_ok["account_id"], "acc_shared")

        close_mock.assert_not_called()
        self.assertEqual(self.db.get_account("acc_shared")["status"], "healthy")

    def test_timeout_with_no_sibling_closes_and_marks_cooldown(self):
        self._add_account("acc_solo", last_used_at=100.0)

        class _TimeoutClient:
            def request(self, method: str, path: str, payload=None, timeout: float = 30.0):
                return 200, b"{}"

            def stream_rpc(self, method: str, path: str, payload=None, timeout: float = 30.0, idle_timeout=None):
                raise TimeoutError("Stream POST /chat/subscribe idle for 120s with no events")
                yield  # pragma: no cover

        close_mock = MagicMock()
        with (
            patch.object(self.pool, "get_client", return_value=_TimeoutClient()),
            patch.object(self.pool, "close_account", close_mock),
        ):
            with self.assertRaises(MuseWSSError):
                self.pool.generate_media("solo timeout", expect_kind="image", timeout=5.0)

        close_mock.assert_called_once_with("acc_solo")
        acc = self.db.get_account("acc_solo")
        self.assertEqual(acc["status"], "cooldown")
        self.assertIn("idle for 120s", acc["last_error"])


class TestMuseWSSClientResilience(unittest.TestCase):
    def test_stream_rpc_raises_on_disconnect_event(self):
        client = MuseWSSClient(cookies={"hatch_sess": "abc"})
        fake_q = MagicMock()
        fake_q.get.return_value = None
        with patch.object(client, "_open_stream", return_value=(1, fake_q)):
            with self.assertRaises(MuseWSSError) as ctx:
                list(client.stream_rpc("POST", "/chat/subscribe", {"session_id": "s1"}, timeout=5.0))
        self.assertIn("WSS disconnected during POST /chat/subscribe", str(ctx.exception))

    def test_connect_once_uses_app_version_2_and_strips_cause_on_bad_status(self):
        client = MuseWSSClient(cookies={"hatch_sess": "abc"})
        bootstrap_payload = {
            "vmName": "vm-uuid-1",
            "authToken": "tok-1",
            "noiseNotaryToken": "notary-1",
        }
        exc_502 = websocket.WebSocketBadStatusException(
            "Handshake status 502 Bad Gateway -+-+- <html>huge fb html</html>",
            status_code=502,
            resp_headers={"x-hatch-resolution-status": "fail_ip_registry_lookup_error"},
        )
        with (
            patch.object(client, "_bootstrap", return_value=bootstrap_payload),
            patch("muse_wss.websocket.create_connection", side_effect=exc_502) as mock_ws,
        ):
            with self.assertRaises(MuseWSSError) as ctx_502:
                client._connect_once(timeout=10.0)
            called_url = mock_ws.call_args.args[0]
            self.assertIn("app_version=2", called_url)
            self.assertEqual(str(ctx_502.exception), "WSS handshake HTTP 502 (fail_ip_registry_lookup_error)")
            self.assertIsNone(ctx_502.exception.__cause__)

        exc_401 = websocket.WebSocketBadStatusException("Handshake status 401", status_code=401)
        with (
            patch.object(client, "_bootstrap", return_value=bootstrap_payload),
            patch("muse_wss.websocket.create_connection", side_effect=exc_401),
        ):
            with self.assertRaises(MuseAuthError) as ctx_401:
                client._connect_once(timeout=10.0)
            self.assertIsNone(ctx_401.exception.__cause__)

    def test_connect_retries_once_on_502_lookup_error_without_wake(self):
        client = MuseWSSClient(cookies={"hatch_sess": "abc"})
        client.vm_name = "vm-uuid-1"
        err = MuseWSSError("WSS handshake HTTP 502 (fail_ip_registry_lookup_error)")

        with (
            patch.object(client, "_connect_once", side_effect=[err, None]) as mock_once,
            patch("muse_wss.wake_vm_http") as mock_wake,
            patch("muse_wss.time.sleep") as mock_sleep,
        ):
            client.connect(timeout=10.0)
        self.assertEqual(mock_once.call_count, 2)
        mock_wake.assert_not_called()
        mock_sleep.assert_called_once_with(1.5)

        with (
            patch.object(client, "_connect_once", side_effect=[err, err, err]) as mock_once_fail,
            patch("muse_wss.wake_vm_http") as mock_wake_fail,
            patch("muse_wss.time.sleep") as mock_sleep_fail,
        ):
            with self.assertRaises(MuseWSSError):
                client.connect(timeout=10.0)
        self.assertEqual(mock_once_fail.call_count, 2)
        mock_wake_fail.assert_not_called()
        mock_sleep_fail.assert_called_once_with(1.5)

    def test_connect_preserves_3_attempt_wake_retry_on_ip_registry_not_found(self):
        client = MuseWSSClient(cookies={"hatch_sess": "abc"})
        client.vm_name = "vm-uuid-1"
        err = MuseWSSError("WSS handshake HTTP 502 (fail_ip_registry_not_found)")

        with (
            patch.object(client, "_connect_once", side_effect=[err, err, None]) as mock_once,
            patch("muse_wss.wake_vm_http") as mock_wake,
            patch("muse_wss.time.sleep") as mock_sleep,
        ):
            client.connect(timeout=10.0)
        self.assertEqual(mock_once.call_count, 3)
        self.assertEqual(mock_wake.call_count, 2)
        self.assertEqual(mock_sleep.call_count, 2)


if __name__ == "__main__":
    unittest.main()
