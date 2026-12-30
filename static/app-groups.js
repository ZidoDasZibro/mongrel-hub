// Mongrel Hub — Mode, Groups, Beacons, Terrain & Version panels (classic script, loaded after app.js)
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
