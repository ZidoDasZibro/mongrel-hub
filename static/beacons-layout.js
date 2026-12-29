// Mongrel Hub helpers for party beacons and dashboard panel layout.
(function (global) {
  "use strict";

  const BEACON_KINDS = ["medic", "fuel", "backup", "danger", "custom"];

  async function request(path, options) {
    const r = await fetch(path, options);
    let data = null;
    try { data = await r.json(); } catch (e) { data = null; }
    if (!r.ok) {
      const detail = data && data.detail;
      throw new Error(typeof detail === "string" ? detail : "Request failed (" + r.status + ")");
    }
    return data;
  }

  function jsonPost(body, method) {
    return { method: method || "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) };
  }

  /** Load active beacons, optionally filtered by star system. */
  async function loadBeacons(system) {
    const q = system ? "?system=" + encodeURIComponent(system) : "";
    const data = await request("/api/beacons/list" + q);
    return Array.isArray(data && data.beacons) ? data.beacons : [];
  }

  /**
   * Drop a beacon.
   * beacon: {kind, x, y, z, label, system, ttl_s}
   */
  async function dropBeacon(beacon) {
    const b = beacon || {};
    const kind = String(b.kind || "custom").toLowerCase();
    if (!BEACON_KINDS.includes(kind)) {
      throw new Error("kind must be one of: " + BEACON_KINDS.join(", "));
    }
    const num = (v) => (Number.isFinite(Number(v)) ? Number(v) : 0);
    const body = {
      kind,
      x: num(b.x), y: num(b.y), z: num(b.z),
      label: b.label == null ? "" : String(b.label),
      system: b.system == null ? "" : String(b.system),
      ttl_s: b.ttl_s == null ? 900 : num(b.ttl_s),
    };
    const data = await request("/api/beacons/create", jsonPost(body));
    return data && data.beacon ? data.beacon : data;
  }

  /** Delete a beacon by id. */
  async function deleteBeacon(beaconId) {
    return request("/api/beacons/" + encodeURIComponent(beaconId), { method: "DELETE" });
  }

  /** Load the saved panel layout (defaults are returned by the hub if none saved). */
  async function loadLayout() {
    const data = await request("/api/layout/");
    return Array.isArray(data && data.panels) ? data.panels : [];
  }

  /** Save the panel layout. panels must be an array of strings. */
  async function saveLayout(panels) {
    if (!Array.isArray(panels) || !panels.every((p) => typeof p === "string")) {
      throw new Error("panels must be a list of strings");
    }
    return request("/api/layout/", jsonPost({ panels }));
  }

  global.MongrelBeaconsLayout = { BEACON_KINDS, loadBeacons, dropBeacon, deleteBeacon, loadLayout, saveLayout };
  global.loadBeacons = global.loadBeacons || loadBeacons;
  global.dropBeacon = global.dropBeacon || dropBeacon;
  global.loadLayout = global.loadLayout || loadLayout;
  global.saveLayout = global.saveLayout || saveLayout;
})(typeof window !== "undefined" ? window : globalThis);
