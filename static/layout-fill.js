/*
 * Apply a Mongrel Hub panel layout.
 * applyLayout(["hologram", "telemetry", ...]) or applyLayout({panels: [...]})
 * resetLayout() restores the original tabbed dashboard.
 */
(function (global) {
  "use strict";

  const PANEL_IDS = ["hologram", "telemetry", "velocity", "fleet", "mining", "inventory", "map", "org"];
  let container = null;
  let entries = null;
  let current = [];
  let styled = new Map();

  function saveStyle(el, prop, value) {
    if (!styled.has(el)) styled.set(el, new Map());
    const props = styled.get(el);
    if (!props.has(prop)) {
      props.set(prop, {
        value: el.style.getPropertyValue(prop),
        priority: el.style.getPropertyPriority(prop)
      });
    }
    el.style.setProperty(prop, value, "important");
  }

  function q(selector) {
    return document.querySelector(selector);
  }

  function closestPanel(selector) {
    const el = q(selector);
    return el ? el.closest(".panel") : null;
  }

  function collect() {
    const found = new Map();
    const used = new Set();

    function add(id, elements) {
      const list = elements.filter(el => el && !used.has(el));
      for (const el of list) used.add(el);
      if (list.length) found.set(id, list);
    }

    // Pages may mark their own panels with data-panel.
    const explicit = Array.from(document.querySelectorAll("[data-panel]"));
    if (explicit.length) {
      for (const el of explicit) {
        const id = el.getAttribute("data-panel");
        if (!id) continue;
        if (!found.has(id)) found.set(id, []);
        found.get(id).push(el);
      }
      return {found, explicit: true};
    }

    add("hologram", [q("#flight .mh-home") || q("#flight .ship-hologram")]);
    add("velocity", [closestPanel("#flight #speed")]);
    const flightPanels = Array.from(document.querySelectorAll("#flight .mh-dashboard > .panel, #flight .cockpit .panels > .panel"));
    const fleetPart = closestPanel("#flight #mh-fleet");
    add("telemetry", flightPanels.filter(el => el !== fleetPart && !used.has(el)));
    if (fleetPart) add("fleet", [fleetPart]);

    // Remaining panels live on their own tabs.
    for (const id of ["fleet", "mining", "inventory", "map", "org"]) {
      const section = document.getElementById(id);
      if (!section || !section.classList.contains("tab")) continue;
      const children = Array.from(section.children);
      for (const child of children) {
        // Skip the empty fleet hologram slot; the hologram itself can move there
        // when the Fleet tab is selected.
        if (child.classList.contains("mh-holo-slot")) continue;
        if (used.has(child)) continue;
        used.add(child);
        if (!found.has(id)) found.set(id, []);
        found.get(id).push(child);
      }
    }
    return {found, explicit: false};
  }

  function gcd(a, b) {
    while (b) { const t = a % b; a = b; b = t; }
    return a;
  }

  function visibleElements() {
    const result = [];
    for (const id of current) {
      const list = entries && entries.get(id);
      if (list) result.push(...list.map(item => item.el));
    }
    return result;
  }

  function renderGrid(grid, elements) {
    const width = grid.getBoundingClientRect().width || grid.clientWidth || global.innerWidth || 1200;
    const gap = 16;
    let columns = Math.max(1, Math.min(4, Math.floor((width + gap) / (320 + gap))));
    if (elements.length <= 1 || width <= 700) columns = 1;
    else columns = Math.min(columns, elements.length);

    // Use four columns for four panels when there is room, otherwise two.
    if (elements.length === 4 && columns === 3) columns = 2;

    const remainder = elements.length % columns;
    const firstLast = elements.length - remainder;
    let tracks = columns;
    if (remainder) tracks = columns * remainder / gcd(columns, remainder);

    saveStyle(grid, "display", "grid");
    saveStyle(grid, "grid-template-columns", "repeat(" + tracks + ", minmax(0, 1fr))");
    saveStyle(grid, "gap", "1rem");
    saveStyle(grid, "width", "100%");

    elements.forEach((el, index) => {
      const last = remainder && index >= firstLast;
      const span = last ? tracks / remainder : tracks / columns;
      saveStyle(el, "grid-column", "span " + span);
      saveStyle(el, "min-width", "0");
      saveStyle(el, "margin-top", "0");
    });
  }

  function nestedPanels() {
    if (!entries) return;
    for (const list of entries.values()) {
      for (const {el} of list) {
        if (el.classList.contains("panels")) {
          const panels = Array.from(el.children).filter(child => !child.hidden);
          saveStyle(el, "display", "grid");
          saveStyle(el, "grid-template-columns", "repeat(auto-fit, minmax(min(260px, 100%), 1fr))");
          for (const panel of panels) {
            if (panel.classList.contains("large")) saveStyle(panel, "grid-column", "1 / -1");
          }
        }
      }
    }
  }

  function render() {
    if (!entries) return;
    const visible = visibleElements();
    const grids = new Map();
    for (const list of entries.values()) {
      for (const item of list) {
        const el = item.el;
        const parent = el.parentElement;
        if (parent && !grids.has(parent)) grids.set(parent, []);
      }
    }
    for (const el of visible) {
      if (grids.has(el.parentElement)) grids.get(el.parentElement).push(el);
    }
    for (const [grid, elements] of grids) renderGrid(grid, elements);
    nestedPanels();
  }

  function initialize() {
    const {found, explicit} = collect();
    entries = new Map();
    const host = q("#flight") || q("main");
    if (!explicit && host) {
      container = document.createElement("div");
      container.id = "layout-fill";
      container.className = "layout-fill";
      const status = host.querySelector(":scope > .mh-status");
      if (status) status.after(container);
      else host.prepend(container);
    }
    for (const [id, elements] of found) {
      entries.set(id, elements.map(el => {
        const marker = document.createComment("layout-fill:" + id);
        el.parentNode.insertBefore(marker, el);
        return {el, marker};
      }));
    }
    if (!explicit && host) {
      for (const selector of [".cockpit", ".mh-dashboard"]) {
        host.querySelectorAll(selector).forEach(el => saveStyle(el, "display", "none"));
      }
    }
  }

  function applyLayout(panels) {
    if (panels && !Array.isArray(panels) && Array.isArray(panels.panels)) panels = panels.panels;
    if (!Array.isArray(panels)) throw new TypeError("applyLayout expects a list of panel ids");

    const requested = [];
    for (const panel of panels) {
      let id = panel;
      if (panel && typeof panel === "object") {
        if (panel.visible === false || panel.hidden === true) continue;
        id = panel.id || panel.name;
      }
      if (typeof id !== "string") continue;
      id = id.trim().toLowerCase();
      if (id && !requested.includes(id)) requested.push(id);
    }

    if (!entries) initialize();

    // Inventory is created dynamically by ship-hologram.js.
    current = requested.filter(id => entries.has(id));
    const visible = new Set(current);

    for (const [id, list] of entries) {
      for (const {el} of list) {
        if (visible.has(id)) {
          if (container) container.appendChild(el);
          saveStyle(el, "display", el.classList.contains("panels") ? "grid" : "block");
        } else {
          saveStyle(el, "display", "none");
        }
      }
    }

    // Preserve the requested order in explicit grids as well.
    if (!container) {
      const parents = new Set();
      for (const el of visibleElements()) parents.add(el.parentElement);
      for (const parent of parents) {
        for (const el of visibleElements()) {
          if (el.parentElement === parent) parent.appendChild(el);
        }
      }
    }

    if (container) container.style.display = visibleElements().length ? "grid" : "none";
    render();
    global.dispatchEvent(new Event("resize"));
    return {
      visible: current.slice(),
      missing: requested.filter(id => !entries.has(id))
    };
  }

  function resetLayout() {
    if (!entries) return;
    for (const [el, props] of styled) {
      for (const [prop, original] of props) {
        if (original.value) el.style.setProperty(prop, original.value, original.priority);
        else el.style.removeProperty(prop);
      }
    }
    for (const list of entries.values()) {
      for (const {el, marker} of list) {
        if (marker.parentNode) {
          marker.parentNode.insertBefore(el, marker);
          marker.remove();
        }
      }
    }
    if (container) container.remove();
    container = null;
    entries = null;
    current = [];
    styled = new Map();
  }

  global.addEventListener("resize", function (event) {
    // Ignore the synthetic event dispatched by applyLayout; render already ran.
    if (entries && event.isTrusted) render();
  });

  global.applyLayout = applyLayout;
  global.resetLayout = resetLayout;
})(window);
