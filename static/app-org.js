// Mongrel Hub — Org, Scanner, Ranks, Ops & Refinery panels (classic script, loaded after app.js)
// Org
let orgOpsError = "";
let protectedOpsError = "";
function sharedOpsError() {
    const login = "Log in with Discord to see this";
    if (orgOpsError === login || protectedOpsError === login) return login;
    return orgOpsError || protectedOpsError || "";
}
async function loadOrg() {
    const [me, orgStatus] = await Promise.all([
        fetch("/api/org/me").then(r => r.ok ? r.json() : {authenticated: false}).catch(() => ({authenticated: false})),
        fetch("/api/org/status").then(r => r.ok ? r.json() : {central_reachable: false, auth_configured: false}).catch(() => ({central_reachable: false, auth_configured: false}))
    ]);
    const statusEl = document.getElementById("org-status");
    const permEl = document.getElementById("my-permissions");
    if (me.authenticated) {
        const label = me.global_name || me.username;
        statusEl.innerHTML = `<div class="stat"><span>Logged in</span><strong>${escapeHtml(label)}</strong></div>`;
        permEl.textContent = "Permissions: " + (me.permissions || []).join(", ");
    } else if (orgStatus.central_reachable === false) {
        statusEl.innerHTML = `<div class="note">Central login server is unreachable. <a href="#" id="org-retry-link" style="color:var(--accent)">Retry</a> or continue without login.</div>`;
        permEl.textContent = "";
        document.getElementById("org-retry-link")?.addEventListener("click", (ev) => { ev.preventDefault(); loadOrg(); });
    } else if (orgStatus.auth_configured === false) {
        statusEl.innerHTML = `<div class="note">Discord login is currently unavailable. You can continue without login.</div>`;
        permEl.textContent = "";
    } else {
        statusEl.innerHTML = `<div class="note">Not logged in. <a href="/api/org/login" id="org-login-link" style="color:var(--accent)">Login with Discord</a> <span style="opacity:0.75">(Mongrel Horde members only)</span></div>`;
        permEl.textContent = "";
        document.getElementById("org-login-link")?.addEventListener("click", () => {
            statusEl.innerHTML = `<div class="note">Logging in with Discord…</div>`;
        });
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
setInterval(loadRefinery, 15000);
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

