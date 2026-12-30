"""Blueprint Farmer: SCMDB LIVE catalog, read-only log analysis and farming planner."""
from __future__ import annotations

import copy
import gzip
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import tempfile
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import quote, urlsplit
from urllib.request import Request as UrlRequest, urlopen

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import FileResponse

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("MONGREL_DATA", str(ROOT / "data")))
if not DATA.is_absolute():
    DATA = ROOT / DATA
CATALOG_FILE = DATA / "blueprint_catalog_cache.json"
PROFILE_FILE = DATA / "blueprint_farmer_profile.json"
LOG_CACHE_FILE = DATA / "blueprint_farmer_logs.json"
GAME_LOG = Path(os.getenv(
    "MONGREL_GAME_LOG",
    "/mnt/f2e1e6f9-2654-4722-86cd-c0dbfcb62068/star-citizen/drive_c/Program Files/Roberts Space Industries/StarCitizen/LIVE/Game.log",
))
WATCHER_LOGS = Path(os.getenv("MONGREL_SCMDB_LOGS", str(Path.home() / ".local/share/scmdb-watcher/logs")))
SOURCE = "https://raw.githubusercontent.com/KrovaxCode/SCMDB_DATA/main/data/"
SOURCE_PAGE = "https://github.com/KrovaxCode/SCMDB_DATA"

router = APIRouter()
_lock = threading.RLock()
_log_lock = threading.RLock()
_refresh_lock = threading.Lock()
_catalog = None
_index = None
_files = None
_history_thread = None
_history_state = {"running": False, "done": 0, "total": 0, "error": None}
_last_sync = 0.0
_revision = 0
_snapshot = None


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def epoch(ts):
    if not ts:
        return 0.0
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError, AttributeError):
        return 0.0


def norm(s):
    return " ".join(str(s or "").replace("“", '"').replace("”", '"').casefold().split())


def clean(s):
    s = re.sub(r"<EM\d>\s*\[[^<]*\]\*?\s*</EM\d>", "", str(s or ""))
    s = re.sub(r"</?EM\d>", "", s)
    return " ".join(s.replace("\\n", " ").split()).strip()


def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return copy.deepcopy(default)


def atomic_write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def fetch_json(name):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+\.json", name):
        raise ValueError("Unexpected SCMDB file name")
    req = UrlRequest(SOURCE + quote(name), headers={"User-Agent": "MongrelHub-BlueprintFarmer/1.0", "Accept-Encoding": "gzip"})
    with urlopen(req, timeout=45) as r:
        raw = r.read(100 * 1024 * 1024 + 1)
        if len(raw) > 100 * 1024 * 1024:
            raise ValueError("SCMDB response is too large")
        if r.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
    return json.loads(raw)


def track_key(faction, scope):
    return f"{faction}|{scope}"


def unique(seq):
    return list(dict.fromkeys(x for x in seq if x))


def normalize_catalog(latest, merged, crafting, settings=None, crafting_items=None):
    settings = settings or {}
    live = latest["channels"]["live"]
    version = live["version"]
    if merged.get("version") != version or crafting.get("version") != version:
        raise ValueError("SCMDB files do not belong to the same LIVE version; try refreshing again")
    scopes = merged["scopes"]
    factions = merged.get("factions", {})
    tracks = {}

    def fname(fid, fallback=None):
        return (factions.get(fid) or {}).get("name") or fallback or fid or "Unknown"

    def ensure_track(fid, sid, fallback=None):
        if not fid or not sid:
            return None
        key = track_key(fid, sid)
        if key not in tracks:
            sc = scopes.get(sid) or {}
            ranks = [
                {"id": r.get("guid"), "name": r.get("name") or str(r.get("minReputation")), "min": r.get("minReputation", 0)}
                for r in sc.get("ranks", [])
            ]
            ranks.sort(key=lambda r: r["min"])
            tracks[key] = {
                "id": key, "faction_id": fid, "faction": fname(fid, fallback),
                "scope_id": sid, "scope": sc.get("displayName") or sc.get("scopeName") or "Reputation",
                "ranks": ranks,
            }
        return key

    def rank_info(r):
        if not r:
            return None
        return {"id": r.get("guid"), "name": r.get("name"), "min": r.get("minReputation", 0)}

    blueprints = {}
    item_map = {x.get("entityClass"): x for x in (crafting_items or {}).get("items", [])}
    for b in crafting["blueprints"]:
        name = b.get("productName") or b.get("suggestedName") or b.get("tag") or b["guid"]
        tiers = []
        for i, t in enumerate(b.get("tiers") or []):
            materials = []
            for slot in t.get("slots") or []:
                opts = []
                for o in slot.get("options") or []:
                    opts.append({
                        "name": o.get("resourceName") or o.get("itemName") or o.get("name") or o.get("type"),
                        "quantity": o.get("quantity"), "min_quality": o.get("minQuality"),
                    })
                materials.append({"slot": slot.get("name"), "options": opts})
            tiers.append({"tier": i + 1, "craft_seconds": t.get("craftTimeSeconds"), "materials": materials})
        item = item_map.get(b.get("productEntityClass")) or {}
        blueprints[b["guid"]] = {
            "size": item.get("size"), "grade": item.get("grade"),
            "component_class": item.get("componentClass"),
            "id": b["guid"], "name": name, "tag": b.get("tag"),
            "category": b.get("type") or b.get("gear") or "other",
            "subtype": b.get("subtype"), "gear": b.get("gear"),
            "manufacturer": b.get("manufacturer"), "default": bool(b.get("isDefault")),
            "tiers": tiers, "sources": [],
        }

    pools = merged.get("blueprintPools", {})
    location_pools = merged.get("locationPools", {})
    reward_pools = merged.get("factionRewardsPools", [])
    overrides = (settings.get("scenario_overrides") or {}).get("live") or {}
    missions = {}

    def convert(c, legacy=False):
        mid = c["id"]
        pre = c.get("prerequisites") or {}
        groups = []
        lo, hi = c.get("minStanding"), c.get("maxStanding")
        base = lo or hi
        if base:
            options = []
            for f in base.get("factions") or []:
                k = ensure_track(f.get("guid"), base.get("scopeGuid"), f.get("name"))
                if k:
                    options.append({"track": k, "min": rank_info(lo), "max": rank_info(hi)})
            if options:
                groups.append({"options": options})
        for a in c.get("additionalStandings") or []:
            k = ensure_track(a.get("factionGuid"), a.get("scopeGuid"), a.get("factionName"))
            if k:
                mx = a.get("maxStanding")
                groups.append({"options": [{
                    "track": k, "min": rank_info(a.get("minStanding")),
                    "max": rank_info(mx) if mx and mx.get("name") else None,
                }]})
        lockouts = []
        for a in c.get("reputationLockout") or []:
            k = ensure_track(a.get("factionGuid"), a.get("scopeGuid"), a.get("factionName"))
            if k:
                lockouts.append({"track": k, "min": rank_info(a.get("minStanding")), "max": rank_info(a.get("maxStanding"))})

        idx = c.get("factionRewardsIndex")
        raw_rep = c.get("factionRewards")
        if raw_rep is None:
            raw_rep = reward_pools[idx] if isinstance(idx, int) and 0 <= idx < len(reward_pools) else []
        rep = []
        for r in raw_rep or []:
            k = ensure_track(r.get("factionGuid"), r.get("scopeGuid"))
            if k:
                rep.append({"track": k, "amount": r.get("amount", 0)})

        locations = []
        for lid in c.get("locations") or []:
            loc = location_pools.get(lid) or {}
            n = loc.get("name")
            if n and not n.startswith("@"):
                locations.append(n)
        if not locations:
            for loc in pre.get("location") or []:
                if isinstance(loc, dict) and loc.get("name"):
                    locations.append(loc["name"])
        destinations = []
        for lid in c.get("destinations") or []:
            loc = location_pools.get(lid) or {}
            n = loc.get("name")
            if n and not n.startswith("@"):
                destinations.append(n)

        scenarios = []
        for s in c.get("requiredScenarios") or []:
            n = s.get("name")
            scenarios.append({"name": n, "enabled": bool(overrides.get(n, s.get("enabled")))})

        tags = pre.get("completedContractTags") or {}
        completion = [{"tag": t.get("tag"), "count": t.get("count", 1)} for t in c.get("completionTags") or [] if t.get("tag")]
        excluded = tags.get("excludedTags") or []
        once = bool(c.get("onceOnly")) or any(t["tag"] in excluded for t in completion)
        board = merged.get("boardPools", {}).get((c.get("board") or {}).get("id")) or {}
        terminals = unique(t.get("label") for t in board.get("terminals") or [])

        drops = []
        for reward in c.get("blueprintRewards") or []:
            pool = pools.get(reward.get("blueprintPool")) or {}
            entries = pool.get("blueprints") or []
            total = sum(max(0, e.get("weight") or 0) for e in entries)
            weights = defaultdict(float)
            for e in entries:
                weights[e.get("blueprintRecord")] += max(0, e.get("weight") or 0)
            for bid, weight in weights.items():
                if bid not in blueprints:
                    continue
                chance = reward.get("chance")
                probability = (float(chance) * weight / total) if chance is not None and total else None
                drop = {
                    "blueprint": bid, "pool": reward.get("poolName") or pool.get("name"),
                    "pool_chance": chance, "weight": weight, "total_weight": total,
                    "pool_size": len(entries), "estimated_chance": probability,
                    "trigger": reward.get("trigger") or "complete",
                    "known_issue": bool(pool.get("knownIssues") or any(e.get("knownIssue") for e in entries if e.get("blueprintRecord") == bid)),
                }
                drops.append(drop)
                if not legacy:
                    blueprints[bid]["sources"].append(mid)

        m = {
            "id": mid, "title": clean(c.get("title")) or c.get("debugName") or mid,
            "title_variants": [clean(t) for t in c.get("titleVariants") or []],
            "debug_name": c.get("debugName"),
            "aliases": unique([c.get("debugName")] + list(c.get("debugNames") or [])),
            "definition_ids": unique([mid] + list(c.get("contractDefinitionIds") or [])),
            "faction_id": c.get("factionGuid"),
            "faction": fname(c.get("factionGuid"), c.get("contractorName")) if c.get("factionGuid") else c.get("contractorName"),
            "giver": c.get("contractorName"),
            "type": c.get("missionType"), "category": c.get("category"),
            "systems": unique(c.get("availableSystems") or c.get("systems") or [
                    (location_pools.get(lid) or {}).get("system")
                    for lid in (c.get("locations") or []) + (c.get("destinations") or [])
                ]),
            "locations": unique(locations), "destinations": unique(destinations),
            "terminals": terminals,
            "auec": c.get("rewardUEC"), "buy_in": c.get("buyIn"),
            "rep": rep, "requirements": groups, "lockouts": lockouts,
            "once_only": once, "cooldown": c.get("personalCooldownTime") if c.get("hasPersonalCooldown") else None,
            "time_limit": c.get("timeToComplete") or None,
            "illegal": bool(c.get("illegal")), "shareable": bool(c.get("canBeShared")),
            "hidden": bool(c.get("hideInMobiGlas")), "legacy": legacy,
            "parent_id": c.get("parentId"), "parent_name": c.get("parentDebugName"),
            "scenarios": scenarios,
            "intros": [{"debug_name": x.get("debugName"), "title": clean(x.get("title"))} for x in c.get("requiredIntros") or []],
            "linked_intros": [{"debug_name": x.get("debugName"), "title": clean(x.get("title"))} for x in c.get("linkedIntros") or []],
            "required_tags": tags.get("tags") or [],
            "required_count": tags.get("requiredCountValue") or 1,
            "excluded_tags": excluded, "completion_tags": completion,
            "crime": [{"min": x.get("min"), "max": x.get("max")} for x in (pre.get("crimeStat") if isinstance(pre.get("crimeStat"), list) else [pre.get("crimeStat")]) if isinstance(x, dict)],
            "known_issue": (c.get("knownIssue") or {}).get("note"),
            "drops": drops,
        }
        return m

    for c in merged["contracts"]:
        missions[c["id"]] = convert(c)
    for c in merged.get("legacyContracts") or []:
        if c["id"] not in missions:
            missions[c["id"]] = convert(c, legacy=True)
    for b in blueprints.values():
        b["sources"] = unique(b["sources"])
    if not blueprints or not missions:
        raise ValueError("SCMDB returned an empty catalog")
    current = [m for m in missions.values() if not m["legacy"]]
    return {
        "schema": 1, "version": version, "generated_at": live.get("generated_at"),
        "fetched_at": now_iso(),
        "source": {"name": "SCMDB public data mirror", "url": SOURCE_PAGE, "website": "https://scmdb.net", "manifest": SOURCE + "latest.json"},
        "counts": {
            "blueprints": len(blueprints),
            "blueprints_with_missions": sum(bool(b["sources"]) for b in blueprints.values()),
            "missions": len(current), "legacy_missions": len(missions) - len(current),
            "factions": len(factions),
            "reputation_factions": len({t["faction_id"] for t in tracks.values()}),
            "reputation_tracks": len(tracks),
        },
        "factions": {k: {"id": k, "name": v.get("name")} for k, v in factions.items()},
        "tracks": tracks, "blueprints": blueprints, "missions": missions,
    }


def title_pattern(title):
    t = norm(clean(title).rstrip(": "))
    parts = re.split(r"(\[[^\]]+\]|~mission\([^)]*\))", t)
    out = []
    literal = 0
    for i, p in enumerate(parts):
        if i % 2:
            out.append(".+?")
        else:
            out.append(re.escape(p))
            literal += len(re.sub(r"\W", "", p))
    if literal < 4:
        return None
    try:
        return re.compile("^" + "".join(out) + "$")
    except re.error:
        return None


def set_catalog(cat):
    global _catalog, _index, _snapshot, _revision
    defs, aliases, names, tags = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(list)
    rep_missions = defaultdict(list)
    patterns = []
    for mid, m in cat["missions"].items():
        for d in m["definition_ids"]:
            defs[d.lower()].append(mid)
        for a in m["aliases"]:
            aliases[a.lower()].append(mid)
        for t in m["completion_tags"]:
            tags[t["tag"]].append(mid)
        if not m["legacy"]:
            for r in m["rep"]:
                if r["amount"] > 0:
                    rep_missions[r["track"]].append(mid)
        for t in unique([m["title"]] + m.get("title_variants", [])):
            p = title_pattern(t)
            if p:
                patterns.append((p, mid))
    for bid, b in cat["blueprints"].items():
        names[norm(b["name"])].append(bid)
    with _lock:
        _catalog = cat
        _index = {
            "defs": defs, "aliases": aliases, "names": names, "tags": tags,
            "rep": rep_missions, "patterns": patterns, "title_cache": {},
        }
        _snapshot = None
        _revision += 1


def refresh_catalog():
    if not _refresh_lock.acquire(blocking=False):
        raise HTTPException(409, "A catalog refresh is already running")
    try:
        latest = fetch_json("latest.json")
        files = latest["channels"]["live"]["files"]
        with ThreadPoolExecutor(max_workers=2) as ex:
            fm = ex.submit(fetch_json, files["merged"])
            fb = ex.submit(fetch_json, files["crafting_blueprints"])
            merged, crafting = fm.result(), fb.result()
        try:
            settings = fetch_json("site-settings.json")
        except Exception:
            settings = {}
        try:
            crafting_items = fetch_json(files["crafting_items"]) if files.get("crafting_items") else None
            if crafting_items and crafting_items.get("version") != latest["channels"]["live"]["version"]:
                crafting_items = None
        except Exception:
            crafting_items = None
        cat = normalize_catalog(latest, merged, crafting, settings, crafting_items)
        atomic_write(CATALOG_FILE, cat)
        set_catalog(cat)
        return cat
    finally:
        _refresh_lock.release()


def get_catalog():
    if _catalog is not None:
        return _catalog
    with _lock:
        if _catalog is None:
            cat = read_json(CATALOG_FILE)
            if cat:
                set_catalog(cat)
    if _catalog is None:
        try:
            return refresh_catalog()
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(503, f"Blueprint catalog unavailable: {e}")
    return _catalog


def default_profile():
    return {"reputation": {}, "owned": {}, "target": None, "tracking_since": None}


def get_profile():
    with _lock:
        p = read_json(PROFILE_FILE, default_profile())
        for k, v in default_profile().items():
            p.setdefault(k, v)
        return p


def save_profile(p):
    atomic_write(PROFILE_FILE, p)


# ---------------------------------------------------------------------------
# Read-only log analysis
# ---------------------------------------------------------------------------
TS_RE = re.compile(r"^<([0-9T:\-.Z]+)>")
MARKER_RE = re.compile(r"CreateMarker.*missionId \[([^\]]+)\].*generator name \[([^\]]+)\].*contract \[([^\]]+)\]")
DEF_RE = re.compile(r"contractDefinitionId\[([^\]]+)\]")
ACCEPT_RE = re.compile(r'Added notification "Contract Accepted:(.*)"\s*\[\d+\]\s+to queue')
MISSION_RE = re.compile(r"MissionId: \[([^\]]+)\]")
SHARED_RE = re.compile(r'Added notification "Contract Shared:(.*)"\s*\[\d+\]\s+to queue')
END_RE = re.compile(r"<EndMission>.*MissionId\[([^\]]+)\].*CompletionType\[(\w+)\]")
BP_RE = re.compile(r'Added notification "Received Blueprint:\s*(.*?)\s*:\s*"\s*\[\d+\]')
BP_FALLBACK_RE = re.compile(r'Added notification "Received Blueprint: ([^:]+):')
LOCATION_RE = re.compile(r"<RequestLocationInventory>.*Location\[([^\]]+)\]")
ZERO = "00000000-0000-0000-0000-000000000000"
GREP_TERMS = [
    "CreateMarker", 'Added notification "Contract Accepted:', 'Added notification "Contract Shared:',
    "<EndMission>", 'Added notification "Received Blueprint:', "<RequestLocationInventory>",
    "<Channel Disconnected>", "Loading screen for Frontend_Main : SC_Frontend closed",
]
LOG_RE = re.compile("|".join(re.escape(t) for t in GREP_TERMS))


def parse_line(line):
    tm = TS_RE.match(line)
    if not tm:
        return None
    ts = tm.group(1)
    if "CreateMarker" in line:
        m = MARKER_RE.search(line)
        if m:
            d = DEF_RE.search(line)
            return {"t": ts, "k": "marker", "id": m.group(1), "contract": m.group(3), "def": d.group(1) if d else None}
        return None
    if 'Added notification "Contract Accepted:' in line:
        m, i = ACCEPT_RE.search(line), MISSION_RE.search(line)
        if m and i:
            return {"t": ts, "k": "accept", "id": i.group(1), "title": clean(m.group(1)).rstrip(": ").strip()}
    if 'Added notification "Contract Shared:' in line:
        m = SHARED_RE.search(line)
        if m:
            return {"t": ts, "k": "shared", "title": clean(m.group(1)).rstrip(": ").strip()}
    if "<EndMission>" in line:
        m = END_RE.search(line)
        if m:
            return {"t": ts, "k": "end", "id": m.group(1), "result": m.group(2)}
    if 'Added notification "Received Blueprint:' in line:
        m = BP_RE.search(line) or BP_FALLBACK_RE.search(line)
        if m:
            i = MISSION_RE.search(line)
            return {"t": ts, "k": "blueprint", "name": clean(m.group(1)), "id": i.group(1) if i and i.group(1) != ZERO else None}
    if "<RequestLocationInventory>" in line:
        m = LOCATION_RE.search(line)
        if m:
            return {"t": ts, "k": "location", "location": m.group(1)}
    if "<Channel Disconnected>" in line and 'reason="' in line and "Player requested disconnect" in line:
        return {"t": ts, "k": "disconnect"}
    if "Loading screen for Frontend_Main : SC_Frontend closed" in line:
        return {"t": ts, "k": "menu"}
    return None


WATCH_RE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) \[INFO\] (Mission started|Mission complete|Mission failed|Mission abandoned|Mission deactivated|Mission ended|Blueprint received): (.*)$")


def parse_watcher(line):
    m = WATCH_RE.match(line.strip())
    if not m:
        return None
    try:
        ts = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except ValueError:
        return None
    kind, rest = m.group(2), m.group(3)
    if kind == "Blueprint received":
        b = re.match(r"(.*) \(from (.*) on ([^()]*)\)$", rest)
        if b:
            return {"t": ts, "k": "blueprint", "name": b.group(1).strip(), "id": None, "watcher": True, "source_contract": b.group(2)}
        name = rest.replace(" (no recent mission to correlate)", "").strip()
        return {"t": ts, "k": "blueprint", "name": name, "id": None, "watcher": True}
    b = re.match(r"(.*) \(([0-9a-fA-F-]{36})\)(?: \[(.*)\])?$", rest)
    if not b:
        return None
    e = {"t": ts, "id": b.group(2), "contract": b.group(1), "watcher": True}
    if kind == "Mission started":
        e["k"] = "accept"
        e["title"] = b.group(1)
    else:
        e["k"] = "end"
        e["result"] = {
            "Mission complete": "Complete", "Mission failed": "Fail", "Mission abandoned": "Abandon",
            "Mission deactivated": "Deactivate", "Mission ended": "Ended",
        }[kind]
    return e


def scan_file(path, old=None, watcher=False):
    """Read only appended bytes when possible. Never opens game files for writing."""
    path = Path(path)
    st = path.stat()
    offset = 0
    events = []
    start = None
    with open(path, "rb") as f:
        head = f.read(256)
        if old and old.get("inode") == st.st_ino and st.st_size >= old.get("offset", 0):
            prev_head = bytes.fromhex(old.get("head", ""))
            if head[:len(prev_head)] == prev_head:
                offset = old.get("offset", 0)
                events = list(old.get("events", []))
                start = old.get("start")
        f.seek(offset)
        size = st.st_size - offset
        if size > 0:
            if not watcher and size > 2 * 1024 * 1024 and shutil.which("grep"):
                # grep reads the same read-only file; bound processing to complete lines below.
                f.seek(max(offset, st.st_size - 65536))
                tail = f.read(st.st_size - f.tell())
                last = tail.rfind(b"\n")
                end = (max(offset, st.st_size - 65536) + last + 1) if last >= 0 else offset
                if end > offset:
                    if offset == 0:
                        cmd = ["grep", "-a", "-F"]
                        for term in GREP_TERMS:
                            cmd += ["-e", term]
                        # Read a fixed byte range through stdin so concurrent appends cannot skip data.
                        f.seek(0)
                        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                                env={**os.environ, "LC_ALL": "C"})
                        def feed():
                            try:
                                remaining = end
                                while remaining > 0:
                                    chunk = f.read(min(1024 * 1024, remaining))
                                    if not chunk:
                                        break
                                    proc.stdin.write(chunk)
                                    remaining -= len(chunk)
                            except (BrokenPipeError, OSError):
                                pass
                            finally:
                                try:
                                    proc.stdin.close()
                                except OSError:
                                    pass
                        writer = threading.Thread(target=feed, daemon=True)
                        writer.start()
                        out = proc.stdout.read()
                        proc.wait()
                        writer.join()
                        proc.stdout.close()
                        if proc.returncode not in (0, 1):
                            raise OSError("grep failed while reading log")
                        for raw in out.splitlines():
                            e = parse_line(raw.decode("utf-8", errors="replace"))
                            if e:
                                events.append(e)
                        offset = end
                    else:
                        data = b""
                        f.seek(offset)
                        data = f.read(end - offset)
                        for raw in data.splitlines():
                            line = raw.decode("utf-8", errors="replace")
                            if LOG_RE.search(line):
                                e = parse_line(line)
                                if e:
                                    events.append(e)
                        offset = end
            else:
                data = f.read(size)
                last = data.rfind(b"\n")
                if last >= 0:
                    data = data[:last + 1]
                    for raw in data.splitlines():
                        line = raw.decode("utf-8", errors="replace")
                        if watcher:
                            e = parse_watcher(line)
                        elif LOG_RE.search(line):
                            e = parse_line(line)
                        else:
                            e = None
                        if e:
                            events.append(e)
                    offset += len(data)
        if not start:
            f.seek(0)
            for raw in f.read(16384).splitlines():
                tm = TS_RE.match(raw.decode("utf-8", errors="replace"))
                if tm:
                    start = tm.group(1)
                    break
    # Collapse repeated markers and location requests within a file.
    compact = []
    seen_markers = set()
    last_location = None
    for e in events:
        if e["k"] == "marker":
            key = (e["id"], e.get("contract"), e.get("def"))
            if key in seen_markers:
                continue
            seen_markers.add(key)
        if e["k"] == "location":
            if e["location"] == last_location:
                continue
            last_location = e["location"]
        compact.append(e)
    return {"inode": st.st_ino, "size": st.st_size, "mtime": st.st_mtime_ns, "offset": offset,
            "head": head.hex(), "start": start, "events": compact}


def load_log_cache():
    global _files
    if _files is None:
        try:
            _files = read_json(LOG_CACHE_FILE, {}) or {}
        except (OSError, ValueError):
            _files = {}
    return _files


def update_file(path, watcher=False):
    global _snapshot, _revision
    files = load_log_cache()
    key = str(path)
    try:
        st = path.stat()
    except OSError:
        return False
    old = files.get(key)
    if old and old.get("inode") == st.st_ino and old.get("size") == st.st_size and old.get("mtime") == st.st_mtime_ns:
        return False
    # Reuse a rotated current log if the backup is the same file.
    if old is None and not watcher:
        for other in files.values():
            if other.get("inode") == st.st_ino and other.get("size") == st.st_size and other.get("mtime") == st.st_mtime_ns:
                old = other
                break
    files[key] = scan_file(path, old, watcher)
    _snapshot = None
    _revision += 1
    return True


def backup_files():
    try:
        fs = [p for p in (GAME_LOG.parent / "logbackups").glob("*.log") if p.is_file()]
        return sorted(fs, key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return []


def _scan_history():
    try:
        backups = backup_files()
        _history_state.update(running=True, done=0, total=len(backups), error=None)
        changed = False
        for i, p in enumerate(backups):
            try:
                with _log_lock:
                    changed = update_file(p) or changed
            except OSError as e:
                _history_state["error"] = str(e)
            _history_state["done"] = i + 1
            if changed and (i + 1) % 50 == 0:
                with _log_lock:
                    atomic_write(LOG_CACHE_FILE, load_log_cache())
        with _log_lock:
            if changed:
                atomic_write(LOG_CACHE_FILE, load_log_cache())
    except Exception as e:
        _history_state["error"] = str(e)
    finally:
        _history_state["running"] = False


def sync_logs(force=False, wait=False):
    global _last_sync, _history_thread
    with _log_lock:
        if not force and time.monotonic() - _last_sync < 2:
            return
        changed = False
        try:
            changed = update_file(GAME_LOG) or changed
        except OSError as e:
            _history_state["error"] = str(e)
        try:
            watcher_files = sorted(WATCHER_LOGS.glob("*.log"))
        except OSError:
            watcher_files = []
        for p in watcher_files:
            try:
                changed = update_file(p, watcher=True) or changed
            except OSError:
                pass
        if changed:
            atomic_write(LOG_CACHE_FILE, load_log_cache())
        _last_sync = time.monotonic()
        if _history_thread is None or not _history_thread.is_alive():
            if force or _history_thread is None:
                _history_state["running"] = True
                _history_thread = threading.Thread(target=_scan_history, daemon=True, name="blueprint-farmer-history")
                _history_thread.start()
        thread = _history_thread
    if wait and thread:
        thread.join(timeout=120)


def match_title(title):
    n = norm(clean(title).rstrip(": "))
    cache = _index["title_cache"]
    if n not in cache:
        hits = unique(mid for p, mid in _index["patterns"] if p.match(n))
        current = [mid for mid in hits if not _catalog["missions"][mid]["legacy"]]
        cache[n] = current or hits
    return cache[n]


def resolve_mission(e):
    cat = _catalog
    if e.get("def"):
        hits = _index["defs"].get(e["def"].lower()) or []
        if hits:
            return hits[0], True
    contract = e.get("contract")
    if contract:
        hits = _index["aliases"].get(contract.lower()) or []
        if hits:
            current = [h for h in hits if not cat["missions"][h]["legacy"]]
            hits = current or hits
            return hits[0], len(hits) == 1
    if e.get("title"):
        hits = match_title(e["title"])
        if len(hits) == 1:
            return hits[0], True
    return None, False


def match_blueprint_name(name):
    exact = _index["names"].get(norm(name)) or []
    if exact:
        return exact
    # Older logs prefixed ship components with class, size and grade.
    m = re.match(r'^(Ind|Mil|Civ|Ste|Com|Sth|Com)-?/?(\d+)[/ -]?([A-D])\s+(.+)$', str(name).strip(), re.I)
    if m:
        base = norm(m.group(4).strip().strip('"'))
        size = int(m.group(2))
        classes = {"ind": "industrial", "mil": "military", "civ": "civilian", "ste": "stealth", "com": "competition", "sth": "stealth"}
        hits = []
        for bid in _index["names"].get(base) or []:
            b = _catalog["blueprints"][bid]
            if b.get("size") == size and (not b.get("component_class") or norm(b["component_class"]) == classes.get(m.group(1).lower())):
                hits.append(bid)
        return hits
    m = re.match(r'^(.+?) Racing (Helmet|Flight Suit)$', str(name).strip(), re.I)
    if m:
        return _index["names"].get(norm(f"Neutrino Racing {m.group(2)} {m.group(1)}")) or []
    return []


def build_snapshot():
    global _snapshot
    get_catalog()
    with _log_lock:
        if _snapshot is not None:
            return _snapshot
        files = dict(load_log_cache())
        revision = _revision
    current_key = str(GAME_LOG)
    game_events = []
    watcher_events = []
    seen = set()
    for path, data in files.items():
        is_watcher = Path(path).parent == WATCHER_LOGS
        for e in data.get("events", []):
            sig = json.dumps(e, sort_keys=True, ensure_ascii=False)
            if sig in seen:
                continue
            seen.add(sig)
            (watcher_events if is_watcher else game_events).append(e)
    order = {"marker": 0, "shared": 1, "accept": 2, "end": 3, "blueprint": 4, "disconnect": 5, "menu": 6, "location": 7}
    game_events.sort(key=lambda e: (epoch(e["t"]), order.get(e["k"], 9)))
    watcher_events.sort(key=lambda e: epoch(e["t"]))

    runs = {}
    drops = []
    shared = []
    disconnected = False

    def run_for(mid):
        if mid not in runs:
            runs[mid] = {"instance": mid, "accepted": None, "ended": None, "result": None,
                         "title": None, "contract": None, "def": None, "shared": False, "sources": []}
        return runs[mid]

    for e in game_events:
        k = e["k"]
        if k == "marker":
            r = run_for(e["id"])
            r["contract"] = e.get("contract") or r["contract"]
            r["def"] = e.get("def") or r["def"]
        elif k == "shared":
            shared.append(e)
        elif k == "accept":
            r = run_for(e["id"])
            if not r["accepted"]:
                r["accepted"] = e["t"]
            r["title"] = e.get("title") or r["title"]
            if "Game.log" not in r["sources"]:
                r["sources"].append("Game.log")
            if re.search(r"\(shared\)\s*$", e.get("title") or "", re.I):
                r["shared"] = True
            for s in reversed(shared[-10:]):
                dt = epoch(e["t"]) - epoch(s["t"])
                if 0 <= dt <= 120:
                    st, at = norm(s["title"]), norm(e.get("title"))
                    pat = title_pattern(s["title"])
                    if st == at or (pat and pat.match(at)):
                        r["shared"] = True
                        break
        elif k == "end":
            r = run_for(e["id"])
            if not r["ended"] or (e["result"] == "Complete" and r["result"] != "Complete"):
                r["ended"] = e["t"]
                r["result"] = e["result"]
            if "Game.log" not in r["sources"]:
                r["sources"].append("Game.log")
        elif k == "blueprint":
            drops.append(dict(e))
        elif k == "disconnect":
            disconnected = True
        elif k == "menu" and disconnected:
            disconnected = False
            for r in runs.values():
                if r["accepted"] and not r["ended"]:
                    r["ended"] = e["t"]
                    r["result"] = "Disconnect"

    for e in watcher_events:
        if e["k"] == "blueprint":
            duplicate = next((d for d in drops if norm(d["name"]) == norm(e["name"]) and abs(epoch(d["t"]) - epoch(e["t"])) < 120), None)
            if duplicate:
                if e.get("source_contract"):
                    duplicate["source_contract"] = e["source_contract"]
            else:
                drops.append(dict(e))
            continue
        r = run_for(e["id"])
        if "SCMDB watcher" not in r["sources"]:
            r["sources"].append("SCMDB watcher")
        if not r["contract"] and e.get("contract") and e["contract"] != "?":
            if e["contract"].lower() in _index["aliases"]:
                r["contract"] = e["contract"]
        if e["k"] == "accept" and not r["accepted"]:
            r["accepted"] = e["t"]
            r["title"] = r["title"] or e.get("title")
        if e["k"] == "end" and (not r["ended"] or (e["result"] == "Complete" and r["result"] != "Complete")):
            r["ended"] = e["t"]
            r["result"] = e["result"]

    stats = defaultdict(lambda: {"accepted": 0, "completed": 0, "failed": 0, "durations": [], "last": None, "unshared": 0})
    tag_counts = Counter()
    inferred = {}
    cat = _catalog
    for r in runs.values():
        mid, certain = resolve_mission(r)
        r["mission"] = mid
        r["certain"] = certain
        m = cat["missions"].get(mid) if mid else None
        r["name"] = r.get("title") or (m["title"] if m else None) or r.get("contract") or "Unknown contract"
        if not mid:
            continue
        s = stats[mid]
        if r["accepted"]:
            s["accepted"] += 1
        if r["result"] == "Complete":
            s["completed"] += 1
            if r["accepted"] and r["ended"]:
                duration = epoch(r["ended"]) - epoch(r["accepted"])
                if 30 <= duration <= 4 * 3600:
                    s["durations"].append(duration / 60)
            if certain and m:
                for t in m["completion_tags"]:
                    tag_counts[t["tag"]] += t.get("count") or 1
        elif r["result"] == "Fail":
            s["failed"] += 1
        when = r["ended"] or r["accepted"]
        if when and (not s["last"] or epoch(when) > epoch(s["last"])):
            s["last"] = when
        if certain and not r["shared"] and (r["accepted"] or r["result"] == "Complete"):
            s["unshared"] += 1
            evidence_time = r["accepted"] or r["ended"]
            for g in m["requirements"]:
                if len(g["options"]) != 1:
                    continue
                o = g["options"][0]
                minimum = o.get("min")
                if not minimum or minimum["min"] <= 0:
                    continue
                tr = cat["tracks"].get(o["track"])
                if not tr or not tr["ranks"]:
                    continue
                prev = inferred.get(o["track"])
                # Prefer the most recent evidence; within the same recent period, use the highest requirement.
                if not prev or epoch(evidence_time) > epoch(prev["time"]):
                    inferred[o["track"]] = {
                        "value": minimum["min"], "rank": minimum["name"], "time": evidence_time,
                        "mission": m["title"], "mission_id": mid,
                    }
    # Use the highest requirement observed in the latest 14 days of evidence for each track.
    for key in list(inferred):
        latest = epoch(inferred[key]["time"])
        best = inferred[key]
        for r in runs.values():
            if not r.get("mission") or not r.get("certain") or r.get("shared"):
                continue
            when = r["accepted"] or (r["ended"] if r["result"] == "Complete" else None)
            if not when or not (0 <= latest - epoch(when) <= 14 * 86400):
                continue
            for g in cat["missions"][r["mission"]]["requirements"]:
                if len(g["options"]) == 1:
                    o = g["options"][0]
                    if o["track"] == key and o.get("min") and o["min"]["min"] > best["value"]:
                        best = {"value": o["min"]["min"], "rank": o["min"]["name"], "time": when,
                                "mission": cat["missions"][r["mission"]]["title"], "mission_id": r["mission"]}
        inferred[key] = best

    for s in stats.values():
        s["median_minutes"] = round(statistics.median(s["durations"]), 1) if s["durations"] else None
        del s["durations"]

    drops.sort(key=lambda d: epoch(d["t"]))
    blueprint_drops = defaultdict(list)
    unmatched = []
    for d in drops:
        ids = match_blueprint_name(d["name"])
        d["blueprints"] = ids
        if not ids:
            unmatched.append(d)
        for bid in ids:
            blueprint_drops[bid].append(d)

    cur = files.get(current_key) or {}
    current_start = cur.get("start")
    current_location = None
    for e in reversed(cur.get("events", [])):
        if e["k"] == "location":
            current_location = e
            break
    system = None
    if current_location:
        for sname in ("Stanton", "Pyro", "Nyx"):
            if sname.lower() in current_location["location"].lower():
                system = sname
                break
    snap = {
        "runs": runs, "stats": dict(stats), "tags": tag_counts, "inferred": inferred,
        "drops": drops, "blueprint_drops": dict(blueprint_drops), "unmatched": unmatched,
        "current_start": current_start, "location": current_location, "system": system,
        "files": len(files), "game_files": sum(Path(p).parent != WATCHER_LOGS for p in files),
        "watcher_files": sum(Path(p).parent == WATCHER_LOGS for p in files),
    }
    with _log_lock:
        if revision == _revision:
            _snapshot = snap
    return snap


# ---------------------------------------------------------------------------
# Planner
# ---------------------------------------------------------------------------
STATUS_LABELS = {
    "UNLOCKED": "UNLOCKED",
    "REP_NEEDED": "REP NEEDED",
    "UNKNOWN_REP": "UNKNOWN REP (set faction rank)",
    "PREREQUISITE": "PREREQUISITE NOT CONFIRMED",
    "UNAVAILABLE": "UNAVAILABLE",
}


def rank_index(track, value):
    if value is None:
        return None
    idx = 0
    for i, r in enumerate(track.get("ranks") or []):
        if value >= r["min"]:
            idx = i
    return idx


def track_label(cat, key):
    t = cat["tracks"].get(key)
    if not t:
        return key
    return f'{t["faction"]} — {t["scope"]}'


class Context:
    def __init__(self, profile=None, system=None):
        self.cat = get_catalog()
        self.profile = profile if profile is not None else get_profile()
        self.snap = build_snapshot()
        self.system = system or None
        self.reps = {}
        self.cache = {}
        self.grind_cache = {}
        for key, t in self.cat["tracks"].items():
            manual = self.profile["reputation"].get(key)
            inf = self.snap["inferred"].get(key)
            if manual is not None:
                value = manual["value"]
                source = "manual"
            elif inf:
                value = inf["value"]
                source = "inferred"
            else:
                value = None
                source = "unknown"
            idx = rank_index(t, value)
            self.reps[key] = {
                "value": value, "source": source, "index": idx,
                "rank": t["ranks"][idx]["name"] if idx is not None and t["ranks"] else None,
                "exact": bool(manual and manual.get("exact")),
                "updated_at": manual.get("updated_at") if manual else None,
                "inferred": inf,
            }

    def owned(self, bid):
        b = self.cat["blueprints"][bid]
        drops = self.snap["blueprint_drops"].get(bid) or []
        manual = self.profile["owned"].get(bid)
        last = drops[-1]["t"] if drops else None
        if manual is not None:
            if not manual["owned"] and last and epoch(last) > epoch(manual.get("updated_at")):
                return {"owned": True, "source": "Game.log", "received_at": last, "manual": False}
            return {"owned": bool(manual["owned"]), "source": "manual", "received_at": last, "manual": True}
        if last:
            return {"owned": True, "source": "Game.log / SCMDB", "received_at": last, "manual": False}
        if b.get("default"):
            return {"owned": True, "source": "default blueprint", "received_at": None, "manual": False}
        return {"owned": False, "source": None, "received_at": None, "manual": False}

    def option_state(self, o, override=None):
        key = o["track"]
        t = self.cat["tracks"][key]
        rep = self.reps[key]
        value = rep["value"]
        if override is not None and key in override:
            value = override[key]
        lo, hi = o.get("min"), o.get("max")
        minimum = lo["min"] if lo else None
        result = {
            "track": key, "label": track_label(self.cat, key),
            "min": lo, "max": hi, "current": value,
            "current_rank": t["ranks"][rank_index(t, value)]["name"] if value is not None and t["ranks"] else None,
            "source": rep["source"], "tiers_needed": 0,
        }
        if value is None:
            if minimum is None or minimum <= 0:
                result["state"] = "ok"
            else:
                result["state"] = "unknown"
                result["tiers_needed"] = max(0, rank_index(t, minimum) or 0)
            return result
        if minimum is not None and value < minimum:
            result["state"] = "needed"
            result["tiers_needed"] = max(1, (rank_index(t, minimum) or 0) - (rank_index(t, value) or 0))
            result["gap"] = minimum - value
            return result
        if hi and hi.get("name") and t["ranks"]:
            hi_idx = rank_index(t, hi["min"])
            if rank_index(t, value) > hi_idx:
                result["state"] = "above"
                return result
        result["state"] = "ok"
        return result

    def group_state(self, g, override=None):
        opts = [self.option_state(o, override) for o in g["options"]]
        priority = {"ok": 0, "needed": 1, "unknown": 2, "above": 3}
        best = min(opts, key=lambda x: (priority[x["state"]], x.get("tiers_needed", 0)))
        return best, opts

    def prerequisites(self, m):
        out = []
        s = self.snap["stats"].get(m["id"]) or {}
        previously_seen = bool(s.get("unshared"))
        for intro in m["intros"]:
            ids = _index["aliases"].get((intro.get("debug_name") or "").lower()) or []
            done = any((self.snap["stats"].get(i) or {}).get("completed", 0) for i in ids)
            out.append({
                "type": "intro", "title": intro.get("title") or intro.get("debug_name"),
                "missions": [{"id": i, "title": self.cat["missions"][i]["title"]} for i in ids[:5]],
                "confirmed": bool(done or previously_seen),
                "evidence": "completed" if done else ("later contract seen in log" if previously_seen else None),
            })
        if m["required_tags"]:
            count = sum(self.snap["tags"].get(t, 0) for t in m["required_tags"])
            providers = unique(i for t in m["required_tags"] for i in _index["tags"].get(t, [])
                               if not self.cat["missions"][i]["legacy"])
            done = count >= m["required_count"]
            out.append({
                "type": "chain", "title": f'Complete {m["required_count"]} preceding contract' + ("s" if m["required_count"] != 1 else ""),
                "required": m["required_count"], "logged": count,
                "missions": [{"id": i, "title": self.cat["missions"][i]["title"]} for i in providers[:8]],
                "mission_count": len(providers),
                "confirmed": bool(done or previously_seen),
                "evidence": "completed" if done else ("later contract seen in log" if previously_seen else None),
            })
        return out

    def evaluate(self, mid, override=None):
        if override is None and mid in self.cache:
            return self.cache[mid]
        m = self.cat["missions"][mid]
        reasons = []
        blocked = []
        needed = []
        unknown = []
        reqs = []
        for g in m["requirements"]:
            best, opts = self.group_state(g, override)
            reqs.append({**best, "alternatives": opts if len(opts) > 1 else []})
            if best["state"] == "above":
                blocked.append(f'Your rank is above the maximum rank for this contract ({best["label"]}: {best["max"]["name"]}).')
            elif best["state"] == "needed":
                needed.append(best)
            elif best["state"] == "unknown":
                unknown.append(best)
        for lockout in m["lockouts"]:
            value = self.reps[lockout["track"]]["value"]
            if override is not None and lockout["track"] in override:
                value = override[lockout["track"]]
            if value is None:
                continue
            t = self.cat["tracks"][lockout["track"]]
            idx = rank_index(t, value)
            lo = rank_index(t, lockout["min"]["min"]) if lockout.get("min") else 0
            hi = rank_index(t, lockout["max"]["min"]) if lockout.get("max") and lockout["max"].get("name") else len(t["ranks"]) - 1
            if lo <= idx <= hi:
                blocked.append(f'SCMDB lists a reputation lockout for {track_label(self.cat, lockout["track"])} at your rank (approximate).')
        if m["legacy"]:
            blocked.append("Legacy contract; not listed among current SCMDB contracts.")
        for sc in m["scenarios"]:
            if not sc["enabled"]:
                blocked.append(f'Required event or scenario is disabled in SCMDB: {sc["name"]}.')
        stats = self.snap["stats"].get(mid) or {}
        if m["once_only"] and stats.get("completed"):
            blocked.append("One-time contract already completed according to your logs.")
        elif any(self.snap["tags"].get(t, 0) for t in m["excluded_tags"]):
            blocked.append("Your logs show a completed contract that excludes this one.")
        prereqs = self.prerequisites(m)
        missing = [p for p in prereqs if not p["confirmed"]]
        tiers = sum(x["tiers_needed"] for x in needed)
        if blocked:
            status = "UNAVAILABLE"
            reasons = blocked
        elif needed:
            status = "REP_NEEDED"
        elif unknown:
            status = "UNKNOWN_REP"
        elif missing:
            status = "PREREQUISITE"
        else:
            status = "UNLOCKED"
        if missing:
            reasons = reasons + ["Previous contract completion is not confirmed in the available logs."]
        label = STATUS_LABELS[status]
        if status == "REP_NEEDED":
            label += f" (+{tiers} tier{'s' if tiers != 1 else ''})"
        result = {"status": status, "label": label, "tiers_needed": tiers,
                  "requirements": reqs, "prerequisites": prereqs, "reasons": reasons}
        if override is None:
            self.cache[mid] = result
        return result

    def rep_amount(self, mid, key):
        return sum(r["amount"] for r in self.cat["missions"][mid]["rep"] if r["track"] == key)

    def location_penalty(self, m):
        preferred = self.system or self.snap.get("system")
        if preferred and m["systems"] and preferred not in m["systems"]:
            return 1
        return 0

    def grind(self, key, target, assumed=False):
        ck = (key, target, assumed)
        if ck in self.grind_cache:
            return self.grind_cache[ck]
        t = self.cat["tracks"][key]
        rep = self.reps[key]
        start = rep["value"]
        if start is None:
            if not assumed:
                return None
            start = t["ranks"][0]["min"] if t["ranks"] else 0
        value = start
        steps = []
        used_once = set()
        complete = True
        guard = 0
        while value < target and guard < 200:
            guard += 1
            idx = rank_index(t, value)
            boundaries = [r["min"] for r in t["ranks"] if value < r["min"] < target]
            next_value = min(boundaries + [target])
            candidates = []
            for mid in _index["rep"].get(key, []):
                m = self.cat["missions"][mid]
                if m["hidden"] or m["parent_id"] or mid in used_once:
                    continue
                ev = self.evaluate(mid, {key: value})
                if ev["status"] in ("UNAVAILABLE",):
                    continue
                # Other reputation tracks must already be satisfied.
                if ev["status"] in ("REP_NEEDED", "UNKNOWN_REP"):
                    continue
                amount = self.rep_amount(mid, key)
                if amount <= 0:
                    continue
                st = self.snap["stats"].get(mid) or {}
                minutes = st.get("median_minutes")
                candidates.append({
                    "id": mid, "title": m["title"], "rep": amount, "auec": m["auec"],
                    "systems": m["systems"], "locations": m["locations"][:6],
                    "giver": m["giver"], "once_only": m["once_only"],
                    "observed_minutes": minutes,
                    "rep_per_minute": round(amount / minutes, 1) if minutes else None,
                    "prerequisite_unconfirmed": ev["status"] == "PREREQUISITE",
                    "illegal": m["illegal"], "cooldown": m["cooldown"],
                    "completed": st.get("completed", 0),
                })
            # Prefer confirmed, repeatable contracts. Rank by reputation per completion;
            # personal timing is shown separately and used as a tie-breaker.
            candidates.sort(key=lambda c: (
                c["once_only"], c["prerequisite_unconfirmed"],
                -c["rep"], self.location_penalty(self.cat["missions"][c["id"]]),
                c["observed_minutes"] if c["observed_minutes"] is not None else float("inf"),
                -(c["auec"] or 0), c["title"],
            ))
            if not candidates:
                complete = False
                steps.append({
                    "from_rank": t["ranks"][idx]["name"] if t["ranks"] else str(value),
                    "to_rank": t["ranks"][rank_index(t, next_value)]["name"] if t["ranks"] else str(next_value),
                    "from_rep": value, "to_rep": next_value, "best": None, "alternatives": [],
                    "runs": None,
                })
                break
            best = candidates[0]
            gap = next_value - value
            runs = 1 if best["once_only"] else math.ceil(gap / best["rep"])
            if best["once_only"]:
                used_once.add(best["id"])
            gained = runs * best["rep"]
            steps.append({
                "from_rank": t["ranks"][idx]["name"] if t["ranks"] else str(value),
                "to_rank": t["ranks"][rank_index(t, min(value + gained, target))]["name"] if t["ranks"] else str(next_value),
                "from_rep": value, "to_rep": next_value,
                "best": best, "alternatives": candidates[1:4], "runs": runs,
                "estimated_minutes": round(runs * best["observed_minutes"], 1) if best["observed_minutes"] else None,
            })
            value += gained
        if value < target:
            complete = False
        known_runs = sum(s["runs"] or 0 for s in steps)
        result = {
            "track": key, "label": track_label(self.cat, key), "assumed_start": assumed,
            "start_rep": start, "target_rep": target, "steps": steps,
            "complete": complete, "estimated_runs": known_runs if complete else None,
        }
        self.grind_cache[ck] = result
        return result

    def drop_for(self, mid, bid):
        drops = [d for d in self.cat["missions"][mid]["drops"] if d["blueprint"] == bid]
        if not drops:
            return None
        miss = 1.0
        known = True
        for d in drops:
            if d["estimated_chance"] is None:
                known = False
            else:
                miss *= 1 - d["estimated_chance"]
        return {**drops[0], "estimated_chance": (1 - miss) if known else None, "rolls": len(drops)}

    def mission_view(self, mid, bid=None):
        m = self.cat["missions"][mid]
        ev = self.evaluate(mid)
        st = self.snap["stats"].get(mid) or {}
        view = {k: m[k] for k in (
            "id", "title", "debug_name", "faction", "giver", "type", "category", "systems",
            "terminals", "auec", "buy_in", "once_only", "cooldown", "time_limit", "illegal",
            "shareable", "hidden", "parent_id", "parent_name", "scenarios", "known_issue", "crime",
        )}
        view.update(ev)
        view["locations"] = m["locations"][:12]
        view["location_count"] = len(m["locations"])
        view["destinations"] = m["destinations"][:8]
        view["rep"] = [{**r, "label": track_label(self.cat, r["track"])} for r in m["rep"]]
        view["lockouts"] = [{**lockout, "label": track_label(self.cat, lockout["track"])} for lockout in m["lockouts"]]
        view["linked_intros"] = m["linked_intros"][:5]
        view["history"] = {
            "accepted": st.get("accepted", 0), "completed": st.get("completed", 0),
            "failed": st.get("failed", 0), "median_minutes": st.get("median_minutes"),
            "last": st.get("last"),
        }
        if m["parent_id"]:
            parent = self.cat["missions"].get(m["parent_id"])
            view["parent_title"] = parent["title"] if parent else m["parent_name"]
        if bid:
            d = self.drop_for(mid, bid)
            view["drop"] = d
            p = d.get("estimated_chance") if d else None
            view["expected_runs"] = round(1 / p, 1) if p else None
            view["expected_minutes"] = round(st["median_minutes"] / p, 1) if p and st.get("median_minutes") else None
        return view

    def route(self, mid, bid):
        view = self.mission_view(mid, bid)
        grinds = []
        assumed = False
        for g in self.cat["missions"][mid]["requirements"]:
            best, opts = self.group_state(g)
            if best["state"] == "ok":
                continue
            choices = []
            for o in g["options"]:
                os_ = self.option_state(o)
                if os_["state"] == "above" or not o.get("min"):
                    continue
                is_unknown = os_["state"] == "unknown"
                gr = self.grind(o["track"], o["min"]["min"], assumed=is_unknown)
                if gr:
                    choices.append(gr)
            if choices:
                choices.sort(key=lambda x: (x["assumed_start"], not x["complete"],
                                            x["estimated_runs"] if x["estimated_runs"] is not None else 10**6))
                grinds.append(choices[0])
                assumed = assumed or choices[0]["assumed_start"]
        grind_complete = all(g["complete"] for g in grinds)
        grind_runs = sum(g["estimated_runs"] or 0 for g in grinds)
        farm = view.get("expected_runs")
        m = self.cat["missions"][mid]
        status_order = {"UNLOCKED": 0, "PREREQUISITE": 1, "REP_NEEDED": 2, "UNKNOWN_REP": 3, "UNAVAILABLE": 4}
        missing_prereqs = sum(not p["confirmed"] for p in view["prerequisites"])
        total = grind_runs + (farm if farm is not None else 1000) + missing_prereqs
        # Keep directly available routes first, then compare estimated effort.
        category = status_order[view["status"]]
        if view["status"] in ("UNLOCKED", "PREREQUISITE"):
            category = 0 if view["status"] == "UNLOCKED" else 1
        score = (
            category == 4,
            m["hidden"] or bool(m["parent_id"]),
            category,
            not grind_complete,
            m["once_only"] and (farm or 0) > 1,
            total + self.location_penalty(m) * 2,
            -(m["auec"] or 0),
        )
        steps = []
        for p in view["prerequisites"]:
            if not p["confirmed"]:
                names = unique(x["title"] for x in p["missions"])
                steps.append({
                    "type": "prerequisite",
                    "title": "Check prerequisite: " + p["title"],
                    "detail": ("Preceding contracts: " + ", ".join(names[:5])) if names else "No preceding contract was identified in the catalog.",
                })
        for g in grinds:
            if g["assumed_start"]:
                steps.append({
                    "type": "set_rep", "track": g["track"],
                    "title": "Set your reputation: " + g["label"],
                    "detail": "Your current rank is unknown. The following estimate assumes the lowest rank until you set it.",
                })
            for s in g["steps"]:
                if s["best"]:
                    b = s["best"]
                    steps.append({
                        "type": "reputation", "track": g["track"], "mission_id": b["id"],
                        "title": f'{g["label"]}: {s["from_rank"]} → {s["to_rank"]}',
                        "detail": f'Run {b["title"]} — {b["rep"]:g} rep per completion; about {s["runs"]} run' + ("s" if s["runs"] != 1 else "") + ".",
                        "systems": b["systems"], "locations": b["locations"],
                        "alternatives": s["alternatives"], "auec": b["auec"],
                    })
                else:
                    steps.append({
                        "type": "blocked", "track": g["track"],
                        "title": f'No confirmed reputation route: {g["label"]}',
                        "detail": f'No accessible contract in the current data raises this track from {s["from_rank"]} to {s["to_rank"]}. Check other reputation requirements or set your ranks.',
                    })
        d = view.get("drop") or {}
        chance = d.get("estimated_chance")
        detail = f'{m["giver"] or m["faction"] or "Contract"}'
        if m["systems"]:
            detail += " · " + ", ".join(m["systems"])
        if chance is not None:
            detail += f' · estimated {chance * 100:.1f}% per roll'
        if m["parent_id"]:
            detail += f' · part of {view.get("parent_title")}'
        steps.append({
            "type": "farm", "mission_id": mid,
            "title": ("Complete " if m["once_only"] else "Farm ") + m["title"],
            "detail": detail, "systems": m["systems"], "locations": m["locations"][:6],
            "auec": m["auec"],
        })
        return {
            "mission": view, "grinds": grinds, "steps": steps,
            "conditional": assumed, "grind_runs": grind_runs if grind_complete else None,
            "expected_farm_runs": farm,
            "estimated_total_runs": round(total, 1) if grind_complete and farm is not None else None,
            "_score": score,
        }


def resolve_blueprint(query):
    cat = get_catalog()
    if not query:
        raise HTTPException(400, "Choose a blueprint")
    if query in cat["blueprints"]:
        return query
    q = re.sub(r"^i want to farm (the )?blueprint for\s+", "", str(query).strip(), flags=re.I)
    q = re.sub(r"^the blueprint for\s+", "", q, flags=re.I).strip()
    exact = _index["names"].get(norm(q)) or []
    if exact:
        return sorted(exact, key=lambda b: -len(cat["blueprints"][b]["sources"]))[0]
    hits = search_blueprints(q, limit=2)
    if hits["total"] == 1:
        return hits["items"][0]["id"]
    if hits["items"]:
        raise HTTPException(409, {"message": "Several blueprints match; choose one.", "items": hits["items"]})
    raise HTTPException(404, "Blueprint not found")


def search_blueprints(q="", category="", ownership="", limit=40, offset=0, ctx=None):
    ctx = ctx or Context()
    q = re.sub(r"^\s*i want to farm (the )?blueprint for\s*", "", q or "", flags=re.I)
    tokens = norm(q).split()
    out = []
    for bid, b in ctx.cat["blueprints"].items():
        if category and b["category"] != category:
            continue
        own = ctx.owned(bid)
        if ownership == "owned" and not own["owned"]:
            continue
        if ownership == "missing" and own["owned"]:
            continue
        if ownership == "farmable" and (own["owned"] or not b["sources"]):
            continue
        hay = norm(" ".join(str(x or "") for x in (b["name"], b["category"], b["subtype"], b["manufacturer"], b["tag"])))
        if not all(t in hay for t in tokens):
            continue
        n = norm(b["name"])
        joined = " ".join(tokens)
        rank = 0 if n == joined else 1 if joined and n.startswith(joined) else 2 if joined and joined in n else 3
        out.append((rank, not bool(b["sources"]), n, bid, own))
    out.sort(key=lambda x: x[:4])
    items = []
    for _, _, _, bid, own in out[offset:offset + limit]:
        b = ctx.cat["blueprints"][bid]
        items.append({
            "id": bid, "name": b["name"], "category": b["category"], "subtype": b["subtype"],
            "manufacturer": b["manufacturer"], "source_count": len(b["sources"]), **own,
        })
    return {"total": len(out), "items": items, "offset": offset, "limit": limit}


def make_plan(bid, system=None):
    ctx = Context(system=system)
    b = ctx.cat["blueprints"][bid]
    routes = [ctx.route(mid, bid) for mid in b["sources"]]
    routes.sort(key=lambda r: r["_score"])
    own = ctx.owned(bid)
    usable = [r for r in routes if r["mission"]["status"] != "UNAVAILABLE"]
    recommended = usable[0] if usable else None
    if own["owned"]:
        summary = f'You already own {b["name"]}. You can still view its sources or farm another blueprint.'
    elif not routes:
        summary = "SCMDB lists no current mission reward for this blueprint. Non-mission loot sources are not included in this dataset."
    elif not recommended:
        summary = "All known mission sources are currently unavailable according to the data and your profile."
    else:
        m = recommended["mission"]
        if m["status"] == "UNLOCKED":
            summary = f'{m["title"]} is unlocked. ' + ("Complete it for a chance at the blueprint." if m["once_only"] else "Start farming this mission now.")
        elif m["status"] == "PREREQUISITE":
            summary = f'Your reputation is sufficient for {m["title"]}, but a preceding contract is not confirmed in your logs.'
        elif m["status"] == "REP_NEEDED":
            summary = f'Build reputation first, then farm {m["title"]}.'
        else:
            summary = f'Set your faction ranks to confirm the best route. The conditional plan below leads to {m["title"]}.'
    relevant = []
    for r in routes:
        for req in r["mission"]["requirements"]:
            relevant.append(req["track"])
            for a in req.get("alternatives") or []:
                relevant.append(a["track"])
        for lockout in r["mission"]["lockouts"]:
            relevant.append(lockout["track"])
    for r in routes:
        r.pop("_score", None)
    return {
        "blueprint": {k: v for k, v in b.items() if k != "sources"},
        "ownership": own, "summary": summary,
        "recommended": recommended,
        "sources": [r["mission"] for r in routes],
        "alternative_routes": [
            {"mission_id": r["mission"]["id"], "title": r["mission"]["title"],
             "status": r["mission"]["status"], "label": r["mission"]["label"],
             "estimated_total_runs": r["estimated_total_runs"], "conditional": r["conditional"],
             "steps": r["steps"], "grinds": r["grinds"]}
            for r in routes[1:6]
        ],
        "reputation": [reputation_view(ctx, k) for k in unique(relevant)],
        "other_sources": [],
        "notes": [
            "Drop estimates use SCMDB's pool chance and relative blueprint weights; actual rewards can differ.",
            "Ranking compares estimated numbers of runs and slightly prefers your selected or last recorded system. SCMDB time limits are not treated as mission durations.",
            "SCMDB does not provide non-mission loot locations in this catalog.",
        ],
        "version": ctx.cat["version"],
    }


def reputation_view(ctx, key):
    t = ctx.cat["tracks"][key]
    return {**t, "label": track_label(ctx.cat, key), **ctx.reps[key]}


def session_view(ctx=None):
    ctx = ctx or Context()
    p, snap, cat = ctx.profile, ctx.snap, ctx.cat
    target = p.get("target")
    if target not in cat["blueprints"]:
        target = None
    game_start = snap.get("current_start")
    since = game_start
    tracking = p.get("tracking_since")
    if tracking and (not since or epoch(tracking) > epoch(since)):
        since = tracking
    start_e = epoch(since)
    target_sources = set(cat["blueprints"][target]["sources"]) if target else set()

    def in_session(ts):
        return bool(ts) and epoch(ts) >= start_e

    completed, active, other = [], [], []
    for r in snap["runs"].values():
        item = {
            "instance": r["instance"], "mission_id": r.get("mission"), "title": r["name"],
            "accepted": r["accepted"], "ended": r["ended"], "result": r["result"],
            "shared": r["shared"], "target_source": r.get("mission") in target_sources,
        }
        if r["result"] == "Complete" and in_session(r["ended"]):
            completed.append(item)
        elif r["ended"] and in_session(r["ended"]):
            other.append(item)
        elif not r["ended"] and r["accepted"] and game_start and epoch(r["accepted"]) >= epoch(game_start):
            active.append(item)
    completed.sort(key=lambda x: epoch(x["ended"]), reverse=True)
    active.sort(key=lambda x: epoch(x["accepted"]), reverse=True)
    drops = []
    for d in snap["drops"]:
        if in_session(d["t"]):
            drops.append({
                "name": d["name"], "time": d["t"], "blueprints": d.get("blueprints", []),
                "target": bool(target and target in d.get("blueprints", [])),
                "source_contract": d.get("source_contract"),
            })
    drops.reverse()
    target_drops = [d for d in drops if d["target"]]
    return {
        "target": {"id": target, "name": cat["blueprints"][target]["name"], **ctx.owned(target)} if target else None,
        "since": since, "game_session_start": game_start,
        "completed_runs": len(completed),
        "target_runs": sum(x["target_source"] for x in completed),
        "completed": completed[:50], "active": active[:30],
        "failed_or_abandoned": len(other),
        "drops": drops[:50], "target_received": bool(target_drops),
        "target_drop": target_drops[0] if target_drops else None,
        "location": snap.get("location"), "system": snap.get("system"),
    }


def catalog_meta(cat):
    return {k: cat.get(k) for k in ("version", "generated_at", "fetched_at", "source", "counts")}


def sync_info():
    snap = build_snapshot()
    watcher = None
    try:
        with urlopen("http://127.0.0.1:23456/ping", timeout=0.7) as r:
            watcher = json.loads(r.read(4096))
    except Exception:
        pass
    return {
        "game_log_available": GAME_LOG.is_file(),
        "game_files": snap["game_files"], "watcher_files": snap["watcher_files"],
        "history": dict(_history_state),
        "missions_seen": sum(bool(r["accepted"] or r["ended"]) for r in snap["runs"].values()),
        "missions_matched": sum(bool((r["accepted"] or r["ended"]) and r.get("mission")) for r in snap["runs"].values()),
        "missions_completed": sum(r["result"] == "Complete" for r in snap["runs"].values()),
        "blueprints_received": len(snap["blueprint_drops"]),
        "unmatched_blueprints": unique(d["name"] for d in snap["unmatched"]),
        "watcher": watcher,
        "read_only": True,
    }


def prepare(force=False):
    get_catalog()
    sync_logs(force=force)


def check_write(request: Request):
    origin = request.headers.get("origin")
    if origin:
        parsed = urlsplit(origin)
        host = request.headers.get("host", "")
        if parsed.netloc.lower() != host.lower():
            raise HTTPException(403, "Cross-origin changes are not allowed")
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "Cross-origin changes are not allowed")


@router.get("/blueprints/farmer", include_in_schema=False)
def farmer_page():
    return FileResponse(ROOT / "templates" / "blueprint_farmer.html", media_type="text/html",
                        headers={"Cache-Control": "no-cache"})


@router.get("/api/blueprint-farmer/catalog")
def api_catalog(q: str = "", category: str = "", ownership: str = "",
                limit: int = Query(40, ge=1, le=2000), offset: int = Query(0, ge=0)):
    prepare()
    ctx = Context()
    result = search_blueprints(q, category, ownership, limit, offset, ctx)
    result["catalog"] = catalog_meta(ctx.cat)
    result["categories"] = sorted({b["category"] for b in ctx.cat["blueprints"].values()})
    result["owned_count"] = sum(ctx.owned(b)["owned"] for b in ctx.cat["blueprints"])
    return result


@router.post("/api/blueprint-farmer/refresh")
def api_refresh(request: Request):
    check_write(request)
    try:
        cat = refresh_catalog()
        return {"refreshed": True, "catalog": catalog_meta(cat)}
    except HTTPException:
        raise
    except Exception as e:
        cached = _catalog
        if cached is None:
            try:
                cached = read_json(CATALOG_FILE)
            except Exception:
                cached = None
        if cached:
            return {"refreshed": False, "offline": True, "error": str(e), "catalog": catalog_meta(cached)}
        raise HTTPException(503, f"Could not download SCMDB catalog: {e}")


@router.get("/api/blueprint-farmer/plan")
def api_plan(blueprint: str = Query(..., min_length=1), system: str = ""):
    prepare()
    bid = resolve_blueprint(blueprint)
    return make_plan(bid, system or None)


def make_guidance(bid, system=None):
    """Short, numbered checklist for unlocking the recommended blueprint mission."""
    ctx = Context(system=system)
    b = ctx.cat["blueprints"][bid]
    routes = [ctx.route(mid, bid) for mid in b["sources"]]
    routes.sort(key=lambda r: r["_score"])
    usable = [r for r in routes if r["mission"]["status"] != "UNAVAILABLE"]
    rec = usable[0] if usable else None
    own = ctx.owned(bid)
    out = {
        "blueprint": {"id": bid, "name": b["name"]},
        "owned": bool(own["owned"]),
        "mission": None, "faction": None, "track": None, "track_label": None,
        "current_rank": "Unknown", "current_rep": None, "rank_source": "unknown",
        "required_rank": None, "required_rep": None,
        "eligible": False, "status": None, "recommended_contracts": [], "steps": [],
    }
    if rec is None:
        out["status"] = "UNAVAILABLE" if routes else "NO_SOURCES"
        out["steps"] = [
            "SCMDB lists no currently available mission that awards this blueprint." if routes
            else "SCMDB lists no mission reward for this blueprint; it may come from non-mission loot.",
            "Pick another blueprint, or refresh the SCMDB data later.",
        ]
        return out
    m = rec["mission"]
    status = m["status"]
    out["mission"] = {"id": m["id"], "title": m["title"], "systems": m["systems"], "giver": m["giver"]}
    out["faction"] = m["faction"] or m["giver"]
    out["status"] = status

    # Reputation requirement that blocks (or cannot be confirmed for) the recommended mission.
    blocking = None
    for req in m["requirements"]:
        if req["state"] in ("needed", "unknown"):
            blocking = req
            break
    if blocking is None and m["requirements"]:
        blocking = m["requirements"][0]
    track = blocking["track"] if blocking else None
    if track:
        rep = ctx.reps.get(track) or {}
        out["track"] = track
        out["track_label"] = track_label(ctx.cat, track)
        out["faction"] = ctx.cat["tracks"][track]["faction"]
        out["current_rep"] = rep.get("value")
        out["rank_source"] = rep.get("source", "unknown")
        out["current_rank"] = rep.get("rank") or "Unknown"
    elif not m["requirements"]:
        out["current_rank"] = "No reputation required"
    if blocking and blocking.get("min") and blocking["state"] in ("needed", "unknown"):
        out["required_rank"] = blocking["min"].get("name")
        out["required_rep"] = blocking["min"].get("min")
    eligible = status in ("UNLOCKED", "PREREQUISITE")
    out["eligible"] = eligible

    systems = m["systems"] or []
    where = ", ".join(systems) if systems else "any system"
    faction = out["faction"] or "the contract giver"
    steps = []
    if eligible:
        steps.append(f'Your reputation is sufficient for {m["title"]}.')
        steps.append(f'Open Contracts in mobiGlas and filter by {faction}' + (f' ({where})' if systems else "") + ".")
        steps.append(("Complete " if m["once_only"] else "Accept and complete ") + f'{m["title"]} for a chance at {b["name"]}.')
        if status == "PREREQUISITE":
            missing = [p["title"] for p in m["prerequisites"] if not p["confirmed"]]
            if missing:
                steps.append("Prerequisite not confirmed in your logs: " + "; ".join(missing) + ".")
        steps.append('Click "Sync from logs" afterwards to record the result and any blueprint drop.')
        out["steps"] = steps
        return out

    # Collect recommended reputation contracts from the route's grind steps.
    contracts = []
    for s in rec["steps"]:
        if s.get("type") == "reputation" and s.get("mission_id"):
            entry = {"id": s["mission_id"], "title": s["title"], "detail": s["detail"],
                     "systems": s.get("systems") or []}
            mm = ctx.cat["missions"].get(s["mission_id"])
            if mm:
                entry["title"] = mm["title"]
            contracts.append(entry)
            for alt in (s.get("alternatives") or [])[:2]:
                contracts.append({"id": alt["id"], "title": alt["title"], "systems": alt.get("systems") or [],
                                  "detail": f'{alt["rep"]:g} rep per completion', "alternative": True})
    seen = set()
    contracts = [c for c in contracts if not (c["id"] in seen or seen.add(c["id"]))]
    out["recommended_contracts"] = contracts[:5]

    if status == "UNKNOWN_REP":
        steps.append(f'Your {out["track_label"] or faction} rank is unknown. Set it on the Faction reputation tab, or run contracts and sync to infer it.')
    else:
        steps.append(f'Your {out["track_label"] or faction} rank is {out["current_rank"]}; {m["title"]} needs {out["required_rank"] or "a higher rank"}.')
    steps.append("Open Contracts in mobiGlas (mission manager).")
    steps.append(f'Filter the contract list by {faction}' + (f' and look in {where}' if systems else "") + ".")
    if contracts:
        names = "; ".join(
            c["title"] + (f' ({", ".join(c["systems"])})' if c["systems"] else "") for c in contracts[:3]
        )
        steps.append("Pick one of the recommended reputation contracts: " + names + ".")
    else:
        steps.append(f'No accessible contract in the current data raises {faction} reputation; check the reputation tab for alternatives.')
    steps.append('Complete the contracts, then click "Sync from logs" to refresh your inferred rank.')
    steps.append(f'Once you reach {out["required_rank"] or "the required rank"}, farm {m["title"]} for {b["name"]}.')
    out["steps"] = steps
    return out


@router.get("/api/blueprint-farmer/guidance")
def api_guidance(blueprint: str = Query(..., min_length=1), system: str = ""):
    prepare()
    bid = resolve_blueprint(blueprint)
    return make_guidance(bid, system or None)


@router.get("/api/blueprint-farmer/missions/{mission_id}")
def api_mission(mission_id: str):
    prepare()
    ctx = Context()
    if mission_id not in ctx.cat["missions"]:
        raise HTTPException(404, "Mission not found")
    return ctx.mission_view(mission_id)


@router.get("/api/blueprint-farmer/reputation")
def api_reputation():
    prepare()
    ctx = Context()
    items = [reputation_view(ctx, k) for k, t in ctx.cat["tracks"].items() if t["ranks"]]
    items.sort(key=lambda x: (x["source"] == "unknown", x["faction"].casefold(), x["scope"].casefold()))
    return {"items": items}


@router.get("/api/blueprint-farmer/reputation/farm")
def api_rep_farm(track: str, target: Optional[float] = None):
    prepare()
    ctx = Context()
    t = ctx.cat["tracks"].get(track)
    if not t:
        raise HTTPException(404, "Reputation track not found")
    current = ctx.reps[track]["value"]
    if target is None:
        higher = [r["min"] for r in t["ranks"] if r["min"] > (current or 0)]
        target = higher[0] if higher else (current or 0)
    return {"reputation": reputation_view(ctx, track),
            "path": ctx.grind(track, target, assumed=current is None)}


@router.post("/api/blueprint-farmer/reputation")
def api_set_reputation(request: Request, body: Dict[str, Any] = Body(...)):
    check_write(request)
    cat = get_catalog()
    key = body.get("track")
    t = cat["tracks"].get(key)
    if not t:
        raise HTTPException(400, "Unknown reputation track")
    with _lock:
        p = get_profile()
        if body.get("reset"):
            p["reputation"].pop(key, None)
        else:
            exact = body.get("value") is not None
            if exact:
                value = body["value"]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < -10000000 or value > 100000000:
                    raise HTTPException(400, "Invalid reputation value")
            else:
                rank = next((r for r in t["ranks"] if r["id"] == body.get("rank") or r["name"] == body.get("rank")), None)
                if not rank:
                    raise HTTPException(400, "Unknown reputation rank")
                value = rank["min"]
            p["reputation"][key] = {"value": value, "exact": exact, "updated_at": now_iso()}
        save_profile(p)
    return {"saved": True, "reputation": reputation_view(Context(profile=p), key)}


@router.post("/api/blueprint-farmer/owned")
def api_owned(request: Request, body: Dict[str, Any] = Body(...)):
    check_write(request)
    cat = get_catalog()
    bid = body.get("blueprint")
    if bid not in cat["blueprints"]:
        raise HTTPException(400, "Unknown blueprint")
    with _lock:
        p = get_profile()
        if body.get("reset"):
            p["owned"].pop(bid, None)
        else:
            if not isinstance(body.get("owned"), bool):
                raise HTTPException(400, "owned must be true or false")
            p["owned"][bid] = {"owned": body["owned"], "updated_at": now_iso()}
        save_profile(p)
    return {"saved": True, "blueprint": bid, **Context(profile=p).owned(bid)}


@router.get("/api/blueprint-farmer/profile")
def api_profile():
    prepare()
    return get_profile()


@router.get("/api/blueprint-farmer/session")
def api_session():
    prepare()
    ctx = Context()
    return {"session": session_view(ctx), "sync": sync_info()}


@router.post("/api/blueprint-farmer/session")
def api_set_session(request: Request, body: Dict[str, Any] = Body(...)):
    check_write(request)
    prepare()
    cat = get_catalog()
    with _lock:
        p = get_profile()
        if "blueprint" in body:
            bid = body["blueprint"]
            if bid is not None and bid not in cat["blueprints"]:
                raise HTTPException(400, "Unknown blueprint")
            p["target"] = bid
            p["tracking_since"] = None if body.get("include_current_game_session", True) else now_iso()
        if body.get("reset"):
            p["tracking_since"] = now_iso()
        save_profile(p)
    return {"saved": True, "session": session_view(Context(profile=p))}


@router.post("/api/blueprint-farmer/sync")
def api_sync(request: Request):
    check_write(request)
    prepare(force=True)
    ctx = Context()
    return {"session": session_view(ctx), "sync": sync_info()}


@router.get("/api/blueprint-farmer/history")
def api_history(limit: int = Query(100, ge=1, le=1000)):
    prepare()
    snap = build_snapshot()
    runs = [r for r in snap["runs"].values() if r["accepted"] or r["ended"]]
    runs.sort(key=lambda r: epoch(r["ended"] or r["accepted"]), reverse=True)
    return {"items": runs[:limit], "total": len(runs)}
