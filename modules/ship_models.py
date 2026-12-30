"""Disk-cached ship holograms from public Fleetyards models."""
import hashlib
from collections import OrderedDict
import json
import logging
import os
import re
import struct
import unicodedata
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote, urlencode, urlparse

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response

router = APIRouter()
log = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent.parent
_data = Path(os.getenv("MONGREL_DATA", "data"))
CACHE = (_data if _data.is_absolute() else ROOT / _data) / "ship-models"
VERSION = 2
API = "https://api.fleetyards.net/v1/models"
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ship-model")
_lock = threading.RLock()
_jobs = {}
_catalog = None
_catalog_lock = threading.Lock()


def normalize(name):
    value = str(name or "").lower()
    if not value.isascii():
        value = "".join(c for c in unicodedata.normalize("NFKD", value)
                        if not unicodedata.combining(c))
        value = value.replace("'", "").replace("’", "")
    else:
        value = value.replace("'", "")
    return re.sub(r"[^a-z0-9]+", "_", value).strip("_")


def _fetch(url, limit=40 * 1024 * 1024):
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ("api.fleetyards.net", "fleetyards.net"):
        raise ValueError("Unexpected model host")
    with httpx.stream("GET", url, follow_redirects=True, timeout=30,
                      headers={"User-Agent": "MongrelHub/1.15 (personal ship hologram)"}) as r:
        r.raise_for_status()
        chunks = []
        size = 0
        for chunk in r.iter_bytes():
            size += len(chunk)
            if size > limit:
                raise ValueError("Model download exceeds size limit")
            chunks.append(chunk)
        return b"".join(chunks)


def _json(url):
    return json.loads(_fetch(url))


def _atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + "." + str(os.getpid()) + "." + str(threading.get_ident()) + ".tmp")
    try:
        tmp.write_text(json.dumps(data, separators=(",", ":"), allow_nan=False), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def _compact(item):
    manufacturer = item.get("manufacturer") or {}
    manufacturers = []
    if isinstance(manufacturer, dict):
        manufacturers = [manufacturer[k] for k in ("code", "shortName", "name")
                         if isinstance(manufacturer.get(k), str) and manufacturer[k]]
    slug = item.get("slug") or ""
    return {
        "key": normalize(item.get("scIdentifier")) or normalize(slug),
        "name": item.get("name") or "",
        "slug": slug,
        "holo": item.get("holo"),
        "erkul": normalize(item.get("erkulIdentifier")),
        "rsi_name": item.get("rsiName") or "",
        "manufacturers": manufacturers,
        "manufacturer": (manufacturer.get("shortName") or manufacturer.get("name") or "")
                        if isinstance(manufacturer, dict) else "",
        "in_game": item.get("inGame"),
        "production_status": item.get("productionStatus"),
    }


_catalog_stamp = None
_refreshing = False


def _stamp(path):
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        return None


def refresh_catalog():
    global _catalog, _catalog_stamp
    with _catalog_lock:
        ships = []
        page = 1
        while True:
            d = _json(API + "?" + urlencode({"perPage": 240, "page": page}))
            items = d.get("items", [])
            ships.extend(_compact(x) for x in items)
            total = int(d.get("meta", {}).get("pagination", {}).get("totalPages", 1) or 1)
            if page >= total:
                break
            if not items or page >= 100:
                raise ValueError("Incomplete ship catalog")
            page += 1
            time.sleep(0.2)
        if not ships:
            raise ValueError("Empty ship catalog")
        unique = {}
        for ship in ships:
            unique[ship["key"]] = ship
        ships = list(unique.values())
        path = CACHE / "catalog.json"
        updated = {"updated": time.time(), "ships": ships}
        _atomic_json(path, updated)
        _catalog = updated
        _catalog_stamp = _stamp(path)
        return ships


def _background_refresh():
    global _refreshing
    try:
        refresh_catalog()
    except Exception:
        log.warning("Using cached ship catalog after refresh failure")
    finally:
        _refreshing = False


def catalog():
    global _catalog, _catalog_stamp, _refreshing
    path = CACHE / "catalog.json"
    stamp = _stamp(path)
    if stamp is not None and (_catalog is None or stamp != _catalog_stamp):
        with _catalog_lock:
            stamp = _stamp(path)
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("ships"), list) and data["ships"]:
                    _catalog = data
                    _catalog_stamp = stamp
            except (OSError, ValueError):
                pass
    if _catalog and _catalog.get("ships"):
        if time.time() - _catalog.get("updated", 0) >= 7 * 86400:
            with _catalog_lock:
                if not _refreshing:
                    _refreshing = True
                    threading.Thread(target=_background_refresh, daemon=True,
                                     name="ship-catalog-refresh").start()
        return _catalog["ships"]
    return refresh_catalog()


MANUFACTURERS = {
    "aegs": ("Aegis", "Aegis Dynamics"),
    "anvl": ("Anvil", "Anvil Aerospace"),
    "argo": ("Argo", "ARGO Astronautics"),
    "banu": ("Banu", "Banu Souli"),
    "cnou": ("CNOU", "Consolidated Outland", "C.O."),
    "crus": ("Crusader", "Crusader Industries"),
    "drak": ("Drake", "Drake Interplanetary"),
    "espr": ("Esperia",),
    "gama": ("Gatac", "Gatac Manufacture"),
    "grin": ("Greycat", "Greycat Industrial"),
    "krig": ("Kruger", "Kruger Intergalactic"),
    "misc": ("MISC", "Musashi", "Musashi Industrial"),
    "mrai": ("Mirai",),
    "orig": ("Origin", "Origin Jumpworks"),
    "rsi": ("RSI", "Roberts Space Industries"),
    "tmbl": ("Tumbril", "Tumbril Land Systems"),
    "vncl": ("Vanduul",),
    "xian": ("Aopoa", "Xian"),
    "xnaa": ("Aopoa", "Xian"),
    "glsn": ("Grey's Market", "Greys Market"),
}
MANUFACTURERS["glsn"] = ("Grey's Market", "Greys Market")

# Legacy and alternate game identifiers. Values are canonical Fleetyards keys.
EXTRA_ALIASES = {
    "aegs_avenger": "aegs_avenger_stalker",
    "aegs_avenger_base": "aegs_avenger_stalker",
    "avenger": "aegs_avenger_stalker",
    "aegs_bengal": "rsi_bengal_pu_ai_uee",
    "rsi_bengal": "rsi_bengal_pu_ai_uee",
    "aegs_hammerhead": "aegs_hammerhead_gs",
    "aegs_idris": "aegs_idris_p",
    "aegs_idris_m": "aegs_idris_m_pu",
    "aegs_vanguard_warden": "aegs_vanguard",
    "anvl_hornet": "anvl_hornet_f7c",
    "anvl_hornet_f7a": "anvl_hornet_f7a_mk1",
    "anvl_f7a": "anvl_hornet_f7a_mk1",
    "anvl_f7c": "anvl_hornet_f7c",
    "anvl_lightning_f8": "anvl_lightning_f8c",
    "anvl_lightning_f8a": "anvl_lightning_f8c",
    "f8a_lightning": "anvl_lightning_f8c",
    "anvl_pisces": "anvl_c8_pisces",
    "anvl_c8": "anvl_c8_pisces",
    "anvl_c8r": "anvl_c8r_pisces",
    "anvl_c8x": "anvl_c8x_pisces_expedition",
    "argo_mpuv": "argo_mpuv_1t",
    "argo_mpuv_cargo": "argo_mpuv_1t",
    "argo_mpuv_transport": "argo_mpuv_1t",
    "argo_mpuv_personnel": "argo_mpuv_1t",
    "argo_csv": "argo_csv_cargo",
    "cnou_mustang": "cnou_mustang_alpha",
    "crus_spirit": "crus_spirit_c1",
    "crus_spirit_e1": "crus_e1_spirit",
    "crus_starlifter": "crus_starlifter_c2",
    "crus_hercules": "crus_starlifter_c2",
    "crus_ares_inferno": "crus_starfighter_inferno",
    "crus_ares_ion": "crus_starfighter_ion",
    "crus_mercury": "crus_star_runner",
    "crus_mercury_star_runner": "crus_star_runner",
    "msr": "crus_star_runner",
    "drak_cutlass": "drak_cutlass_black",
    "drak_command_module": "drak_caterpillar",
    "drak_caterpillar_command_module": "drak_caterpillar",
    "misc_fury_mx": "misc_fury_miru",
    "misc_pelican": "misc_raptor_cargo",
    "misc_reliant_kore": "misc_reliant",
    "misc_starlancer": "misc_starlancer_max",
    "orig_890": "orig_890jump",
    "orig_890_jump": "orig_890jump",
    "rsi_apollo": "rsi_apollo_triage",
    "rsi_aurora": "rsi_aurora_gs_mr",
    "rsi_aurora_mr": "rsi_aurora_gs_mr",
    "rsi_aurora_cl": "rsi_aurora_gs_cl",
    "rsi_aurora_es": "rsi_aurora_gs_es",
    "rsi_aurora_ln": "rsi_aurora_gs_ln",
    "rsi_aurora_lx": "rsi_aurora_gs_lx",
    "rsi_aurora_se": "rsi_aurora_gs_se",
    "rsi_constellation": "rsi_constellation_andromeda_gs",
    "rsi_constellation_andromeda": "rsi_constellation_andromeda_gs",
    "rsi_constellation_aquila": "rsi_constellation_aquila_gs",
    "rsi_constellation_phoenix": "rsi_constellation_phoenix_gs",
    "rsi_constellation_taurus": "rsi_constellation_taurus_gs",
    "rsi_ursa": "rsi_ursa_rover",
    "rsi_zeus": "rsi_zeus_cl",
    "rsi_zeus_mr": "rsi_zeus_mk_ii_mr",
    "rsi_zeus_mk2_mr": "rsi_zeus_mk_ii_mr",
    "tmbl_ranger": "tmbl_ranger_cv",
    "xian_khartu_al": "xian_scout",
    "xian_khartual": "xian_scout",
    "xnaa_khartu_al": "xian_scout",
    "xian_santokyai": "xnaa_santokyai",
    "xnaa_nox": "xian_nox",
    "xnaa_nox_kue": "xian_nox_kue",
}

# Cosmetic, edition, and instance suffixes. Distinct catalog entries are always
# checked before any suffix is removed.
_SUFFIX = re.compile(
    r"_(?:\d{5,}|[0-9a-f]{8}_[0-9a-f]{4}_[0-9a-f]{4}_[0-9a-f]{4}_[0-9a-f]{12}|"
    r"gs|bis\d*|exec|executive|edition|showdown|pyro|stanton|nyx|pu|ai|npc|"
    r"collector|wikelo|military|stealth|stealthindustrial|industrial|indust|"
    r"civilian|competition|plat|platinum|temp|template|default|base|"
    r"rental|loaner|player|spawn|wreck|destroyed|display|hangar|"
    r"ea|sq42|pvp|pve|bounty|criminal|pirate_edition|uee)$"
)
_ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5"}


def canonical_name(name):
    key = normalize(name)
    key = re.sub(r"(?:^|_)mk_?(iii|ii|iv|i|v|[1-5])(?=_|$)",
                 lambda m: ("_" if m.group(0).startswith("_") else "") +
                 "mk" + _ROMAN.get(m.group(1), m.group(1)), key)
    return key.strip("_")


def _manufacturer_names(s):
    code = (s.get("key") or "").split("_", 1)[0]
    names = [code, *MANUFACTURERS.get(code, ())]
    names.extend(s.get("manufacturers") or [])
    return list(dict.fromkeys(normalize(n) for n in names if normalize(n)))


def _display_variants(name):
    n = canonical_name(name)
    if not n:
        return set()
    out = {n}
    # Remove generation labels only as secondary aliases; distinct generations
    # retain priority through their canonical identifiers.
    no_mk = re.sub(r"_?mk[1-5](?=_|$)", "", n).strip("_")
    no_mk = re.sub(r"_+", "_", no_mk)
    if no_mk:
        out.add(no_mk)
    for value in list(out):
        parts = value.split("_")
        if len(parts) == 2:
            out.add("_".join(reversed(parts)))
        # "F7C-M Super Hornet" / "Super Hornet F7C-M", etc.
        if len(parts) >= 3:
            out.add("_".join(parts[1:] + parts[:1]))
            out.add("_".join(parts[-1:] + parts[:-1]))
    return out


_index_cache = None
_index_lock = threading.RLock()
_wiki_cache = None
_wiki_stamp = None


def _read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def wiki_vehicles():
    global _wiki_cache, _wiki_stamp
    path = CACHE / "wiki-vehicles.json"
    try:
        st = path.stat()
        stamp = (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        _wiki_cache, _wiki_stamp = [], None
        return []
    if stamp != _wiki_stamp:
        data = _read_json(path)
        _wiki_cache = data.get("vehicles", []) if isinstance(data, dict) else []
        _wiki_stamp = stamp
    return _wiki_cache or []


def build_alias_index(ships, wiki=None):
    available = [s for s in ships if s.get("holo") and s.get("key")]
    by_key = {s["key"]: s for s in available}
    index = {}

    def add(alias, s, kind="exact"):
        a = canonical_name(alias)
        if a and a not in index:
            index[a] = (s["key"], kind)

    def add_group(pairs, kind="alias"):
        groups = {}
        for alias, s in pairs:
            a = canonical_name(alias)
            if a:
                groups.setdefault(a, {})[s["key"]] = s
        for a, group in groups.items():
            if len(group) == 1:
                add(a, next(iter(group.values())), kind)

    for s in available:
        add(s["key"], s)
    for field in ("erkul", "slug", "name", "rsi_name"):
        add_group(((s.get(field), s) for s in available), "exact")

    direct = []
    for s in available:
        for field in ("name", "rsi_name"):
            if s.get(field):
                for manufacturer in _manufacturer_names(s):
                    direct.append((manufacturer + "_" + s[field], s))
        key = s["key"]
        if key.endswith("_gs"):
            direct.append((key[:-3], s))
    add_group(direct, "exact")

    for alias, target in EXTRA_ALIASES.items():
        if target in by_key:
            s = by_key[target]
            # Generic family names and distinct unavailable variants are
            # explicitly marked as base models.
            kind = "base" if alias in {
                "anvl_lightning_f8", "anvl_lightning_f8a", "f8a_lightning",
                "argo_mpuv_transport", "argo_mpuv_personnel",
                "drak_command_module", "drak_caterpillar_command_module",
            } else "alias"
            add(alias, s, kind)

    generated = []
    for s in available:
        variants = set()
        for field in ("name", "rsi_name"):
            variants.update(_display_variants(s.get(field)))
        key = s["key"]
        if "_" in key:
            short = key.split("_", 1)[1]
            variants.add(short)
            if short.endswith("_gs"):
                variants.add(short[:-3])
        for v in variants:
            generated.append((v, s))
            for manufacturer in _manufacturer_names(s):
                generated.append((manufacturer + "_" + v, s))
    add_group(generated)

    # Manufacturer-qualified aliases derived from already known identifiers.
    extra = []
    for alias, (target, _kind) in list(index.items()):
        s = by_key[target]
        for manufacturer in _manufacturer_names(s):
            if not alias.startswith(manufacturer + "_"):
                extra.append((manufacturer + "_" + alias, s))
    add_group(extra)

    unmatched = []
    wiki = wiki_vehicles() if wiki is None else wiki
    wiki_pairs = []
    for v in wiki:
        found = None
        kind = "none"
        for field in ("class_name", "name", "game_name", "shipmatrix_name", "slug"):
            value = v.get(field)
            if not value:
                continue
            found, kind = _match_indexed(value, index, by_key)
            if found is not None:
                break
        if found is None:
            unmatched.append({
                "class_name": v.get("class_name") or "",
                "name": v.get("name") or "",
                "display_name": v.get("game_name") or v.get("name") or "",
                "reason": "No public Fleetyards hologram",
            })
            continue
        for field in ("class_name", "name", "game_name", "shipmatrix_name", "slug"):
            if v.get(field):
                wiki_pairs.append((v[field], found, kind))
    groups = {}
    for alias, s, kind in wiki_pairs:
        a = canonical_name(alias)
        if a:
            groups.setdefault(a, {})[s["key"]] = (s, kind)
    for a, group in groups.items():
        if len(group) == 1 and a not in index:
            s, kind = next(iter(group.values()))
            add(a, s, "alias" if kind == "exact" else kind)

    compact = {}
    for alias, (target, kind) in index.items():
        c = alias.replace("_", "")
        compact.setdefault(c, {})[target] = (target, kind)
    compact = {c: next(iter(v.values())) for c, v in compact.items() if len(v) == 1}
    return {"aliases": index, "compact": compact, "by_key": by_key, "unmatched": unmatched}


def _strip_suffix(key):
    previous = None
    while key and key != previous:
        previous = key
        key = _SUFFIX.sub("", key)
    return key


def _match_indexed(name, index, by_key):
    key = canonical_name(name)
    if not key:
        return None, "none"
    hit = index.get(key)
    if hit:
        return by_key[hit[0]], hit[1]

    current = key
    while True:
        reduced = _SUFFIX.sub("", current)
        if reduced == current or not reduced:
            break
        entity_only = bool(re.fullmatch(r"\d{5,}", current[len(reduced) + 1:])) and current == key
        current = reduced
        hit = index.get(current)
        if hit:
            return by_key[hit[0]], hit[1] if entity_only else "base"

    # Longest known prefix, including display-name and wiki aliases.
    parts = key.split("_")
    for n in range(len(parts) - 1, 0, -1):
        prefix = "_".join(parts[:n])
        hit = index.get(prefix)
        if hit:
            return by_key[hit[0]], "base"

    # Some catalog entries add a generation or suffix to the game class name.
    extended = [s for k, s in by_key.items() if k.startswith(key + "_")]
    if extended:
        return min(extended, key=lambda s: (len(s["key"]), s["key"])), "variant"

    # Some manufacturers were renamed; accept the same model suffix only if unique.
    if "_" in current:
        first, suffix = current.split("_", 1)
        if first in MANUFACTURERS:
            hit = index.get(suffix)
            if hit:
                return by_key[hit[0]], "alias"
            same = [s for k, s in by_key.items() if "_" in k and k.split("_", 1)[1] == suffix]
            if len(same) == 1:
                return same[0], "alias"
    return None, "none"


def alias_index(ships):
    global _index_cache
    with _index_lock:
        wiki = wiki_vehicles()
        if (_index_cache is not None and _index_cache[0] is ships
                and _index_cache[1] is wiki):
            return _index_cache[2]
        built = build_alias_index(ships, wiki)
        _index_cache = (ships, wiki, built)
        return built


def match_ship(name, ships):
    """Return (catalog entry, match type). Prefer exact class names."""
    if not normalize(name):
        return None, "none"
    idx = alias_index(ships)
    key = canonical_name(name)
    hit = idx["aliases"].get(key)
    if hit:
        return idx["by_key"][hit[0]], hit[1]
    hit = idx["compact"].get(key.replace("_", ""))
    if hit:
        return idx["by_key"][hit[0]], hit[1]
    return _match_indexed(name, idx["aliases"], idx["by_key"])


def _matrix(node):
    import numpy as np
    if "matrix" in node:
        return np.asarray(node["matrix"], dtype=float).reshape(4, 4).T
    x, y, z, w = node.get("rotation", [0, 0, 0, 1])
    rot = np.array([
        [1 - 2*y*y - 2*z*z, 2*x*y - 2*z*w, 2*x*z + 2*y*w],
        [2*x*y + 2*z*w, 1 - 2*x*x - 2*z*z, 2*y*z - 2*x*w],
        [2*x*z - 2*y*w, 2*y*z + 2*x*w, 1 - 2*x*x - 2*y*y],
    ], dtype=float)
    m = np.eye(4)
    m[:3, :3] = rot @ np.diag(node.get("scale", [1, 1, 1]))
    m[:3, 3] = node.get("translation", [0, 0, 0])
    return m


def _unique_rows(a):
    """Fast exact unique rows for three integer columns."""
    import numpy as np
    if not len(a):
        return np.unique(a, axis=0, return_index=True, return_inverse=True)[1:]
    lo = a.min(axis=0)
    hi = a.max(axis=0)
    ranges = [int(hi[k]) - int(lo[k]) + 1 for k in range(3)]
    if ranges[0] * ranges[1] * ranges[2] < (1 << 63):
        packed = (a[:, 0] - lo[0])
        packed *= ranges[1]
        packed += a[:, 1] - lo[1]
        packed *= ranges[2]
        packed += a[:, 2] - lo[2]
        _, idx, inv = np.unique(packed, return_index=True, return_inverse=True)
    else:
        _, idx, inv = np.unique(a, axis=0, return_index=True, return_inverse=True)
    return idx, inv.reshape(-1)


def _clean(points, faces):
    import numpy as np
    points = np.asarray(points, dtype=np.float64)
    faces = np.asarray(faces, dtype=np.int64).reshape(-1, 3)
    if not len(faces):
        return points, faces
    ok = (faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])
    faces = faces[ok]
    del ok
    if len(faces):
        ordered = np.sort(faces, axis=1)
        idx, _ = _unique_rows(ordered)
        del ordered
        faces = faces[np.sort(idx)]
    used, inv = np.unique(faces.reshape(-1), return_inverse=True)
    return points[used], inv.reshape(-1, 3).astype(np.int32)


def _cluster(points, faces, resolution):
    import numpy as np
    q = np.floor(points * resolution).astype(np.int64)
    _, inv = _unique_rows(q)
    del q
    count = np.bincount(inv)
    out = np.empty((len(count), 3), dtype=np.float64)
    for k in range(3):
        out[:, k] = np.bincount(inv, weights=points[:, k]) / count
    return _clean(out, inv[faces])


def _simplify(points, faces, target):
    import numpy as np
    import fast_simplification
    points = np.asarray(points, dtype=np.float64)
    faces = np.asarray(faces, dtype=np.int64).reshape(-1, 3)
    if len(faces) <= target:
        return _clean(points, faces)
    # Clustering below also removes degenerate and duplicate triangles.
    # Pre-cluster dense, disconnected game geometry so quadric simplification
    # can reach a predictable real-time budget.
    p, f = _cluster(points, faces, 56 if target > 500 else 40)
    if len(f) > target:
        p, f = fast_simplification.simplify(
            np.asarray(p, dtype=np.float32), np.asarray(f, dtype=np.int32),
            target_count=max(4, target), agg=10)
        p, f = _clean(p, f)
    resolution = 36
    while len(f) > target and resolution >= 3:
        cp, cf = _cluster(p, f, resolution)
        if len(cf) >= 4:
            p, f = cp, cf
        resolution -= 3
    if len(f) > target:
        # Last-resort removal of the smallest remaining triangles.
        tri = p[f]
        area = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
        p, f = _clean(p, f[np.argsort(area)[-target:]])
    return p, f


def convert_glb(blob):
    import numpy as np
    if len(blob) < 20 or blob[:4] != b"glTF":
        raise ValueError("Not a GLB model")
    version, length = struct.unpack_from("<II", blob, 4)
    if version != 2 or length > len(blob):
        raise ValueError("Unsupported GLB")
    offset = 12
    doc = None
    binary = b""
    while offset + 8 <= len(blob):
        size, kind = struct.unpack_from("<II", blob, offset)
        offset += 8
        chunk = blob[offset:offset + size]
        offset += size
        if kind == 0x4E4F534A:
            doc = json.loads(chunk)
        elif kind == 0x004E4942:
            binary = chunk
    if doc is None:
        raise ValueError("GLB has no JSON chunk")

    def view(i):
        v = doc["bufferViews"][i]
        if v.get("buffer", 0) != 0:
            raise ValueError("External GLB buffers are unsupported")
        start = v.get("byteOffset", 0)
        return binary[start:start + v["byteLength"]]

    def accessor(i):
        a = doc["accessors"][i]
        types = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
        counts = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
        dt = np.dtype(types[a["componentType"]])
        n = counts[a["type"]]
        v = doc["bufferViews"][a["bufferView"]]
        data = view(a["bufferView"])
        stride = v.get("byteStride", dt.itemsize * n)
        arr = np.ndarray((a["count"], n), dtype=dt, buffer=data,
                         offset=a.get("byteOffset", 0), strides=(stride, dt.itemsize)).copy()
        if a.get("normalized"):
            if dt.kind == "i":
                arr = np.maximum(arr.astype(float) / np.iinfo(dt).max, -1)
            elif dt.kind == "u":
                arr = arr.astype(float) / np.iinfo(dt).max
        return arr

    groups = {}

    def visit(index, parent, ancestors):
        if index in ancestors:
            raise ValueError("Cyclic GLB scene")
        node = doc["nodes"][index]
        transform = parent @ _matrix(node)
        if "mesh" in node:
            mesh = doc["meshes"][node["mesh"]]
            for prim in mesh.get("primitives", []):
                if prim.get("mode", 4) != 4:
                    continue
                draco = prim.get("extensions", {}).get("KHR_draco_mesh_compression")
                if draco:
                    import DracoPy
                    decoded = DracoPy.decode(view(draco["bufferView"]))
                    p = np.asarray(decoded.points, dtype=np.float64)
                    f = np.asarray(decoded.faces, dtype=np.int64)
                else:
                    p = np.asarray(accessor(prim["attributes"]["POSITION"]), dtype=np.float64)
                    f = (accessor(prim["indices"]).reshape(-1, 3).astype(np.int64)
                         if "indices" in prim else np.arange(len(p), dtype=np.int64).reshape(-1, 3))
                if not len(p) or not len(f):
                    continue
                p = p @ transform[:3, :3].T + transform[:3, 3]
                if np.linalg.det(transform[:3, :3]) < 0:
                    f = f[:, [0, 2, 1]]
                material = ""
                if "material" in prim:
                    material = doc.get("materials", [])[prim["material"]].get("name", "")
                label = (node.get("name", "") + " " + mesh.get("name", "") + " " + material).lower()
                part = "hull"
                if any(x in label for x in ("window", "glass", "canopy", "cockpit")):
                    part = "canopy"
                elif any(x in label for x in ("engine", "thruster", "nozzle")):
                    part = "engine"
                elif "wing" in label:
                    part = "wing"
                elif any(x in label for x in ("landing", "gear")):
                    part = "gear"
                groups.setdefault(part, []).append((p, f))
        for child in node.get("children", []):
            visit(child, transform, ancestors | {index})

    scenes = doc.get("scenes", [])
    if scenes:
        roots = scenes[doc.get("scene", 0)].get("nodes", [])
    else:
        children = {c for n in doc.get("nodes", []) for c in n.get("children", [])}
        roots = [i for i in range(len(doc.get("nodes", []))) if i not in children]
    for root in roots:
        visit(root, np.eye(4), set())
    if not groups:
        raise ValueError("GLB contains no triangle geometry")

    merged = {}
    for part, items in groups.items():
        ps, fs = [], []
        base = 0
        for p, f in items:
            ps.append(p)
            fs.append(f + base)
            base += len(p)
        merged[part] = (np.concatenate(ps), np.concatenate(fs))
        groups[part] = []
        del ps, fs
    groups.clear()
    arrays = [p for p, _ in merged.values()]
    if not all(np.isfinite(p).all() for p in arrays):
        raise ValueError("Non-finite model coordinates")
    lo = np.min([p.min(axis=0) for p in arrays], axis=0)
    hi = np.max([p.max(axis=0) for p in arrays], axis=0)
    center = (lo + hi) / 2
    largest = float((hi - lo).max())
    if largest <= 0:
        raise ValueError("Empty model bounds")

    # Fleetyards models face -Z with the ship's right side at +X.
    # Rotate 180 degrees around Y to face +Z, preserving handedness.
    # After rotation, the ship's right side is -X.
    original = sum(len(f) for _, f in merged.values())
    vertices, output = [], []
    parts = list(merged)
    budgets = {}
    remaining = 2400
    small = [p for p in parts if p != "hull"]
    for part in small:
        budgets[part] = min(len(merged[part][1]), max(80, int(2400 * len(merged[part][1]) / original)), 400)
        remaining -= budgets[part]
    if "hull" in merged:
        budgets["hull"] = remaining
    elif remaining > 0 and parts:
        budgets[parts[0]] += remaining

    for part in parts:
        p, f = merged.pop(part)
        p = (p - center) / largest
        p = p * np.array([-1.0, 1.0, -1.0])
        p, f = _simplify(p, f, budgets[part])
        base = len(vertices)
        vertices.extend(np.round(p * 3.6, 5).tolist())
        output.extend({"indices": [int(i) + base for i in tri], "part": part} for tri in f)

    # Estimate engine exhaust positions from the rearmost geometry on each side.
    v = np.asarray(vertices, dtype=float)
    engines = []
    rear = v[:, 2].min()
    for side in (-1, 1):
        candidates = v[(v[:, 0] * side > 0.12)]
        if len(candidates):
            threshold = candidates[:, 2].min() + 0.18
            tail = candidates[candidates[:, 2] <= threshold]
            e = np.median(tail, axis=0)
            e[2] = float(candidates[:, 2].min()) - 0.02
            engines.append(np.round(e, 5).tolist())
    if not engines:
        engines = [[0.0, 0.0, round(float(rear), 5)]]
    return {
        "vertices": vertices,
        "faces": output,
        "engines": engines,
        "engine_radius": 0.065,
        "right_x": -1,
        "original_triangles": int(original),
        "triangles": len(output),
    }


def _cache_path(key):
    if len(key) > 120:
        key = key[:100] + "_" + hashlib.sha256(key.encode()).hexdigest()[:16]
    return CACHE / (key + ".json")


# Keep serialized meshes in a bounded memory cache. Canonical files are shared
# by every alias, so arbitrary entity IDs never create additional disk files.
_mesh_memory = OrderedDict()
_mesh_memory_size = 0
_mesh_memory_lock = threading.RLock()
_MEMORY_LIMIT = 40 * 1024 * 1024


def _valid_mesh(d):
    return (isinstance(d, dict) and d.get("version") == VERSION
            and bool(d.get("vertices")) and bool(d.get("faces")))


def _model_bytes(entry):
    global _mesh_memory_size
    key = entry.get("key") or normalize(entry.get("slug"))
    path = _cache_path("model_" + key)
    stamp = _stamp(path)
    ident = str(path)
    with _mesh_memory_lock:
        old = _mesh_memory.get(ident)
        if old and old[0] == stamp:
            _mesh_memory.move_to_end(ident)
            return old[1], old[2]
        if old:
            del _mesh_memory[ident]
            _mesh_memory_size -= len(old[1])
    if stamp is None:
        return None
    try:
        raw = path.read_bytes()
        d = json.loads(raw)
        if not _valid_mesh(d) or d.get("model") != key:
            return None
    except (OSError, ValueError):
        return None
    meta = {k: d.get(k) for k in ("triangles", "original_triangles", "source")}
    with _mesh_memory_lock:
        old = _mesh_memory.pop(ident, None)
        if old:
            _mesh_memory_size -= len(old[1])
        if len(raw) <= _MEMORY_LIMIT:
            _mesh_memory[ident] = (stamp, raw, meta)
            _mesh_memory_size += len(raw)
        while _mesh_memory_size > _MEMORY_LIMIT and _mesh_memory:
            _, removed = _mesh_memory.popitem(last=False)
            _mesh_memory_size -= len(removed[1])
    return raw, meta


def cached(name):
    key = normalize(name)
    if not key:
        return None
    # Reserved metadata files must never be interpreted as ship meshes.
    if key in ("catalog", "aliases", "wiki_vehicles", "precache_report"):
        return None
    path = _cache_path(key)
    d = _read_json(path)
    return path if _valid_mesh(d) else None


def _download_model(entry):
    data = convert_glb(_fetch(entry["holo"]))
    if not data.get("vertices") or not data.get("faces"):
        raise ValueError("Converted model is empty")
    data.update({
        "version": VERSION,
        "status": "ready",
        "source": "Fleetyards",
        "source_url": "https://fleetyards.net/ships/" + entry["slug"],
        "model": entry["key"],
        "model_name": entry["name"],
    })
    path = _cache_path("model_" + entry["key"])
    _atomic_json(path, data)
    return path


def resolve(name):
    key = normalize(name)
    if not key:
        raise LookupError("No ship name")
    entry, kind = match_ship(key, catalog())
    if entry is None:
        existing = cached(key)
        if existing:
            return existing
        raise LookupError("No public hologram found for " + str(name))
    model_path = _cache_path("model_" + entry["key"])
    if _model_bytes(entry) is not None:
        return model_path
    return _download_model(entry)


def _run(key, name):
    try:
        resolve(name)
        with _lock:
            _jobs.pop(key, None)
    except Exception as e:
        log.warning("Ship model %s unavailable: %s", name, e)
        with _lock:
            _jobs[key] = {
                "status": "unavailable",
                "error": str(e),
                "time": time.time(),
            }


def write_alias_index():
    ships = catalog()
    idx = alias_index(ships)
    data = {
        "version": VERSION,
        "updated": time.time(),
        "aliases": {a: {"model": target, "match": kind}
                    for a, (target, kind) in sorted(idx["aliases"].items())},
        "unmatched_vehicles": idx["unmatched"],
    }
    _atomic_json(CACHE / "aliases.json", data)
    return data


@router.get("/catalog")
def list_catalog():
    try:
        ships = catalog()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Ship catalog unavailable") from exc
    idx = alias_index(ships)
    aliases = {s["key"]: [] for s in ships}
    for alias, (target, _) in idx["aliases"].items():
        aliases.setdefault(target, []).append(alias)
    result = []
    for s in ships:
        key = s["key"]
        model = _model_bytes(s) if s.get("holo") else None
        manufacturer = s.get("manufacturer") or ""
        if not manufacturer:
            manufacturer = (MANUFACTURERS.get(key.split("_", 1)[0]) or ("",))[0]
        name = s.get("name") or key
        display = name if not manufacturer or normalize(name).startswith(normalize(manufacturer) + "_") else manufacturer + " " + name
        result.append({
            "key": key,
            "class_name": key,
            "name": name,
            "display_name": display,
            "manufacturer": manufacturer,
            "slug": s.get("slug") or "",
            "cached": model is not None,
            "has_holo": bool(s.get("holo")),
            "mesh_url": "/api/hologram/mesh/" + quote(key, safe=""),
            "source_url": "https://fleetyards.net/ships/" + (s.get("slug") or ""),
            "triangles": model[1].get("triangles") if model else None,
            "in_game": s.get("in_game"),
            "production_status": s.get("production_status"),
            "aliases": sorted(aliases.get(key, [])),
        })
    result.sort(key=lambda x: x["display_name"].casefold())
    count = sum(1 for x in result if x["cached"])
    return JSONResponse({
        "status": "ready" if count == len(result) else "partial",
        "total": len(result),
        "cached": count,
        "missing": len(result) - count,
        "updated": (_catalog or {}).get("updated"),
        "ships": result,
        "unmatched_vehicles": idx["unmatched"],
    }, headers={"Cache-Control": "no-cache"})


@router.get("/mesh/{ship_name}")
def mesh(ship_name: str):
    key = normalize(ship_name)
    if not key or len(ship_name) > 160:
        raise HTTPException(status_code=400, detail="Invalid ship name")
    try:
        ships = catalog()
    except Exception as exc:
        existing = cached(key)
        if existing:
            return FileResponse(existing, media_type="application/json")
        raise HTTPException(status_code=503, detail="Ship catalog unavailable") from exc
    entry, kind = match_ship(key, ships)
    if entry is None:
        existing = cached(key)
        if existing:
            return FileResponse(existing, media_type="application/json")
        return JSONResponse({"status": "unavailable",
                             "error": "No public hologram found for " + ship_name},
                            status_code=404)
    model = _model_bytes(entry)
    if model is not None:
        # Canonical JSON is an object; append request-specific metadata without
        # reparsing and reserializing thousands of geometry values.
        raw = model[0].rstrip()
        extra = json.dumps({"requested": ship_name, "match": kind},
                           separators=(",", ":"), ensure_ascii=True).encode("utf-8")
        body = raw[:-1] + b"," + extra[1:]
        return Response(content=body, media_type="application/json",
                        headers={"Cache-Control": "no-cache"})

    job_key = entry["key"]
    with _lock:
        job = _jobs.get(job_key)
        if job and job["status"] == "unavailable":
            if time.time() - job["time"] < 120:
                return JSONResponse({"status": "unavailable", "error": job["error"]}, status_code=404)
            job = None
        if job is None:
            if sum(1 for j in _jobs.values() if j["status"] == "pending") >= 8:
                return JSONResponse({"status": "pending"}, status_code=202)
            _jobs[job_key] = {"status": "pending", "time": time.time()}
            _pool.submit(_run, job_key, ship_name)
    return JSONResponse({"status": "pending", "requested": ship_name}, status_code=202)
