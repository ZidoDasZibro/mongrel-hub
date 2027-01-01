from fastapi import APIRouter, Request, Depends, HTTPException, Body
from fastapi.responses import RedirectResponse, HTMLResponse
from itsdangerous import URLSafeTimedSerializer, BadSignature
from html import escape as html_escape
from urllib.parse import urlencode
import logging
import os
import httpx
import secrets
import json
import time
import re
from pathlib import Path
from modules.storage import atomic_write_json

logger = logging.getLogger("mongrel.org")

router = APIRouter()

# Discord credentials: persist in both the app data dir and a user-level
# config that survives reinstalls. Env vars override both.
DATA_DIR = Path(os.getenv("MONGREL_DATA", "data"))
DATA_DIR.mkdir(exist_ok=True)
DISCORD_CONFIG_FILE = DATA_DIR / "discord.json"

# User-level config that survives app reinstalls / clean data dirs
USER_CONFIG_DIR = Path.home() / ".config" / "mongrel-hub"
USER_DISCORD_FILE = USER_CONFIG_DIR / "discord.json"

DEFAULT_CENTRAL_HUB = "https://mongrel-hub-central.fly.dev"
CENTRAL_PENDING_TTL = 300.0
_CENTRAL_STATUS_CACHE_TTL = 15.0
_central_status_cache = {"ts": 0.0, "data": None}

# Optional async client factory for unit tests.
_http_client_factory = None


def _make_http_client(timeout: float = 10.0) -> httpx.AsyncClient:
    if _http_client_factory is not None:
        return _http_client_factory()
    return httpx.AsyncClient(timeout=timeout)


def load_discord_config():
    cfg = {
        "client_id": "",
        "client_secret": "",
        "redirect_uri": "http://127.0.0.1/api/org/callback",
        "public_base_url": ""  # optional: if set, used to build redirect when hosted
    }
    # 1. Seed from user-level config (survives reinstalls)
    if USER_DISCORD_FILE.exists():
        try:
            cfg.update(json.loads(USER_DISCORD_FILE.read_text()))
        except Exception:
            pass
    # 2. App data dir overrides user-level (current install)
    if DISCORD_CONFIG_FILE.exists():
        try:
            cfg.update(json.loads(DISCORD_CONFIG_FILE.read_text()))
        except Exception:
            pass
    # 3. Env vars take precedence
    if os.getenv("DISCORD_CLIENT_ID"):
        cfg["client_id"] = os.getenv("DISCORD_CLIENT_ID")
    if os.getenv("DISCORD_CLIENT_SECRET"):
        cfg["client_secret"] = os.getenv("DISCORD_CLIENT_SECRET")
    if os.getenv("DISCORD_REDIRECT_URI"):
        cfg["redirect_uri"] = os.getenv("DISCORD_REDIRECT_URI")
    if os.getenv("DISCORD_PUBLIC_BASE_URL"):
        cfg["public_base_url"] = os.getenv("DISCORD_PUBLIC_BASE_URL")
    return cfg


def save_discord_config(client_id: str, client_secret: str, redirect_uri: str = "", public_base_url: str = ""):
    cfg = load_discord_config()
    cfg["client_id"] = client_id.strip()
    cfg["client_secret"] = client_secret.strip()
    if redirect_uri:
        cfg["redirect_uri"] = redirect_uri.strip()
    if public_base_url is not None:
        cfg["public_base_url"] = public_base_url.strip()
    # Write to both locations so it survives reinstalls
    atomic_write_json(DISCORD_CONFIG_FILE, cfg, mode=0o600)
    try:
        atomic_write_json(USER_DISCORD_FILE, cfg, mode=0o600)
    except Exception:
        pass


_discord = load_discord_config()
DISCORD_CLIENT_ID = _discord["client_id"]
DISCORD_CLIENT_SECRET = _discord["client_secret"]
DISCORD_REDIRECT = _discord.get("redirect_uri") or "http://127.0.0.1/api/org/callback"
# If a public base URL is set, derive the redirect from it (hosted mode)
if _discord.get("public_base_url"):
    base = _discord["public_base_url"].rstrip("/")
    DISCORD_REDIRECT = base + "/api/org/callback"
GUILD_ID = "1246275219866517615"

# Persistent secret so sessions survive restarts
SECRET_FILE = Path(os.getenv("MONGREL_DATA", "data")) / ".secret"
SECRET_FILE.parent.mkdir(exist_ok=True)
if os.getenv("MONGREL_SECRET"):
    SECRET_KEY = os.getenv("MONGREL_SECRET")
elif SECRET_FILE.exists():
    SECRET_KEY = SECRET_FILE.read_text().strip()
else:
    SECRET_KEY = secrets.token_urlsafe(32)
    SECRET_FILE.write_text(SECRET_KEY)
    try:
        os.chmod(SECRET_FILE, 0o600)
    except OSError:
        pass

serializer = URLSafeTimedSerializer(SECRET_KEY)

# In-memory sessions (use Redis/DB in production)
sessions = {}

# Flutter login nonce: 16-128 URL-safe characters (letters, digits, - and _).
_NONCE_RE = re.compile(r"[A-Za-z0-9_-]{16,128}")
FLUTTER_TOKEN_TTL = 60
PENDING_STATE_TTL = 600
SESSION_TTL = 86400


def _valid_nonce(nonce: str) -> bool:
    return bool(nonce) and _NONCE_RE.fullmatch(nonce) is not None


def _central_base() -> str:
    env_hub = os.getenv("MONGREL_CENTRAL_HUB", "").strip()
    if env_hub:
        return env_hub.rstrip("/")
    try:
        # Late import: avoids circular startup dependency with modules.groups / modules.config.
        from modules.groups import central_settings
        hub, _key = central_settings()
        if hub:
            return hub.rstrip("/")
    except Exception:
        pass
    return DEFAULT_CENTRAL_HUB


def _has_local_credentials() -> bool:
    return bool(DISCORD_CLIENT_ID and DISCORD_CLIENT_SECRET)


def _auth_mode() -> str:
    forced = os.getenv("MONGREL_AUTH_MODE", "").strip().lower()
    if forced == "central":
        return "central"
    if _has_local_credentials():
        return "local"
    return "central"


def _is_loopback_host(host) -> bool:
    import ipaddress
    host = (host or "").strip().strip("[]").lower().rstrip(".")
    if host == "localhost":
        return True
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    mapped = getattr(addr, "ipv4_mapped", None)
    return (mapped or addr).is_loopback


def _auth_mode_for(request=None) -> str:
    """Local-credential login redirects Discord to a loopback address, which only
    works in a browser on the same machine as the hub. Other devices (laptop second
    screen, tablet, phone) use the central login, which returns to the LAN address."""
    mode = _auth_mode()
    if mode != "local" or request is None:
        return mode
    from urllib.parse import urlparse
    if not _is_loopback_host(urlparse(DISCORD_REDIRECT).hostname):
        return mode  # explicitly hosted public redirect works for every client
    client_host = request.client.host if request.client else ""
    request_host = request.url.hostname or ""
    if _is_loopback_host(client_host) and _is_loopback_host(request_host):
        return "local"
    return "central"


def _html_page(title: str, heading: str, body: str, *, status_code: int = 200, ok: bool = True, back_link: bool = False) -> HTMLResponse:
    accent = "#4ad7ff" if ok else "#ff6b6b"
    back_html = (
        "<p style='margin-top:1.25rem'><a href='/' style='color:#4ad7ff;text-decoration:none'>"
        "Return to Mongrel Hub</a></p>"
        if back_link
        else ""
    )
    html = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>{html_escape(title)}</title>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "</head><body style='font-family:system-ui,-apple-system,sans-serif;"
        "background:#03080d;color:#eaf6fb;text-align:center;padding:4rem 1.5rem;margin:0'>"
        "<div style='max-width:460px;margin:0 auto;padding:2rem;border-radius:12px;"
        "background:#09141f;border:1px solid #163047'>"
        f"<h1 style='margin:0 0 0.75rem;font-size:1.5rem;color:{accent}'>{html_escape(heading)}</h1>"
        f"<p style='margin:0;line-height:1.5;color:#cfe4ef'>{html_escape(body)}</p>"
        f"{back_html}"
        "</div></body></html>"
    )
    return HTMLResponse(html, status_code=status_code)


async def _check_central_org_status(force: bool = False) -> dict:
    now = time.time()
    cached = _central_status_cache.get("data")
    if not force and cached is not None and (now - _central_status_cache.get("ts", 0.0)) < _CENTRAL_STATUS_CACHE_TTL:
        return cached
    central = _central_base()
    try:
        async with _make_http_client(timeout=3.0) as client:
            r = await client.get(f"{central}/api/org/status")
        if r.status_code == 200:
            data = r.json()
            result = {
                "reachable": True,
                "configured": bool(data.get("configured")),
                "guild_id": data.get("guild_id") or GUILD_ID,
                "error": None if data.get("configured") else "Discord login is not configured on the central hub.",
            }
            _central_status_cache["ts"] = now
            _central_status_cache["data"] = result
            return result
        result = {
            "reachable": False,
            "configured": False,
            "guild_id": GUILD_ID,
            "error": f"Central login server returned HTTP {r.status_code}.",
        }
    except Exception as exc:
        logger.debug("Central org status check failed: %s", exc)
        result = {
            "reachable": False,
            "configured": False,
            "guild_id": GUILD_ID,
            "error": "Central login server is unreachable.",
        }
    # Do not cache failures for long so recovery is immediate.
    _central_status_cache["ts"] = 0.0
    _central_status_cache["data"] = None
    return result


def _prune_sessions(now: float | None = None) -> None:
    """Drop expired pending OAuth states, central handoffs, flutter handoffs, and sessions."""
    now = time.time() if now is None else now
    expired = []
    for key, val in list(sessions.items()):
        if not isinstance(val, dict):
            expired.append(key)
        elif key.startswith("flutter_"):
            if now - val.get("ts", 0) > FLUTTER_TOKEN_TTL:
                expired.append(key)
        elif key.startswith("central_flutter_") or key.startswith("central_web_"):
            if now - val.get("ts", 0) > CENTRAL_PENDING_TTL:
                expired.append(key)
        elif val.get("pending"):
            if now - val.get("ts", 0) > PENDING_STATE_TTL:
                expired.append(key)
        elif val.get("authenticated"):
            created = val.get("created_at")
            if created is not None and now - created > SESSION_TTL:
                expired.append(key)
    for key in expired:
        sessions.pop(key, None)


def _create_user_session(user: dict) -> str:
    sid = secrets.token_urlsafe(16)
    while sid.startswith(("flutter_", "central_")):
        sid = secrets.token_urlsafe(16)
    sessions[sid] = {
        "id": str(user.get("id") or ""),
        "username": str(user.get("username") or ""),
        "global_name": str(user.get("global_name") or user.get("username") or ""),
        "avatar": user.get("avatar"),
        "roles": [str(r) for r in (user.get("roles") or [])],
        "authenticated": True,
        "created_at": time.time(),
    }
    return sid


def _authenticated(session):
    """Only real, non-expired logged-in sessions count."""
    if isinstance(session, dict) and session.get("authenticated"):
        created = session.get("created_at")
        if created is not None and time.time() - created > SESSION_TTL:
            return None
        return session
    return None


def get_session(request: Request):
    token = request.headers.get("X-Mongrel-Token")
    if token and not token.startswith(("flutter_", "central_")):
        found = _authenticated(sessions.get(token))
        if found:
            return found
    cookie = request.cookies.get("mongrel_session")
    if not cookie:
        return None
    try:
        data = serializer.loads(cookie, max_age=86400)
        return _authenticated(sessions.get(data.get("sid")))
    except BadSignature:
        return None


@router.get("/login")
async def discord_login(request: Request, client: str = "", nonce: str = ""):
    if client == "flutter" and not _valid_nonce(nonce):
        return _html_page(
            "Mongrel Hub — Invalid login",
            "Invalid app login request",
            "A valid login nonce is required for desktop or mobile app login. Please try again from the app.",
            status_code=400,
            ok=False,
        )

    _prune_sessions()

    if _auth_mode_for(request) == "central":
        central = _central_base()
        return_url = ""
        local_state = ""
        if client != "flutter":
            local_state = secrets.token_urlsafe(16)
            while local_state.startswith(("flutter_", "central_")):
                local_state = secrets.token_urlsafe(16)
            base_url = str(request.base_url).rstrip("/")
            return_url = f"{base_url}/api/org/central-complete?state={local_state}"

        try:
            async with _make_http_client(timeout=8.0) as http:
                r = await http.post(f"{central}/api/org/start", json={"return_url": return_url})
        except Exception as exc:
            logger.warning("Could not reach central login server at %s: %s", central, exc)
            return _html_page(
                "Mongrel Hub — Login unavailable",
                "Central login server is unreachable",
                "Could not reach the central Discord login service. Check your internet connection and try again, or continue without login.",
                status_code=503,
                ok=False,
                back_link=(client != "flutter"),
            )

        if r.status_code != 200:
            logger.warning("Central /api/org/start returned HTTP %s", r.status_code)
            return _html_page(
                "Mongrel Hub — Login unavailable",
                "Discord login is currently unavailable",
                "The central login service could not start Discord sign-in right now. Please try again shortly or continue without login.",
                status_code=503,
                ok=False,
                back_link=(client != "flutter"),
            )

        data = r.json()
        login_id = data.get("login_id") or ""
        poll_secret = data.get("poll_secret") or ""
        login_path = data.get("login_path") or ""
        if not login_id or not poll_secret or not login_path:
            return _html_page(
                "Mongrel Hub — Login error",
                "Discord login failed",
                "The central login service returned an unexpected response. Please try again.",
                status_code=502,
                ok=False,
                back_link=(client != "flutter"),
            )

        record = {
            "central_pending": True,
            "login_id": login_id,
            "poll_secret": poll_secret,
            "ts": time.time(),
        }
        if client == "flutter":
            sessions[f"central_flutter_{nonce}"] = record
        else:
            sessions[f"central_web_{local_state}"] = record

        return RedirectResponse(f"{central}{login_path}", status_code=302)

    # Local-credential fallback mode
    if not _has_local_credentials():
        return _html_page(
            "Mongrel Hub — Login unavailable",
            "Discord login is not available",
            "Discord login is not configured on this hub. You can continue without login.",
            status_code=400,
            ok=False,
            back_link=(client != "flutter"),
        )
    state = secrets.token_urlsafe(16)
    while state.startswith(("flutter_", "central_")):
        state = secrets.token_urlsafe(16)
    sessions[state] = {
        "pending": True,
        "client": client,
        "nonce": nonce if client == "flutter" else "",
        "ts": time.time(),
    }
    params = urlencode({
        "client_id": DISCORD_CLIENT_ID,
        "redirect_uri": DISCORD_REDIRECT,
        "response_type": "code",
        "scope": "identify guilds.members.read",
        "state": state,
    })
    return RedirectResponse(f"https://discord.com/api/oauth2/authorize?{params}", status_code=302)


@router.get("/central-complete")
async def central_complete(state: str = ""):
    _prune_sessions()
    key = f"central_web_{state}" if state else ""
    pending = sessions.pop(key, None) if key else None
    if not isinstance(pending, dict) or not pending.get("central_pending"):
        return _html_page(
            "Mongrel Hub — Login expired",
            "Login session expired",
            "This Discord login session is invalid or has expired. Please try logging in again.",
            status_code=400,
            ok=False,
            back_link=True,
        )

    central = _central_base()
    try:
        async with _make_http_client(timeout=8.0) as http:
            r = await http.post(
                f"{central}/api/org/claim",
                json={"login_id": pending["login_id"], "poll_secret": pending["poll_secret"]},
            )
    except Exception as exc:
        logger.warning("Could not claim central login: %s", exc)
        return _html_page(
            "Mongrel Hub — Login unavailable",
            "Central login server is unreachable",
            "Could not complete Discord sign-in with the central server. Please try again.",
            status_code=503,
            ok=False,
            back_link=True,
        )

    if r.status_code != 200:
        return _html_page(
            "Mongrel Hub — Login expired",
            "Could not complete Discord login",
            "The login session expired before it could be completed. Please try again.",
            status_code=400,
            ok=False,
            back_link=True,
        )

    data = r.json()
    status = data.get("status")
    if status == "not_member":
        return _html_page(
            "Mongrel Hub — Members only",
            "Access denied",
            "This app is only for members of our Discord server.",
            status_code=403,
            ok=False,
            back_link=True,
        )
    if status != "ready" or not isinstance(data.get("user"), dict):
        return _html_page(
            "Mongrel Hub — Login failed",
            "Discord login did not complete",
            str(data.get("error") or "Please try logging in again."),
            status_code=400,
            ok=False,
            back_link=True,
        )

    sid = _create_user_session(data["user"])
    resp = RedirectResponse("/", status_code=302)
    resp.set_cookie(
        "mongrel_session",
        serializer.dumps({"sid": sid}),
        httponly=True,
        secure=False,  # set True behind HTTPS
        samesite="lax",
        max_age=86400,
    )
    return resp


@router.get("/callback")
async def discord_callback(code: str = "", state: str = "", client: str = "", error: str = ""):
    _prune_sessions()
    if error:
        pending = sessions.pop(state, None) if state else None
        if isinstance(pending, dict) and pending.get("client") == "flutter" and _valid_nonce(pending.get("nonce") or ""):
            sessions[f"flutter_{pending['nonce']}"] = {
                "token": None,
                "status": "cancelled",
                "error": "Discord login was cancelled.",
                "ts": time.time(),
            }
        return _html_page(
            "Mongrel Hub — Login cancelled",
            "Discord login cancelled",
            "You cancelled Discord authorization. You can close this tab and try again.",
            status_code=400,
            ok=False,
            back_link=True,
        )
    if not code or not state or state not in sessions:
        return _html_page(
            "Mongrel Hub — Invalid callback",
            "Invalid or expired login",
            "This Discord login session is invalid or has expired. Please start login again.",
            status_code=400,
            ok=False,
            back_link=True,
        )
    # Consume pending state immediately to prevent replay.
    pending = sessions.pop(state, None)
    if not isinstance(pending, dict) or not pending.get("pending"):
        return _html_page(
            "Mongrel Hub — Invalid callback",
            "Invalid or expired login",
            "This Discord login session is invalid or has expired. Please start login again.",
            status_code=400,
            ok=False,
            back_link=True,
        )

    is_flutter = pending.get("client") == "flutter" and _valid_nonce(pending.get("nonce") or "")
    nonce = pending.get("nonce") or ""

    # Exchange code for token
    try:
        async with _make_http_client(timeout=10.0) as discord_http:
            token_resp = await discord_http.post(
                "https://discord.com/api/oauth2/token",
                data={
                    "client_id": DISCORD_CLIENT_ID,
                    "client_secret": DISCORD_CLIENT_SECRET,
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": DISCORD_REDIRECT,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            if token_resp.status_code != 200:
                if is_flutter:
                    sessions[f"flutter_{nonce}"] = {
                        "token": None,
                        "status": "error",
                        "error": "Discord token exchange failed.",
                        "ts": time.time(),
                    }
                return _html_page(
                    "Mongrel Hub — Login failed",
                    "Discord login failed",
                    "Could not complete Discord sign-in. Please close this tab and try again.",
                    status_code=502,
                    ok=False,
                    back_link=not is_flutter,
                )
            token_data = token_resp.json()
            access_token = token_data["access_token"]

            # Get user
            user_resp = await discord_http.get(
                "https://discord.com/api/users/@me",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if user_resp.status_code != 200:
                if is_flutter:
                    sessions[f"flutter_{nonce}"] = {
                        "token": None,
                        "status": "error",
                        "error": "Could not load your Discord profile.",
                        "ts": time.time(),
                    }
                return _html_page(
                    "Mongrel Hub — Login failed",
                    "Could not load Discord profile",
                    "Please close this tab and try again.",
                    status_code=502,
                    ok=False,
                    back_link=not is_flutter,
                )
            user = user_resp.json()

            # Get guild member roles — membership is strictly required!
            member_resp = await discord_http.get(
                f"https://discord.com/api/users/@me/guilds/{GUILD_ID}/member",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if member_resp.status_code != 200:
                logger.info("Rejected non-member local Discord login (member status=%s)", member_resp.status_code)
                if is_flutter:
                    sessions[f"flutter_{nonce}"] = {
                        "token": None,
                        "status": "not_member",
                        "error": "This app is only for members of our Discord server.",
                        "ts": time.time(),
                    }
                return _html_page(
                    "Mongrel Hub — Members only",
                    "Access denied",
                    "This app is only for members of our Discord server.",
                    status_code=403,
                    ok=False,
                    back_link=not is_flutter,
                )
            member = member_resp.json()
            roles = member.get("roles", [])
    except Exception as exc:
        logger.warning("Local Discord OAuth error: %s", exc)
        if is_flutter:
            sessions[f"flutter_{nonce}"] = {
                "token": None,
                "status": "error",
                "error": "Could not reach Discord.",
                "ts": time.time(),
            }
        return _html_page(
            "Mongrel Hub — Discord unreachable",
            "Could not reach Discord",
            "Please check your connection and try again.",
            status_code=502,
            ok=False,
            back_link=not is_flutter,
        )

    sid = _create_user_session({
        "id": user["id"],
        "username": user["username"],
        "global_name": user.get("global_name") or member.get("nick") or user["username"],
        "avatar": user.get("avatar"),
        "roles": roles,
    })

    # Flutter / desktop app: stash the session id for the app to poll, and show a
    # plain page (the token is never displayed in the browser).
    if is_flutter:
        sessions[f"flutter_{nonce}"] = {
            "token": sid,
            "username": user["username"],
            "status": "ready",
            "ts": time.time(),
        }
        return _html_page(
            "Mongrel Hub — Logged in",
            "Logged in to Mongrel Hub",
            "You can close this tab and return to the app.",
            status_code=200,
            ok=True,
        )

    resp = RedirectResponse("/")
    resp.set_cookie(
        "mongrel_session",
        serializer.dumps({"sid": sid}),
        httponly=True,
        secure=False,  # set True behind HTTPS
        samesite="lax",
        max_age=86400,
    )
    return resp


@router.get("/discord-setup")
async def get_discord_setup(request: Request):
    """Public status only — never returns credentials."""
    mode = _auth_mode_for(request)
    configured = _has_local_credentials()
    if mode == "central":
        cs = await _check_central_org_status()
        configured = bool(cs["reachable"] and cs["configured"])
    return {
        "configured": configured,
        "auth_mode": mode,
        "central_url": _central_base(),
        "members_only": True,
        "redirect_uri": DISCORD_REDIRECT if mode == "local" else f"{_central_base()}/api/org/callback",
        "public_base_url": _discord.get("public_base_url", ""),
        "guild_id": GUILD_ID,
    }

# Credential setup endpoint removed — credentials are internal only.


@router.get("/flutter-token")
async def flutter_token(nonce: str = ""):
    """Flutter login token for this nonce (short-lived, single-use, polled by the app)."""
    if not nonce:
        raise HTTPException(400, "nonce is required")
    if not _valid_nonce(nonce):
        return {"token": None, "status": "invalid"}

    _prune_sessions()

    # 1. Local fallback handoff
    key = f"flutter_{nonce}"
    latest = sessions.get(key)
    if isinstance(latest, dict):
        sessions.pop(key, None)  # single-use
        if time.time() - latest.get("ts", 0) > FLUTTER_TOKEN_TTL:
            return {"token": None, "status": "expired", "error": "Login timed out. Try again."}
        if latest.get("token"):
            return {"token": latest["token"], "username": latest["username"], "status": "ready"}
        return {
            "token": None,
            "status": latest.get("status") or "error",
            "error": latest.get("error") or "Discord login failed.",
        }

    # 2. Central login handoff
    ckey = f"central_flutter_{nonce}"
    cpending = sessions.get(ckey)
    if isinstance(cpending, dict) and cpending.get("central_pending"):
        if time.time() - cpending.get("ts", 0) > CENTRAL_PENDING_TTL:
            sessions.pop(ckey, None)
            return {"token": None, "status": "expired", "error": "Login timed out. Try again."}
        central = _central_base()
        try:
            async with _make_http_client(timeout=5.0) as http:
                r = await http.post(
                    f"{central}/api/org/claim",
                    json={"login_id": cpending["login_id"], "poll_secret": cpending["poll_secret"]},
                )
        except Exception as exc:
            logger.debug("Central flutter-token poll failed: %s", exc)
            return {
                "token": None,
                "status": "central_unreachable",
                "error": "Central login server is unreachable.",
            }

        if r.status_code == 404:
            sessions.pop(ckey, None)
            return {"token": None, "status": "expired", "error": "Login session expired. Try again."}
        if r.status_code != 200:
            sessions.pop(ckey, None)
            return {"token": None, "status": "error", "error": "Could not verify login with central server."}

        data = r.json()
        status = data.get("status")
        if status == "pending":
            return {"token": None, "status": "pending"}

        # Terminal status: consume local pending record immediately.
        sessions.pop(ckey, None)
        if status == "ready" and isinstance(data.get("user"), dict):
            user = data["user"]
            sid = _create_user_session(user)
            return {"token": sid, "username": user.get("username") or "", "status": "ready"}
        if status == "not_member":
            return {
                "token": None,
                "status": "not_member",
                "error": data.get("error") or "This app is only for members of our Discord server.",
            }
        return {
            "token": None,
            "status": status or "error",
            "error": data.get("error") or "Discord login failed.",
        }

    return {"token": None, "status": "pending"}


@router.get("/me")
async def me(session=Depends(get_session)):
    if not session:
        return {"authenticated": False}
    return {
        "authenticated": True,
        "id": session["id"],
        "username": session["username"],
        "global_name": session.get("global_name") or session["username"],
        "avatar": session.get("avatar"),
        "roles": session["roles"],
        "permissions": sorted(get_user_permissions(session)),
    }


# Role system — practical for a Star Citizen org
# Roles come from Discord as IDs. We match by ID (exact) or by name substring (case-insensitive).
# Configure which Discord role IDs or name fragments grant which permission in Config UI or here.

ROLE_PERMISSIONS = {
    # Anyone logged in via Discord (member of the guild) gets these
    "member": ["view_fleet", "view_map", "view_inventory", "submit_inventory", "use_mining", "view_telemetry"],
    # Officer / leadership (role name contains any of these, or matching ID)
    "officer": ["manage_ops", "manage_inventory", "send_webhook", "view_members", "edit_config"],
    # Admin (highest)
    "admin": ["*"],
}

# Default name fragments that grant officer / admin (case-insensitive)
OFFICER_FRAGMENTS = ["officer", "lead", "leadership", "council", "command", "admin", "moderator"]
ADMIN_FRAGMENTS = ["admin", "owner", "founder"]


def get_user_permissions(session: dict | None) -> set:
    """Return the set of permission strings for this session."""
    if not session or not session.get("authenticated"):
        return set()
    roles = [str(r).lower() for r in session.get("roles", [])]
    role_text = " ".join(roles)
    perms = set(ROLE_PERMISSIONS.get("member", []))

    is_admin = any(frag in role_text for frag in ADMIN_FRAGMENTS)
    is_officer = is_admin or any(frag in role_text for frag in OFFICER_FRAGMENTS)

    if is_officer:
        perms.update(ROLE_PERMISSIONS.get("officer", []))
    if is_admin:
        perms.add("*")
    return perms


def has_permission(session: dict | None, perm: str) -> bool:
    perms = get_user_permissions(session)
    return "*" in perms or perm in perms


def require_permission(perm: str):
    """Dependency that requires the user to be logged in and have the given permission."""
    def checker(session=Depends(get_session)):
        if not session:
            raise HTTPException(401, "Login with Discord required")
        if not has_permission(session, perm):
            raise HTTPException(403, f"Permission '{perm}' required (check Discord roles)")
        return session
    return checker


def require_any_role(fragments: list[str]):
    """Legacy-style role gate by name fragment or exact ID."""
    def checker(session=Depends(get_session)):
        if not session:
            raise HTTPException(401, "Login required")
        roles = [str(r).lower() for r in session.get("roles", [])]
        role_text = " ".join(roles)
        if any(f.lower() in role_text or f in session.get("roles", []) for f in fragments):
            return session
        raise HTTPException(403, f"One of these roles required: {fragments}")
    return checker


@router.get("/protected-example")
async def protected(session=Depends(require_permission("view_members"))):
    return {"ok": True, "user": session["username"], "note": "Role-gated example."}


# --- Ops calendar (simple JSON, officer-managed) ---
OPS_FILE = Path(os.getenv("MONGREL_DATA", "data")) / "ops.json"


def load_ops() -> list:
    if OPS_FILE.exists():
        try:
            return json.loads(OPS_FILE.read_text())
        except Exception:
            pass
    return []


def save_ops(ops: list):
    atomic_write_json(OPS_FILE, ops)


OPS = load_ops()


@router.get("/ops")
async def ops_calendar(session=Depends(get_session)):
    """Anyone can view upcoming ops. Officers can manage them."""
    return {
        "upcoming": OPS,
        "can_manage": has_permission(session, "manage_ops"),
        "note": "Officers can add/remove ops via POST /api/org/ops"
    }


@router.post("/ops")
async def add_op(op: dict = Body(...), session=Depends(require_permission("manage_ops"))):
    """Add an op (officer+)."""
    entry = {
        "id": secrets.token_urlsafe(6),
        "title": op.get("title", "Op"),
        "when": op.get("when", ""),
        "location": op.get("location", ""),
        "notes": op.get("notes", ""),
        "created_by": session.get("username"),
        "timestamp": time.time()
    }
    OPS.append(entry)
    save_ops(OPS)
    # Webhook notification
    try:
        # Late import: avoids circular dependency with modules.config and modules.live_map.
        from modules.config import PREFS
        webhook = PREFS.get("discord_webhook") or ""
        if webhook:
            async with httpx.AsyncClient(timeout=5) as client:
                await client.post(webhook, json={
                    "content": f"**Ops** — New op: **{entry['title']}** ({entry['when'] or 'TBD'}) at {entry['location'] or 'TBD'} by {entry['created_by']}"
                })
    except Exception:
        pass
    return {"added": True, "op": entry}


@router.get("/ready-check")
async def ready_check():
    """Simple ready check using live map members."""
    try:
        from modules.live_map import live_map
        data = await live_map()
        members = data.get("members", [])
        return {
            "online": len(members),
            "members": [{"name": m.get("name"), "ship": m.get("ship")} for m in members],
            "note": "Based on recent telemetry pushes to the hub."
        }
    except Exception as e:
        return {"online": 0, "error": str(e)}


@router.delete("/ops/{op_id}")
async def remove_op(op_id: str, session=Depends(require_permission("manage_ops"))):
    global OPS
    OPS = [o for o in OPS if o.get("id") != op_id]
    save_ops(OPS)
    return {"removed": True}


@router.get("/members")
async def org_members(session=Depends(require_permission("view_members"))):
    return {
        "roles": session.get("roles", []),
        "permissions": sorted(get_user_permissions(session)),
        "note": "Full member list requires officer role. This shows your own roles."
    }


@router.get("/status")
async def org_status(request: Request):
    mode = _auth_mode_for(request)
    if mode == "central":
        cs = await _check_central_org_status()
        return {
            "module": "org",
            "discord_server": GUILD_ID,
            "auth_configured": bool(cs["reachable"] and cs["configured"]),
            "auth_mode": "central",
            "central_url": _central_base(),
            "central_reachable": cs["reachable"],
            "members_only": True,
            "error": cs["error"],
            "secure": True,
            "role_system": "permission-based (member / officer / admin via Discord role names or IDs)",
            "note": "Central OAuth2 (members only), signed local session cookie, role-derived permissions. No token leakage.",
        }
    return {
        "module": "org",
        "discord_server": GUILD_ID,
        "auth_configured": _has_local_credentials(),
        "auth_mode": "local",
        "central_url": _central_base(),
        "central_reachable": True,
        "members_only": True,
        "error": None,
        "secure": True,
        "role_system": "permission-based (member / officer / admin via Discord role names or IDs)",
        "note": "OAuth2 with state (members only), signed session cookie, role-derived permissions. No token leakage.",
    }

