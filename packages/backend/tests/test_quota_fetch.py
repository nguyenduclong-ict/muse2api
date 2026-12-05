"""Unit and integration tests for quota fetching, Next-Action rediscovery, and quota routes."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

_BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

import muse_wss
from config import Config
from db import Database
from main import app
from muse_wss import (
    MuseAuthError,
    MuseWSSError,
    fetch_quota_http,
    sync_vm_selection_best_effort,
)
from services.wss_pool import WSSPool


class _FakeResponse:
    def __init__(
        self,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
        text: str = "",
    ):
        self.status_code = status_code
        self.ok = 200 <= status_code < 400
        self.headers = dict(headers or {})
        self.text = text


async def _call_asgi(
    app_instance,
    method: str,
    path: str,
    headers: list[tuple[bytes, bytes]] | None = None,
    body: bytes = b"",
):
    status_code = None
    response_headers: list[tuple[bytes, bytes]] = []
    body_chunks: list[bytes] = []
    req_sent = False

    async def receive():
        nonlocal req_sent
        if not req_sent:
            req_sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        nonlocal status_code, response_headers
        if message["type"] == "http.response.start":
            status_code = message["status"]
            response_headers = message.get("headers", [])
        elif message["type"] == "http.response.body":
            body_chunks.append(message.get("body", b""))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": headers or [],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }
    await app_instance(scope, receive, send)
    return status_code, response_headers, b"".join(body_chunks)


_VALID_RSC_BODY = (
    '0:{"a":"$@1","q":"","i":false}\n'
    '1:{"success":true,"subscription":{"tier":{"name":"Muse Free"},'
    '"usage":{"percentUsed":100,"resetsAt":1796548085},'
    '"statusSubtitle":"Weekly limit resets on Dec 6",'
    '"topupBalance":43435976,"topupTotal":80000000,'
    '"topupRowValueLabel":"46% used (1B tokens left)"}}\n'
)


class QuotaFetchTest(unittest.TestCase):
    def setUp(self):
        self._orig_quota_id = muse_wss._QUOTA_NEXT_ACTION_ID
        self._orig_pref_id = muse_wss._UPDATE_USER_PREFERENCES_NEXT_ACTION_ID
        muse_wss._NEXT_ACTION_CACHE.clear()
        muse_wss._NEXT_ACTION_CACHE["fetchSubscriptionAction"] = self._orig_quota_id
        muse_wss._NEXT_ACTION_CACHE["updateUserPreferencesAction"] = self._orig_pref_id
        muse_wss._NEXT_ACTION_FAILED_AT.clear()

    def tearDown(self):
        muse_wss._QUOTA_NEXT_ACTION_ID = self._orig_quota_id
        muse_wss._UPDATE_USER_PREFERENCES_NEXT_ACTION_ID = self._orig_pref_id
        muse_wss._NEXT_ACTION_CACHE.clear()
        muse_wss._NEXT_ACTION_CACHE["fetchSubscriptionAction"] = self._orig_quota_id
        muse_wss._NEXT_ACTION_CACHE["updateUserPreferencesAction"] = self._orig_pref_id
        muse_wss._NEXT_ACTION_FAILED_AT.clear()

    @patch("muse_wss.requests.post")
    def test_fetch_quota_http_parses_valid_200_rsc(self, mock_post):
        mock_post.return_value = _FakeResponse(status_code=200, text=_VALID_RSC_BODY)
        q = fetch_quota_http({"hatch_sess": "s1"})
        self.assertEqual(q["plan"], "Muse Free")
        self.assertEqual(q["weekly_pct"], 100)
        self.assertEqual(q["weekly_reset"], "Weekly limit resets on Dec 6")
        self.assertEqual(q["extra_pct"], 46)
        self.assertEqual(q["extra_remaining"], "46% used (1B tokens left)")
        self.assertIsInstance(q["checked_at"], float)

    @patch("muse_wss.requests.post")
    def test_fetch_quota_http_401_raises_muse_auth_error(self, mock_post):
        mock_post.return_value = _FakeResponse(status_code=401, text='{"error":"Authentication required"}')
        with self.assertRaises(MuseAuthError):
            fetch_quota_http({"hatch_sess": "expired"})

    @patch("muse_wss.requests.Session")
    @patch("muse_wss.requests.post")
    def test_fetch_quota_http_409_discovers_rotated_id_and_caches(self, mock_post, mock_sess_cls):
        old_id = self._orig_quota_id
        new_id = "40aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        posted_ids: list[str] = []

        def _post_side(url, headers=None, **kwargs):
            aid = (headers or {}).get("next-action")
            posted_ids.append(aid)
            if aid == old_id:
                return _FakeResponse(
                    status_code=409,
                    headers={"x-nextjs-action-not-found": "1"},
                    text="Server Action unavailable.",
                )
            if aid == new_id:
                return _FakeResponse(status_code=200, text=_VALID_RSC_BODY)
            return _FakeResponse(status_code=500, text="unexpected")

        mock_post.side_effect = _post_side

        sess = MagicMock()
        mock_sess_cls.return_value = sess

        def _get_side(url, **kwargs):
            if url == "https://muse.ai/thread/new":
                return _FakeResponse(
                    status_code=200,
                    text='<script src="/_next/static/immutable/chunks/init1.js"></script>',
                )
            if url == "https://muse.ai/_next/static/immutable/chunks/init1.js":
                return _FakeResponse(
                    status_code=200,
                    text='var x="static/immutable/chunks/lazy2.js";',
                )
            if url == "https://muse.ai/_next/static/immutable/chunks/lazy2.js":
                return _FakeResponse(
                    status_code=200,
                    text=f'let n=(0,t.createServerReference)("{new_id}",t.callServer,void 0,t.findSourceMapURL,"fetchSubscriptionAction");',
                )
            return _FakeResponse(status_code=404)

        sess.get.side_effect = _get_side

        q1 = fetch_quota_http({"hatch_sess": "s1"})
        self.assertEqual(q1["weekly_pct"], 100)
        self.assertEqual(posted_ids, [old_id, new_id])
        self.assertEqual(muse_wss.get_next_action_id("fetchSubscriptionAction"), new_id)

        # Subsequent call should use cached new_id directly without re-crawling
        sess.get.reset_mock()
        q2 = fetch_quota_http({"hatch_sess": "s1"})
        self.assertEqual(q2["plan"], "Muse Free")
        self.assertEqual(posted_ids, [old_id, new_id, new_id])
        sess.get.assert_not_called()

    @patch("muse_wss.requests.post")
    def test_fetch_quota_http_raises_action_error_when_success_false(self, mock_post):
        mock_post.return_value = _FakeResponse(
            status_code=200,
            text='1:{"success":false,"error":"Billing unavailable"}\n',
        )
        with self.assertRaises(MuseWSSError) as ctx:
            fetch_quota_http({"hatch_sess": "s1"})
        self.assertIn("Billing unavailable", str(ctx.exception))

    @patch("muse_wss.requests.Session")
    @patch("muse_wss.requests.get")
    @patch("muse_wss.requests.post")
    def test_sync_vm_selection_recovers_from_409(self, mock_post, mock_get, mock_sess_cls):
        old_pref = self._orig_pref_id
        new_pref = "40bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
        mock_get.return_value = _FakeResponse(
            status_code=200,
            text='"ownerId":"owner_1" <script src="/_next/static/immutable/chunks/pref.js"></script>',
        )

        sess = MagicMock()
        mock_sess_cls.return_value = sess
        sess.get.return_value = _FakeResponse(
            status_code=200,
            text=f'let n=(0,t.createServerReference)("{new_pref}",t.callServer,void 0,t.findSourceMapURL,"updateUserPreferencesAction");',
        )

        posted: list[str] = []

        def _post_side(url, headers=None, **kwargs):
            aid = (headers or {}).get("next-action")
            posted.append(aid)
            if aid == old_pref:
                return _FakeResponse(status_code=409, headers={"x-nextjs-action-not-found": "1"})
            return _FakeResponse(status_code=200, text="0:{}\n")

        mock_post.side_effect = _post_side
        ok = sync_vm_selection_best_effort(
            {"hatch_sess": "s1"},
            "vm_new",
            "wss://vm_new.metaaivm.com/",
            expected_revision=5,
        )
        self.assertTrue(ok)
        self.assertEqual(posted, [old_pref, new_pref])


class QuotaRouterTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.cfg = Config(data_dir=self._tmp.name, db_path_override=os.path.join(self._tmp.name, "test.db"))
        self.db = Database(self.cfg)
        self.pool = WSSPool(self.cfg, self.db)
        self.keepalive = MagicMock()
        app.state.cfg = self.cfg
        app.state.db = self.db
        app.state.wss_pool = self.pool
        app.state.keepalive = self.keepalive

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def _create_acc(self, aid: str, status: str = "healthy", enabled: bool = True):
        self.db.create_account(
            account_id=aid,
            label=aid,
            cookies={"hatch_sess": "s1", "__Host-hatch_one_tap": "ot1"},
            enabled=enabled,
            status=status,
        )

    def test_check_quota_on_resetting_account_returns_skipped_without_nameerror(self):
        self._create_acc("acc_rst", status="resetting")
        st, _, raw = asyncio.run(_call_asgi(app, "POST", "/admin/accounts/acc_rst/quota"))
        self.assertEqual(st, 200)
        body = json.loads(raw.decode("utf-8"))
        self.assertFalse(body["ok"])
        self.assertTrue(body["skipped"])
        self.assertEqual(body["account"]["status"], "resetting")

    @patch("routers.accounts.fetch_quota_http")
    def test_refresh_all_quotas_skips_resetting_and_preserves_cooldown(self, mock_fetch):
        self._create_acc("acc_rst", status="resetting")
        self._create_acc("acc_cd", status="cooldown")
        self._create_acc("acc_err", status="healthy")

        def _fetch_side(cookies, proxy_url=""):
            # Differentiate by inspecting nothing; first/second order may run in threadpool,
            # so use a deterministic side_effect based on call count or raise for acc_err via DB check:
            return {"plan": "Muse Free", "weekly_pct": 42, "weekly_reset": "Dec 7", "checked_at": 100.0}

        # Verify resetting skipped + cooldown preserved
        mock_fetch.side_effect = _fetch_side
        st, _, raw = asyncio.run(_call_asgi(app, "POST", "/admin/accounts/quota"))
        self.assertEqual(st, 200)
        body = json.loads(raw.decode("utf-8"))
        returned_ids = {r["account_id"] for r in body["results"]}
        self.assertNotIn("acc_rst", returned_ids)
        self.assertEqual(returned_ids, {"acc_cd", "acc_err"})
        self.assertEqual(self.db.get_account("acc_cd")["status"], "cooldown")
        self.assertEqual(json.loads(self.db.get_account("acc_cd")["quota_json"])["weekly_pct"], 42)
        self.assertEqual(self.db.get_account("acc_err")["status"], "healthy")

        # Verify error surfacing per account
        mock_fetch.side_effect = MuseWSSError("Quota check HTTP 409")
        st2, _, raw2 = asyncio.run(_call_asgi(app, "POST", "/admin/accounts/quota"))
        self.assertEqual(st2, 200)
        body2 = json.loads(raw2.decode("utf-8"))
        self.assertTrue(all(not r["ok"] and "409" in r["error"] for r in body2["results"]))


if __name__ == "__main__":
    unittest.main()
