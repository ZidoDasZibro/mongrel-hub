/*
 * Mongrel Hub fixed-core layout for Stream Deck / OpenDeck.
 *
 * Keys 0-5 always show: flight, shields, weapons, power, warnings, map.
 * Ship-specific panels and special buttons start at key 6. The core never moves.
 * Keep CORE in sync with CORE_PANELS in modules/starter_layouts.py.
 *
 * Browser:
 *   <script src="/static/deck-core.js"><\/script>
 *   const slots = await MongrelDeckCore.fetchDeckLayout("Golem", 15);
 *
 * Stream Deck / OpenDeck plugins can name the hub explicitly:
 *   await MongrelDeckCore.fetchDeckLayout("Mantis", 15, {baseUrl: "http://mongrel-hub.local"});
 *
 * This file only describes the layout. It does not send keys or change deck profiles.
 */
(function (global) {
  "use strict";

  const CORE = Object.freeze(["flight", "shields", "weapons", "power", "warnings", "map"]);
  const DEFAULT_SLOT_COUNT = 15;
  const DATA = {
    "groups": [
        [
            "mining",
            [
                "Prospector",
                "MOLE",
                "Arrastra",
                "ROC-DS",
                "ROC",
                "Orion",
                "Golem"
            ]
        ],
        [
            "salvage",
            [
                "Vulture",
                "Reclaimer",
                "Salvation",
                "Fortune"
            ]
        ],
        [
            "towing",
            [
                "SRV"
            ]
        ],
        [
            "combat",
            [
                "Gladius",
                "Arrow",
                "Wolf",
                "F7A Hornet",
                "F7C Hornet",
                "F7A Hornet Mk II",
                "F7C Hornet Mk II",
                "Sabre",
                "Meteor",
                "Guardian",
                "Guardian MX",
                "Guardian QI",
                "F8C Lightning",
                "Talon",
                "Mantis",
                "Marauder",
                "Spirit A1"
            ]
        ],
        [
            "light",
            [
                "Razor EX",
                "Sabre Raven",
                "Sabre Raven EX"
            ]
        ],
        [
            "cargo",
            [
                "Prowler Utility",
                "Golem OX"
            ]
        ]
    ],
    "aliases": {
        "F7A Hornet": [
            "F7A"
        ],
        "F7C Hornet": [
            "F7C"
        ],
        "F7A Hornet Mk II": [
            "F7A Mk II"
        ],
        "F7C Hornet Mk II": [
            "F7C Mk II"
        ],
        "F8C Lightning": [
            "F8C"
        ],
        "Spirit A1": [
            "A1 Spirit"
        ],
        "Sabre Raven": [
            "Raven"
        ],
        "Sabre Raven EX": [
            "Raven EX"
        ]
    },
    "manufacturers": [
        "aegs",
        "anvl",
        "argo",
        "banu",
        "cnou",
        "crus",
        "drak",
        "espr",
        "gatac",
        "gatc",
        "glsn",
        "krig",
        "mira",
        "mrai",
        "misc",
        "musa",
        "mnsc",
        "orig",
        "rsi",
        "tmbl",
        "aopo",
        "xian",
        "vncl"
    ],
    "extras": {
        "mining": [
            "mining",
            "yield",
            "hold"
        ],
        "salvage": [
            "salvage",
            "hold"
        ],
        "cargo": [
            "hold"
        ],
        "towing": [
            "hold"
        ]
    },
    "specials": {
        "Mantis": [
            "qed_snare",
            "qed_dampen"
        ],
        "Sabre Raven": [
            "emp"
        ],
        "Sabre Raven EX": [
            "qed_dampen"
        ]
    }
};

  function tokens(value) {
    return value.toLowerCase()
      .replace(/(?:mk|mark)[\s_-]*(?:ii|2)(?=$|[^a-z0-9]|\d*$)/g, "mk2")
      .split(/[^a-z0-9]+/).filter(Boolean);
  }

  function matchShip(ship) {
    const normalized = ship.toLowerCase();
    const parts = tokens(ship);
    const segments = new Set();
    parts.forEach(function (token, start) {
      let joined = "";
      for (let end = start; end < Math.min(parts.length, start + 8); end++) {
        joined += parts[end];
        segments.add(joined);
      }
      for (const code of DATA.manufacturers) {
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

    let role = "default";
    let matched = null;
    let best = 0;
    for (const [candidate, names] of DATA.groups) {
      for (const name of names) {
        const aliases = Object.prototype.hasOwnProperty.call(DATA.aliases, name) ? DATA.aliases[name] : [];
        for (const alias of [name, ...aliases]) {
          const key = tokens(alias).join("");
          let found = segments.has(key);
          if (!found && (candidate === "mining" || candidate === "salvage") && alias.length > 4) {
            found = normalized.includes(alias.toLowerCase()) || normalized.replace(/ /g, "").includes(key);
          }
          if (found && key.length > best) {
            role = candidate;
            matched = name;
            best = key.length;
          }
        }
      }
    }

    if (!matched && normalized.length >= 4 && normalized !== "default") {
      const compact = parts.join("");
      for (const [candidate, names] of DATA.groups) {
        for (const name of names) {
          const key = tokens(name).join("");
          if (key.length >= 5 && compact && key.startsWith(compact)) return {role: candidate, matched: name};
        }
      }
    }
    return {role: role, matched: matched};
  }

  function own(map, key) {
    return typeof key === "string" && Object.prototype.hasOwnProperty.call(map, key) ? map[key] : [];
  }

  // Returns an array of slotCount entries: panel ids, followed by null for empty keys.
  function buildDeckLayout(shipOrStarter, slotCount) {
    const count = slotCount === undefined ? DEFAULT_SLOT_COUNT : slotCount;
    if (!Number.isInteger(count) || count < CORE.length) {
      throw new RangeError("slotCount must be an integer of at least " + CORE.length);
    }

    let extras = [];
    if (shipOrStarter && typeof shipOrStarter === "object" && !Array.isArray(shipOrStarter)) {
      if (Array.isArray(shipOrStarter.extra)) {
        extras = shipOrStarter.extra.slice();
      } else {
        extras = own(DATA.extras, shipOrStarter.role).concat(own(DATA.specials, shipOrStarter.matched));
      }
      if (Array.isArray(shipOrStarter.specials)) {
        for (const special of shipOrStarter.specials) {
          if (special && typeof special.id === "string") extras.push(special.id);
        }
      }
    } else if (typeof shipOrStarter === "string") {
      const match = matchShip(shipOrStarter.trim());
      extras = own(DATA.extras, match.role).concat(own(DATA.specials, match.matched));
    }

    const slots = new Array(count).fill(null);
    CORE.forEach(function (panel, index) { slots[index] = panel; });
    let next = CORE.length;
    for (const panel of extras) {
      if (typeof panel !== "string" || !panel || slots.includes(panel)) continue;
      if (next >= count) break;
      slots[next++] = panel;
    }
    return slots;
  }

  async function fetchDeckLayout(ship, slotCount, options) {
    const opts = options || {};
    const base = String(opts.baseUrl || "").replace(/\/+$/, "");
    const response = await global.fetch(base + "/api/layout/starter?ship=" + encodeURIComponent(ship || "default"), {
      cache: "no-store"
    });
    if (!response.ok) throw new Error("Failed to load starter layout: HTTP " + response.status);
    return buildDeckLayout(await response.json(), slotCount);
  }

  global.MongrelDeckCore = Object.freeze({CORE: CORE, buildDeckLayout: buildDeckLayout, fetchDeckLayout: fetchDeckLayout});
  if (typeof module !== "undefined" && module.exports) module.exports = global.MongrelDeckCore;
})(typeof window !== "undefined" ? window : globalThis);
