"""
Native Star Citizen OCR and structured parsing.

Third-party language-pack blocks headed by VERSEKIT: are stripped.
Crafted bonus lines that appear underneath those headers are kept,
because they are the item's crafted modifiers, but no parsed field
depends on VerseKit text.
"""

from __future__ import annotations

import re
from collections import OrderedDict

try:
    import pytesseract
    from PIL import Image, ImageEnhance, ImageOps, ImageStat
except ImportError:
    pytesseract = None
    Image = None
    ImageEnhance = None
    ImageOps = None
    ImageStat = None

try:
    from .capture import configure_tesseract
except ImportError:
    from capture import configure_tesseract

configure_tesseract()


BASE_STAT_LABELS = OrderedDict([
    ("battery size", "battery_size"),
    ("rate of fire", "rate_of_fire"),
    ("effective range", "effective_range"),
    ("attachments", "attachments"),
    ("damage reduction", "damage_reduction"),
    ("temp. rating", "temp_rating"),
    ("temp rating", "temp_rating"),
    ("radiation protection", "radiation_protection"),
    ("radiation scrub rate", "radiation_scrub_rate"),
])

CRAFTED_LABELS = OrderedDict([
    ("fire rate", "fire_rate"),
    ("firerate", "fire_rate"),
    ("impact force", "impact_force"),
    ("recoil kick", "recoil_kick"),
    ("recoil smoothness", "recoil_smoothness"),
    ("recoil handling", "recoil_handling"),
    ("damage mitigation", "damage_mitigation"),
    ("min temp", "min_temp"),
    ("max temp", "max_temp"),
    ("radiation capacity", "radiation_capacity"),
    ("radiation dissipation", "radiation_dissipation"),
])

ASSET_CHROME = (
    "no item selected",
    "select item to view details",
    "object information",
    "all categories",
    "(prev)",
    "(next)",
    "prev",
    "next",
    "assets",
    "home",
    "health",
    "comms",
    "contracts",
    "maps",
    "journal",
    "rep",
    "wallet",
    "landing",
    "vehicles",
)

VERSEKIT_ONLY = re.compile(
    r"^(blueprint\s*:|crafting\s*:|dps\b|magazine\b|resistance\s*:|temperature\s*-)",
    re.I,
)


def _prep(img, scale=2, contrast=2.0, threshold=None):
    if scale and scale != 1:
        img = img.resize(
            (max(1, int(img.width * scale)), max(1, int(img.height * scale))),
            Image.Resampling.LANCZOS,
        )
    gray = ImageOps.grayscale(img)
    if ImageStat.Stat(gray).mean[0] < 128:
        gray = ImageOps.invert(gray)
    gray = ImageEnhance.Contrast(gray).enhance(contrast)
    if threshold is not None:
        gray = gray.point(lambda p: 255 if p > threshold else 0)
    return gray


def ocr_image(img, scale=2, psm=6, contrast=2.0, threshold=None) -> str:
    if not pytesseract or img is None or Image is None:
        return ""
    prepped = _prep(img, scale=scale, contrast=contrast, threshold=threshold)
    return pytesseract.image_to_string(prepped, config=f"--psm {psm}").strip()


def ocr_tooltip(img) -> str:
    return ocr_image(img, scale=2, psm=6, contrast=2.0)


def ocr_assets(img) -> str:
    # Native resolution reads "RediMake Item Fabricator AA Support" cleanly.
    return ocr_image(img, scale=1, psm=6, contrast=2.0)


def ocr_pagination(img) -> str:
    texts = [
        ocr_image(img, scale=3, psm=7, contrast=2.0, threshold=150),
        ocr_image(img, scale=2, psm=6, contrast=2.0, threshold=150),
        ocr_image(img, scale=3, psm=11, contrast=2.0, threshold=150),
    ]
    for text in texts:
        if parse_pagination(text):
            return text
    return texts[0]


def _clean_line(line: str) -> str:
    line = line.replace("\u00a0", " ")
    line = re.sub(r"[|]+", " ", line)
    line = re.sub(r"\s+", " ", line).strip()
    line = line.strip(" .,:;_-~'\"")
    return line


def strip_versekit(text: str) -> str:
    """Drop VERSEKIT headers and VerseKit-only metadata, keep crafted bonus lines."""
    kept = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        low = line.lower()
        if "versekit" in low or "ersekit" in low:
            continue
        cleaned = _clean_line(line)
        if VERSEKIT_ONLY.search(cleaned):
            continue
        kept.append(line)
    return "\n".join(kept)


def _lines(text: str):
    out = []
    for raw in strip_versekit(text).splitlines():
        cleaned = _clean_line(raw)
        if cleaned:
            out.append(cleaned)
    return out


def _norm_key(label: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")
    return key or "stat"


def _looks_like_noise(line: str) -> bool:
    letters = re.sub(r"[^A-Za-z]", "", line)
    if len(letters) < 2:
        return True
    return False



def _clean_stat_value(value: str) -> str:
    value = re.sub(r"[▲△^«»]+", "", value)
    value = value.replace("\\", " ")
    value = re.sub(r"\s+[A-Za-z&*]\s*$", "", value)
    value = re.sub(r"(%|°C|rpm|REM/s|mRem/s|mRem)\s+\d\s*$", r"\1", value, flags=re.I)
    # OCR crumbs after a unit, e.g. "50m TS Sak"
    m = re.match(r"^([+\-]?\d+(?:[.,]\d+)?\s*(?:%|rpm|m|REM/s|REM|mRem/s|mRem|°C)?)\b", value, re.I)
    if m and len(value) > len(m.group(1)) + 1:
        tail = value[m.end():].strip()
        if tail and not re.match(r"^[/%]", tail):
            value = m.group(1)
    return value.strip(" .\\")

def parse_tooltip(text: str) -> dict:
    lines = _lines(text)
    item = {
        "name": None,
        "volume_uscu": None,
        "capacity_mscu": None,
        "quality": None,
        "scu": None,
        "manufacturer": None,
        "item_type": None,
        "item_class": None,
        "base_stats": {},
        "crafted_stats": {},
        "is_crafted": False,
        "raw_text": "\n".join(lines),
    }

    joined = "\n".join(lines)

    line_vol = next((ln for ln in lines if re.search(r"volume", ln, re.I)), "")
    mvol = re.search(r"volume\s*[:._\s]*([0-9]+)", line_vol, re.I)
    if mvol:
        item["volume_uscu"] = int(mvol.group(1))

    for ln in lines:
        if re.search(r"capacity\s*:", ln, re.I) and re.search(r"m\s*scu", ln, re.I) and not re.search(r"radiation\s+capacity", ln, re.I):
            m = re.search(r"capacity\s*:\s*([0-9]+(?:[.,][0-9]+)?)", ln, re.I)
            if m:
                item["capacity_mscu"] = m.group(1).replace(",", ".")
            break

    badge = re.search(
        r"\b([A-Za-z][A-Za-z0-9' ]{0,40}?)\s+(\d{1,4})\s+(\d+(?:\.\d+)?)\s*SCU\b",
        joined,
        re.I,
    )
    if badge and "mscu" not in badge.group(0).lower():
        item["quality"] = int(badge.group(2))
        item["scu"] = float(badge.group(3))
    else:
        q = re.search(r"\b(\d{2,4})\s*Q\b", joined)
        if q:
            item["quality"] = int(q.group(1))
        scu = re.search(r"\b(\d+\.\d+)\s*SCU\b", joined, re.I)
        if scu and "mscu" not in scu.group(0).lower():
            item["scu"] = float(scu.group(1))

    def grab_label(label):
        for ln in lines:
            m = re.search(rf"{label}\s*:\s*(.+)$", ln, re.I)
            if m:
                return m.group(1).strip(" .")
        return None

    item["manufacturer"] = grab_label("manufacturer")
    if item["manufacturer"] and re.search(r"\bCo$", item["manufacturer"]):
        item["manufacturer"] += "."
    item["item_type"] = grab_label(r"item\s*type")
    item["item_class"] = grab_label("class")

    for i, ln in enumerate(lines):
        for label, key in BASE_STAT_LABELS.items():
            m = re.search(rf"{re.escape(label)}\s*:\s*(.+)$", ln, re.I)
            if not m:
                continue
            value = m.group(1).strip(" .")
            if key == "attachments" and i + 1 < len(lines):
                nxt = lines[i + 1]
                if re.search(r"underbarrel|barrel|optic", nxt, re.I) and ":" not in nxt:
                    value = (value + " " + nxt).strip()
            item["base_stats"][key] = _clean_stat_value(value)

        for label, key in CRAFTED_LABELS.items():
            m = re.search(rf"{re.escape(label)}\s*:\s*(.+)$", ln, re.I)
            if m:
                value = _clean_stat_value(m.group(1))
                item["crafted_stats"][key] = value

        m = re.match(r"([A-Za-z][A-Za-z .]{2,40}?)\s*:\s*([+\-]\s*\d+(?:[.,]\d+)?\s*%?.*)$", ln)
        if m:
            label = m.group(1).strip().lower()
            if label not in BASE_STAT_LABELS and label not in CRAFTED_LABELS and label not in (
                "volume", "capacity", "manufacturer", "item type", "class"
            ):
                key = _norm_key(label)
                if key not in item["crafted_stats"]:
                    item["crafted_stats"][key] = re.sub(r"[▲△^]+", "", m.group(2)).strip(" .")

    vol_idx = next((i for i, ln in enumerate(lines) if re.search(r"volume", ln, re.I)), None)
    candidates = []
    if vol_idx is not None:
        candidates.extend(reversed(lines[max(0, vol_idx - 3):vol_idx]))
    candidates.extend(lines)
    for ln in candidates:
        if _looks_like_noise(ln):
            continue
        if re.search(
            r"(volume|capacity|manufacturer|item\s*type|class|battery|rate of fire|effective|attachments)\b",
            ln,
            re.I,
        ):
            continue
        if ":" in ln:
            continue
        name = ln.lstrip(" -~_=.,;:|'\"“”()[]{}<>/\\")
        name = name.replace("“", '"').replace("”", '"').replace("’", "'")
        if len(re.sub(r"[^A-Za-z]", "", name)) >= 3:
            item["name"] = name
            break

    commodity = item["quality"] is not None or item["scu"] is not None
    if not commodity:
        item["capacity_mscu"] = None

    item["is_crafted"] = bool(item["crafted_stats"])
    if "versekit" in (item["raw_text"] or "").lower():
        item["raw_text"] = strip_versekit(item["raw_text"])
    return item


def tooltip_is_useful(item: dict) -> bool:
    if not item or not item.get("name"):
        return False
    return any(
        item.get(k) is not None
        for k in ("volume_uscu", "quality", "scu", "manufacturer", "item_type")
    ) or bool(item.get("base_stats")) or bool(item.get("crafted_stats"))


def item_fingerprint(item: dict) -> str:
    name = re.sub(r"[^a-z0-9]+", "", (item.get("name") or "").lower())
    crafted = item.get("crafted_stats") or {}
    crafted_sig = ",".join(f"{k}={crafted[k]}" for k in sorted(crafted))
    return "|".join([
        name,
        str(item.get("volume_uscu") or ""),
        str(item.get("quality") or ""),
        str(item.get("scu") or ""),
        str(item.get("item_type") or ""),
        crafted_sig,
    ])


def _asset_name(line: str) -> str | None:
    line = _clean_line(line)
    line = re.sub(r"^[^A-Za-z0-9]+", "", line)
    line = re.sub(r"[^A-Za-z0-9)\"']+$", "", line).strip()
    line = re.sub(r"\s+[E—_\-]{3,}.*$", "", line).strip()
    low = line.lower()
    if not line or len(re.sub(r"[^A-Za-z]", "", line)) < 3:
        return None
    if any(low == c or low.startswith(c + " ") or low == c for c in ASSET_CHROME):
        return None
    if low in ASSET_CHROME:
        return None
    if "\\" in line:
        return None
    if re.fullmatch(r"[\d\s.,]+", line):
        return None
    if "versekit" in low:
        return None
    return line


def parse_assets(text: str) -> dict:
    location = None
    counts = OrderedDict()
    raw_lines = []
    in_list = False
    saw_location = False
    for raw in text.splitlines():
        if "versekit" in raw.lower() or "ersekit" in raw.lower():
            continue
        line = _clean_line(raw)
        if not line:
            continue
        raw_lines.append(line)
        if location is None and "\\" in line:
            loc = re.split(r"\s+OBJECT INFORMATION", line, flags=re.I)[0]
            loc = re.sub(r"^[^A-Z0-9]+", "", loc).strip()
            loc = re.sub(r"\s*\\\s*", " \\\\ ", loc)
            location = loc
            in_list = True
            saw_location = True
            continue
        low_line = line.lower()
        if "prev" in low_line or "next" in low_line:
            if in_list:
                in_list = False
            continue
        if any(tok in low_line for tok in ("home", "health", "comms", "contracts", "journal", "wallet", "vehicles", "landing")):
            continue
        if saw_location and not in_list:
            continue
        if not saw_location:
            continue
        qty = 1
        m = re.search(r"\bx\s*(\d+)\b", line, re.I)
        if m:
            qty = int(m.group(1))
            line = (line[: m.start()] + line[m.end():]).strip()
        name = _asset_name(line)
        if not name:
            continue
        key = name.lower()
        if key not in counts:
            counts[key] = {"name": name, "count": 0}
        counts[key]["count"] += qty
    return {
        "location": location,
        "items": list(counts.values()),
        "raw_text": "\n".join(raw_lines),
    }


def merge_assets(pages: list) -> dict:
    location = None
    counts = OrderedDict()
    for page in pages:
        if page.get("location") and not location:
            location = page["location"]
        for item in page.get("items") or []:
            key = item["name"].lower()
            if key not in counts:
                counts[key] = {"name": item["name"], "count": 0}
            counts[key]["count"] = max(counts[key]["count"], int(item.get("count") or 1))
    return {"location": location, "items": list(counts.values())}


def parse_pagination(text: str):
    """Return (current, total) from '< N/M >', or None."""
    if not text:
        return None
    m = re.search(r"(\d+)\s*/\s*(\d+)", text)
    if not m:
        return None
    cur, total = int(m.group(1)), int(m.group(2))
    if total <= 0 or cur <= 0 or cur > total + 1:
        return None
    return cur, total


def parse_log_lines(lines) -> list:
    events = []
    for line in lines:
        if "Received Blueprint" in line or "AddItem" in line or "Inventory" in line:
            events.append(line.strip())
    return events
