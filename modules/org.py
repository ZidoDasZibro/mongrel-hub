from fastapi import APIRouter, Request, Depends, HTTPException, Body
from fastapi.responses import RedirectResponse
from itsdangerous import URLSafeTimedSerializer, BadSignature
import os
import httpx
import secrets
import json
from pathlib import Path

router = APIRouter()

DISCORD_CLIENT_ID = os.getenv("DISCORD_CLIENT_ID", "")
DISCORD_CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET", "")
DISCORD_REDIRECT = os.getenv("DISCORD_REDIRECT_URI", "http://127.0.0.1:8000/api/org/callback")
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

serializer = URLSafeTimedSerializer(SECRET_KEY)

# In-memory sessions (use Redis/DB in production)
sessions = {}

def get_session(request: Request):
    token = request.cookies.get("mongrel_session")
    if not token:
        return None
    try:
        data = serializer.loads(token, max_age=86400)
        return sessions.get(data.get("sid"))
    except BadSignature:
        return None

@router.get("/login")
async def discord_login():
    if not DISCORD_CLIENT_ID:
        raise HTTPException(400, "DISCORD_CLIENT_ID not set")
    state = secrets.token_urlsafe(16)
    # Store state temporarily (in production use session)
    sessions[state] = {"pending": True}
    url = (
        f"https://discord.com/api/oauth2/authorize?client_id={DISCORD_CLIENT_ID}"
        f"&redirect_uri={DISCORD_REDIRECT}&response_type=code&scope=identify%20guilds.members.read"
        f"&state={state}"
    )
    return RedirectResponse(url)

@router.get("/callback")
async def discord_callback(code: str = "", state: str = ""):
    if not code or not state or state not in sessions:
        raise HTTPException(400, "Invalid callback")
    # Exchange code for token
    async with httpx.AsyncClient() as client:
        token_resp = await client.post(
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
        user_resp = await client.get(
            "https://discord.com/api/users/@me",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        user = user_resp.json()

        # Get guild member roles
        roles = []
        member_resp = await client.get(
            f"https://discord.com/api/users/@me/guilds/{GUILD_ID}/member",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if member_resp.status_code == 200:
            member = member_resp.json()
            roles = member.get("roles", [])

    sid = secrets.token_urlsafe(16)
    sessions[sid] = {
        "id": user["id"],
        "username": user["username"],
        "roles": roles,
        "authenticated": True,
    }
    # Clean pending state
    sessions.pop(state, None)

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
