(() => {
"use strict";
const API = "/api/blueprint-farmer";
const $ = id => document.getElementById(id);
const state = {selected:null, plan:null, offset:0, limit:40, total:0, suggestions:[], activeSuggestion:-1,
  sourceLimit:20, session:null, reputation:[], lastHistory:null, planSeq:0, catalogSeq:0, searchSeq:0};
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const num = v => v === null || v === undefined ? "—" : Number(v).toLocaleString("en-US", {maximumFractionDigits:1});
const money = v => v === null || v === undefined ? "Not listed" : num(v) + " aUEC";
const pct = v => v === null || v === undefined ? "Unknown" : (v*100).toLocaleString("en-US",{maximumFractionDigits:1}) + "%";
function date(v) {
  if (!v) return "—";
  const d = new Date(v);
  return isNaN(d) ? esc(v) : esc(d.toLocaleString("en-GB",{timeZone:"Europe/Berlin",dateStyle:"short",timeStyle:"short"}));
}
function debounce(fn, ms=180) { let t; return (...args) => {clearTimeout(t); t=setTimeout(()=>fn(...args),ms);}; }
let toastTimer;
function toast(msg) { const el=$("toast"); el.textContent=msg; el.style.display="block"; clearTimeout(toastTimer); toastTimer=setTimeout(()=>el.style.display="none",3500); }
function error(e) { $("error").textContent = e ? (e.message || String(e)) : ""; $("error").style.display=e?"block":"none"; }
async function api(path, body) {
  const opt = body === undefined ? {} : {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)};
  const r = await fetch(API+path,opt);
  let data;
  try { data=await r.json(); } catch { throw new Error("Unexpected server response ("+r.status+")"); }
  if (!r.ok) {
    const d=data.detail;
    throw new Error(typeof d === "string" ? d : d?.message || "Request failed ("+r.status+")");
  }
  return data;
}
const badge = m => '<span class="badge '+esc(m.status)+'">'+esc(m.label)+'</span>';
function place(m) {
  const systems=(m.systems||[]).join(", ");
  const locs=(m.locations||[]);
  if (!systems && !locs.length) return "Location not listed";
  return esc(systems || "") + (locs.length ? (systems?" · ":"") + esc(locs.slice(0,4).join(", ")) + ((m.location_count||locs.length)>4?" +"+( (m.location_count||locs.length)-4):"") : "");
}

async function loadCatalog() {
  const seq=++state.catalogSeq;
  const params=new URLSearchParams({q:$("search").value,category:$("category").value,ownership:$("ownership").value,limit:state.limit,offset:state.offset});
  const d=await api("/catalog?"+params);
  if(seq!==state.catalogSeq) return;
  state.total=d.total;
  const cat=$("category"), current=cat.value;
  if(cat.options.length===1) cat.innerHTML='<option value="">All categories</option>'+d.categories.map(c=>'<option value="'+esc(c)+'">'+esc(c)+'</option>').join("");
  cat.value=current;
  $("ownedCount").textContent=d.owned_count+" / "+d.catalog.counts.blueprints+" owned";
  $("catalog").innerHTML=d.items.length ? d.items.map(b=>
    '<div class="bp-row '+(b.id===state.selected?"selected":"")+'">'+
    '<input type="checkbox" data-owned="'+esc(b.id)+'" '+(b.owned?"checked":"")+' aria-label="Owned: '+esc(b.name)+'" title="Owned">'+
    '<button class="bp-pick" data-pick="'+esc(b.id)+'"><span class="bp-name">'+esc(b.name)+'</span><span class="small muted">'+esc(b.category)+" · "+b.source_count+" mission"+(b.source_count===1?"":"s")+'</span></button></div>'
  ).join("") : '<p class="muted">No matching blueprints.</p>';
  $("pageInfo").textContent=d.total ? (d.offset+1)+"–"+Math.min(d.offset+d.limit,d.total)+" of "+d.total : "0";
  $("prev").disabled=d.offset===0;
  $("next").disabled=d.offset+d.limit>=d.total;
  const c=d.catalog;
  $("footer").innerHTML='Data: <a href="'+esc(c.source.url)+'" target="_blank" rel="noopener">SCMDB public data mirror</a> · '+esc(c.version)+" · "+num(c.counts.blueprints)+" blueprints · "+num(c.counts.missions)+" missions · "+num(c.counts.factions)+" factions · cached "+date(c.fetched_at)+" (Berlin). Game logs are read-only.";
}

function closeSuggestions(){ $("suggestions").style.display="none"; $("search").setAttribute("aria-expanded","false"); state.activeSuggestion=-1; }
function renderSuggestions(){
  const el=$("suggestions");
  if(!state.suggestions.length){closeSuggestions();return;}
  el.innerHTML=state.suggestions.map((b,i)=>'<button class="suggestion '+(i===state.activeSuggestion?"active":"")+'" role="option" data-pick="'+esc(b.id)+'"><span>'+esc(b.name)+'</span><span class="small muted">'+(b.owned?"Owned · ":"")+b.source_count+" missions</span></button>").join("");
  el.style.display="block"; $("search").setAttribute("aria-expanded","true");
}
const searchChanged=debounce(async()=>{
  state.offset=0;
  const seq=++state.searchSeq;
  try{
    await loadCatalog();
    const q=$("search").value.trim();
    if(!q){state.suggestions=[];closeSuggestions();return;}
    const d=await api("/catalog?"+new URLSearchParams({q,limit:12}));
    if(seq!==state.searchSeq)return;
    state.suggestions=d.items;state.activeSuggestion=-1;
    if(document.activeElement===$("search"))renderSuggestions();
  }catch(e){error(e);}
});

async function selectBlueprint(id){
  state.selected=id;state.sourceLimit=20;
  closeSuggestions();
  const url=new URL(location.href);url.searchParams.set("blueprint",id);history.replaceState(null,"",url);
  showTab("planner");
  await loadPlan();
  document.querySelectorAll(".bp-row").forEach(row=>row.classList.toggle("selected",row.querySelector("[data-pick]")?.dataset.pick===id));
}
async function loadPlan(){
  if(!state.selected)return;
  const seq=++state.planSeq;
  try{
    const params=new URLSearchParams({blueprint:state.selected});
    if(state.system)params.set("system",state.system);
    const p=await api("/plan?"+params);
    if(seq!==state.planSeq)return;
    state.plan=p;renderPlan();error(null);
    loadGuidance();
  }catch(e){if(seq===state.planSeq)error(e);}
}

function repControl(r){
  const manual=r.source==="manual";
  let status="Unknown — set your rank";
  if(r.value!==null) status=(manual?"Set by you":"Inferred from logs")+": "+esc(r.rank)+" ("+(r.exact?"":"at least ")+num(r.value)+" rep)";
  const currentRank=r.index!==null && r.index!==undefined && r.ranks[r.index] ? r.ranks[r.index].id : "";
  let options='<option value="">'+(r.value===null?"Set faction rank…":"Change rank…")+"</option>";
  options+=r.ranks.map(k=>'<option value="'+esc(k.id)+'" '+(manual&&k.id===currentRank?"selected":"")+'>'+esc(k.name)+" — "+num(k.min)+"</option>").join("");
  let evidence="";
  if(r.inferred) evidence='<div class="small muted">Log evidence: '+esc(r.inferred.mission)+" requires "+esc(r.inferred.rank)+" · "+date(r.inferred.time)+"</div>";
  return '<div class="rep"><strong>'+esc(r.faction)+'</strong> <span class="small muted">'+esc(r.scope)+'</span><div class="small">'+status+'</div>'+evidence+
    '<select data-rep="'+esc(r.id)+'" aria-label="Reputation rank for '+esc(r.label)+'">'+options+'</select>'+
    '<details><summary>Exact reputation / reset</summary><div class="exact"><input type="number" step="1" data-exact="'+esc(r.id)+'" placeholder="Current rep" value="'+(r.exact?esc(r.value):"")+'"><button class="smallbtn" data-save-exact="'+esc(r.id)+'">Save</button></div>'+
    (manual?'<button class="smallbtn" style="margin-top:6px" data-reset-rep="'+esc(r.id)+'">Use log inference</button>':"")+
    '<button class="smallbtn" style="margin-top:6px" data-rep-farm="'+esc(r.id)+'">Best rep missions</button><div class="rep-farm small"></div></details></div>';
}

function renderSteps(steps){
  return '<ol class="steps">'+steps.map(s=>'<li><strong>'+esc(s.title)+'</strong><div class="muted">'+esc(s.detail)+'</div>'+
    ((s.locations||[]).length?'<div class="small muted">'+esc(s.locations.slice(0,5).join(", "))+'</div>':"")+
    (s.auec!==null&&s.auec!==undefined?'<div class="small">'+money(s.auec)+'</div>':"")+
    ((s.alternatives||[]).length?'<details><summary>Alternative reputation missions</summary>'+s.alternatives.map(a=>'<div class="small">'+esc(a.title)+" — "+num(a.rep)+" rep · "+esc((a.systems||[]).join(", "))+" · "+money(a.auec)+'</div>').join("")+'</details>':"")+
    '</li>').join("")+'</ol>';
}

function requirementText(m){
  if(!m.requirements.length)return '<span class="muted">No reputation requirement listed</span>';
  return m.requirements.map(r=>{
    const all=r.alternatives?.length?r.alternatives:[r];
    return '<div>'+all.map(o=>esc(o.label)+": "+esc(o.min?.name||"No minimum")+(o.min?" ("+num(o.min.min)+")":"")+(o.max?.name?'<span class="muted"> · up to '+esc(o.max.name)+'</span>':"")).join(" <strong>or</strong> ")+'</div>';
  }).join("");
}
function sourceRow(m){
  const d=m.drop||{};
  const flags=[];
  if(m.once_only)flags.push("One-time");else flags.push("Repeatable");
  if(m.illegal)flags.push("Illegal");
  if(m.shareable)flags.push("Shareable");
  if(m.hidden)flags.push("Hidden in mobiGlas");
  if(m.parent_id)flags.push("Sub-contract of "+(m.parent_title||m.parent_name||"another mission"));
  if(m.cooldown)flags.push("Cooldown: "+m.cooldown);
  const details=[];
  if(m.prerequisites.length)details.push(...m.prerequisites.map(p=>'<div>'+(p.confirmed?"✓ ":"? ")+esc(p.title)+(p.missions.length?": "+esc([...new Set(p.missions.map(x=>x.title))].slice(0,5).join(", ")):"")+'</div>'));
  if(m.linked_intros.length)details.push('<div>Related intro (not required): '+esc([...new Set(m.linked_intros.map(x=>x.title))].slice(0,4).join(", "))+'</div>');
  if(m.lockouts.length)details.push(...m.lockouts.map(l=>'<div>Reputation lockout: '+esc(l.label)+" "+esc(l.min?.name||"")+" – "+esc(l.max?.name||"")+'</div>'));
  if(m.crime.length)details.push('<div>CrimeStat: '+esc(m.crime.map(c=>c.min+"–"+c.max).join(", "))+'</div>');
  if(m.terminals.length)details.push('<div>Contract terminals: '+esc(m.terminals.join(", "))+'</div>');
  if(m.time_limit)details.push('<div>SCMDB time limit: '+esc(m.time_limit)+'</div>');
  if(m.buy_in)details.push('<div>Buy-in: '+money(m.buy_in)+'</div>');
  if(m.known_issue)details.push('<div>SCMDB note: '+esc(m.known_issue)+'</div>');
  if(d.known_issue)details.push('<div>SCMDB reports a known issue with this blueprint reward pool.</div>');
  details.push('<div>Contract ID: '+esc(m.debug_name)+'</div>');
  return '<tr><td><strong>'+esc(m.title)+'</strong><div class="small muted">'+esc(m.giver||m.faction||"Unknown giver")+(m.faction&&m.faction!==m.giver?" · "+esc(m.faction):"")+'</div>'+
    '<div class="small muted">'+esc(m.type||"")+" · "+esc(flags.join(" · "))+'</div><details><summary>Details</summary><div class="small muted">'+details.join("")+'</div></details></td>'+
    '<td>'+badge(m)+'<div class="small" style="margin-top:5px">'+requirementText(m)+'</div>'+m.reasons.map(r=>'<div class="small muted">'+esc(r)+'</div>').join("")+'</td>'+
    '<td><strong>'+pct(d.estimated_chance)+'</strong><div class="small muted">'+esc(d.pool_size??"?")+" entries in pool · "+pct(d.pool_chance)+" pool chance<br>On "+esc(d.trigger||"complete")+'</div></td>'+
    '<td>'+money(m.auec)+m.rep.map(r=>'<div class="small muted">+'+num(r.amount)+" "+esc(r.label)+'</div>').join("")+'</td>'+
    '<td>'+place(m)+'<div class="small muted">'+(m.history.completed?m.history.completed+" completed by you":"No logged completions")+(m.history.median_minutes?" · median "+num(m.history.median_minutes)+" min":"")+'</div></td></tr>';
}

function renderPlan(){
  const p=state.plan;if(!p)return;
  const b=p.blueprint,o=p.ownership,r=p.recommended;
  const tracking=state.session?.target?.id===b.id;
  let h='<div class="panel"><div class="titlebar"><div><div class="eyebrow">'+esc(b.category)+(b.subtype?" · "+esc(b.subtype):"")+'</div><h1 style="font-size:1.6rem">'+esc(b.name)+'</h1><div class="muted small">'+esc(b.manufacturer||"")+'</div></div>'+
    '<div class="actions"><label><input type="checkbox" data-owned="'+esc(b.id)+'" '+(o.owned?"checked":"")+'> Owned</label>'+
    (o.manual?'<button class="smallbtn" data-reset-owned="'+esc(b.id)+'">Reset ownership</button>':"")+
    '<button class="primary" data-track="'+esc(b.id)+'" '+(tracking?"disabled":"")+'>'+(tracking?"Tracking":"Track this blueprint")+'</button></div></div>'+
    (o.owned?'<p class="small muted">Ownership: '+esc(o.source)+(o.received_at?" · received "+date(o.received_at):"")+'</p>':"")+
    '<div class="actions" style="margin-top:12px"><label class="small muted" for="system">Preferred system</label><select id="system"><option value="">Automatic (last logged location)</option>'+["Stanton","Pyro","Nyx"].map(s=>'<option '+(state.system===s?"selected":"")+'>'+s+'</option>').join("")+'</select></div></div>';

  h+='<div class="panel recommended"><div class="eyebrow">Smartest path</div><h2 style="margin-top:5px">'+esc(p.summary)+'</h2>';
  if(r){
    const m=r.mission;
    h+='<div class="actions">'+badge(m)+(r.conditional?'<span class="small muted">Conditional estimate</span>':"")+'</div>';
    h+='<div class="metrics"><div class="metric"><b>'+num(r.grind_runs)+'</b><span>Estimated reputation runs</span></div><div class="metric"><b>'+num(r.expected_farm_runs)+'</b><span>Expected blueprint runs</span></div><div class="metric"><b>'+money(m.auec)+'</b><span>Payment per completion</span></div>'+
      (m.expected_minutes?'<div class="metric"><b>'+num(m.expected_minutes)+' min</b><span>Expected farming time from your logs</span></div>':"")+'</div>';
    h+=renderSteps(r.steps);
  }
  h+='</div>';
  h+='<div id="guidance"></div>';
  if(p.reputation.length)h+='<div class="panel"><h2>Your reputation for these missions</h2><p class="small muted">Editable profile. Inferred values are minimum ranks derived from your mission history.</p><div class="rep-grid">'+p.reputation.map(repControl).join("")+'</div></div>';
  if(p.alternative_routes.length)h+='<div class="panel"><h2>Alternative routes</h2>'+p.alternative_routes.map(a=>'<details><summary>'+esc(a.title)+" &nbsp; "+badge(a)+(a.estimated_total_runs!==null?" · ~"+num(a.estimated_total_runs)+" total runs":"")+'</summary>'+renderSteps(a.steps)+'</details>').join("")+'</div>';
  h+='<div class="panel"><h2>All mission sources ('+p.sources.length+')</h2>';
  if(p.sources.length){
    h+='<div class="tablewrap"><table><thead><tr><th>Mission</th><th>Unlock status</th><th>Estimated drop</th><th>Rewards</th><th>Location</th></tr></thead><tbody>'+p.sources.slice(0,state.sourceLimit).map(sourceRow).join("")+'</tbody></table></div>';
    if(p.sources.length>state.sourceLimit)h+='<button id="moreSources" style="margin-top:12px">Show more missions</button>';
  }else h+='<p class="muted">No current mission in SCMDB awards this blueprint.</p>';
  h+='<p class="small muted" style="margin-top:12px">Other loot sources: none are listed in the SCMDB dataset.</p></div>';
  if(b.tiers?.length){
    h+='<div class="panel"><details><summary>Crafting materials</summary>'+b.tiers.map(t=>'<h3 style="margin-top:12px">Tier '+t.tier+'</h3><ul>'+t.materials.map(s=>'<li>'+esc(s.slot)+": "+s.options.map(x=>esc(x.name)+" × "+num(x.quantity)+(x.min_quality?" (min. quality "+num(x.min_quality)+")":"")).join(" or ")+'</li>').join("")+'</ul>' ).join("")+'</details></div>';
  }
  h+='<div class="small muted">'+p.notes.map(n=>'<p>'+esc(n)+'</p>').join("")+'</div>';
  $("plan").innerHTML=h;
}

function renderGuidance(g){
  const el=$("guidance");if(!el)return;
  if(!g){el.innerHTML="";return;}
  const insufficient=!g.eligible;
  if(!insufficient){el.innerHTML="";return;}
  const req=g.required_rank||(g.status==="UNAVAILABLE"||g.status==="NO_SOURCES"?"—":"None");
  let h='<div class="panel guidance"><div class="titlebar"><div><div class="eyebrow">Reputation guidance</div><h2 style="margin-top:5px">'+
    (g.status==="UNKNOWN_REP"?"Confirm your faction rank to unlock this blueprint":g.status==="REP_NEEDED"?"Your rank is too low for the recommended mission":"No available mission route")+'</h2></div>'+
    '<button class="primary" data-sync-logs>Sync from logs</button></div>';
  h+='<div class="ranks"><div class="metric"><b>'+esc(g.current_rank||"Unknown")+'</b><span>Current rank'+(g.track_label?" · "+esc(g.track_label):"")+(g.rank_source&&g.rank_source!=="unknown"?" ("+esc(g.rank_source)+")":"")+'</span></div><span class="muted">→</span><div class="metric"><b>'+esc(req)+'</b><span>Required rank'+(g.mission?" · "+esc(g.mission.title):"")+'</span></div></div>';
  h+='<ol class="guidance-steps">'+(g.steps||[]).map(s=>'<li>'+esc(s)+'</li>').join("")+'</ol>';
  h+='</div>';
  el.innerHTML=h;
}
async function loadGuidance(){
  const id=state.selected;if(!id)return;
  const seq=state.planSeq;
  try{
    const params=new URLSearchParams({blueprint:id});
    if(state.system)params.set("system",state.system);
    const g=await api("/guidance?"+params);
    if(seq!==state.planSeq||state.selected!==id)return;
    state.guidance=g;renderGuidance(g);
  }catch(e){const el=$("guidance");if(el)el.innerHTML="";console.warn(e);}
}

function renderSession(d){
  const s=d.session, sync=d.sync;
  const previous=state.session;
  state.session=s;
  let h='<div class="titlebar"><h2>Live farming session</h2><span class="small muted">'+(sync.watcher?"SCMDB watcher online":"Reading Game.log")+'</span></div>';
  if(s.target)h+='<div><span class="small muted">Target</span><div><button class="bp-pick" data-pick="'+esc(s.target.id)+'"><strong>'+esc(s.target.name)+'</strong></button></div></div>';
  else h+='<p class="small muted">Select a blueprint and choose “Track this blueprint”.</p>';
  h+='<div class="metrics"><div class="metric"><b>'+s.target_runs+'</b><span>Target mission runs</span></div><div class="metric"><b>'+s.completed_runs+'</b><span>All completed runs</span></div><div class="metric"><b>'+s.drops.length+'</b><span>Blueprints received</span></div></div>';
  if(s.target_received)h+='<p style="color:var(--green);font-weight:700">Target blueprint received!</p>';
  if(s.active.length)h+='<div class="small"><strong>Active contracts</strong><ul class="clean">'+s.active.map(a=>'<li>'+esc(a.title)+(a.target_source?' <span class="badge UNLOCKED">TARGET</span>':"")+'</li>').join("")+'</ul></div>';
  if(s.completed.length||s.drops.length)h+='<details><summary>Session activity</summary><ul class="clean small">'+s.drops.map(x=>'<li style="color:var(--green)">Blueprint: '+esc(x.name)+' <span class="muted">'+date(x.time)+'</span></li>').join("")+s.completed.map(x=>'<li>'+esc(x.title)+' <span class="muted">'+date(x.ended)+'</span></li>').join("")+'</ul></details>';
  h+='<div class="actions" style="margin-top:10px"><button class="smallbtn" id="resetSession">Reset counter</button>'+(s.target?'<button class="smallbtn" id="stopTracking">Stop tracking</button>':"")+'</div>';
  h+='<p class="small muted" style="margin-top:10px">'+(sync.history.running?"Importing log history: "+sync.history.done+" / "+sync.history.total+" files":num(sync.game_files)+" game logs and "+num(sync.watcher_files)+" watcher logs read")+(sync.game_log_available?"":" · Game.log not found")+'</p>';
  if(s.location)h+='<div class="small muted">Last logged location: '+esc(s.location.location)+'</div>';
  $("session").innerHTML=h;
  if(s.target_received&&s.target_drop){
    const key="bpf-drop-"+s.target.id+"-"+s.target_drop.time;
    $("dropAlert").textContent="Blueprint received: "+s.target.name+" — "+new Date(s.target_drop.time).toLocaleString("en-GB",{timeZone:"Europe/Berlin"});
    $("dropAlert").classList.remove("hidden");
    let seen=false;try{seen=sessionStorage.getItem(key)==="1";sessionStorage.setItem(key,"1");}catch{}
    if(!seen){
      toast("Target blueprint received: "+s.target.name);
      if("Notification" in window && Notification.permission==="granted")new Notification("Mongrel Hub — Blueprint received",{body:s.target.name});
      if(state.sound)beep();
    }
  }else $("dropAlert").classList.add("hidden");

  const signature=JSON.stringify([sync.history.running,sync.missions_seen,sync.missions_completed,sync.blueprints_received,s.drops.length]);
  if(state.lastHistory!==null && state.lastHistory!==signature){
    loadCatalog().catch(error);
    // Avoid replacing a reputation control while the user is interacting with it.
    if(state.selected && !$("plan").contains(document.activeElement))loadPlan();
    if(!$("tab-reputation").classList.contains("hidden"))loadReputation().catch(error);
  }
  state.lastHistory=signature;
  if(previous && previous.target?.id!==s.target?.id && state.plan)renderPlan();
}
function beep(){
  try{const a=new (window.AudioContext||window.webkitAudioContext)();const o=a.createOscillator(),g=a.createGain();o.connect(g);g.connect(a.destination);o.frequency.value=660;g.gain.value=.06;o.start();o.stop(a.currentTime+.25);o.onended=()=>a.close();}catch{}
}
async function loadSession(){renderSession(await api("/session"));}
async function loadReputation(){
  state.reputation=(await api("/reputation")).items;
  renderReputation();
}
function renderReputation(){
  const q=$("repSearch").value.toLowerCase();
  $("allRep").innerHTML=state.reputation.filter(r=>r.label.toLowerCase().includes(q)).map(repControl).join("");
}
async function loadHistory(){
  const d=await api("/history?limit=150");
  $("history").innerHTML='<p class="muted small">'+num(d.total)+' contracts found in logs. Showing the latest '+d.items.length+'.</p><div class="tablewrap"><table><thead><tr><th>Time (Berlin)</th><th>Contract</th><th>Result</th></tr></thead><tbody>'+
    d.items.map(r=>'<tr><td>'+date(r.ended||r.accepted)+'</td><td>'+esc(r.name)+(r.shared?' <span class="small muted">(shared)</span>':"")+'</td><td>'+esc(r.result||"Active / no end logged")+'</td></tr>').join("")+'</tbody></table></div>';
}
function showTab(name){
  for(const t of ["planner","reputation","history"])$("tab-"+t).classList.toggle("hidden",t!==name);
  document.querySelectorAll("[data-tab]").forEach(b=>b.classList.toggle("active",b.dataset.tab===name));
  if(name==="reputation")loadReputation().catch(error);
  if(name==="history")loadHistory().catch(error);
}
async function changed(){
  await Promise.all([loadCatalog(),loadPlan(),loadSession(),$("tab-reputation").classList.contains("hidden")?Promise.resolve():loadReputation()]);
}
async function setRep(body){
  await api("/reputation",body);toast("Reputation saved");await changed();
}

document.addEventListener("click",async e=>{
  const t=e.target.closest("button");
  if(!t){if(!e.target.closest(".searchbox"))closeSuggestions();return;}
  try{
    if(t.dataset.tab){showTab(t.dataset.tab);return;}
    if(t.dataset.pick){await selectBlueprint(t.dataset.pick);return;}
    if(t.dataset.track){
      state.sound=true;
      if("Notification" in window && Notification.permission==="default")Notification.requestPermission().catch(()=>{});
      await api("/session",{blueprint:t.dataset.track,include_current_game_session:true});
      await loadSession();renderPlan();toast("Now tracking this blueprint");return;
    }
    if(t.dataset.saveExact){
      const input=[...t.closest(".rep").querySelectorAll("[data-exact]")][0];
      if(input.value==="")throw new Error("Enter a reputation value");
      await setRep({track:t.dataset.saveExact,value:Number(input.value)});return;
    }
    if(t.dataset.resetRep){await setRep({track:t.dataset.resetRep,reset:true});return;}
    if(t.dataset.resetOwned){await api("/owned",{blueprint:t.dataset.resetOwned,reset:true});await changed();return;}
    if(t.dataset.repFarm){
      const d=await api("/reputation/farm?"+new URLSearchParams({track:t.dataset.repFarm}));
      const out=t.closest(".rep").querySelector(".rep-farm");
      const steps=d.path?.steps||[];
      out.innerHTML=steps.length?steps.map(s=>'<p>'+esc(s.from_rank)+" → "+esc(s.to_rank)+": "+(s.best?esc(s.best.title)+" · "+num(s.best.rep)+" rep · ~"+s.best.runs+" runs":"No accessible contract found")+'</p>').join("")+(d.path.assumed_start?'<p class="muted">Assumes the lowest rank.</p>':""):'<p>No further rank listed.</p>';
      return;
    }
    if(t.id==="moreSources"){state.sourceLimit+=30;renderPlan();return;}
    if(t.id==="resetSession"){await api("/session",{reset:true});await loadSession();return;}
    if(t.id==="stopTracking"){await api("/session",{blueprint:null});await loadSession();renderPlan();return;}
  }catch(err){error(err);}
});
document.addEventListener("change",async e=>{
  const t=e.target;
  try{
    if(t.dataset.owned){await api("/owned",{blueprint:t.dataset.owned,owned:t.checked});await changed();}
    else if(t.dataset.rep&&t.value){await setRep({track:t.dataset.rep,rank:t.value});}
    else if(t.id==="system"){state.system=t.value;await loadPlan();}
    else if(t.id==="category"||t.id==="ownership"){state.offset=0;await loadCatalog();}
  }catch(err){error(err);await changed().catch(()=>{});}
});
$("search").addEventListener("input",searchChanged);
$("search").addEventListener("keydown",e=>{
  if(e.key==="ArrowDown"||e.key==="ArrowUp"){
    if(!state.suggestions.length)return;
    e.preventDefault();
    state.activeSuggestion=(state.activeSuggestion+(e.key==="ArrowDown"?1:-1)+state.suggestions.length)%state.suggestions.length;
    renderSuggestions();
  }else if(e.key==="Enter"){
    const b=state.suggestions[Math.max(0,state.activeSuggestion)];
    if(b&&$("search").value.trim()){e.preventDefault();selectBlueprint(b.id).catch(error);}
  }else if(e.key==="Escape")closeSuggestions();
});
$("prev").addEventListener("click",()=>{state.offset=Math.max(0,state.offset-state.limit);loadCatalog().catch(error);});
$("next").addEventListener("click",()=>{state.offset+=state.limit;loadCatalog().catch(error);});
$("repSearch").addEventListener("input",renderReputation);
async function syncFromLogs(b){
  if(b)b.disabled=true;
  try{renderSession(await api("/sync",{}));await changed();toast("Logs synchronized — reputation and guidance refreshed");}catch(e){error(e);}finally{if(b)b.disabled=false;}
}
document.addEventListener("click",e=>{const t=e.target.closest?.("[data-sync-logs]");if(t)syncFromLogs(t);});
$("sync").addEventListener("click",async()=>{
  await syncFromLogs($("sync"));
});
$("refresh").addEventListener("click",async()=>{
  const b=$("refresh");b.disabled=true;b.textContent="Refreshing…";
  try{
    const d=await api("/refresh",{});
    await changed();
    if(d.refreshed)toast("SCMDB catalog refreshed");else error(new Error("Refresh failed; continuing with the cached catalog. "+d.error));
  }catch(e){error(e);}finally{b.disabled=false;b.textContent="Refresh SCMDB data";}
});

(async()=>{
  try{
    await loadCatalog();
    await loadSession();
    const initial=new URL(location.href).searchParams.get("blueprint")||state.session?.target?.id;
    if(initial)await selectBlueprint(initial);
  }catch(e){error(e);}
  let busy=false;
  setInterval(async()=>{
    if(busy||document.hidden)return;
    busy=true;
    try{await loadSession();}catch(e){console.warn(e);}finally{busy=false;}
  },5000);
})();
})();
