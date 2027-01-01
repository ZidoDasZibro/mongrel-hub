
"""Remote LAN clients log in through central; the hub's own PC keeps local mode."""
import json
import os
import unittest
from urllib.parse import parse_qs, urlparse

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx

os.environ.setdefault("MONGREL_DATA", "/tmp/mongrel-hub-test-org")

from modules import org as org_mod


class RemoteClientLoginTests(unittest.TestCase):
    def setUp(self):
        self.saved = (org_mod.DISCORD_CLIENT_ID, org_mod.DISCORD_CLIENT_SECRET,
                      org_mod.DISCORD_REDIRECT, org_mod._http_client_factory)
        self.env = {k: os.environ.get(k) for k in ("MONGREL_AUTH_MODE", "MONGREL_CENTRAL_HUB")}
        os.environ.pop("MONGREL_AUTH_MODE", None)
        os.environ["MONGREL_CENTRAL_HUB"] = "https://central.test"
        org_mod.DISCORD_CLIENT_ID = "local-cid"
        org_mod.DISCORD_CLIENT_SECRET = "local-csec"
        org_mod.DISCORD_REDIRECT = "http://127.0.0.1/api/org/callback"
        org_mod.sessions.clear()
        org_mod._central_status_cache.update({"ts": 0.0, "data": None})
        self.starts = []

        def handler(req):
            url = str(req.url)
            if url == "https://central.test/api/org/status":
                return httpx.Response(200, json={"configured": True, "guild_id": org_mod.GUILD_ID})
            if url == "https://central.test/api/org/start":
                self.starts.append(json.loads(req.content.decode()))
                return httpx.Response(200, json={"login_id": "lid", "poll_secret": "sec",
                                                 "login_path": "/api/org/login?login_id=lid"})
            if url == "https://central.test/api/org/claim":
                return httpx.Response(200, json={"status": "ready", "user": {
                    "id": "42", "username": "laptop_pilot", "roles": ["officer_role"]}})
            return httpx.Response(404)

        org_mod._http_client_factory = lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))
        app = FastAPI()
        app.include_router(org_mod.router, prefix="/api/org")
        self.app = app

    def tearDown(self):
        (org_mod.DISCORD_CLIENT_ID, org_mod.DISCORD_CLIENT_SECRET,
         org_mod.DISCORD_REDIRECT, org_mod._http_client_factory) = self.saved
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        org_mod._central_status_cache.update({"ts": 0.0, "data": None})
        org_mod.sessions.clear()

    def client(self, base, host):
        return TestClient(self.app, base_url=base, client=(host, 50000))

    def test_hub_pc_keeps_local_login(self):
        for base, host in [("http://127.0.0.1", "127.0.0.1"), ("http://localhost", "127.0.0.1"),
                           ("http://[::1]", "::1")]:
            c = self.client(base, host)
            self.assertEqual(c.get("/api/org/status").json()["auth_mode"], "local")
            self.assertEqual(c.get("/api/org/discord-setup").json()["auth_mode"], "local")
            r = c.get("/api/org/login", follow_redirects=False)
            self.assertEqual(urlparse(r.headers["location"]).hostname, "discord.com")
        self.assertEqual(self.starts, [])

    def test_lan_web_login_uses_central_and_returns_to_lan(self):
        c = self.client("http://192.168.178.31", "192.168.178.36")
        st = c.get("/api/org/status").json()
        self.assertEqual(st["auth_mode"], "central")
        self.assertTrue(st["auth_configured"])
        setup = c.get("/api/org/discord-setup").json()
        self.assertEqual(setup["auth_mode"], "central")
        self.assertEqual(setup["redirect_uri"], "https://central.test/api/org/callback")
        r = c.get("/api/org/login", follow_redirects=False)
        self.assertEqual(r.headers["location"], "https://central.test/api/org/login?login_id=lid")
        ret = urlparse(self.starts[-1]["return_url"])
        self.assertEqual(ret.netloc, "192.168.178.31")
        self.assertEqual(ret.path, "/api/org/central-complete")
        state = parse_qs(ret.query)["state"][0]
        done = c.get(f"/api/org/central-complete?state={state}", follow_redirects=False)
        self.assertEqual(done.status_code, 302)
        me = c.get("/api/org/me").json()
        self.assertTrue(me["authenticated"])
        self.assertEqual(me["username"], "laptop_pilot")
        self.assertIn("manage_ops", me["permissions"])

    def test_lan_flutter_login(self):
        c = self.client("http://mongrel-hub.local:8000", "192.168.178.36")
        nonce = "R" * 32
        r = c.get(f"/api/org/login?client=flutter&nonce={nonce}", follow_redirects=False)
        self.assertEqual(urlparse(r.headers["location"]).hostname, "central.test")
        tok = c.get(f"/api/org/flutter-token?nonce={nonce}").json()
        self.assertEqual(tok["status"], "ready")
        me = c.get("/api/org/me", headers={"X-Mongrel-Token": tok["token"]}).json()
        self.assertEqual(me["username"], "laptop_pilot")

    def test_pc_opening_its_lan_address_uses_central(self):
        c = self.client("http://192.168.178.31", "127.0.0.1")
        self.assertEqual(c.get("/api/org/status").json()["auth_mode"], "central")

    def test_explicit_public_redirect_is_kept(self):
        org_mod.DISCORD_REDIRECT = "https://hub.example/api/org/callback"
        c = self.client("https://hub.example", "192.168.178.36")
        self.assertEqual(c.get("/api/org/status").json()["auth_mode"], "local")


if __name__ == "__main__":
    unittest.main()
