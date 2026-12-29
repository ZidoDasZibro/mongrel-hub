/*
 * Mongrel Hub terrain warnings.
 *
 * checkTerrain(telemetry) accepts /api/telemetry/latest (nested ship object)
 * or flat /api/deck/values telemetry. Always returns the current warnings,
 * pull_up first, as [{id, type, severity, message, altitude, ...}].
 *
 * Height priority:
 *   1. ship.radar_altitude / radar_altitude (metres above ground)
 *   2. ship.agl / agl, if supplied
 *   3. ship.altitude / altitude (metres). This fallback may be a reference
 *      altitude rather than true height above ground.
 * FLT_MAX-like values (>= 1e30) mean no reference body and are ignored.
 *
 * Descent uses negative vertical_speed (m/s, positive upwards), also checking
 * changes between successive altitude samples. Without either, total speed
 * is not assumed to be directed toward the ground.
 *
 * Integration: the dashboard already emits "mongrel:telemetry":
 *   window.addEventListener("mongrel:telemetry", e => checkTerrain(e.detail));
 * Existing global pushWarning(warningObject) and clearWarning(id, warning)
 * are called only when a warning starts or ends.
 */
(function (global) {
  "use strict";

  const TERRAIN_ON = 100;       // m
  const TERRAIN_OFF = 130;      // m
  const PULL_UP_MAX = 1500;     // m
  const PULL_UP_RELEASE = 1800; // m
  const DESCENT_ON = 20;        // m/s
  const DESCENT_OFF = 10;       // m/s
  const IMPACT_ON = 8;          // seconds to ground
  const IMPACT_OFF = 12;        // seconds to ground
  const MAX_SAMPLE_GAP = 10;    // seconds

  let active = Object.create(null);
  let published = Object.create(null);
  let previous = null;

  function obj(v) {
    return v && typeof v === "object" && !Array.isArray(v) ? v : {};
  }

  function num(v) {
    if (v && typeof v === "object" && !Array.isArray(v)) {
      if (v.current != null) return num(v.current);
      if (v.value != null) return num(v.value);
      return null;
    }
    if (typeof v === "string" && v.trim() !== "") v = Number(v);
    if (typeof v !== "number" || !Number.isFinite(v)) return null;
    return v;
  }

  function altitude(v) {
    const n = num(v);
    return n !== null && Math.abs(n) < 1e30 ? n : null;
  }

  function first(...values) {
    for (const v of values) {
      const n = num(v);
      if (n !== null) return n;
    }
    return null;
  }

  function truthy(v) {
    return v === true || v === 1 || (typeof v === "string" && ["true", "1", "yes"].includes(v.toLowerCase()));
  }

  function publish(next) {
    for (const id of Object.keys(active)) {
      if (!next[id] && published[id]) {
        if (typeof global.clearWarning === "function") {
          global.clearWarning(id, active[id]);
        }
        delete published[id];
      }
    }
    for (const id of Object.keys(next)) {
      if (!published[id] && typeof global.pushWarning === "function") {
        global.pushWarning(next[id]);
        published[id] = true;
      }
    }
    active = next;
    return ["pull_up", "terrain"].filter(id => active[id]).map(id => Object.assign({}, active[id]));
  }

  function warn(id, severity, message, height, descent) {
    const result = {
      id: id,
      type: id,
      severity: severity,
      message: message,
      altitude: Math.round(height.value),
      altitude_source: height.source,
      descent_rate: Math.round(descent * 10) / 10
    };
    result.time_to_impact = descent > 0 ? Math.round(Math.max(0, height.value) / descent * 10) / 10 : null;
    return result;
  }

  function checkTerrain(telemetry) {
    let t = obj(telemetry);
    if (t.data && typeof t.data === "object" && !Array.isArray(t.data)) t = t.data;
    else if (t.telemetry && typeof t.telemetry === "object") t = t.telemetry;

    const s = obj(t.ship);
    const status = typeof t.status === "string" ? t.status.toLowerCase() : "";
    const name = typeof t.ship === "string" ? t.ship : (s.name || s.display_name || null);
    const landed = truthy(s.landed) || truthy(t.landed);
    const onFoot = truthy(t.on_foot) || truthy(s.on_foot) || truthy(t.is_on_foot);

    if (["offline", "waiting", "error"].includes(status) || t.source === "error" || t.source === "none" || landed || onFoot) {
      previous = null;
      return publish(Object.create(null));
    }

    let height = null;
    const candidates = [
      ["radar_altitude", s.radar_altitude],
      ["radar_altitude", t.radar_altitude],
      ["agl", s.agl],
      ["agl", t.agl],
      ["altitude", s.altitude],
      ["altitude", t.altitude]
    ];
    for (const [source, value] of candidates) {
      const n = altitude(value);
      if (n !== null) {
        height = {value: n, source: source};
        break;
      }
    }
    if (!height) {
      previous = null;
      return publish(Object.create(null));
    }

    let time = first(t.timestamp, s.timestamp);
    if (time === null) time = Date.now() / 1000;
    else if (time > 1e12) time /= 1000;

    let derived = null;
    if (previous && previous.source === height.source && previous.name === name) {
      const dt = time - previous.time;
      if (dt >= 0.2 && dt <= MAX_SAMPLE_GAP) {
        derived = (previous.value - height.value) / dt;
      } else if (dt >= 0 && dt < 0.2) {
        derived = previous.derived;
      }
    }

    const vertical = first(s.vertical_speed, t.vertical_speed, s.vertical_speed_indicator, t.vertical_speed_indicator);
    let descent = 0;
    if (vertical !== null) descent = Math.max(0, -vertical);
    // A derived descent rate also detects changing terrain beneath the ship.
    if (derived !== null && derived > 0) descent = Math.max(descent, derived);

    const sameTime = previous && previous.source === height.source && previous.name === name && time >= previous.time && time - previous.time < 0.2;
    if (!sameTime) {
      previous = {value: height.value, source: height.source, name: name, time: time, derived: derived};
    }

    const h = height.value;
    const impact = descent > 0 ? Math.max(0, h) / descent : Infinity;
    const next = Object.create(null);

    let pull = h <= PULL_UP_MAX && descent >= DESCENT_ON && impact <= IMPACT_ON;
    if (!pull && active.pull_up) {
      pull = h <= PULL_UP_RELEASE && descent >= DESCENT_OFF && impact <= IMPACT_OFF;
    }

    let terrain = h <= TERRAIN_ON;
    if (!terrain && active.terrain) terrain = h <= TERRAIN_OFF;

    const label = height.source === "altitude" ? "altitude" : "above ground";
    if (pull) {
      next.pull_up = warn("pull_up", "critical",
        "Pull up! " + Math.round(h) + " m " + label + ", descending at " + Math.round(descent) + " m/s.",
        height, descent);
    }
    if (terrain) {
      next.terrain = warn("terrain", "warning",
        "Low altitude: " + Math.round(h) + " m " + label + ".",
        height, descent);
    }
    return publish(next);
  }

  function resetTerrainWarnings() {
    previous = null;
    return publish(Object.create(null));
  }

  global.checkTerrain = checkTerrain;
  global.resetTerrainWarnings = resetTerrainWarnings;

  if (typeof module !== "undefined" && module.exports) {
    module.exports = {checkTerrain: checkTerrain, resetTerrainWarnings: resetTerrainWarnings};
  }
})(typeof window !== "undefined" ? window : globalThis);
