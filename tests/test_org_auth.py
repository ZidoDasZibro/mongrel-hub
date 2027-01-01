"""Unit tests for local hub Discord login (central mode + local fallback membership enforcement)."""
import os
import time
import unittest
from urllib.parse import parse_qs, urlparse

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx

os.environ.setdefault("MONGREL_DATA", "/tmp/mongrel-hub-test-org")

from modules import org as org_mod


def _make_app():
    app = FastAPI()
    app.include_router(org_mod.router, prefix="/api/org")
    return app


class LocalOrgAuthTests(unittest.TestCase):
    def setUp(self):
        org_mod.sessions.clear()
        org_mod._central_status_cache["ts"] = 0.0
        org_mod._central_status_cache["data"] = None
        self._orig_cid = org_mod.DISCORD_CLIENT_ID
        self._orig_csec = org_mod.DISCORD_CLIENT_SECRET
        self._orig_factory = org_mod._http_client_factory
        self._orig_mode = os.environ.get("MONGREL_AUTH_MODE")
        self._orig_central = os.environ.get("MONGREL_CENTRAL_HUB")
        self.client = TestClient(_make_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 50000))

    def tearDown(self):
        org_mod.DISCORD_CLIENT_ID = self._orig_cid
        org_mod.DISCORD_CLIENT_SECRET = self._orig_csec
        org_mod._http_client_factory = self._orig_factory
        if self._orig_mode is None:
            os.environ.pop("MONGREL_AUTH_MODE", None)
        else:
            os.environ["MONGREL_AUTH_MODE"] = self._orig_mode
        if self._orig_central is None:
            os.environ.pop("MONGREL_CENTRAL_HUB", None)
        else:
            os.environ["MONGREL_CENTRAL_HUB"] = self._orig_central

    def test_central_flutter_member_and_non_member(self):
        org_mod.DISCORD_CLIENT_ID = ""
        org_mod.DISCORD_CLIENT_SECRET = ""
        os.environ["MONGREL_CENTRAL_HUB"] = "https://central.test"

        state = {"claim_response": {"status": "pending"}}

        def handler(req: httpx.Request) -> httpx.Response:
            url = str(req.url)
            if url.endswith("/api/org/status"):
                return httpx.Response(200, json={"configured": True, "guild_id": org_mod.GUILD_ID, "members_only": True})
            if url.endswith("/api/org/start"):
                return httpx.Response(200, json={
                    "login_id": "lid-123",
                    "poll_secret": "sec-456",
                    "login_path": "/api/org/login?login_id=lid-123",
                })
            if url.endswith("/api/org/claim"):
                return httpx.Response(200, json=state["claim_response"])
            return httpx.Response(404)

        org_mod._http_client_factory = lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))

        # Status reports central mode and auth_configured=True
        st = self.client.get("/api/org/status").json()
        self.assertEqual(st["auth_mode"], "central")
        self.assertTrue(st["auth_configured"])
        self.assertTrue(st["central_reachable"])

        # Start Flutter login
        nonce = "A" * 32
        r_login = self.client.get(f"/api/org/login?client=flutter&nonce={nonce}", follow_redirects=False)
        self.assertEqual(r_login.status_code, 302)
        self.assertEqual(r_login.headers["location"], "https://central.test/api/org/login?login_id=lid-123")

        # Pending poll
        r_p = self.client.get(f"/api/org/flutter-token?nonce={nonce}").json()
        self.assertIsNone(r_p["token"])
        self.assertEqual(r_p["status"], "pending")

        # Ready poll -> local session created, single-use
        state["claim_response"] = {
            "status": "ready",
            "user": {
                "id": "42",
                "username": "zibro",
                "global_name": "Zido",
                "avatar": None,
                "roles": ["officer_role"],
            },
        }
        r_ok = self.client.get(f"/api/org/flutter-token?nonce={nonce}").json()
        self.assertEqual(r_ok["status"], "ready")
        token = r_ok["token"]
        self.assertTrue(token)

        # Token works via X-Mongrel-Token header
        me = self.client.get("/api/org/me", headers={"X-Mongrel-Token": token}).json()
        self.assertTrue(me["authenticated"])
        self.assertEqual(me["username"], "zibro")
        self.assertIn("manage_ops", me["permissions"])

        # Second poll with same nonce returns no token (single-use)
        r_again = self.client.get(f"/api/org/flutter-token?nonce={nonce}").json()
        self.assertIsNone(r_again["token"])

        # Non-member rejection via central
        nonce2 = "B" * 32
        self.client.get(f"/api/org/login?client=flutter&nonce={nonce2}", follow_redirects=False)
        state["claim_response"] = {"status": "not_member", "error": "This app is only for members of our Discord server."}
        r_nm = self.client.get(f"/api/org/flutter-token?nonce={nonce2}").json()
        self.assertIsNone(r_nm["token"])
        self.assertEqual(r_nm["status"], "not_member")
        self.assertIn("only for members", r_nm["error"])

    def test_central_web_login_sets_cookie(self):
        org_mod.DISCORD_CLIENT_ID = ""
        org_mod.DISCORD_CLIENT_SECRET = ""
        os.environ["MONGREL_CENTRAL_HUB"] = "https://central.test"
        captured_return = {}

        def handler(req: httpx.Request) -> httpx.Response:
            url = str(req.url)
            if url.endswith("/api/org/start"):
                import json as _json
                captured_return["url"] = _json.loads(req.content.decode())["return_url"]
                return httpx.Response(200, json={
                    "login_id": "lid-web",
                    "poll_secret": "sec-web",
                    "login_path": "/api/org/login?login_id=lid-web",
                })
            if url.endswith("/api/org/claim"):
                return httpx.Response(200, json={
                    "status": "ready",
                    "user": {"id": "77", "username": "web_pilot", "global_name": "WebPilot", "roles": []},
                })
            return httpx.Response(404)

        org_mod._http_client_factory = lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))

        r_login = self.client.get("/api/org/login", follow_redirects=False)
        self.assertEqual(r_login.status_code, 302)
        ret = urlparse(captured_return["url"])
        self.assertEqual(ret.path, "/api/org/central-complete")
        local_state = parse_qs(ret.query)["state"][0]

        r_done = self.client.get(f"/api/org/central-complete?state={local_state}", follow_redirects=False)
        self.assertEqual(r_done.status_code, 302)
        self.assertIn("mongrel_session", r_done.cookies)

        me = self.client.get("/api/org/me", cookies=r_done.cookies).json()
        self.assertTrue(me["authenticated"])
        self.assertEqual(me["username"], "web_pilot")

    def test_central_unreachable_returns_friendly_html_and_status(self):
        org_mod.DISCORD_CLIENT_ID = ""
        org_mod.DISCORD_CLIENT_SECRET = ""
        os.environ["MONGREL_CENTRAL_HUB"] = "https://central.down"

        def handler(req: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused")

        org_mod._http_client_factory = lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))

        st = self.client.get("/api/org/status").json()
        self.assertFalse(st["central_reachable"])
        self.assertFalse(st["auth_configured"])

        r_login = self.client.get("/api/org/login", follow_redirects=False)
        self.assertEqual(r_login.status_code, 503)
        self.assertIn("text/html", r_login.headers["content-type"])
        self.assertIn("Central login server is unreachable", r_login.text)

    def test_local_fallback_enforces_membership(self):
        org_mod.DISCORD_CLIENT_ID = "local-cid"
        org_mod.DISCORD_CLIENT_SECRET = "local-csec"
        os.environ.pop("MONGREL_AUTH_MODE", None)

        def handler(req: httpx.Request) -> httpx.Response:
            url = str(req.url)
            if url.endswith("/oauth2/token"):
                return httpx.Response(200, json={"access_token": "tok"})
            if url.endswith("/users/@me"):
                return httpx.Response(200, json={"id": "88", "username": "outsider"})
            if f"/users/@me/guilds/{org_mod.GUILD_ID}/member" in url:
                return httpx.Response(404, json={"message": "Unknown Guild"})
            return httpx.Response(404)

        org_mod._http_client_factory = lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))

        nonce = "C" * 32
        r_login = self.client.get(f"/api/org/login?client=flutter&nonce={nonce}", follow_redirects=False)
        self.assertEqual(r_login.status_code, 302)
        st = parse_qs(urlparse(r_login.headers["location"]).query)["state"][0]

        r_cb = self.client.get(f"/api/org/callback?code=abc&state={st}", follow_redirects=False)
        self.assertEqual(r_cb.status_code, 403)
        self.assertIn("only for members of our Discord server", r_cb.text)

        # Flutter poll receives not_member and NO session token
        r_tok = self.client.get(f"/api/org/flutter-token?nonce={nonce}").json()
        self.assertIsNone(r_tok["token"])
        self.assertEqual(r_tok["status"], "not_member")


if __name__ == "__main__":
    unittest.main()

