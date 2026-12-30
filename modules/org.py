from fastapi import APIRouter, Request, Depends, HTTPException, Body
from fastapi.responses import RedirectResponse, HTMLResponse
from itsdangerous import URLSafeTimedSerializer, BadSignature
import os
import httpx
import secrets
import json
import time
import re
from pathlib import Path

router = APIRouter()

# Discord credentials: persist in both the app data dir and a user-level
# config that survives reinstalls. Env vars override both.
DATA_DIR = Path(os.getenv("MONGREL_DATA", "data"))
DATA_DIR.mkdir(exist_ok=True)
DISCORD_CONFIG_FILE = DATA_DIR / "discord.json"

# User-level config that survives app reinstalls / clean data dirs
USER_CONFIG_DIR = Path.home() / ".config" / "mongrel-hub"
USER_DISCORD_FILE = USER_CONFIG_DIR / "discord.json"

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
    DISCORD_CONFIG_FILE.write_text(json.dumps(cfg, indent=2))
    try:
        os.chmod(DISCORD_CONFIG_FILE, 0o600)
    except OSError:
        pass
    try:
        USER_CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        USER_DISCORD_FILE.write_text(json.dumps(cfg, indent=2))
        os.chmod(USER_DISCORD_FILE, 0o600)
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

def _prune_sessions(now: float | None = None) -> None:
    """Drop expired pending OAuth states, flutter handoffs, and sessions."""
    now = time.time() if now is None else now
    expired = []
    for key, val in list(sessions.items()):
        if not isinstance(val, dict):
            expired.append(key)
        elif key.startswith("flutter_"):
            if now - val.get("ts", 0) > FLUTTER_TOKEN_TTL:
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
    if token and not token.startswith("flutter_"):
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
async def discord_login(client: str = "", nonce: str = ""):
    if not DISCORD_CLIENT_ID or not DISCORD_CLIENT_SECRET:
        raise HTTPException(400, "Discord login is not available.")
    if client == "flutter" and not _valid_nonce(nonce):
        raise HTTPException(400, "A valid nonce (16-128 URL-safe characters) is required for app login.")
    state = secrets.token_urlsafe(16)
    while state.startswith("flutter_"):
        state = secrets.token_urlsafe(16)
    _prune_sessions()
    sessions[state] = {"pending": True, "client": client, "nonce": nonce if client == "flutter" else "", "ts": time.time()}
    url = (
        f"https://discord.com/api/oauth2/authorize?client_id={DISCORD_CLIENT_ID}"
        f"&redirect_uri={DISCORD_REDIRECT}&response_type=code&scope=identify%20guilds.members.read"
        f"&state={state}"
    )
    return RedirectResponse(url)

@router.get("/callback")
async def discord_callback(code: str = "", state: str = "", client: str = ""):
    _prune_sessions()
    if not code or not state or state not in sessions:
        raise HTTPException(400, "Invalid callback")
    # Consume pending state immediately to prevent replay.
    pending = sessions.pop(state, None)
    if not isinstance(pending, dict) or not pending.get("pending"):
        raise HTTPException(400, "Invalid callback")
    # Exchange code for token
    async with httpx.AsyncClient(timeout=10.0) as discord_http:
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
            raise HTTPException(400, "Token exchange failed")
        token_data = token_resp.json()
        access_token = token_data["access_token"]

        # Get user
        user_resp = await discord_http.get(
            "https://discord.com/api/users/@me",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if user_resp.status_code != 200:
            raise HTTPException(400, "Could not fetch Discord profile")
        user = user_resp.json()

        # Get guild member roles
        roles = []
        member_resp = await discord_http.get(
            f"https://discord.com/api/users/@me/guilds/{GUILD_ID}/member",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if member_resp.status_code == 200:
            member = member_resp.json()
            roles = member.get("roles", [])

    sid = secrets.token_urlsafe(16)
    while sid.startswith("flutter_"):
        sid = secrets.token_urlsafe(16)
    sessions[sid] = {
        "id": user["id"],
        "username": user["username"],
        "roles": roles,
        "authenticated": True,
        "created_at": time.time(),
    }

    # Flutter / desktop app: stash the session id for the app to poll, and show a
    # plain page (the token is never displayed in the browser).
    nonce = pending.get("nonce") or ""
    if pending.get("client") == "flutter" and _valid_nonce(nonce):
        # Bound to the nonce the app generated, so only that app instance can pick it up.
        sessions[f"flutter_{nonce}"] = {"token": sid, "username": user["username"], "ts": time.time()}
        return HTMLResponse(
            "<!doctype html><html><head><meta charset='utf-8'><title>Mongrel Hub</title></head>"
            "<body style='font-family:sans-serif;background:#03080d;color:#eaf6fb;text-align:center;padding-top:4rem'>"
            "<h1>Logged in to Mongrel Hub</h1><p>You can close this tab and return to the app.</p>"
            "</body></html>"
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
async def get_discord_setup():
    """Public status only — never returns credentials."""
    return {
        "configured": bool(DISCORD_CLIENT_ID and DISCORD_CLIENT_SECRET),
        "redirect_uri": DISCORD_REDIRECT,
        "public_base_url": _discord.get("public_base_url", ""),
        "guild_id": GUILD_ID
    }

# Credential setup endpoint removed — credentials are internal only.

@router.get("/flutter-token")
async def flutter_token(nonce: str = ""):
    """Flutter login token for this nonce (short-lived, single-use, polled by the app)."""
    if not nonce:
        raise HTTPException(400, "nonce is required")
    if not _valid_nonce(nonce):
        return {"token": None}
    key = f"flutter_{nonce}"
    latest = sessions.get(key)
    if not isinstance(latest, dict):
        # Unknown nonce, or the Discord login has not finished yet.
        return {"token": None}
    sessions.pop(key, None)  # single-use
    if time.time() - latest.get("ts", 0) > FLUTTER_TOKEN_TTL:
        return {"token": None}
    return {"token": latest["token"], "username": latest["username"]}

@router.get("/me")
async def me(session=Depends(get_session)):
    if not session:
        return {"authenticated": False}
    return {
        "authenticated": True,
        "id": session["id"],
        "username": session["username"],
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
    OPS_FILE.write_text(json.dumps(ops, indent=2))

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
        "timestamp": __import__("time").time()
    }
    OPS.append(entry)
    save_ops(OPS)
    # Webhook notification
    try:
        from modules.config import PREFS
        webhook = PREFS.get("discord_webhook") or ""
        if webhook:
            import httpx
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
async def org_status():
    return {
        "module": "org",
        "discord_server": GUILD_ID,
        "auth_configured": bool(DISCORD_CLIENT_ID and DISCORD_CLIENT_SECRET),
        "secure": True,
        "role_system": "permission-based (member / officer / admin via Discord role names or IDs)",
        "note": "OAuth2 with state, signed session cookie, role-derived permissions. No token leakage.",
    }
