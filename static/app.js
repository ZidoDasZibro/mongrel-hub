// Tab switching
document.querySelectorAll("#tabs button").forEach(btn => {
    btn.addEventListener("click", () => {
        document.querySelectorAll("#tabs button").forEach(b => b.classList.remove("active"));
        document.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
        btn.classList.add("active");
        document.getElementById(btn.dataset.tab).classList.add("active");
    });
});

// Telemetry SSE
const statusEl = document.getElementById("connection-status");
const evtSource = new EventSource("/api/telemetry/stream");

evtSource.onopen = () => { statusEl.textContent = "Connecting…"; statusEl.style.color = "#94a3b8"; };
evtSource.onerror = () => { statusEl.textContent = "Offline"; statusEl.style.color = "#ef4444"; window.dispatchEvent(new CustomEvent("mongrel:connection", {detail:false})); };

evtSource.onmessage = (event) => {
    let d;
    try { d = JSON.parse(event.data); } catch (_) { return; }
    if (!d || typeof d !== "object") return;
    window.dispatchEvent(new CustomEvent("mongrel:telemetry", {detail:d}));
    if (d.status === "error" || d.source === "error") {
        statusEl.textContent = d.message || "Error";
        statusEl.style.color = "#ef4444";
        return;
    }
    if (d.status === "live" || d.source === "real") {
        statusEl.textContent = "Live";
        statusEl.style.color = "#4ade80";
    }

    const ship = d.ship || {};
    const player = d.player || {};
    const q = d.quantum || {};

    const set = (id, val) => {
        const el = document.getElementById(id);
        const value = String(val != null ? val : "—");
        if (el && el.textContent !== value) el.textContent = value;
    };
    const unit = (v, suffix, digits = 0) => {
        if (v == null || v === "") return null;
        const n = Number(v);
        return Number.isFinite(n) ? Number(n.toFixed(digits)) + suffix : null;
    };
    const damage = ship.damage || {};
    const faceValue = (direction) => {
        const f = Array.isArray(damage.shield_faces)
            ? damage.shield_faces.find(item => item && item.direction === direction.toUpperCase())
            : null;
        return f ? f.value : ship["shield_" + direction];
    };

    set("ship-name", ship.display_name || ship.name);
    set("speed", unit(ship.speed, " m/s"));
    set("altitude", unit(ship.altitude, " m"));
    set("hull", unit(damage.hull ?? ship.hull, "%", 1));
    for (const direction of ["front", "rear", "left", "right"]) {
        set("shield-" + direction, unit(faceValue(direction), "%", 1));
    }
    set("fuel-qt", unit(ship.fuel_qt, "%", 1));
    set("q-dest", q.destination);
    set("q-eta", unit(q.eta, "s"));

    // Update shield face colors on hologram
    const colorFor = (pct) => {
        if (pct == null) return "#7dd3fc";
        if (pct > 60) return "#4ade80";
        if (pct > 30) return "#f59e0b";
        return "#ef4444";
    };
    const setShield = (id, pct) => {
        const el = document.getElementById(id);
        if (el) {
            el.setAttribute("fill", colorFor(pct));
            el.setAttribute("stroke", colorFor(pct));
        }
    };
    setShield("shield-front-face", ship.shield_front);
    setShield("shield-rear-face", ship.shield_rear);
    setShield("shield-left-face", ship.shield_left);
    setShield("shield-right-face", ship.shield_right);

    // Optional voice alerts (user-configurable styles)
    if (window._voicePrefs) {
        const v = window._voicePrefs;
        const style = window._voiceStyle || "urgent";
        function speak(text) {
            const u = new SpeechSynthesisUtterance(text);
            if (style === "urgent") { u.rate = 1.15; u.pitch = 1.1; }
            else if (style === "calm") { u.rate = 0.9; u.pitch = 0.95; }
            else if (style === "formal") { u.rate = 1.0; u.pitch = 1.0; }
            else if (style === "brief") { u.rate = 1.3; u.pitch = 1.05; }
            if (window._voiceName) {
                const voices = speechSynthesis.getVoices();
                const match = voices.find(vv => vv.name === window._voiceName);
                if (match) u.voice = match;
            }
            speechSynthesis.speak(u);
        }
        if (v.hull_critical && ship.hull != null && ship.hull < 25 && !window._hullAlerted) {
            window._hullAlerted = true;
            speak("Hull critical");
        }
        if (v.shields_low && ship.shield_front != null && ship.shield_front < 15 && !window._shieldAlerted) {
            window._shieldAlerted = true;
            speak("Shields low");
        }
        if (v.health_low && player.health != null && player.health < 30 && !window._healthAlerted) {
            window._healthAlerted = true;
            speak("Health low");
        }
        if (v.oxygen_low && player.oxygen != null && player.oxygen < 25 && !window._oxyAlerted) {
            window._oxyAlerted = true;
            speak("Oxygen low");
        }
    }

    set("health", unit(player.health, "%", 1));
    set("oxygen", unit(player.oxygen, "%", 1));
    set("hr", unit(player.heart_rate, " bpm"));
    set("temp", unit(player.temperature, "°C", 1));
};

// Load voice prefs
fetch("/api/config/").then(r => r.json()).then(p => {
    window._voicePrefs = p.voice_alerts || {};
    window._voiceStyle = p.voice_style || "urgent";
    window._voiceName = p.voice_name || "";
});

// Hold / Refinery forms
async function loadHold() {
    try {
        const r = await fetch("/api/mining/hold");
        if (!r.ok) return;
        const d = await r.json();
        const el = document.getElementById("hold-list");
        if (el) el.innerHTML = (d.hold || []).map(h => `${escapeHtml(h.ore || h.name || "")}: ${escapeHtml(h.amount || h.quantity || 1)}`).join("<br>") || "Empty";
    } catch (e) {}
}
async function loadRefineryJobs() {
    try {
        const r = await fetch("/api/mining/refinery");
        if (!r.ok) return;
        const d = await r.json();
        const el = document.getElementById("refinery-jobs-list");
        if (el) el.innerHTML = (d.jobs || []).map(j => `${escapeHtml(j.ore || "")} ${escapeHtml(j.amount || "")} — ${j.remaining_seconds != null ? escapeHtml(Math.round(j.remaining_seconds) + "s") : "done"}`).join("<br>") || "None";
    } catch (e) {}
}
document.getElementById("hold-form")?.addEventListener("submit", async e => {
    e.preventDefault();
    const ore = document.getElementById("hold-ore").value.trim();
    const amt = parseFloat(document.getElementById("hold-amt").value) || 1;
    if (!ore) return;
    try {
        const curResp = await fetch("/api/mining/hold");
        const cur = curResp.ok ? await curResp.json() : {};
        const items = [...(cur.hold || []), { ore, amount: amt }];
        const r = await fetch("/api/mining/hold", { method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify(items) });
        if (r.ok) {
            loadHold();
            e.target.reset();
        }
    } catch (e) {}
});
document.getElementById("refinery-form")?.addEventListener("submit", async e => {
    e.preventDefault();
    const ore = document.getElementById("ref-ore").value.trim();
    const amt = parseFloat(document.getElementById("ref-amt").value) || 0;
    const eta = parseFloat(document.getElementById("ref-eta").value) || 0;
    if (!ore) return;
    try {
        const r = await fetch("/api/mining/refinery", { method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify({ ore, amount: amt, eta_seconds: eta }) });
        if (r.ok) {
            loadRefineryJobs();
            e.target.reset();
        }
    } catch (e) {}
});
loadHold(); loadRefineryJobs();
setInterval(loadRefinery, 15000);
async function loadLiveMap() {
    const membersEl = document.getElementById("live-members");
    const snaresEl = document.getElementById("live-snares");
    const jumpEl = document.getElementById("live-jump-path");
    const svg = document.getElementById("map-svg");
    let d;
    try {
        const r = await fetch("/api/live-map/live");
        if (!r.ok) {
            if (membersEl) membersEl.textContent = "Live map unavailable (HTTP " + r.status + ").";
            if (jumpEl) { jumpEl.textContent = ""; jumpEl.style.display = "none"; }
            return;
        }
        d = await r.json();
    } catch (err) {
        if (membersEl) membersEl.textContent = "Live map request failed.";
        if (jumpEl) { jumpEl.textContent = ""; jumpEl.style.display = "none"; }
        return;
    }

    // Text lists
    if (d.members && d.members.length) {
        membersEl.innerHTML = "<strong>Members</strong><br>" + d.members.map(m =>
            `<div class="stat"><span>${escapeHtml(m.name || m.id)}</span><strong>${escapeHtml(m.ship || "—")}</strong></div>
             <div class="note">${escapeHtml(m.system || "")} ${escapeHtml(m.body || "")} | x:${escapeHtml(m.x ?? "—")} y:${escapeHtml(m.y ?? "—")}</div>`
        ).join("");
    } else {
        membersEl.textContent = d.note || "No live members.";
    }

    if (d.snares && d.snares.length) {
        snaresEl.innerHTML = "<strong>Snare Fields</strong><br>" + d.snares.map(s =>
            `<div class="stat"><span>${escapeHtml(s.name || "Lane")}</span><strong>${s.outside_comm ? "Outside comm" : "Inside range"}</strong></div>
             <div class="note">x:${escapeHtml(s.position?.x)} y:${escapeHtml(s.position?.y)} z:${escapeHtml(s.position?.z ?? "—")} | radius ${escapeHtml(s.radius_km)} km</div>`
        ).join("");
    } else {
        snaresEl.textContent = "No saved snare lanes yet.";
    }

    const jp = d.jump_path;
    const hasJumpPath = Boolean(
        jp && jp.from && jp.to &&
        jp.from.x != null && jp.from.y != null &&
        jp.to.x != null && jp.to.y != null &&
        Number.isFinite(Number(jp.from.x)) && Number.isFinite(Number(jp.from.y)) &&
        Number.isFinite(Number(jp.to.x)) && Number.isFinite(Number(jp.to.y))
    );

    if (jumpEl) {
        if (hasJumpPath) {
            const label = jp.name || jp.note || "Nearest snare";
            const distText = jp.distance != null && Number.isFinite(Number(jp.distance))
                ? ` (${Math.round(Number(jp.distance))} km)`
                : "";
            jumpEl.innerHTML =
                `<span style="display:inline-block;width:16px;border-top:2px dashed #38bdf8;vertical-align:middle;margin-right:4px;"></span>` +
                `<span>Jump path</span> · ` +
                `<span style="color:#ef4444;font-weight:700;">◆</span> ` +
                `<strong>${escapeHtml(label)}</strong>${escapeHtml(distText)}`;
            jumpEl.style.display = "block";
        } else {
            jumpEl.textContent = "";
            jumpEl.style.display = "none";
        }
    }

    // Simple relative SVG (normalized positions)
    if (svg) {
        if (d.members?.length || d.snares?.length || hasJumpPath) {
            const pts = [
                ...(d.members || []),
                ...(d.snares || []).map(s => ({...(s.position || {}), type: "snare", name: s.name})),
            ];
            if (hasJumpPath) {
                pts.push({x: Number(jp.from.x), y: Number(jp.from.y), type: "jp_origin"});
                pts.push({x: Number(jp.to.x), y: Number(jp.to.y), type: "jp_target"});
            }
            const xs = pts.map(p => Number(p.x)).filter(Number.isFinite);
            const ys = pts.map(p => Number(p.y)).filter(Number.isFinite);
            if (xs.length && ys.length) {
                const minX = Math.min(...xs), maxX = Math.max(...xs);
                const minY = Math.min(...ys), maxY = Math.max(...ys);
                const rangeX = maxX - minX || 1, rangeY = maxY - minY || 1;
                const projX = v => 20 + ((Number(v) - minX) / rangeX) * 160;
                const projY = v => 20 + ((Number(v) - minY) / rangeY) * 100;

                const circles = pts
                    .filter(p => p.type !== "jp_origin" && p.type !== "jp_target" && p.x != null && p.y != null)
                    .map(p => {
                        const cx = projX(p.x);
                        const cy = projY(p.y);
                        const color = p.type === "snare" ? "#f59e0b" : "#7dd3fc";
                        const rad = p.type === "snare" ? 8 : 4;
                        return `<circle cx="${cx}" cy="${cy}" r="${rad}" fill="${color}" opacity="0.8"><title>${escapeHtml(p.name || p.id || "point")}</title></circle>`;
                    }).join("");

                let jpMarkup = "";
                if (hasJumpPath) {
                    const x1 = projX(jp.from.x), y1 = projY(jp.from.y);
                    const x2 = projX(jp.to.x), y2 = projY(jp.to.y);
                    const title = escapeHtml(jp.name || jp.note || "Nearest snare");
                    const diamond = `${x2},${y2 - 6} ${x2 + 6},${y2} ${x2},${y2 + 6} ${x2 - 6},${y2}`;
                    jpMarkup =
                        `<line class="jump-path-line" x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="#38bdf8" stroke-width="2" stroke-dasharray="4 3" opacity="0.95"><title>Jump path: ${title}</title></line>` +
                        `<circle class="nearest-snare-ring" cx="${x2}" cy="${y2}" r="10" fill="none" stroke="#ef4444" stroke-width="1.5" opacity="0.85"/>` +
                        `<polygon class="nearest-snare-marker" points="${diamond}" fill="#ef4444" stroke="#ffffff" stroke-width="1"><title>Nearest snare: ${title}</title></polygon>`;
                }
                svg.innerHTML = `<rect width="200" height="140" fill="none" stroke="#1e293b"/>${circles}${jpMarkup}`;
            } else {
                svg.innerHTML = "";
            }
        } else {
            svg.innerHTML = "";
        }
    }
}
loadLiveMap();
setInterval(loadLiveMap, 10000);

// Config
async function loadConfig() {
    const r = await fetch("/api/config/");
    const p = await r.json();
    document.getElementById("cfg-name").value = p.member_name || "";
    document.getElementById("cfg-id").value = p.member_id || "";
    document.getElementById("cfg-key").value = p.hub_key || "";
    document.getElementById("cfg-webhook").value = p.discord_webhook || "";
    const hangar = document.getElementById("cfg-hangar");
    if (hangar) hangar.checked = !!p.personal_hangar_share;
    if (p.voice_style) {
        const vs = document.getElementById("v-style");
        if (vs) vs.value = p.voice_style;
    }
    if (p.voice_alerts) {
        const va = p.voice_alerts;
        const set = (id, key) => { const el = document.getElementById(id); if (el) el.checked = !!va[key]; };
        set("v-hull", "hull_critical");
        set("v-shield", "shields_low");
        set("v-health", "health_low");
        set("v-oxy", "oxygen_low");
        set("v-wanted", "wanted_item");
    }
}
loadConfig();
document.getElementById("config-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const updates = {
        member_name: document.getElementById("cfg-name").value,
        member_id: document.getElementById("cfg-id").value,
        personal_hangar_share: document.getElementById("cfg-hangar")?.checked || false
    };
    const r = await fetch("/api/config/", { method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(updates) });
    const d = await r.json();
    document.getElementById("config-result").textContent = d.saved ? "Profile saved." : "Failed";
});

document.getElementById("conn-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const updates = {
        hub_key: document.getElementById("cfg-key").value,
        discord_webhook: document.getElementById("cfg-webhook").value
    };
    const r = await fetch("/api/config/", { method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(updates) });
    const d = await r.json();
    document.getElementById("conn-result").textContent = d.saved ? "Connection saved." : "Failed";
});

document.getElementById("save-voice")?.addEventListener("click", async () => {
    const updates = {
        voice_style: document.getElementById("v-style").value,
        voice_alerts: {
            hull_critical: document.getElementById("v-hull").checked,
            shields_low: document.getElementById("v-shield").checked,
            health_low: document.getElementById("v-health").checked,
            oxygen_low: document.getElementById("v-oxy").checked,
            wanted_item: document.getElementById("v-wanted").checked
        }
    };
    const r = await fetch("/api/config/", { method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(updates) });
    const d = await r.json();
    document.getElementById("voice-result").textContent = d.saved ? "Voice saved." : "Failed";
});
async function loadFleet() {
    try {
        const r = await fetch("/api/fleet/org");
        if (!r.ok) return;
        const d = await r.json();
        const el = document.getElementById("fleet-totals");
        if (!el) return;
        if (d.fleet && Object.keys(d.fleet).length) {
            el.innerHTML = Object.entries(d.fleet)
                .map(([ship, count]) => `<div class="stat"><span>${escapeHtml(ship)}</span><strong>${escapeHtml(count)}</strong></div>`)
                .join("");
        } else {
            el.textContent = "No ships imported yet. Upload a fleetview.json.";
        }
    } catch (e) {}
}
loadFleet();

document.getElementById("import-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = document.getElementById("fleet-file").files[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    const r = await fetch("/api/fleet/import-json", { method: "POST", body: fd });
    const result = await r.json();
    document.getElementById("import-result").textContent = JSON.stringify(result, null, 2);
    loadFleet();
});

// VerseMFD import
function escapeHtml(s) {
    if (s == null) return "";
    return String(s)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

async function loadVmfdList() {
    const el = document.getElementById("vmfd-list");
    if (!el) return;
    try {
        const r = await fetch("/api/versemfd-convert/imported");
        if (!r.ok) { el.textContent = "Could not load imported panels."; return; }
        const d = await r.json();
        const panels = d.panels || [];
        if (!panels.length) {
            el.innerHTML = '<div class="note">No imported panels yet.</div>';
            return;
        }
        el.innerHTML = panels.map(p => {
            const title = escapeHtml(p.title || p.id);
            const id = escapeHtml(p.id);
            const tiles = (p.tiles || []).length;
            return `
            <div class="stat" style="margin:0.25rem 0">
                <span>${title}</span>
                <span class="note">${tiles} tiles</span>
                <button type="button" data-vmfd-del="${id}" style="margin-left:0.5rem">Remove</button>
            </div>`;
        }).join("");
        el.querySelectorAll("[data-vmfd-del]").forEach(btn => {
            btn.addEventListener("click", async () => {
                const id = btn.dataset.vmfdDel;
                await fetch(`/api/versemfd-convert/imported/${encodeURIComponent(id)}`, { method: "DELETE" });
                loadVmfdList();
            });
        });
    } catch (e) {
        el.textContent = "Could not load imported panels.";
    }
}
loadVmfdList();

document.getElementById("vmfd-import")?.addEventListener("click", async () => {
    const raw = document.getElementById("vmfd-json")?.value.trim();
    const result = document.getElementById("vmfd-result");
    if (!result) return;
    if (!raw) { result.textContent = "Paste JSON first."; return; }
    try {
        const payload = JSON.parse(raw);
        const r = await fetch("/api/versemfd-convert/import", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(payload)
        });
        if (!r.ok) {
            let detail = "Failed";
            try { const err = await r.json(); detail = err.detail || detail; } catch {}
            result.textContent = detail;
            return;
        }
        const d = await r.json();
        result.textContent = d.ok ? `Imported ${d.count} panel(s).` : (d.detail || "Failed");
        if (d.ok) loadVmfdList();
    } catch (e) {
        result.textContent = "Invalid JSON.";
    }
});

document.getElementById("vmfd-import-url")?.addEventListener("click", async () => {
    const url = document.getElementById("vmfd-url")?.value.trim();
    const result = document.getElementById("vmfd-result");
    if (!result) return;
    if (!url) { result.textContent = "Enter a URL."; return; }
    try {
        const r = await fetch("/api/versemfd-convert/import-url", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({ url })
        });
        if (!r.ok) {
            let detail = "Failed";
            try { const err = await r.json(); detail = err.detail || detail; } catch {}
            result.textContent = detail;
            return;
        }
        const d = await r.json();
        result.textContent = d.ok ? `Imported ${d.count} panel(s) from URL.` : (d.detail || "Failed");
        if (d.ok) loadVmfdList();
    } catch (e) {
        result.textContent = "Could not import from URL.";
    }
});

// Mining
fetch("/api/mining/blueprints").then(r => r.ok ? r.json() : {}).then(d => {
    const el = document.getElementById("blueprints");
    if (d.tracked && d.tracked.length) {
        el.innerHTML = d.tracked
            .map(b => `<div class="stat"><span>${escapeHtml(b.item)}</span><strong>${escapeHtml(b.status)}</strong></div>`)
            .join("");
    } else {
        el.textContent = "No blueprints yet. Add one above.";
    }
});
document.getElementById("bp-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const item = document.getElementById("bp-item").value.trim();
    const ores = document.getElementById("bp-ores").value.split(",").map(s => s.trim()).filter(Boolean);
    if (!item) return;
    await fetch("/api/mining/blueprints", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({item, ores_needed: ores, status: "missing"})
    });
    location.reload();
});

document.getElementById("rs-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const rs = document.getElementById("rs-input").value.trim();
    if (!rs) return;
    const r = await fetch("/api/mining/rs", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({rs})
    });
    const d = await r.json();
    const el = document.getElementById("rs-result");
    if (d.found) {
        el.innerHTML = `<strong>${escapeHtml(d.ore)}</strong> ×${escapeHtml(d.nodes)} (${escapeHtml(d.rarity)})<br>${escapeHtml(d.notes || "")}`;
    } else {
        el.textContent = d.message || "Not found";
    }
});

// Lookup
const lookupForm = document.getElementById("lookup-form");
if (lookupForm) {
    const lookupInput = document.getElementById("lookup-input");
    const lookupResult = document.getElementById("lookup-result");
    let lookupSeq = 0;

    const lookupValue = (v) => {
        if (v == null || v === "") return "—";
        if (Array.isArray(v)) return v.length ? v.map(lookupValue).join(", ") : "—";
        if (typeof v === "object") return JSON.stringify(v);
        return String(v);
    };
    const lookupIsObject = (v) => v != null && typeof v === "object" && !Array.isArray(v);
    const lookupList = (v) => Array.isArray(v) ? v.filter(x => x != null) : [];
    const lookupSystems = (v) => {
        const names = {S: "Stanton", P: "Pyro", N: "Nyx"};
        if (typeof v === "string" && /^[SPN]+$/.test(v)) {
            return v.split("").map(c => names[c]).join(", ");
        }
        return lookupValue(v);
    };

    lookupForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const q = lookupInput.value.trim();
        const seq = ++lookupSeq;
        if (!q) {
            lookupResult.innerHTML = '<div class="note">Enter an ore or commodity name.</div>';
            return;
        }
        lookupResult.innerHTML = '<div class="note">Loading…</div>';
        try {
            const r = await fetch("/api/lookup?q=" + encodeURIComponent(q));
            if (!r.ok) {
                let detail = "";
                try {
                    const err = await r.json();
                    if (err && typeof err.detail === "string") detail = err.detail;
                } catch {}
                if (r.status === 401) detail = "Log in with Discord to see this";
                throw new Error("Lookup failed (HTTP " + r.status + ")" + (detail ? ": " + detail : ""));
            }
            let d;
            try {
                d = await r.json();
            } catch {
                throw new Error("Lookup failed: unexpected response from the hub.");
            }
            if (seq !== lookupSeq) return;
            if (!lookupIsObject(d)) {
                throw new Error("Lookup failed: unexpected response from the hub.");
            }

            const ores = lookupList(d.matching_ores).filter(lookupIsObject);
            const crafts = lookupList(d.crafts_into);
            const inventory = lookupList(d.inventory_matches).filter(lookupIsObject);
            const hasPrice = d.price != null && d.price !== "";
            let html = "";
            if (!ores.length && !crafts.length && !inventory.length && !hasPrice) {
                html = '<div class="note">No results</div>';
            } else {
                html += '<div class="note">Results for <strong>' + escapeHtml(lookupValue(d.query || q)) + '</strong></div>';
                if (ores.length) {
                    html += "<h4>Ore info</h4>" + ores.map(o =>
                        '<div class="stat" style="gap:1rem; flex-wrap:wrap"><span>' + escapeHtml(lookupValue(o.ore)) +
                        '</span><span>Signal: <strong>' + escapeHtml(lookupValue(o.base_signal)) +
                        '</strong> · Systems: ' + escapeHtml(lookupSystems(o.systems)) + '</span></div>'
                    ).join("");
                }
                if (hasPrice) {
                    const p = d.price;
                    const priceText = lookupIsObject(p)
                        ? (p.name != null && p.name !== "" ? '<span>' + escapeHtml(lookupValue(p.name)) + '</span>' : '<span>Price</span>') +
                          '<strong>' + escapeHtml(lookupValue(p.value)) + '</strong>'
                        : '<span>Price</span><strong>' + escapeHtml(lookupValue(p)) + '</strong>';
                    html += '<h4>Price</h4><div class="stat">' + priceText + '</div>';
                } else {
                    html += '<h4>Price</h4><div class="note" style="margin-top:0">No price available</div>';
                }
                if (crafts.length) {
                    html += "<h4>Crafts into</h4><div>" + crafts.map(c => escapeHtml(lookupValue(c))).join(", ") + "</div>";
                }
                if (inventory.length) {
                    html += "<h4>Inventory matches</h4>" + inventory.map(i =>
                        '<div class="stat" style="gap:1rem; flex-wrap:wrap"><span>' + escapeHtml(lookupValue(i.name)) +
                        '</span><span>Quantity: <strong>' + escapeHtml(lookupValue(i.quantity)) +
                        '</strong> · Location: ' + escapeHtml(lookupValue(i.location)) +
                        ' · Quality: ' + escapeHtml(lookupValue(i.quality)) + '</span></div>'
                    ).join("");
                }
            }
            if (d.note != null && d.note !== "") {
                html += '<div class="note">' + escapeHtml(lookupValue(d.note)) + '</div>';
            }
            lookupResult.innerHTML = html;
        } catch (err) {
            if (seq !== lookupSeq) return;
            let msg = err && err.message ? err.message : "";
            if (!msg.startsWith("Lookup failed")) msg = "Lookup failed: could not reach the hub.";
            lookupResult.innerHTML = '<div class="note" role="alert" style="color:#fca5a5">' + escapeHtml(msg) + '</div>';
        }
    });
}

document.getElementById("break-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
        mass: parseFloat(document.getElementById("mass").value) || 0,
        resistance: parseFloat(document.getElementById("resistance").value) || 0,
        instability: parseFloat(document.getElementById("instability").value) || 0
    };
    const r = await fetch("/api/mining/break", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify(payload)
    });
    const d = await r.json();
    document.getElementById("break-result").innerHTML =
        `<strong>Suggested power: ${escapeHtml(d.suggested_power_pct)}%</strong> | Risk: ${escapeHtml(d.risk)}<br>` +
        (d.tips || []).map(t => `• ${escapeHtml(t)}`).join("<br>");
});

// Map / Snare
document.getElementById("snare-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
        origins: [{x: parseFloat(document.getElementById("origin-x").value)||0, y: parseFloat(document.getElementById("origin-y").value)||0}],
        destination: {x: parseFloat(document.getElementById("dest-x").value)||0, y: parseFloat(document.getElementById("dest-y").value)||0}
    };
    const r = await fetch("/api/map/calculate", {method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify(payload)});
    const d = await r.json();
    document.getElementById("snare-result").textContent = JSON.stringify(d, null, 2);
});
fetch("/api/map/lanes").then(r => r.ok ? r.json() : {}).then(d => {
    const el = document.getElementById("lanes");
    if (d.lanes && d.lanes.length) {
        el.innerHTML = d.lanes.map(l => `<div class="stat"><span>${escapeHtml(l.name)}</span><strong>${escapeHtml(l.calculation?.distance_to_destination_km ?? "?")} km</strong></div>`).join("");
    } else {
        el.textContent = "No saved lanes yet.";
    }
});

// Org
let orgOpsError = "";
let protectedOpsError = "";
function sharedOpsError() {
    const login = "Log in with Discord to see this";
    if (orgOpsError === login || protectedOpsError === login) return login;
    return orgOpsError || protectedOpsError || "";
}
async function loadOrg() {
    const me = await fetch("/api/org/me").then(r => r.json()).catch(() => ({authenticated: false}));
    const statusEl = document.getElementById("org-status");
    const permEl = document.getElementById("my-permissions");
    if (me.authenticated) {
        statusEl.innerHTML = `<div class="stat"><span>Logged in</span><strong>${escapeHtml(me.username)}</strong></div>`;
        permEl.textContent = "Permissions: " + (me.permissions || []).join(", ");
    } else {
        statusEl.innerHTML = `<div class="note">Not logged in. <a href="/api/org/login" style="color:var(--accent)">Login with Discord</a></div>`;
        permEl.textContent = "";
    }

    let ops = {};
    orgOpsError = "";
    try {
        const r = await fetch("/api/org/ops");
        if (r.status === 401) {
            orgOpsError = "Log in with Discord to see this";
        } else if (!r.ok) {
            orgOpsError = `Could not load ops (HTTP ${r.status}).`;
        } else {
            ops = await r.json();
        }
    } catch (e) {
        orgOpsError = "Could not load ops.";
    }
    const opsEl = document.getElementById("ops");
    const opsError = sharedOpsError();
    if (!opsEl) return;
    if (opsError) {
        opsEl.textContent = opsError;
    } else if (ops.upcoming && ops.upcoming.length) {
        opsEl.innerHTML = ops.upcoming.map(o => 
            `<div class="stat"><span>${escapeHtml(o.title || "Op")}</span><strong>${escapeHtml(o.when || "")}</strong></div>
             <div class="note">${escapeHtml(o.location || "")} ${escapeHtml(o.notes || "")}</div>`
        ).join("");
    } else {
        opsEl.textContent = "No upcoming ops.";
    }
    if (ops.can_manage) {
        document.getElementById("ops-form").style.display = "block";
    }
}
loadOrg();

document.getElementById("ops-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const title = document.getElementById("ops-title").value.trim();
    if (!title) return;
    await fetch("/api/org/ops", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({
            title,
            when: document.getElementById("ops-when").value,
            location: document.getElementById("ops-loc").value
        })
    });
    loadOrg();
});

// Inventory scanner (manual only: Assets single capture + passive Hover-Watch)
const SCANNER_HINTS = {
    assets: "Open mobiGlas Assets (left list visible) and click Scan Assets for a single local-only capture.",
    hover: "Open Local Inventory in Star Citizen and hover over each item slowly; press Stop when done."
};
let scannerWasRunning = false;
let scannerPollTimer = null;

function scannerEsc(v) {
    return String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
}

function renderScannerItems(items) {
    const list = document.getElementById("scanner-items");
    if (!list) return;
    if (!Array.isArray(items) || !items.length) { list.innerHTML = ""; return; }
    list.innerHTML = items.map(i => {
        const qty = i.quantity ?? i.count;
        return `<li>${scannerEsc(i.name || i.item || "?")}${qty && qty !== 1 ? " × " + scannerEsc(qty) : ""}${i.location ? ` <span class="note">(${scannerEsc(i.location)})</span>` : ""}</li>`;
    }).join("");
}

function refreshInventoryList() {
    const form = document.getElementById("mh-inv-form");
    if (form) form.dispatchEvent(new Event("submit", { cancelable: true }));
}

function setScannerButtons(running, mode) {
    const assets = document.getElementById("scan-assets");
    const hover = document.getElementById("scan-hover");
    const stop = document.getElementById("scan-stop");
    if (assets) assets.disabled = running;
    if (hover) hover.disabled = running;
    if (stop) stop.disabled = !running || mode === "assets";
}

function scheduleScannerPoll(running) {
    clearTimeout(scannerPollTimer);
    scannerPollTimer = setTimeout(refreshScannerStatus, running ? 800 : 2500);
}

async function refreshScannerStatus() {
    try {
        const r = await fetch("/api/scanner/status");
        const d = await r.json();
        const el = document.getElementById("scanner-status");
        if (!el) return;
        if (!d.available) {
            el.textContent = "Scanner modules not loaded.";
            el.style.color = "#f87171";
            return;
        }
        const running = !!(d.running ?? d.active);
        el.textContent = running
            ? (d.mode === "assets" ? "Scanning Assets…" : "Hover-Watch running — hover over your items")
            : (d.status && d.status !== "idle" ? d.status : "Idle");
        el.style.color = running ? "#86efac" : "#94a3b8";
        const hint = document.getElementById("scanner-hint");
        if (hint) hint.textContent = d.hint || "";
        const count = document.getElementById("scanner-count");
        if (count) count.textContent = String(d.items_seen ?? 0);
        const last = document.getElementById("scanner-last");
        if (last) last.textContent = d.last_item || "—";
        const live = document.getElementById("scanner-live");
        if (live) live.classList.toggle("active", running);
        setScannerButtons(running, d.mode);
        if (scannerWasRunning && !running) {
            // A scan finished (e.g. Assets single capture) — show what was collected and refresh inventory.
            renderScannerItems(d.items);
            refreshInventoryList();
        }
        scannerWasRunning = running;
        scheduleScannerPoll(running);
    } catch (e) {
        const el = document.getElementById("scanner-status");
        if (el) el.textContent = "Scanner unavailable.";
        scheduleScannerPoll(false);
    }
}
refreshScannerStatus();

async function startScanner(mode) {
    const result = document.getElementById("scanner-result");
    try {
        const r = await fetch("/api/scanner/start", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({ mode })
        });
        const d = await r.json().catch(() => ({}));
        if (result) {
            result.textContent = d.started
                ? (mode === "assets" ? "Assets capture started (local only)." : "Hover-Watch started. " + SCANNER_HINTS.hover)
                : (d.reason || d.detail || "Could not start the scanner.");
        }
        if (d.started) { scannerWasRunning = true; renderScannerItems([]); }
    } catch (e) {
        if (result) result.textContent = "Scanner request failed.";
    }
    refreshScannerStatus();
}

// Delegated: the Inventory tab (and its scanner buttons) is created later by ship-hologram.js.
document.addEventListener("click", (e) => {
    const t = e.target instanceof Element ? e.target.closest("button") : null;
    if (!t) return;
    if (t.id === "scan-assets") startScanner("assets");
    else if (t.id === "scan-hover") startScanner("hover");
    else if (t.id === "scan-stop") stopScanner();
});

async function stopScanner() {
    const result = document.getElementById("scanner-result");
    const stop = document.getElementById("scan-stop");
    if (stop) stop.disabled = true;
    if (result) result.textContent = "Stopping and saving…";
    try {
        const r = await fetch("/api/scanner/stop", { method: "POST" });
        const d = await r.json().catch(() => ({}));
        const items = Array.isArray(d.items) ? d.items : [];
        if (result) {
            if (d.stopped) {
                const saved = d.saved || {};
                result.textContent = d.finished === false
                    ? "Still saving… the list updates when done."
                    : `Saved ${items.length} item${items.length === 1 ? "" : "s"}` +
                      (saved.saved_locally === false && items.length ? " (nothing new saved)" : "") +
                      (saved.pushed_to_central ? " · shared with central hub" : "") + ".";
            } else {
                result.textContent = d.reason || d.detail || "Not running";
            }
        }
        renderScannerItems(items);
        scannerWasRunning = false;
        refreshInventoryList();
    } catch (e) {
        if (result) result.textContent = "Scanner request failed.";
    }
    refreshScannerStatus();
}

async function loadDiscordSetup() {
    try {
        const r = await fetch("/api/org/discord-setup");
        const d = await r.json();
        const status = document.getElementById("discord-status");
        if (status) {
            status.textContent = d.configured
                ? "Discord login is ready. Users only need to log in via Discord."
                : "Discord login is not configured yet (internal).";
            status.style.color = d.configured ? "#86efac" : "#fbbf24";
        }
    } catch (e) {
        const status = document.getElementById("discord-status");
        if (status) status.textContent = "Could not check Discord setup status.";
    }
}
loadDiscordSetup();

// Ranks
async function loadRanks() {
    const el = document.getElementById("ranks-list");
    try {
        const r = await fetch("/api/ops/ranks");
        if (r.status === 401) {
            if (el) el.textContent = "Log in with Discord to see this";
            return;
        }
        if (!r.ok) {
            if (el) el.textContent = `Could not load ranks (HTTP ${r.status}).`;
            return;
        }
        const d = await r.json();
        if (el) {
            el.innerHTML = (d.ranks || []).map(rk =>
                `<div class="stat"><span>${escapeHtml(rk.name)}</span><strong>${escapeHtml((rk.permissions||[]).join(", "))}</strong></div>`
            ).join("") || "No ranks";
        }
    } catch(e) {
        if (el) el.textContent = "Could not load ranks.";
    }
}
loadRanks();
document.getElementById("ranks-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = document.getElementById("rank-name").value.trim();
    if (!name) return;
    const el = document.getElementById("ranks-list");
    try {
        const r = await fetch("/api/ops/ranks");
        if (!r.ok) {
            if (el) el.textContent = r.status === 401 ? "Log in with Discord to see this" : `Could not load ranks (HTTP ${r.status}).`;
            return;
        }
        const d = await r.json();
        const ranks = d.ranks || [];
        ranks.push({name, permissions: ["view_inventory"]});
        const saved = await fetch("/api/ops/ranks", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(ranks)});
        if (!saved.ok) {
            if (el) el.textContent = saved.status === 401 ? "Log in with Discord to see this" : `Could not save ranks (HTTP ${saved.status}).`;
            return;
        }
    } catch(e) {
        if (el) el.textContent = "Could not save ranks.";
        return;
    }
    loadRanks();
    document.getElementById("rank-name").value = "";
});

// Ops
async function loadOps() {
    const el = document.getElementById("ops");
    protectedOpsError = "";
    try {
        const r = await fetch("/api/ops/ops");
        if (r.status === 401) {
            protectedOpsError = "Log in with Discord to see this";
        } else if (!r.ok) {
            protectedOpsError = `Could not load ops (HTTP ${r.status}).`;
        } else {
            const d = await r.json();
            if (el) {
                const opsError = sharedOpsError();
                if (opsError) el.textContent = opsError;
                else el.innerHTML = (d.ops || []).map(o =>
                    `<div class="stat"><span>${escapeHtml(o.title || "Op")}</span><strong>${escapeHtml(o.start || "")}</strong></div>`
                ).join("") || "No upcoming ops";
            }
            return;
        }
    } catch(e) {
        protectedOpsError = "Could not load ops.";
    }
    if (el) el.textContent = sharedOpsError();
}
loadOps();
document.getElementById("ops-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const op = {
        title: document.getElementById("ops-title").value,
        start: document.getElementById("ops-when").value,
        location: document.getElementById("ops-loc").value
    };
    await fetch("/api/ops/ops", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(op)});
    loadOps();
});
document.getElementById("import-discord-ops")?.addEventListener("click", async () => {
    // Placeholder: real Discord import would pull scheduled events
    alert("Discord import requires a connected bot token. Manual add works now.");
});

// Op codes
document.getElementById("code-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const op_id = document.getElementById("code-op").value.trim();
    if (!op_id) return;
    const r = await fetch("/api/ops/op-code", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({op_id})});
    const d = await r.json();
    document.getElementById("code-result").textContent = d.code ? `Code: ${d.code}` : "Failed";
});
document.getElementById("join-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const code = document.getElementById("join-code").value.trim();
    const r = await fetch("/api/ops/join-code", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({code})});
    const d = await r.json();
    document.getElementById("join-result").textContent = d.joined ? `Joined op ${d.op_id}` : "Invalid code";
});

// Refinery
async function loadRefinery() {
    try {
        const r = await fetch("/api/refinery/compare");
        const d = await r.json();
        const el = document.getElementById("refinery-list");
        if (el) {
            el.innerHTML = (d.stations || []).map(s =>
                `<div class="stat"><span>${escapeHtml(s.station)}</span><strong>${escapeHtml(s.total)}</strong></div>`
            ).join("") || "No hold data";
        }
    } catch(e) {}
}
loadRefinery();
document.getElementById("refresh-refinery")?.addEventListener("click", loadRefinery);

// Streamer mode
document.getElementById("streamer-mode")?.addEventListener("change", async (e) => {
    const enabled = e.target.checked;
    await fetch("/api/extras/streamer", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({enabled})});
    document.getElementById("streamer-result").textContent = enabled ? "Streamer mode on" : "Streamer mode off";
});

// Multi-window detach: right-click a tab to open in new window
document.querySelectorAll("#tabs button").forEach(btn => {
    btn.addEventListener("contextmenu", (e) => {
        e.preventDefault();
        const tab = btn.dataset.tab;
        if (tab) window.open(`/?tab=${tab}`, "_blank", "width=900,height=700");
    });
});

// ---- Mode Indicator (parity with Flutter ModeIndicator) ----
const VALID_MODES = new Set(["flight", "fps", "turret", "mining"]);
async function loadModeIndicator() {
    const el = document.getElementById("mode-indicator");
    if (!el) return;
    try {
        const r = await fetch("/api/mode/current");
        if (!r.ok) {
            el.textContent = "MODE: OFFLINE";
            el.title = "Gameplay mode unavailable (HTTP " + r.status + ")";
            return;
        }
        const d = await r.json();
        const raw = typeof d.mode === "string" ? d.mode.trim().toLowerCase() : "";
        const mode = VALID_MODES.has(raw) ? raw : "unknown";
        el.textContent = mode.toUpperCase();
        el.title = "Gameplay mode: " + mode.toUpperCase() + (d.source ? " (" + d.source + ")" : "");
        el.style.color = mode === "unknown" ? "" : (mode === "turret" ? "#f59e0b" : "var(--accent)");
    } catch {
        el.textContent = "MODE: OFFLINE";
        el.title = "Gameplay mode unavailable";
    }
}
loadModeIndicator();
setInterval(loadModeIndicator, 3000);

// ---- Groups Panel (parity with Flutter GroupPanel: central hub with local backup) ----
const ACTIVE_GROUP_KEY = "mongrel_hub_active_group";
let activeGroupCode = "";
try {
    activeGroupCode = (localStorage.getItem(ACTIVE_GROUP_KEY) || "").trim().toUpperCase();
} catch {}

function setActiveGroupCode(code) {
    activeGroupCode = (code || "").trim().toUpperCase();
    try {
        if (activeGroupCode) localStorage.setItem(ACTIVE_GROUP_KEY, activeGroupCode);
        else localStorage.removeItem(ACTIVE_GROUP_KEY);
    } catch {}
}

function getGroupMemberName() {
    const input = document.getElementById("group-member-input");
    const val = input ? input.value.trim() : "";
    return val || "Pilot";
}

function renderGroupSource(source) {
    const badge = document.getElementById("group-source-badge");
    if (!badge) return;
    if (source === "central") badge.textContent = "[central hub]";
    else if (source === "local") badge.textContent = "[local backup]";
    else badge.textContent = "";
}

function renderActiveGroup(group, source) {
    const box = document.getElementById("group-active-box");
    const nameEl = document.getElementById("group-active-name");
    const codeEl = document.getElementById("group-active-code");
    const membersEl = document.getElementById("group-members-list");
    if (!box) return;
    if (!group || !group.code) {
        box.style.display = "none";
        return;
    }
    box.style.display = "block";
    if (nameEl) nameEl.textContent = group.name || "OP Group";
    if (codeEl) codeEl.textContent = group.code;
    renderGroupSource(source || group.source);
    if (membersEl) {
        const members = Array.isArray(group.members) ? group.members : [];
        if (members.length) {
            membersEl.innerHTML = "<strong>Members (" + members.length + "):</strong> " + members.map(m => {
                const isLeader = group.leader && String(m).toLowerCase() === String(group.leader).toLowerCase();
                return "<span style=\"display:inline-block;padding:2px 6px;margin:2px;border-radius:4px;border:1px solid #1e293b;\">" + escapeHtml(m) + (isLeader ? " ★" : "") + "</span>";
            }).join(" ");
        } else {
            membersEl.textContent = "No members listed.";
        }
    }
}

async function initGroupMemberFromConfig() {
    const input = document.getElementById("group-member-input");
    if (!input || input.value.trim()) return;
    try {
        const r = await fetch("/api/config/");
        if (!r.ok) return;
        const cfg = await r.json();
        const handle = cfg.player_name || cfg.handle || cfg.rsi_handle || cfg.prefs?.player_name || "";
        if (handle && !input.value.trim()) input.value = String(handle).trim();
    } catch {}
}

async function loadGroups() {
    const statusEl = document.getElementById("group-status");
    const mineEl = document.getElementById("group-mine-list");
    if (!statusEl) return;
    await initGroupMemberFromConfig();
    const member = getGroupMemberName();
    let lastSource = "";

    if (activeGroupCode) {
        try {
            const r = await fetch("/api/groups/" + encodeURIComponent(activeGroupCode));
            if (r.ok) {
                const g = await r.json();
                lastSource = g.source || "";
                renderActiveGroup(g, lastSource);
                statusEl.textContent = "Active group " + g.code + (lastSource ? " (" + lastSource + ")" : "");
            } else if (r.status === 404) {
                setActiveGroupCode("");
                renderActiveGroup(null, "");
                statusEl.textContent = "Previous group no longer exists.";
            } else {
                statusEl.textContent = "Could not load group (HTTP " + r.status + ").";
            }
        } catch {
            statusEl.textContent = "Could not reach hub for group details.";
        }
    } else {
        renderActiveGroup(null, "");
        statusEl.textContent = "No active group.";
    }

    if (mineEl && member) {
        try {
            const r = await fetch("/api/groups/mine/" + encodeURIComponent(member));
            if (!r.ok) {
                mineEl.textContent = "Could not load your groups (HTTP " + r.status + ").";
                return;
            }
            const d = await r.json();
            if (!lastSource && d.source) renderGroupSource(d.source);
            const list = Array.isArray(d.groups) ? d.groups : [];
            if (!list.length) {
                mineEl.innerHTML = '<div class="note">No saved groups for ' + escapeHtml(member) + ".</div>";
            } else {
                mineEl.innerHTML = '<div class="note" style="margin-bottom:0.25rem;">Your groups:</div>' + list.map(g => {
                    const code = String(g.code || "");
                    const activeMark = code === activeGroupCode ? " (active)" : "";
                    return '<div class="stat" style="align-items:center;"><span><strong>' + escapeHtml(g.name || "OP Group") + "</strong> <code>" + escapeHtml(code) + "</code>" + escapeHtml(activeMark) + '</span><button type="button" class="group-select-btn" data-code="' + escapeHtml(code) + '">Select</button></div>';
                }).join("");
                mineEl.querySelectorAll(".group-select-btn").forEach(btn => {
                    btn.addEventListener("click", () => {
                        setActiveGroupCode(btn.dataset.code || "");
                        loadGroups();
                        loadBeacons();
                    });
                });
            }
        } catch {
            mineEl.textContent = "Could not load your groups.";
        }
    }
}

document.getElementById("group-create-form")?.addEventListener("submit", async e => {
    e.preventDefault();
    const statusEl = document.getElementById("group-status");
    const nameInput = document.getElementById("group-name-input");
    const leader = getGroupMemberName();
    const name = (nameInput?.value || "").trim() || (leader + "'s Group");
    try {
        const r = await fetch("/api/groups/create", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name, leader }),
        });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) {
            if (statusEl) statusEl.textContent = d.detail || ("Create failed (HTTP " + r.status + ")");
            return;
        }
        const g = d.group || d;
        const code = (d.code || g.code || "").trim().toUpperCase();
        if (code) setActiveGroupCode(code);
        renderActiveGroup(g, d.source);
        if (statusEl) statusEl.textContent = "Group created: " + code + (d.source ? " (" + d.source + ")" : "");
        if (nameInput) nameInput.value = "";
        loadGroups();
        loadBeacons();
    } catch {
        if (statusEl) statusEl.textContent = "Create group request failed.";
    }
});

document.getElementById("group-join-form")?.addEventListener("submit", async e => {
    e.preventDefault();
    const statusEl = document.getElementById("group-status");
    const codeInput = document.getElementById("group-code-input");
    const code = (codeInput?.value || "").trim().toUpperCase();
    const member = getGroupMemberName();
    if (!code) {
        if (statusEl) statusEl.textContent = "Enter a group code.";
        return;
    }
    try {
        const r = await fetch("/api/groups/join", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ code, member }),
        });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) {
            if (statusEl) statusEl.textContent = d.detail || (r.status === 404 ? "Group not found" : "Join failed (HTTP " + r.status + ")");
            return;
        }
        const g = d.group || d;
        setActiveGroupCode(d.code || g.code || code);
        renderActiveGroup(g, d.source);
        if (statusEl) statusEl.textContent = "Joined group " + activeGroupCode + (d.source ? " (" + d.source + ")" : "");
        if (codeInput) codeInput.value = "";
        loadGroups();
        loadBeacons();
    } catch {
        if (statusEl) statusEl.textContent = "Join group request failed.";
    }
});

document.getElementById("group-leave-btn")?.addEventListener("click", async () => {
    const statusEl = document.getElementById("group-status");
    if (!activeGroupCode) return;
    const code = activeGroupCode;
    const member = getGroupMemberName();
    try {
        const r = await fetch("/api/groups/leave", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ code, member }),
        });
        const d = await r.json().catch(() => ({}));
        if (!r.ok && r.status !== 404) {
            if (statusEl) statusEl.textContent = d.detail || ("Leave failed (HTTP " + r.status + ")");
            return;
        }
        setActiveGroupCode("");
        renderActiveGroup(null, d.source || "");
        if (statusEl) statusEl.textContent = r.status === 404 ? "Group no longer exists." : ("Left group " + code + (d.source ? " (" + d.source + ")" : ""));
        loadGroups();
        loadBeacons();
    } catch {
        if (statusEl) statusEl.textContent = "Leave group request failed.";
    }
});

document.getElementById("group-copy-code")?.addEventListener("click", () => {
    if (!activeGroupCode) return;
    const statusEl = document.getElementById("group-status");
    if (navigator.clipboard?.writeText) {
        navigator.clipboard.writeText(activeGroupCode).then(() => {
            if (statusEl) statusEl.textContent = "Copied group code " + activeGroupCode;
        }).catch(() => {});
    }
});

document.getElementById("group-refresh-btn")?.addEventListener("click", () => {
    loadGroups();
    loadBeacons();
});

// ---- Beacons Panel (central hub with local backup) ----
async function loadBeacons() {
    const listEl = document.getElementById("beacons-list");
    const srcEl = document.getElementById("beacons-source");
    const statusEl = document.getElementById("beacons-status");
    if (!listEl) return;
    const useGroup = document.getElementById("beacon-use-group")?.checked && activeGroupCode;
    const qs = useGroup ? ("?group=" + encodeURIComponent(activeGroupCode)) : "";
    try {
        const r = await fetch("/api/beacons/list" + qs);
        if (!r.ok) {
            listEl.textContent = "Could not load beacons (HTTP " + r.status + ").";
            return;
        }
        const d = await r.json();
        if (srcEl) {
            srcEl.textContent = d.source === "central" ? "[central hub]" : (d.source === "local" ? "[local backup]" : "");
        }
        const beacons = Array.isArray(d.beacons) ? d.beacons : [];
        if (!beacons.length) {
            listEl.innerHTML = '<div class="note">No active beacons' + (useGroup ? " in group " + escapeHtml(activeGroupCode) : "") + ".</div>";
            return;
        }
        listEl.innerHTML = beacons.map(b => {
            const bid = String(b.beacon_id || "");
            const coords = "x:" + escapeHtml(b.x) + " y:" + escapeHtml(b.y) + " z:" + escapeHtml(b.z);
            const meta = [b.system, b.creator ? "by " + b.creator : "", b.group ? "grp " + b.group : ""].filter(Boolean).join(" · ");
            return '<div class="stat" style="align-items:center;"><div><strong>[' + escapeHtml(b.kind || "custom") + "]</strong> " + escapeHtml(b.label || "Beacon") + '<div class="note">' + coords + (meta ? " | " + escapeHtml(meta) : "") + '</div></div><button type="button" class="beacon-del-btn" data-id="' + escapeHtml(bid) + '" data-group="' + escapeHtml(b.group || "") + '">Remove</button></div>';
        }).join("");
        listEl.querySelectorAll(".beacon-del-btn").forEach(btn => {
            btn.addEventListener("click", async () => {
                const bid = btn.dataset.id || "";
                const grp = btn.dataset.group || "";
                if (!bid) return;
                const delQs = grp ? ("?group=" + encodeURIComponent(grp)) : "";
                try {
                    const dr = await fetch("/api/beacons/" + encodeURIComponent(bid) + delQs, { method: "DELETE" });
                    if (!dr.ok) {
                        if (statusEl) statusEl.textContent = "Delete failed (HTTP " + dr.status + ").";
                        return;
                    }
                    if (statusEl) statusEl.textContent = "Beacon removed.";
                    loadBeacons();
                } catch {
                    if (statusEl) statusEl.textContent = "Delete beacon request failed.";
                }
            });
        });
    } catch {
        listEl.textContent = "Could not reach hub for beacons.";
    }
}

document.getElementById("beacon-form")?.addEventListener("submit", async e => {
    e.preventDefault();
    const statusEl = document.getElementById("beacons-status");
    const kind = document.getElementById("beacon-kind")?.value || "custom";
    const label = (document.getElementById("beacon-label")?.value || "").trim();
    const system = (document.getElementById("beacon-system")?.value || "").trim();
    const x = parseFloat(document.getElementById("beacon-x")?.value || "0") || 0;
    const y = parseFloat(document.getElementById("beacon-y")?.value || "0") || 0;
    const z = parseFloat(document.getElementById("beacon-z")?.value || "0") || 0;
    const useGroup = document.getElementById("beacon-use-group")?.checked && activeGroupCode;
    const payload = {
        kind, label, system, x, y, z,
        creator: getGroupMemberName(),
        group: useGroup ? activeGroupCode : "",
    };
    try {
        const r = await fetch("/api/beacons/create", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
        });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) {
            if (statusEl) statusEl.textContent = d.detail || ("Place beacon failed (HTTP " + r.status + ")");
            return;
        }
        if (statusEl) statusEl.textContent = "Beacon placed" + (d.source ? " (" + d.source + ")" : "") + ".";
        const lblInput = document.getElementById("beacon-label");
        if (lblInput) lblInput.value = "";
        loadBeacons();
    } catch {
        if (statusEl) statusEl.textContent = "Place beacon request failed.";
    }
});

document.getElementById("beacons-refresh")?.addEventListener("click", loadBeacons);
document.getElementById("beacon-use-group")?.addEventListener("change", loadBeacons);

loadGroups();
loadBeacons();
setInterval(loadBeacons, 15000);

// ---- Terrain Warnings (wired to static/terrain-warnings.js via mongrel:telemetry) ----
window.addEventListener("mongrel:telemetry", e => {
    const banner = document.getElementById("terrain-warning-banner");
    if (!banner || typeof window.checkTerrain !== "function") return;
    try {
        const warnings = window.checkTerrain(e.detail) || [];
        if (!warnings.length) {
            banner.textContent = "";
            banner.style.display = "none";
            return;
        }
        const critical = warnings.some(w => w.severity === "critical");
        banner.style.borderColor = critical ? "#ef4444" : "#f59e0b";
        banner.style.background = critical ? "rgba(127,29,29,0.45)" : "rgba(120,53,15,0.35)";
        banner.innerHTML = warnings.map(w => "<strong>" + escapeHtml(String(w.type || "warning").toUpperCase()) + ":</strong> " + escapeHtml(w.message || "")).join(" · ");
        banner.style.display = "block";
    } catch {}
});

// ---- Hub version header (single source of truth from /api/health) ----
async function loadHubVersion() {
    const el = document.getElementById("hub-version");
    if (!el) return;
    try {
        const r = await fetch("/api/health");
        if (!r.ok) return;
        const d = await r.json();
        if (d && d.version) el.textContent = "v" + String(d.version);
    } catch {}
}
loadHubVersion();
