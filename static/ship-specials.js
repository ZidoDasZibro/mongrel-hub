/*
 * Mongrel Hub ship-specific button labels for the web UI and Stream Deck / OpenDeck.
 * Display metadata only: this file does not send keys, network requests, or game actions.
 * The fixed core remains: flight, shields, weapons, power, warnings, map.
 */
(function (global) {
  "use strict";

  const snare = Object.freeze({id: "qed_snare", label: "Quantum Snare"});
  const dampen = Object.freeze({id: "qed_dampen", label: "Quantum Dampen"});
  const emp = Object.freeze({id: "emp", label: "EMP"});
  const mantis = Object.freeze([snare, dampen]);
  const raven = Object.freeze([emp]);
  const ravenEX = Object.freeze([dampen]);

  const SPECIALS = Object.freeze({
    "Mantis": mantis,
    "Sabre Raven": raven,
    "Raven": raven,
    "Sabre Raven EX": ravenEX,
    "Raven EX": ravenEX
  });

  const MANUFACTURERS = ["aegs", "anvl", "argo", "banu", "cnou", "crus", "drak", "espr",
    "gatac", "gatc", "glsn", "krig", "mira", "mrai", "misc", "musa",
    "mnsc", "orig", "rsi", "tmbl", "aopo", "xian", "vncl"];

  function tokens(value) {
    return value.toLowerCase()
      .replace(/(?:mk|mark)[\s_-]*(?:ii|2)(?=$|[^a-z0-9]|\d*$)/g, "mk2")
      .split(/[^a-z0-9]+/).filter(Boolean);
  }

  // Other ships participate in matching so a more specific match cannot inherit
  // special buttons from a shorter name.
  const OTHER_SHIPS = [["Prospector", true], ["MOLE", true], ["Arrastra", true], ["ROC-DS", true], ["ROC", true], ["Orion", true], ["Golem", true], ["Vulture", true], ["Reclaimer", true], ["Salvation", true], ["Fortune", true], ["SRV", false], ["Gladius", false], ["Arrow", false], ["Wolf", false], ["F7A Hornet", false], ["F7A", false], ["F7C Hornet", false], ["F7C", false], ["F7A Hornet Mk II", false], ["F7A Mk II", false], ["F7C Hornet Mk II", false], ["F7C Mk II", false], ["Sabre", false], ["Meteor", false], ["Guardian", false], ["Guardian MX", false], ["Guardian QI", false], ["F8C Lightning", false], ["F8C", false], ["Talon", false], ["Marauder", false], ["Spirit A1", false], ["A1 Spirit", false], ["Razor EX", false], ["Prowler Utility", false], ["Golem OX", false]];

  function specialsFor(ship) {
    if (ship && typeof ship === "object") {
      if (Array.isArray(ship.specials)) {
        return ship.specials.filter(Boolean).map(function (item) {
          return {id: item.id, label: item.label};
        });
      }
      ship = ship.matched || ship.ship;
    }
    if (typeof ship !== "string") return [];

    const normalized = ship.trim().toLowerCase();
    const parts = tokens(normalized);
    const segments = new Set();
    parts.forEach(function (token, start) {
      let joined = "";
      for (let end = start; end < Math.min(parts.length, start + 8); end++) {
        joined += parts[end];
        segments.add(joined);
      }
      for (const code of MANUFACTURERS) {
        if (token.startsWith(code) && token.length > code.length) {
          joined = token.slice(code.length);
          segments.add(joined);
          for (let end = start + 1; end < Math.min(parts.length, start + 8); end++) {
            joined += parts[end];
            segments.add(joined);
          }
        }
      }
    });

    let best = 0;
    let result = [];
    for (const name of Object.keys(SPECIALS)) {
      const key = tokens(name).join("");
      if (segments.has(key) && key.length > best) {
        best = key.length;
        result = SPECIALS[name];
      }
    }
    for (const entry of OTHER_SHIPS) {
      const alias = entry[0];
      const key = tokens(alias).join("");
      let found = segments.has(key);
      if (!found && entry[1] && alias.length > 4) {
        found = normalized.includes(alias.toLowerCase()) || normalized.replace(/ /g, "").includes(key);
      }
      if (found && key.length > best) {
        best = key.length;
        result = [];
      }
    }

    if (!best && normalized.length >= 4 && normalized !== "default") {
      const compact = parts.join("");
      let match = null;
      for (const name of ["Prospector", "MOLE", "Arrastra", "ROC-DS", "ROC", "Orion", "Golem", "Vulture", "Reclaimer", "Salvation", "Fortune", "SRV", "Gladius", "Arrow", "Wolf", "F7A Hornet", "F7C Hornet", "F7A Hornet Mk II", "F7C Hornet Mk II", "Sabre", "Meteor", "Guardian", "Guardian MX", "Guardian QI", "F8C Lightning", "Talon", "Mantis", "Marauder", "Spirit A1", "Razor EX", "Sabre Raven", "Sabre Raven EX", "Prowler Utility", "Golem OX"]) {
        const key = tokens(name).join("");
        if (key.length >= 5 && compact && key.startsWith(compact)) {
          match = name;
          break;
        }
      }
      if (match && Object.prototype.hasOwnProperty.call(SPECIALS, match)) result = SPECIALS[match];
    }
    return result.map(function (item) { return {id: item.id, label: item.label}; });
  }

  global.MongrelShipSpecials = Object.freeze({SPECIALS: SPECIALS, specialsFor: specialsFor});
  if (typeof module !== "undefined" && module.exports) module.exports = global.MongrelShipSpecials;
})(typeof window !== "undefined" ? window : globalThis);
