// Mongrel Hub web hologram. Dependency-free Canvas 2D renderer.
(() => {
  "use strict";
  const root = document.querySelector("#flight .ship-hologram");
  if (!root) return;
  const $ = id => document.getElementById(id);
  const obj = v => v && typeof v === "object" && !Array.isArray(v) ? v : {};
  const arr = v => Array.isArray(v) ? v : [];
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  function num(v) {
    if (v == null || v === "" || typeof v === "boolean") return null;
    if (typeof v === "object") {
      if (v.fraction != null) return num(v.fraction) == null ? null : num(v.fraction) * 100;
      return num(v.current ?? v.value);
    }
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
  }
  const pct = v => { const n = num(v); return n == null ? null : clamp(n, 0, 100); };
  const fmt = (v, digits = 0, suffix = "") => { const n = num(v); return n == null ? "—" : n.toFixed(digits) + suffix; };
  const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const label = v => String(v ?? "").replace(/_/g, " ");
  const text = (el, v) => { if (el && el.textContent !== String(v)) el.textContent = String(v); };
  const html = (el, v) => { if (el && el._mhHtml !== v) { el.innerHTML = v; el._mhHtml = v; } };
  const C = {
    cyan:[95,216,245], amber:[255,182,63], red:[255,76,95],
    destroyed:[143,36,53], gray:[143,170,181], white:[235,250,255]
  };
  const mix = (a,b,t) => a.map((v,i) => Math.round(v + (b[i]-v)*t));
  const rgba = (c,a=1) => "rgba(" + c[0] + "," + c[1] + "," + c[2] + "," + clamp(a,0,1).toFixed(3) + ")";
  function severity(v) {
    if (v == null) return "unknown";
    if (v <= 0) return "destroyed";
    if (v < 30) return "critical";
    if (v < 75) return "caution";
    return "nominal";
  }
  function sevColor(s) {
    return ({nominal:C.cyan,caution:C.amber,critical:C.red,destroyed:C.destroyed})[s] || C.gray;
  }
  function shieldColor(v) {
    if (v == null) return C.gray;
    if (v >= 75) return C.cyan;
    if (v >= 50) return mix(C.amber,C.cyan,(v-50)/25);
    if (v >= 25) return mix(C.red,C.amber,(v-25)/25);
    return C.red;
  }
  function hullColor(v) {
    if (v == null) return C.cyan;
    const s = severity(v);
    return s === "caution" && v >= 50 ? mix(C.amber,C.cyan,(v-50)/25*.45) : sevColor(s);
  }
  const problem = e => ["caution","critical","destroyed"].includes(e.severity);
  const on = v => v === true || (typeof v === "number" && v > 0) ||
    (typeof v === "string" && ["true","on","online","active","enabled","deployed","down","1"].includes(v.toLowerCase()));
  const powerText = v => v == null ? "—" : typeof v === "number" ? fmt(v,0,"%") : on(v) ? "ONLINE" : "OFFLINE";
  const str = v => typeof v === "string" ? v.trim() : "";
  const shipId = s => str(s.class_name) || str(s.name) || str(s.display_name) || "";
  const pretty = s => s ? label(s) : "No active ship";

  function normalizeDamage(ship) {
    const d = obj(ship.damage);
    const hull = pct(d.hull ?? ship.hull);
    let shields = arr(d.shield_faces).map((f,i) => ({
      direction: String(obj(f).direction || ("FACE " + (i+1))).toUpperCase().replace("BACK","REAR"),
      value: pct(obj(f).value)
    }));
    if (!shields.length) {
      const f = ship.shield_faces;
      if (Array.isArray(f) && f.length) {
        const names = f.length === 1 ? ["ALL"] : f.length === 2 ? ["FRONT","REAR"] : ["FRONT","REAR","LEFT","RIGHT","TOP","BOTTOM"];
        shields = f.map((v,i) => ({direction:names[i] || ("FACE "+(i+1)),value:pct(v)}));
      } else if (f && typeof f === "object" && Object.keys(f).length) {
        shields = Object.entries(f).map(([k,v]) => ({direction:k.toUpperCase(),value:pct(v && typeof v === "object" ? (v.percent ?? v.value ?? v.level) : v)}));
      } else {
        for (const k of ["front","rear","left","right","top","bottom"]) {
          const v = pct(ship["shield_"+k]);
          if (v != null) shields.push({direction:k.toUpperCase(),value:v});
        }
      }
    }
    const known = shields.filter(s => s.value != null);
    const overall = pct(d.shield_level ?? ship.shields) ??
      (known.length ? known.reduce((a,s)=>a+s.value,0)/known.length : null);
    const systems = Object.entries(obj(d.annunciators)).filter(([,a]) => a && a.state != null && a.state !== "UNSPECIFIED")
      .map(([id,a]) => ({id,label:String(a.label || id),status:label(a.state),severity:String(a.severity || "unknown"),flashing:!!a.flashing}));
    for (const a of arr(d.alerts)) {
      if (!a || typeof a !== "object") continue;
      const id = String(a.id || a.label || "alert");
      if (!systems.some(s => s.id === id)) systems.push({id,label:String(a.label || id),status:label(a.state || a.severity || "WARNING"),severity:String(a.severity || "caution"),flashing:!!a.flashing});
    }
    const parts = arr(d.parts ?? ship.parts).filter(p => p && (p.id ?? p.name) != null && num(p.health) != null).map(p => {
      const h = pct(p.health), dead = !!p.destroyed || h <= 0;
      return {id:String(p.id ?? p.name).toLowerCase().replace(/[ -]/g,"_"),label:label(p.name ?? p.id),status:dead ? "DESTROYED" : fmt(h,0,"%"),severity:dead ? "destroyed" : severity(h),flashing:false};
    });
    return {hull,shields,overall,systems,parts,power:obj(d.power),weapons:arr(d.weapons),raw:d};
  }
  function face(d, direction) {
    const direct = d.shields.find(s => s.direction === direction);
    if (direct) return direct.value;
    const all = d.shields.find(s => s.direction === "ALL");
    if (all) return all.value;
    if (d.shields.length === 2 && d.shields.every(s => s.direction === "FRONT" || s.direction === "REAR")) return d.overall;
    return d.shields.length ? null : d.overall;
  }
  function simulation(ship, mode) {
    const dead = mode === "destroyed", damaged = mode !== "healthy";
    const hull = dead ? 0 : damaged ? 46 : 100;
    const values = dead ? [0,0,0,0] : damaged ? [100,55,18,0] : [100,100,100,100];
    const names = {pwr:"Power",wpn:"Weapons",thr:"Thrusters",shld:"Shields",cool:"Cooling",qdrv:"Quantum drive",radr:"Radar",hit:"Projectile hit"};
    const annunciators = {};
    for (const [id,name] of Object.entries(names)) {
      let sev = "nominal", state = "NOMINAL";
      if (damaged && ["thr","shld"].includes(id)) { sev="critical"; state="MAJOR_FLASHING"; }
      else if (damaged && ["cool","hit"].includes(id)) { sev="caution"; state="MINOR_ON"; }
      if (dead) { sev="critical"; state="MAJOR_ON"; }
      annunciators[id] = {label:name,state,severity:sev,flashing:state.endsWith("FLASHING")};
    }
    return {...ship,hull,shields:values.reduce((a,b)=>a+b,0)/4,power:!dead,engines:!dead,damage:{
      hull,per_part_available:false,shield_level:values.reduce((a,b)=>a+b,0)/4,
      shield_faces:["FRONT","REAR","LEFT","RIGHT"].map((direction,index)=>({index,direction,value:values[index]})),
      annunciators,alerts:[],power:{powerplants:!dead,engines:!dead,coolers:!dead,shield_generators:!dead,weapons:!dead},
      weapons:[{name:"Preview weapon",is_powered:!dead,ready_to_fire:!dead}]
    }};
  }

  function prepare(data) {
    if (!data || !Array.isArray(data.vertices) || !Array.isArray(data.faces) || !data.vertices.length || !data.faces.length)
      throw new Error("Invalid ship mesh");
    const valid = v => Array.isArray(v) && v.length >= 3 && v.slice(0,3).every(n => typeof n === "number" && Number.isFinite(n));
    if (!data.vertices.every(valid)) throw new Error("Invalid ship vertices");
    const min=[Infinity,Infinity,Infinity], max=[-Infinity,-Infinity,-Infinity];
    for (const v of data.vertices) for(let i=0;i<3;i++){min[i]=Math.min(min[i],v[i]);max[i]=Math.max(max[i],v[i]);}
    const size=Math.max(...max.map((v,i)=>v-min[i]));
    if (!(size>0)) throw new Error("Empty ship mesh");
    const center=min.map((v,i)=>(v+max[i])/2), k=3.6/size;
    const norm=v=>v.slice(0,3).map((n,i)=>(n-center[i])*k);
    const vertices=data.vertices.map(norm);
    const faces=[];
    for(const f of data.faces) {
      const ids=Array.isArray(f)?f:f && f.indices;
      if(!Array.isArray(ids)||ids.length<3||!ids.every(i=>Number.isInteger(i)&&i>=0&&i<vertices.length)) continue;
      for(let j=1;j<ids.length-1;j++) {
        const a=ids[0],b=ids[j],c=ids[j+1];
        faces.push({a,b,c,part:String(f.part || "hull").toLowerCase(),x:(vertices[a][0]+vertices[b][0]+vertices[c][0])/3,z:(vertices[a][2]+vertices[b][2]+vertices[c][2])/3});
      }
    }
    if(!faces.length) throw new Error("Empty ship faces");
    const extent=max.map((v,i)=>(v-min[i])*k/2);
    const engines=arr(data.engines).filter(valid).map(norm);
    return {vertices,faces,extent,engines,engineRadius:Math.max(.025,(num(data.engine_radius)||.065)*k),
      rightX:data.right_x === 1 ? 1 : -1,name:str(data.model_name),source:str(data.source),match:str(data.match),
      rx:new Float32Array(vertices.length),ry:new Float32Array(vertices.length),rz:new Float32Array(vertices.length),
      px:new Float32Array(vertices.length),py:new Float32Array(vertices.length)};
  }
  function procedural() {
    const vertices=[],faces=[];
    const tri=(a,b,c,part="hull")=>{const n=vertices.length;vertices.push(a,b,c);faces.push({indices:[n,n+1,n+2],part});};
    const nose=[0,0,1.8],tail=[0,0,-1.5],top=[0,.4,.1],bottom=[0,-.3,0],l=[.48,0,-.3],r=[-.48,0,-.3];
    const ring=[top,l,bottom,r];
    for(let i=0;i<4;i++){tri(nose,ring[i],ring[(i+1)%4]);tri(tail,ring[(i+1)%4],ring[i]);}
    for(const s of [-1,1]) {
      tri([s*.3,0,.65],[s*1.65,-.05,-.85],[s*.4,0,-1.1]);
      tri([s*1.65,-.05,-.85],[s*1.25,-.08,-1.35],[s*.4,0,-1.1]);
      const a=[s*.55,.12,-.3],b=[s*1.05,.12,-.3],c=[s*1.05,-.22,-.3],d=[s*.55,-.22,-.3];
      const back=p=>[p[0],p[1],-1.65];
      const q=[a,b,c,d];
      for(let i=0;i<4;i++){const p=q[i],n=q[(i+1)%4];tri(p,n,back(n),"engine");tri(p,back(n),back(p),"engine");}
      tri(back(a),back(b),back(c),"engine");tri(back(a),back(c),back(d),"engine");
    }
    tri([0,.42,.95],[.25,.23,.05],[-.25,.23,.05],"canopy");
    tri([0,.42,.95],[0,.43,-.25],[.25,.23,.05],"canopy");
    tri([0,.42,.95],[-.25,.23,.05],[0,.43,-.25],"canopy");
    return prepare({vertices,faces,engines:[[.8,-.05,-1.65],[-.8,-.05,-1.65]],engine_radius:.13,right_x:-1});
  }
  const fallback=procedural();

  const previews = {
    MISC_Razor_EX:"MISC Razor EX",ESPR_Prowler_Utility:"Esperia Prowler",ANVL_Hornet_F7A_Mk2:"Anvil Hornet F7A Mk II",
    DRAK_Cutlass_Black:"Drake Cutlass Black",RSI_Constellation_Andromeda:"RSI Constellation Andromeda",
    ANVL_Arrow:"Anvil Arrow",ANVL_Vanguard:"Anvil Vanguard",ANVL_Valkyrie:"Anvil Valkyrie",
    DRAK_Caterpillar:"Drake Caterpillar",MISC_Prospector:"MISC Prospector",RSI_Polaris:"RSI Polaris"
  };
  const reduced=window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)");
  const legacy=document.createElement("div");
  legacy.hidden=true;
  while(root.firstChild)legacy.append(root.firstChild);
  root.after(legacy);
  root.classList.add("mh-holo");
  root.innerHTML = 
    '<div class="mh-head"><div class="mh-title"><div class="mh-kicker">/// SHIP HOLOGRAM</div><h2 id="mh-title">No active ship</h2><div id="mh-model" class="mh-muted"></div></div>' +
    '<div class="mh-head-actions"><select id="mh-preview" aria-label="Choose ship hologram"><option value="">Follow live ship</option>' +
    Object.entries(previews).map(([k,v])=>'<option value="'+k+'">'+v+'</option>').join("") +
    '<option value="__custom">Other ship…</option></select><button type="button" id="mh-reload" title="Reload ship model" aria-label="Reload ship model">↻</button></div></div>' +
    '<form id="mh-custom" class="mh-custom" hidden><input id="mh-custom-name" maxlength="160" placeholder="Ship name or class, e.g. DRAK_Cutlass_Black" aria-label="Ship name" required><button type="submit">Show</button></form>' +
    '<div id="mh-banner" class="mh-banner" role="status" aria-live="polite">Live Data</div>' +
    '<div class="mh-stage"><canvas id="mh-canvas" tabindex="0" aria-label="Interactive 3D ship hologram. Drag to rotate, scroll or pinch to zoom. Arrow keys rotate, plus and minus zoom, Home resets."></canvas>' +
    '<div class="mh-overlay" id="mh-overlay"></div><div class="mh-hint">Drag to rotate · Scroll / pinch to zoom</div></div>' +
    '<div class="mh-controls"><button type="button" id="mh-orbit" aria-pressed="true">Auto-orbit</button><button type="button" id="mh-shield-toggle" aria-pressed="true">Shields</button>' +
    '<button type="button" id="mh-wire" aria-pressed="false">Wireframe</button><button type="button" id="mh-out" aria-label="Zoom out">−</button><span id="mh-zoom">100%</span><button type="button" id="mh-in" aria-label="Zoom in">+</button>' +
    '<button type="button" id="mh-reset">Reset view</button><button type="button" id="mh-test" class="mh-test">TEST DAMAGE</button></div>' +
    '<div class="mh-shields" id="mh-shields"></div><div class="mh-badges" id="mh-badges" aria-label="Subsystem warnings"></div>' +
    '<details id="mh-breakdown"><summary>Damage Breakdown <span id="mh-summary"></span></summary><div id="mh-details"></div></details>';

  const canvas=$("mh-canvas"),ctx=canvas.getContext("2d",{alpha:false});
  if(!ctx) return;
  let telemetry={},live=false,preview="",custom="",mode="live";
  let mesh=fallback,loadedName=null,token=0,controller=null,retryTimer=null;
  const cache=new Map();
  const modes=["live","healthy","damaged","destroyed"];
  const modeNames={live:"Live Data",healthy:"Simulated Healthy",damaged:"Simulated Damaged",destroyed:"Simulated Destroyed"};
  let yaw=-.72,pitch=.43,zoom=1,auto=!(reduced && reduced.matches),showShields=true,wire=false;
  let width=1,height=1,dpr=1,timer=0,raf=0,last=0,time=0,visible=true,dirty=true;
  let displayShip={},damage=normalizeDamage({}),modelStatus="";
  let slowFrames=0,frameInterval=1000/30;
  const pointers=new Map();
  let pinchDistance=0;

  function selection() {
    const actual=shipId(obj(telemetry.ship));
    if(preview==="__custom" && custom) return {name:custom,kind:"preview"};
    if(preview && preview!=="__custom") return {name:preview,kind:"preview"};
    if(actual) return {name:actual,kind:"live"};
    if(mode!=="live") return {name:"MISC_Razor_EX",kind:"sample"};
    return {name:"",kind:"none"};
  }
  function remember(name,m) {
    cache.delete(name);cache.set(name,m);
    while(cache.size>12) cache.delete(cache.keys().next().value);
  }
  function setModelStatus(s){modelStatus=s;text($("mh-model"),s);}
  function load(name,force=false) {
    if(!force && name===loadedName) return;
    loadedName=name;
    const current=++token;
    if(controller) controller.abort();
    clearTimeout(retryTimer);
    mesh=fallback;dirty=true;
    if(!name){setModelStatus("Procedural preview · board a ship or choose a model");wake();return;}
    if(!force && cache.has(name)){mesh=cache.get(name);remember(name,mesh);readyStatus();wake();return;}
    setModelStatus("Loading ship model… · procedural preview");
    let attempts=0;
    const ctl=new AbortController();controller=ctl;
    async function fetchMesh() {
      if(current!==token)return;
      try {
        const response=await fetch("/api/hologram/mesh/"+encodeURIComponent(name),{signal:ctl.signal,credentials:"same-origin"});
        if(current!==token)return;
        if(response.status===202) {
          attempts++;
          if(attempts<=120){retryTimer=setTimeout(fetchMesh,attempts<10?1000:2000);return;}
          throw new Error("Model loading timed out");
        }
        if(!response.ok)throw new Error("Model unavailable");
        const data=await response.json();
        if(current!==token)return;
        if(data.status==="pending") {
          attempts++;
          if(attempts<=120){retryTimer=setTimeout(fetchMesh,1000);return;}
          throw new Error("Model loading timed out");
        }
        const parsed=prepare(data);
        remember(name,parsed);mesh=parsed;readyStatus();dirty=true;wake();
      } catch(e) {
        if(current!==token || e.name==="AbortError")return;
        mesh=fallback;setModelStatus("Model unavailable · procedural preview");dirty=true;wake();
        const delay=attempts<3?3000:125000;
        attempts++;
        retryTimer=setTimeout(()=>{if(current===token)fetchMesh();},delay);
      }
    }
    fetchMesh();wake();
  }
  function readyStatus() {
    setModelStatus((mesh.name || pretty(loadedName))+" · "+mesh.faces.length.toLocaleString()+" triangles · "+(mesh.source || "Ship model")+(mesh.match && mesh.match!=="exact"?" · "+label(mesh.match)+" match":""));
    refreshTitle();
  }
  function refreshTitle() {
    const sel=selection(),s=obj(telemetry.ship);
    let title=sel.kind==="live" ? (str(s.display_name)||mesh.name||pretty(sel.name)) : (previews[sel.name]||mesh.name||pretty(sel.name));
    if(sel.kind==="none")title="No active ship";
    text($("mh-title"),title);
  }

  function row(name,value,color) {
    return '<div class="mh-row"><span>'+esc(name)+'</span><strong'+(color?' style="color:'+rgba(color)+'"':'')+'>'+esc(value)+'</strong></div>';
  }
  function bar(name,value,suffix="%") {
    const v=pct(value),c=v==null?C.gray:shieldColor(v);
    return '<div class="mh-bar"><div class="mh-row"><span>'+esc(name)+'</span><strong style="color:'+rgba(c)+'">'+fmt(v,0,suffix)+'</strong></div><div class="mh-track"><i style="width:'+(v||0)+'%;background:'+rgba(c)+'"></i></div></div>';
  }
  function warnings(d) {
    const list=[...d.parts.filter(problem),...d.systems.filter(problem)];
    if(d.hull!=null && d.hull<=0)list.unshift({id:"hull",label:"Hull",status:"DESTROYED",severity:"destroyed",flashing:true});
    return list;
  }
  function updateHologram() {
    const sel=selection(),s=obj(telemetry.ship);
    load(sel.name);
    const other=sel.kind==="preview" && sel.name!==shipId(s);
    displayShip=mode!=="live"?simulation(s,mode):other?{}:s;
    damage=normalizeDamage(displayShip);
    refreshTitle();
    let banner=modeNames[mode];
    if(mode!=="live")banner+=" · Preview only — live telemetry is unchanged";
    else if(other)banner="Ship model preview · damage is not shown for a different ship";
    else if(!live)banner="Live Data · telemetry unavailable or stale";
    else if(!shipId(s))banner="Live Data · no active ship — use TEST DAMAGE to preview";
    else banner="Live Data · "+(str(s.manufacturer)?str(s.manufacturer)+" · ":"")+"tracking current ship";
    text($("mh-banner"),banner);
    $("mh-banner").className="mh-banner"+(mode!=="live"?" simulated":"");
    text($("mh-test"),mode==="live"?"TEST DAMAGE":"TEST DAMAGE · "+modeNames[mode]);
    $("mh-test").setAttribute("aria-pressed",String(mode!=="live"));
    const hs=severity(damage.hull);
    html($("mh-overlay"),'<span style="color:'+rgba(damage.hull==null?C.gray:hullColor(damage.hull))+'">HULL <b>'+fmt(damage.hull,0,"%")+'</b> '+esc(hs==="unknown"?"":hs.toUpperCase())+'</span><span>SHIELD <b>'+fmt(damage.overall,0,"%")+'</b></span>');
    const faces=damage.shields.length?damage.shields:["FRONT","REAR","LEFT","RIGHT"].map(direction=>({direction,value:damage.overall}));
    html($("mh-shields"),faces.map(f=>bar(f.direction,f.value)).join(""));
    const ws=warnings(damage);
    html($("mh-badges"),ws.length?ws.map(w=>'<button type="button" class="mh-warning" data-system="'+esc(w.id)+'" style="--wc:'+rgba(w.severity==="destroyed"?C.red:sevColor(w.severity))+'">'+esc(w.label)+' · '+esc(w.status)+'</button>').join(""):
      '<span class="mh-muted">'+(damage.hull!=null||damage.systems.length?"No subsystem warnings":"No ship damage data")+'</span>');
    text($("mh-summary"),"— "+modeNames[mode]+" · "+ws.length+" warning"+(ws.length===1?"":"s"));
    if($("mh-breakdown").open)renderDetails();
    dirty=true;wake();
  }
  function renderDetails() {
    const d=damage,r=d.raw;
    const section=(title,body)=>'<section class="mh-detail"><h4>'+esc(title)+'</h4>'+body+'</section>';
    let out=section("Integrity",bar("Hull",d.hull)+bar("Overall shields",d.overall)+d.shields.map(f=>row(f.direction,fmt(f.value,1,"%"),shieldColor(f.value))).join(""));
    out+=section("Subsystems",d.systems.length?d.systems.map(s=>row(s.label,s.status,s.severity==="destroyed"?C.red:sevColor(s.severity))).join(""):'<p class="mh-muted">No subsystem data</p>');
    out+=section("Power distribution",Object.keys(d.power).length?Object.entries(d.power).map(([k,v])=>row(label(k),powerText(v))).join(""):'<p class="mh-muted">No power data</p>');
    out+=section("Weapons",d.weapons.length?d.weapons.map((w,i)=>{w=obj(w);return row(w.name||("Weapon "+(i+1)),w.is_powered===false?"UNPOWERED":w.ready_to_fire===true?"READY":w.is_powered===true?"POWERED / NOT READY":"UNKNOWN");}).join(""):'<p class="mh-muted">No weapon data</p>');
    if(d.parts.length)out+=section("Reported parts",d.parts.map(p=>row(p.label,p.status,sevColor(p.severity))).join(""));
    let extra="";
    if(r.boost){const b=obj(r.boost);extra+=row("Boost",b.engaged==null?"—":b.engaged?"Engaged":"Inactive")+row("Boost reserve",fmt(b.reserves,0,"%"))+row("Boost output",fmt(b.output,0,"%"));if(b.critical)extra+=row("Boost warning","CRITICAL",C.red);}
    for(const [k,v] of Object.entries(obj(r.flight_state)))extra+=row(label(k),v==null?"—":label(v));
    for(const [k,v] of Object.entries(obj(r.doors)))extra+=row("Doors "+label(k),v==null?"—":label(v));
    if(extra)out+=section("Additional systems",extra);
    out+='<p class="mh-muted mh-detail-note">'+(r.per_part_available?"Reported part damage is shown where available.":"Subsystem markers are schematic. Star Citizen telemetry reports overall hull health, not individual wing or panel damage.")+'</p>';
    html($("mh-details"),out);
  }

  // Additional live dashboard panels. Existing controls and tabs remain intact.
  const flight=$("flight"),cockpit=flight.querySelector(".cockpit");
  const side=cockpit.querySelector(".panels");
  side.classList.add("mh-side");
  const statusBar=document.createElement("div");
  statusBar.className="mh-status";
  statusBar.innerHTML='<div id="mh-status"></div>';
  flight.prepend(statusBar);
  const dashboard=document.createElement("div");
  dashboard.className="mh-dashboard";
  dashboard.innerHTML='<div class="panel"><h3>Ship Systems</h3><div id="mh-systems"></div></div>'+
    '<div class="panel"><h3>Player Vitals</h3><div id="mh-vitals"></div></div>'+
    '<div class="panel"><h3>Fleet &amp; Party</h3><div id="mh-fleet"></div><div class="mh-links"><a href="/hologram/fleet" target="_blank" rel="noopener">Party Fleet</a><a href="/hologram/onfoot" target="_blank" rel="noopener">On-Foot Hologram</a></div></div>';
  flight.append(dashboard);
  const hud=document.createElement("div");hud.className="panel";
  hud.innerHTML='<h3>Flight HUD</h3><div id="mh-hud"></div>';
  side.append(hud);

  const foot=$("onfoot");
  const footPanel=document.createElement("div");footPanel.className="panel";
  footPanel.innerHTML='<h3>Environment &amp; Supplies</h3><div id="mh-foot"></div><div class="mh-links"><a href="/hologram/onfoot" target="_blank" rel="noopener">Open On-Foot Hologram</a></div>';
  foot.querySelector(".panels").append(footPanel);
  const fleet=$("fleet");
  const fleetPanel=document.createElement("div");fleetPanel.className="panel mh-fleet-panel";
  fleetPanel.innerHTML='<h3>Current Ship &amp; Shared Fleet</h3><div id="mh-fleet-detail"></div>';
  fleet.prepend(fleetPanel);

  const inventoryTab=document.createElement("button");
  inventoryTab.type="button";inventoryTab.dataset.tab="inventory";inventoryTab.textContent="Inventory";
  $("tabs").append(inventoryTab);
  const inventory=document.createElement("section");inventory.id="inventory";inventory.className="tab";
  inventory.innerHTML='<div class="panels"><div class="panel large"><h3>Organization Inventory</h3><form id="mh-inv-form" class="mh-search"><input id="mh-inv-query" type="search" placeholder="Search inventory…" aria-label="Search inventory"><button type="submit">Search</button></form><div id="mh-inventory">Open this tab to load inventory.</div></div><div class="panel" id="scanner-panel"><h3>Inventory Scanner</h3><p class="note" id="scanner-status">Checking…</p><p class="note" id="scanner-hint"></p><div class="scanner-buttons" style="display:flex;gap:0.6rem;flex-wrap:wrap;margin:0.75rem 0"><button type="button" id="scan-assets" class="scanner-big">Scan Assets</button><button type="button" id="scan-hover" class="scanner-big">Start Hover-Watch</button><button type="button" id="scan-stop" class="scanner-big scanner-stop">Stop &amp; Save</button></div><div id="scanner-live" class="scanner-live"><div><span class="muted">Items seen</span> <strong id="scanner-count">0</strong></div><div><span class="muted">Last item</span> <strong id="scanner-last">—</strong></div></div><div class="scanner-instructions small" style="margin-top:0.6rem"><p class="note"><strong>Assets:</strong> Open mobiGlas → Assets with the left item list visible, then click <em>Scan Assets</em>. One capture, saved locally only.</p><p class="note"><strong>Hover-Watch:</strong> Click <em>Start Hover-Watch</em>, open Local Inventory in Star Citizen and hover over each item slowly. Nothing is clicked or moved for you. Click <em>Stop &amp; Save</em> when done.</p></div><p class="note">Assets scans stay local. Local inventory scans push to the central hub only if you opt in.</p><div id="scanner-result" class="note"></div><ul id="scanner-items" class="scanner-items"></ul></div></div>';
  document.querySelector("main").append(inventory);
  function activate(tab) {
    const target=$(tab);
    if(!target || !target.classList.contains("tab"))return;
    document.querySelectorAll("#tabs button").forEach(b=>b.classList.toggle("active",b.dataset.tab===tab));
    document.querySelectorAll(".tab").forEach(t=>t.classList.toggle("active",t===target));
    syncTab();
  }
  inventoryTab.addEventListener("click",()=>activate("inventory"));

  // Move a single renderer between views to avoid duplicate animation loops.
  const fleetSlot=document.createElement("div");fleetSlot.className="mh-holo-slot";fleet.prepend(fleetSlot);
  const home=document.createElement("div");home.className="mh-home";
  cockpit.insertBefore(home,root);home.append(root);
  function syncTab() {
    const inFleet=fleet.classList.contains("active");
    const parent=inFleet?fleetSlot:home;
    if(root.parentElement!==parent)parent.append(root);
    resize();wake();
    if(inventory.classList.contains("active"))loadInventory();
    if(inFleet)loadFleetStatus();
  }
  const tabObserver=new MutationObserver(syncTab);
  document.querySelectorAll("main > .tab").forEach(t=>tabObserver.observe(t,{attributes:true,attributeFilter:["class"]}));

  let fleetData=null,fleetError=false,streamer=false;
  async function getJSON(url) {
    const ctl=new AbortController(),timeout=setTimeout(()=>ctl.abort(),8000);
    try {
      const r=await fetch(url,{credentials:"same-origin",signal:ctl.signal,cache:"no-store"});
      if(!r.ok){const e=new Error("HTTP "+r.status);e.status=r.status;throw e;}
      return await r.json();
    } finally {clearTimeout(timeout);}
  }
  let fleetBusy=false;
  async function loadFleetStatus() {
    if(fleetBusy || document.hidden)return;
    fleetBusy=true;
    try {
      const results=await Promise.allSettled([getJSON("/api/fleet/org"),getJSON("/api/fleet/personal"),getJSON("/api/live-map/live"),getJSON("/api/config/")]);
      const val=i=>results[i].status==="fulfilled"?results[i].value:null;
      const config=val(3);
      if(config)streamer=!!config.streamer_mode;
      fleetData={org:val(0),personal:val(1),members:val(2)};
      fleetError=results.slice(0,3).every(r=>r.status==="rejected");
      renderFleet();
    } finally {fleetBusy=false;}
  }
  function renderFleet() {
    const s=obj(telemetry.ship),f=fleetData||{};
    const org=Object.entries(obj(f.org && f.org.fleet));
    const hangars=arr(f.personal && f.personal.hangars);
    const members=arr(f.members && f.members.members);
    const shared=[];
    for(const h of hangars)for(const sh of arr(h.ships))shared.push(typeof sh==="string"?sh:String(obj(sh).ship||obj(sh).name||"Ship"));
    const count=org.reduce((n,[,v])=>n+(num(v)||0),0);
    const summary=row("Current ship",shipId(s)?(str(s.display_name)||pretty(shipId(s))):"—")+
      row("Organization fleet",f.org?count+" ships · "+org.length+" types":"—")+
      row("Shared hangars",f.personal?shared.length+" ships":"—")+
      row("Party / map members",f.members?String(members.length):"—");
    const memberRows=members.slice(0,8).map((m,i)=>row(streamer?"Member "+(i+1):(m.name||m.id||"Member"),m.ship?pretty(String(m.ship)):"On foot / unknown")).join("");
    html($("mh-fleet"),summary+memberRows+(fleetError?'<p class="mh-muted">Fleet data temporarily unavailable</p>':""));
    const choices=[...new Set([...shared,...org.map(([k])=>k)])].slice(0,40);
    html($("mh-fleet-detail"),summary+(choices.length?'<div class="mh-badges">'+choices.map(n=>'<button type="button" data-ship="'+esc(n)+'">'+esc(pretty(n))+'</button>').join("")+"</div>":"")+memberRows);
  }
  $("mh-fleet-detail").addEventListener("click",e=>{
    const b=e.target.closest("[data-ship]");if(!b)return;
    custom=b.dataset.ship;preview="__custom";$("mh-preview").value="__custom";$("mh-custom").hidden=false;$("mh-custom-name").value=custom;
    updateHologram();root.scrollIntoView({behavior:"smooth",block:"start"});
  });

  let invBusy=false,invAgain=false;
  async function loadInventory() {
    if(invBusy){invAgain=true;return;}
    invBusy=true;
    const q=$("mh-inv-query").value.trim();
    try {
      const [inv,scan]=await Promise.allSettled([getJSON("/api/inventory/search?q="+encodeURIComponent(q)),getJSON("/api/scanner/status")]);
      if(inv.status==="fulfilled") {
        const items=arr(inv.value.results);
        html($("mh-inventory"),items.length?'<div class="mh-table-wrap"><table><thead><tr><th>Item</th><th>Qty</th><th>Location</th><th>Owner</th></tr></thead><tbody>'+
          items.slice(0,300).map(i=>'<tr><td>'+esc(i.item)+'</td><td>'+esc(i.quantity??"—")+'</td><td>'+esc(streamer?"—":(i.location??"—"))+'</td><td>'+esc(streamer?"—":(i.owner_name??"—"))+'</td></tr>').join("")+"</tbody></table></div>":'<p class="mh-muted">No inventory items found.</p>');
      } else {
        const code=inv.reason && inv.reason.status;
        html($("mh-inventory"),code===401||code===403?'<p class="mh-muted">Sign in with Discord to view organization inventory.</p><a href="/api/org/login">Sign in with Discord</a>':'<p class="mh-muted">Inventory temporarily unavailable.</p>');
      }
      if(scan.status==="fulfilled") {
        const sc=obj(scan.value);
        const entries=Object.entries(sc).filter(([k,v])=>["running","active","status","mode","state","enabled","scanning","watching","message"].includes(k)&&(v==null||typeof v!=="object"));
        html($("mh-scanner"),entries.length?entries.map(([k,v])=>row(label(k),v==null?"—":typeof v==="boolean"?(v?"Yes":"No"):v)).join(""):row("Scanner","Connected"));
      } else html($("mh-scanner"),row("Scanner","Unavailable"));
    } finally {
      invBusy=false;
      if(invAgain){invAgain=false;loadInventory();}
    }
  }
  $("mh-inv-form").addEventListener("submit",e=>{e.preventDefault();loadInventory();});

  function renderTelemetry() {
    const d=telemetry,s=obj(d.ship),p=obj(d.player),dm=obj(s.damage),loc=obj(d.location),cm=obj(d.countermeasures);
    const hasShip=!!shipId(s);
    const state=!live?"Telemetry offline / stale":hasShip?"In vehicle":"No active ship · on foot";
    html($("mh-status"),'<span class="mh-pill '+(live?"ok":"warn")+'">'+esc(state)+'</span>'+
      (hasShip?'<span class="mh-pill">'+esc(str(s.display_name)||pretty(shipId(s)))+'</span>':"")+
      (s.master_mode?'<span class="mh-pill">'+esc(label(s.master_mode))+'</span>':"")+
      (s.landed!=null?'<span class="mh-pill">'+(on(s.landed)?"LANDED":"AIRBORNE")+'</span>':"")+
      ([loc.system,loc.body].some(Boolean)?'<span class="mh-pill">'+esc([loc.system,loc.body].filter(Boolean).join(" · "))+'</span>':"")+
      (loc.armistice?'<span class="mh-pill">ARMISTICE</span>':""));
    let heading=num(s.heading);
    if(heading!=null)heading=((heading%360)+360)%360;
    html($("mh-hud"),row("Heading",fmt(heading,0,"°"))+row("Vertical speed",fmt(s.vertical_speed,1," m/s"))+
      row("Radar altitude",fmt(s.radar_altitude,0," m"))+row("G-force",fmt(s.g_force,2," G"))+
      row("Master mode",s.master_mode?label(s.master_mode):"—")+row("Seat",s.seat?label(s.seat):"—"));
    html($("mh-systems"),bar("Hull integrity",dm.hull??s.hull)+bar("Shields",normalizeDamage(s).overall)+
      bar("Hydrogen / H2",s.fuel_h2)+bar("Quantum fuel",s.fuel_qt)+bar("Boost reserve",obj(dm.boost).reserves??s.boost)+
      row("Power",powerText(s.power))+row("Engines",powerText(s.engines))+
      row("Landing gear",s.gear==null?"—":typeof s.gear==="boolean"?(s.gear?"DEPLOYED":"RETRACTED"):label(s.gear))+
      row("Decoys",fmt(cm.decoy??s.decoy??s.decoys))+row("Noise",fmt(cm.noise??s.noise)));
    html($("mh-vitals"),bar("Health",p.health)+bar("Oxygen",p.oxygen)+bar("Nutrition",p.hunger)+bar("Hydration",p.thirst)+
      row("Heart rate",fmt(p.heart_rate,0," bpm"))+row("Body temperature",fmt(p.temperature,1," °C")));
    html($("mh-foot"),bar("Nutrition",p.hunger)+bar("Hydration",p.thirst)+row("External temperature",fmt(p.external_temperature,1," °C"))+
      row("Gravity",fmt(p.gravity,2," G"))+row("Radiation",fmt(p.radiation,2)));
    updateHologram();
  }

  let uiTimer=0,lastUI=0,lastData=0,lastSSE=0,polling=false;
  function scheduleUI() {
    if(uiTimer || document.hidden)return;
    const delay=Math.max(0,200-(performance.now()-lastUI));
    uiTimer=setTimeout(()=>{uiTimer=0;lastUI=performance.now();renderTelemetry();},delay);
  }
  function receive(d,source) {
    if(!d || typeof d!=="object")return;
    if(d.status==="error" || d.source==="error") {
      live=false;scheduleUI();return;
    }
    if(d.status==="waiting" || d.source==="none")return;
    telemetry=d;lastData=Date.now();
    const ts=num(d.timestamp);
    live=(d.status==="live"||d.source==="real") && (!ts || Math.abs(Date.now()/1000-ts)<15);
    if(source==="sse")lastSSE=Date.now();
    scheduleUI();
  }
  window.addEventListener("mongrel:telemetry",e=>receive(e.detail,"sse"));
  window.addEventListener("mongrel:connection",e=>{
    if(e.detail===false)poll();
  });
  async function poll() {
    if(polling || document.hidden)return;
    polling=true;
    try {
      const d=await getJSON("/api/telemetry/latest");
      if(Date.now()-lastSSE>2500)receive(d,"poll");
    } catch(e) {
      if(Date.now()-lastData>5000){live=false;scheduleUI();}
    } finally {polling=false;}
  }
  setInterval(()=>{
    if(document.hidden)return;
    if(Date.now()-lastSSE>3000)poll();
    if(live && Date.now()-lastData>8000){live=false;scheduleUI();}
  },2000);
  setInterval(()=>{
    if(document.hidden)return;
    loadFleetStatus();
    if(inventory.classList.contains("active"))loadInventory();
  },15000);

  // Rendering
  let cy=1,sy=0,cp=1,sp=0,scale=1,bob=0;
  function rotate(x,y,z) {
    const a=x*cy+z*sy,b=-x*sy+z*cy;
    return [a,y*cp-b*sp,y*sp+b*cp];
  }
  function project(r) {
    const p=7.5/Math.max(1,7.5-r[2]);
    return [width/2+r[0]*scale*p,height*.48-r[1]*scale*p];
  }
  const pt=(x,y,z)=>project(rotate(x,y+bob,z));
  function line(a,b){ctx.moveTo(a[0],a[1]);ctx.lineTo(b[0],b[1]);}
  function resize() {
    const rect=canvas.getBoundingClientRect();
    if(rect.width<1||rect.height<1)return;
    const ratio=Math.min(window.devicePixelRatio||1,1.5);
    if(width!==rect.width||height!==rect.height||dpr!==ratio||canvas.width!==Math.round(rect.width*ratio)) {
      width=rect.width;height=rect.height;dpr=ratio;
      canvas.width=Math.round(width*dpr);canvas.height=Math.round(height*dpr);
      dirty=true;
    }
    wake();
  }
  function anchor(id) {
    const e=mesh.extent;
    if(id.includes("thr")||id.includes("engine"))return mesh.engines[0]||[0,0,-e[2]*.65];
    if(id.includes("wing"))return [(id.includes("left")?-mesh.rightX:mesh.rightX)*e[0]*.65,0,0];
    switch(id) {
      case "shld":return [e[0]*.35,e[1]*.5,e[2]*.25];
      case "cool":return [-e[0]*.3,0,-e[2]*.2];
      case "wpn":case "misl":return [e[0]*.55,0,e[2]*.3];
      case "qdrv":return [0,0,-e[2]*.35];
      case "radr":case "prox":return [0,e[1]*.3,e[2]*.65];
      case "hit":return [-e[0]*.45,0,e[2]*.1];
      case "pwr":return [0,-e[1]*.2,-e[2]*.1];
      default:return [0,0,0];
    }
  }
  function drawShields(front) {
    if(!showShields || (damage.overall==null&&!damage.shields.some(s=>s.value!=null)))return;
    const e=mesh.extent,rx=e[0]+.22,ry=Math.max(.65,e[1]+.3),rz=e[2]+.22;
    const dirs=[
      {name:"FRONT",angle:0},{name:"REAR",angle:Math.PI},
      {name:"RIGHT",angle:mesh.rightX*Math.PI/2},{name:"LEFT",angle:-mesh.rightX*Math.PI/2}
    ];
    const point=(lat,lon)=>rotate(rx*Math.cos(lat)*Math.sin(lon),ry*Math.sin(lat)+bob,rz*Math.cos(lat)*Math.cos(lon));
    for(const dir of dirs) {
      const v=face(damage,dir.name);if(v==null)continue;
      const c=shieldColor(v),weak=v<30;
      for(const lat of [-.65,0,.65]) {
        ctx.beginPath();
        const steps=12;
        for(let j=0;j<steps;j++) {
          if(v<=0 && j%3!==0)continue;
          if(weak && j%3===2)continue;
          const a=dir.angle-Math.PI/4+.08+(Math.PI/2-.16)*j/steps;
          const b=dir.angle-Math.PI/4+.08+(Math.PI/2-.16)*(j+1)/steps;
          const p=point(lat,a),q=point(lat,b);
          if(((p[2]+q[2])>=0)!==front)continue;
          line(project(p),project(q));
        }
        ctx.strokeStyle=rgba(c,(lat===0?.85:.35)*(front?1:.4)*(weak?.65+.35*Math.sin(time*4):1));
        ctx.lineWidth=lat===0?2.2:1;ctx.stroke();
      }
      if(front) {
        ctx.beginPath();
        for(let j=0;j<12;j++) {
          if(v<=0&&j%3!==0)continue;
          const a=-Math.PI/2+j*Math.PI/12,b=-Math.PI/2+(j+1)*Math.PI/12;
          const p=point(a,dir.angle),q=point(b,dir.angle);
          if((p[2]+q[2])/2>=0)line(project(p),project(q));
        }
        ctx.strokeStyle=rgba(c,.45);ctx.lineWidth=1;ctx.stroke();
      }
    }
  }
  function draw() {
    const started=performance.now();
    ctx.setTransform(dpr,0,0,dpr,0,0);
    ctx.fillStyle="#030b12";ctx.fillRect(0,0,width,height);
    cy=Math.cos(yaw);sy=Math.sin(yaw);cp=Math.cos(pitch);sp=Math.sin(pitch);
    scale=Math.min(width/5.2,height/4.0)*zoom;
    const dead=damage.hull!=null&&damage.hull<=0;
    const pulse=.5+.5*Math.sin(time*5);
    let color=hullColor(damage.hull);
    if(dead)color=mix(C.destroyed,C.red,.12+.28*pulse);
    if(!live&&mode==="live"&&selection().kind==="live")color=C.gray;
    bob=Math.sin(time*1.3)*.025;
    const grad=ctx.createRadialGradient(width/2,height*.48,0,width/2,height*.48,Math.max(width,height)*.6);
    grad.addColorStop(0,rgba(color,.13));grad.addColorStop(1,"rgba(3,11,18,0)");
    ctx.fillStyle=grad;ctx.fillRect(0,0,width,height);

    const floorY=-Math.max(.55,mesh.extent[1]+.3);
    const floor=(x,z)=>project(rotate(x,floorY,z));
    ctx.lineWidth=.7;ctx.strokeStyle=rgba(color,.13);ctx.beginPath();
    for(let a=-2.4;a<=2.41;a+=.4) {
      const ext=Math.sqrt(Math.max(0,2.65*2.65-a*a));
      line(floor(a,-ext),floor(a,ext));line(floor(-ext,a),floor(ext,a));
    }
    ctx.stroke();
    ctx.strokeStyle=rgba(color,.38);ctx.beginPath();
    for(let i=0;i<=72;i++){const a=i*Math.PI*2/72,p=floor(Math.cos(a)*2.2,Math.sin(a)*2.2);if(i)ctx.lineTo(p[0],p[1]);else ctx.moveTo(p[0],p[1]);}
    for(let i=0;i<60;i++){const a=i*Math.PI*2/60,r=i%5===0?2.4:2.28;line(floor(Math.cos(a)*2.2,Math.sin(a)*2.2),floor(Math.cos(a)*r,Math.sin(a)*r));}
    ctx.stroke();
    const ring=1.65+((time*.35)%1)*.75;
    ctx.strokeStyle=rgba(color,.2*(1-(ring-1.65)/.75));ctx.beginPath();
    for(let i=0;i<=64;i++){const a=i*Math.PI*2/64,p=floor(Math.cos(a)*ring,Math.sin(a)*ring);if(i)ctx.lineTo(p[0],p[1]);else ctx.moveTo(p[0],p[1]);}
    ctx.stroke();
    ctx.fillStyle=rgba(color,.035);ctx.beginPath();
    const base=floor(0,0);ctx.moveTo(base[0]-scale*1.5,base[1]);ctx.lineTo(width/2-scale*.8,height*.15);ctx.lineTo(width/2+scale*.8,height*.15);ctx.lineTo(base[0]+scale*1.5,base[1]);ctx.closePath();ctx.fill();

    drawShields(false);
    const m=mesh,vs=m.vertices;
    for(let i=0;i<vs.length;i++) {
      const v=vs[i],x=v[0]*cy+v[2]*sy,z=-v[0]*sy+v[2]*cy,y=v[1]+bob;
      const yy=y*cp-z*sp,zz=y*sp+z*cp,p=7.5/Math.max(1,7.5-zz);
      m.rx[i]=x;m.ry[i]=yy;m.rz[i]=zz;m.px[i]=width/2+x*scale*p;m.py[i]=height*.48-yy*scale*p;
    }
    const gear=on(displayShip.gear)||on(displayShip.landed);
    const order=[];
    for(let i=0;i<m.faces.length;i++) {
      const f=m.faces[i];if(f.part==="gear"&&!gear)continue;
      f.depth=(m.rz[f.a]+m.rz[f.b]+m.rz[f.c])/3;order.push(f);
    }
    order.sort((a,b)=>a.depth-b.depth);
    const scanY=Math.sin(time*.9)*2;
    const partColors=new Map();
    for(const p of damage.parts)if(problem(p))partColors.set(p.id,sevColor(p.severity));
    const thr=damage.systems.find(s=>s.id==="thr");
    if(thr&&problem(thr)&&!partColors.has("engine"))partColors.set("engine",sevColor(thr.severity));
    ctx.lineWidth=.65;ctx.lineJoin="round";
    let lastFill="",lastStroke="";
    for(const f of order) {
      const a=f.a,b=f.b,c=f.c;
      const ux=m.rx[b]-m.rx[a],uy=m.ry[b]-m.ry[a],uz=m.rz[b]-m.rz[a];
      const vx=m.rx[c]-m.rx[a],vy=m.ry[c]-m.ry[a],vz=m.rz[c]-m.rz[a];
      const nx=uy*vz-uz*vy,ny=uz*vx-ux*vz,nz=ux*vy-uy*vx;
      const len=Math.sqrt(nx*nx+ny*ny+nz*nz)||1;
      const light=Math.abs((- .35*nx+.8*ny+.5*nz)/len);
      let col=color;
      if(!dead) {
        if(f.part==="canopy")col=mix(color,C.white,.45);
        else if(f.part==="gear")col=C.amber;
        else if(f.part==="detail")col=mix(color,[138,255,229],.25);
        if(partColors.size) {
          const sideName=f.x*m.rightX>=0?"right":"left";
          col=partColors.get(f.part)||partColors.get(sideName+"_"+f.part)||partColors.get(f.part+"_"+sideName)||col;
        }
      }
      const scan=Math.max(0,1-Math.abs(f.z-scanY)*3);
      const depth=clamp((f.depth+2)/4,0,1);
      const shade=Math.round(clamp(.12+.24*depth+.38*light+.25*scan,0,1)*12)/12;
      const fill=rgba(mix([4,16,25],col,shade*(dead?.65:1)),wire?0:1);
      const edge=rgba(col,Math.round(clamp(.22+.35*depth+.2*light+.2*scan,0,1)*8)/8*(dead?.65:1));
      ctx.beginPath();ctx.moveTo(m.px[a],m.py[a]);ctx.lineTo(m.px[b],m.py[b]);ctx.lineTo(m.px[c],m.py[c]);ctx.closePath();
      if(!wire){if(fill!==lastFill){ctx.fillStyle=fill;lastFill=fill;}ctx.fill();}
      if(edge!==lastStroke){ctx.strokeStyle=edge;lastStroke=edge;}ctx.stroke();
    }
    if(!dead&&on(displayShip.engines)&&displayShip.power!==false) {
      const intensity=.35+.65*clamp(Math.abs(num(displayShip.speed)||0)/250,0,1)+(on(displayShip.boosting)?.5:0);
      const ec=on(displayShip.boosting)?C.amber:mix(color,C.white,.35);
      for(const e of m.engines) {
        const p=pt(...e),tip=pt(e[0],e[1],e[2]-(.18+.65*intensity));
        const radius=Math.max(2,scale*m.engineRadius*1.8);
        ctx.fillStyle=rgba(ec,.22);ctx.beginPath();ctx.arc(p[0],p[1],radius*1.8,0,Math.PI*2);ctx.fill();
        ctx.strokeStyle=rgba(ec,.75);ctx.lineWidth=Math.max(1.5,radius*.7);ctx.beginPath();line(p,tip);ctx.stroke();
        ctx.fillStyle=rgba(ec,.8);ctx.beginPath();ctx.arc(p[0],p[1],radius*.55,0,Math.PI*2);ctx.fill();
      }
    }
    drawShields(true);

    // Direction labels rotate with the ship.
    ctx.font=(width<480?"10":"11")+"px ui-monospace, monospace";
    ctx.textBaseline="middle";
    if(showShields) {
      const e=m.extent;
      const dirs=[["FRONT",0,e[2]+.43],["REAR",0,-e[2]-.43],["LEFT",-m.rightX*(e[0]+.4),0],["RIGHT",m.rightX*(e[0]+.4),0]];
      ctx.textAlign="center";
      for(const [name,x,z] of dirs) {
        const v=face(damage,name);if(v==null)continue;
        const p=pt(x,0,z),t=name+" "+Math.round(v)+"%";
        const tw=ctx.measureText(t).width;
        const xx=clamp(p[0],tw/2+4,width-tw/2-4),yy=clamp(p[1],42,height-28);
        ctx.fillStyle="rgba(3,11,18,.78)";ctx.fillRect(xx-tw/2-3,yy-8,tw+6,16);
        ctx.fillStyle=rgba(shieldColor(v));ctx.fillText(t,xx,yy);
      }
    }
    const ws=warnings(damage),count=Math.min(ws.length,width<480?4:6);
    for(let i=0;i<count;i++) {
      const w=ws[i],a=anchor(w.id),p=pt(a[0],a[1],a[2]);
      const c=w.severity==="destroyed"?C.red:sevColor(w.severity);
      const right=i%2===0,rowIndex=Math.floor(i/2),rows=Math.ceil(count/2);
      const yy=62+(height-112)*(rowIndex+.5)/Math.max(1,rows);
      const t=w.label;
      const tw=Math.min(ctx.measureText(t).width,width*.43);
      const xx=right?width-tw-12:12;
      const end=right?xx-5:xx+tw+5;
      ctx.globalAlpha=w.flashing?.7+.3*pulse:1;
      ctx.strokeStyle=rgba(c,.8);ctx.lineWidth=1;ctx.beginPath();line(p,[end,yy]);ctx.stroke();
      ctx.fillStyle=rgba(c);ctx.beginPath();ctx.arc(p[0],p[1],3.5,0,Math.PI*2);ctx.fill();
      ctx.strokeStyle=rgba(c,.45);ctx.beginPath();ctx.arc(p[0],p[1],6+3*pulse,0,Math.PI*2);ctx.stroke();
      ctx.fillStyle="rgba(3,11,18,.9)";ctx.fillRect(xx-4,yy-10,tw+8,20);
      ctx.strokeStyle=rgba(c,.65);ctx.strokeRect(xx-4,yy-10,tw+8,20);
      ctx.fillStyle=rgba(c);ctx.textAlign="left";ctx.fillText(t,xx,yy,width*.43);
      ctx.globalAlpha=1;
    }
    ctx.fillStyle="rgba(0,0,0,.10)";
    for(let y=0;y<height;y+=4)ctx.fillRect(0,y,width,1);
    const elapsed=performance.now()-started;
    if(elapsed>22)slowFrames++;else slowFrames=Math.max(0,slowFrames-1);
    if(slowFrames>12)frameInterval=1000/20;
    else if(slowFrames===0)frameInterval=1000/30;
    canvas.dataset.model=m===fallback?"fallback":"ship";
    canvas.dataset.mode=mode;
    dirty=false;
  }
  function active() {
    return !document.hidden && visible && root.getClientRects().length>0;
  }
  function animated() {
    return auto || (damage.hull!=null&&damage.hull<30) || warnings(damage).some(w=>w.flashing);
  }
  function wake() {
    if(timer||raf||!active())return;
    if(!dirty&&!animated())return;
    const wait=Math.max(0,frameInterval-(performance.now()-last)-16);
    timer=setTimeout(()=>{
      timer=0;
      if(!active())return;
      raf=requestAnimationFrame(frame);
    },wait);
  }
  function frame(now) {
    raf=0;if(!active())return;
    if(last && performance.now()-last < frameInterval-5){wake();return;}
    const dt=last?clamp((now-last)/1000,0,.1):0;
    last=performance.now();
    if(animated())time+=dt;
    if(auto&&!pointers.size)yaw+=dt*.16;
    draw();wake();
  }
  function stop(){clearTimeout(timer);cancelAnimationFrame(raf);timer=0;raf=0;last=0;}
  function changed(){dirty=true;wake();}
  function controls() {
    for(const [id,v] of [["mh-orbit",auto],["mh-shield-toggle",showShields],["mh-wire",wire]])$(id).setAttribute("aria-pressed",String(v));
    text($("mh-zoom"),Math.round(zoom*100)+"%");
  }
  function setZoom(z){zoom=clamp(z,.55,2.2);controls();changed();}
  function reset(){yaw=-.72;pitch=.43;zoom=1;controls();changed();}
  $("mh-orbit").addEventListener("click",()=>{auto=!auto;controls();changed();});
  $("mh-shield-toggle").addEventListener("click",()=>{showShields=!showShields;controls();changed();});
  $("mh-wire").addEventListener("click",()=>{wire=!wire;controls();changed();});
  $("mh-in").addEventListener("click",()=>setZoom(zoom+.15));
  $("mh-out").addEventListener("click",()=>setZoom(zoom-.15));
  $("mh-reset").addEventListener("click",reset);
  $("mh-test").addEventListener("click",()=>{mode=modes[(modes.indexOf(mode)+1)%modes.length];updateHologram();});
  $("mh-reload").addEventListener("click",()=>{const n=selection().name;cache.delete(n);load(n,true);});
  $("mh-preview").addEventListener("change",e=>{
    preview=e.target.value;$("mh-custom").hidden=preview!=="__custom";
    if(preview==="__custom")$("mh-custom-name").focus();
    updateHologram();
  });
  let catalogLoading=false,catalogLoaded=false;
  async function loadShipCatalog() {
    if(catalogLoading || catalogLoaded)return;
    catalogLoading=true;
    try {
      const response=await fetch("/api/hologram/catalog",{credentials:"same-origin",cache:"no-store"});
      if(!response.ok)throw new Error("Ship catalog unavailable");
      const data=await response.json();
      if(!Array.isArray(data.ships))throw new Error("Invalid ship catalog");
      const select=$("mh-preview"),selected=preview;
      const entries=data.ships.filter(s=>s && s.key && s.has_holo!==false);
      if(!entries.length)return;
      entries.sort((a,b)=>String(a.display_name||a.name).localeCompare(String(b.display_name||b.name)));
      const fragment=document.createDocumentFragment();
      const option=(value,label)=>{const o=document.createElement("option");o.value=value;o.textContent=label;return o;};
      fragment.append(option("","Follow live ship"));
      for(const k of Object.keys(previews))delete previews[k];
      for(const s of entries) {
        const label=String(s.display_name||s.name||s.key);
        previews[s.key]=label;
        fragment.append(option(s.key,label));
      }
      // Preserve a selection made from the initial short list.
      if(selected && selected!=="__custom" && !Object.prototype.hasOwnProperty.call(previews,selected)) {
        const key=selected.toLowerCase();
        const found=entries.find(s=>s.key===key || (Array.isArray(s.aliases)&&s.aliases.includes(key)));
        if(found)preview=found.key;
        else fragment.append(option(selected,pretty(selected)));
      }
      fragment.append(option("__custom","Other ship…"));
      select.replaceChildren(fragment);
      select.value=preview;
      catalogLoaded=data.cached===data.total;
      refreshTitle();
    } catch(e) {
      // Keep the initial preview choices if the catalog cannot be loaded.
    } finally {
      catalogLoading=false;
    }
  }
  $("mh-preview").addEventListener("focus",loadShipCatalog);
  $("mh-preview").addEventListener("pointerdown",loadShipCatalog);

  $("mh-custom").addEventListener("submit",e=>{
    e.preventDefault();const n=$("mh-custom-name").value.trim();
    if(n){custom=n;preview="__custom";updateHologram();}
  });
  $("mh-breakdown").addEventListener("toggle",()=>{if($("mh-breakdown").open)renderDetails();});
  $("mh-badges").addEventListener("click",e=>{if(e.target.closest("[data-system]")){$("mh-breakdown").open=true;renderDetails();}});

  const distance=()=>{const p=[...pointers.values()];return p.length<2?0:Math.hypot(p[0].x-p[1].x,p[0].y-p[1].y);};
  canvas.addEventListener("pointerdown",e=>{
    if(e.pointerType==="mouse"&&e.button!==0)return;
    canvas.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId,{x:e.clientX,y:e.clientY});
    pinchDistance=distance();canvas.classList.add("dragging");
  });
  canvas.addEventListener("pointermove",e=>{
    const prev=pointers.get(e.pointerId);if(!prev)return;
    const dx=e.clientX-prev.x,dy=e.clientY-prev.y;
    pointers.set(e.pointerId,{x:e.clientX,y:e.clientY});
    if(pointers.size>=2) {
      const d=distance();if(pinchDistance>0&&d>0)setZoom(zoom*d/pinchDistance);pinchDistance=d;
    } else {
      yaw+=dx*.009;pitch=clamp(pitch+dy*.009,-1.35,1.35);changed();
    }
  });
  function release(e) {
    pointers.delete(e.pointerId);pinchDistance=distance();
    if(!pointers.size)canvas.classList.remove("dragging");
    changed();
  }
  canvas.addEventListener("pointerup",release);
  canvas.addEventListener("pointercancel",release);
  canvas.addEventListener("lostpointercapture",e=>{if(pointers.has(e.pointerId))release(e);});
  canvas.addEventListener("wheel",e=>{
    e.preventDefault();
    const delta=e.deltaY*(e.deltaMode===1?16:e.deltaMode===2?height:1);
    setZoom(zoom*Math.exp(-delta*.0015));
  },{passive:false});
  canvas.addEventListener("dblclick",reset);
  canvas.addEventListener("keydown",e=>{
    switch(e.key) {
      case "ArrowLeft":yaw-=.12;break;
      case "ArrowRight":yaw+=.12;break;
      case "ArrowUp":pitch=clamp(pitch-.12,-1.35,1.35);break;
      case "ArrowDown":pitch=clamp(pitch+.12,-1.35,1.35);break;
      case "+":case "=":setZoom(zoom+.15);break;
      case "-":setZoom(zoom-.15);break;
      case "Home":reset();break;
      default:return;
    }
    e.preventDefault();changed();
  });
  new ResizeObserver(resize).observe(canvas);
  if(window.IntersectionObserver)new IntersectionObserver(entries=>{
    visible=entries[0].isIntersecting;
    if(visible){dirty=true;wake();}else stop();
  }).observe(canvas);
  function resumeHologram() {
    dirty=true;resize();scheduleUI();poll();loadShipCatalog();
    const selected=selection().name;
    if(selected && mesh===fallback)load(selected,true);
    else wake();
  }
  document.addEventListener("visibilitychange",()=>{
    if(document.hidden)stop();
    else resumeHologram();
  });
  window.addEventListener("online",resumeHologram);
  window.addEventListener("pagehide",stop);
  window.addEventListener("pageshow",resumeHologram);
  controls();renderTelemetry();loadFleetStatus();poll();loadShipCatalog();
  const requested=new URLSearchParams(location.search).get("tab");
  if(requested)activate(requested);
})();
