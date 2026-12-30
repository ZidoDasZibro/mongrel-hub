// Mongrel Hub — Mining, Lookup & Snare panels (classic script, loaded after app.js)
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

