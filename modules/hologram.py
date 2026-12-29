"""
Hologram views (Spooner-style).
On-foot: suit + equipped guns.
Ship: party fleet with health/shields.

Visual polish: denser lighting, solid materials with edge highlights, tighter camera.
"""
from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse
from modules.org import require_permission

router = APIRouter()

ON_FOOT_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>On-Foot Hologram</title>
<style>
body { margin:0; background:#03050a; color:#7dd3fc; font-family:system-ui; overflow:hidden; }
#stage { width:100vw; height:100vh; }
.panel { position:absolute; top:12px; left:12px; background:rgba(8,12,20,0.85); padding:10px 14px; border-radius:6px; border:1px solid #1e3a5f; font-size:12px; backdrop-filter:blur(4px); }
</style>
<script src="https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js"></script>
</head>
<body>
<div id="stage"></div>
<div class="panel" id="info">On-foot hologram — waiting for telemetry</div>
<script>
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x03050a);
const camera = new THREE.PerspectiveCamera(45, innerWidth/innerHeight, 0.1, 100);
camera.position.set(0, 1.4, 3.2);
const renderer = new THREE.WebGLRenderer({antialias:true});
renderer.setSize(innerWidth, innerHeight);
renderer.setPixelRatio(window.devicePixelRatio || 1);
document.getElementById("stage").appendChild(renderer.domElement);

// Soft ambient + directional for density
scene.add(new THREE.AmbientLight(0x1e3a5f, 0.6));
const key = new THREE.DirectionalLight(0x7dd3fc, 0.8);
key.position.set(2, 4, 3);
scene.add(key);

// Suit body — solid with edge wire
const bodyMat = new THREE.MeshPhongMaterial({color:0x0f2744, shininess:30, emissive:0x061422});
const body = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.38, 1.35, 24), bodyMat);
body.position.y = 0.7;
scene.add(body);
const bodyEdge = new THREE.Mesh(new THREE.CylinderGeometry(0.29, 0.39, 1.36, 24), new THREE.MeshBasicMaterial({color:0x38bdf8, wireframe:true, transparent:true, opacity:0.35}));
bodyEdge.position.copy(body.position);
scene.add(bodyEdge);

const head = new THREE.Mesh(new THREE.SphereGeometry(0.18, 24, 24), new THREE.MeshPhongMaterial({color:0x7dd3fc, shininess:60, emissive:0x1e3a5f}));
head.position.y = 1.55;
scene.add(head);

// Guns — solid with accent
const gunMat = new THREE.MeshPhongMaterial({color:0x4ade80, shininess:40});
const backGun = new THREE.Mesh(new THREE.BoxGeometry(0.07, 0.55, 0.07), gunMat);
backGun.position.set(0.22, 1.05, -0.18);
scene.add(backGun);
const handGun = new THREE.Mesh(new THREE.BoxGeometry(0.05, 0.28, 0.05), new THREE.MeshPhongMaterial({color:0xf59e0b, shininess:40}));
handGun.position.set(-0.32, 0.85, 0.28);
scene.add(handGun);

function animate() {
  requestAnimationFrame(animate);
  body.rotation.y += 0.004;
  bodyEdge.rotation.y = body.rotation.y;
  renderer.render(scene, camera);
}
animate();

async function tick() {
  try {
    const r = await fetch("/api/telemetry/latest");
    const d = await r.json();
    const p = d.player || {};
    document.getElementById("info").textContent =
      `Health ${p.health ?? "—"}  Oxygen ${p.oxygen ?? "—"}  Suit ${p.suit || "—"}`;
  } catch(e) {}
  setTimeout(tick, 1500);
}
tick();
window.addEventListener("resize", () => {
  camera.aspect = innerWidth/innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(innerWidth, innerHeight);
});
</script>
</body>
</html>
"""

FLEET_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Party Fleet Hologram</title>
<style>
body { margin:0; background:#03050a; color:#e2e8f0; font-family:system-ui; overflow:hidden; }
#stage { width:100vw; height:100vh; }
.panel { position:absolute; top:12px; left:12px; background:rgba(8,12,20,0.85); padding:10px 14px; border-radius:6px; border:1px solid #1e3a5f; font-size:12px; max-width:280px; backdrop-filter:blur(4px); }
.ship { margin:4px 0; }
.bar { height:5px; background:#1e293b; border-radius:3px; overflow:hidden; margin-top:2px; }
.bar > div { height:100%; }
</style>
<script src="https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js"></script>
</head>
<body>
<div id="stage"></div>
<div class="panel" id="list">Party fleet — waiting</div>
<script>
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x03050a);
const camera = new THREE.PerspectiveCamera(50, innerWidth/innerHeight, 0.1, 200);
camera.position.set(0, 6, 14);
const renderer = new THREE.WebGLRenderer({antialias:true});
renderer.setSize(innerWidth, innerHeight);
renderer.setPixelRatio(window.devicePixelRatio || 1);
document.getElementById("stage").appendChild(renderer.domElement);

scene.add(new THREE.AmbientLight(0x1e3a5f, 0.5));
const key = new THREE.DirectionalLight(0x7dd3fc, 0.7);
key.position.set(4, 8, 6);
scene.add(key);

const ships = [];
function makeShip(i, total) {
  const g = new THREE.Group();
  const hullMat = new THREE.MeshPhongMaterial({color:0x0f2744, shininess:40, emissive:0x061422});
  const hull = new THREE.Mesh(new THREE.ConeGeometry(0.35, 1.4, 12), hullMat);
  hull.rotation.x = Math.PI/2;
  g.add(hull);
  const edge = new THREE.Mesh(new THREE.ConeGeometry(0.36, 1.42, 12), new THREE.MeshBasicMaterial({color:0x38bdf8, wireframe:true, transparent:true, opacity:0.4}));
  edge.rotation.x = Math.PI/2;
  g.add(edge);
  const angle = (i / Math.max(total,1)) * Math.PI * 2;
  g.position.set(Math.cos(angle)*3.5, 0, Math.sin(angle)*3.5);
  scene.add(g);
  ships.push(g);
  return g;
}

function animate() {
  requestAnimationFrame(animate);
  ships.forEach(s => s.rotation.y += 0.008);
  renderer.render(scene, camera);
}
animate();

async function tick() {
  try {
    const r = await fetch("/api/live/members");
    const d = await r.json();
    const members = d.members || [];
    ships.forEach(s => scene.remove(s));
    ships.length = 0;
    members.forEach((m, i) => makeShip(i, members.length));
    const html = members.map(m => {
      const hull = m.hull ?? 100;
      const sh = m.shields ?? 100;
      return `<div class="ship"><strong>${m.name || m.id}</strong><div class="bar"><div style="width:${hull}%;background:#4ade80"></div></div><div class="bar"><div style="width:${sh}%;background:#38bdf8"></div></div></div>`;
    }).join("") || "No party members";
    document.getElementById("list").innerHTML = html;
  } catch(e) {}
  setTimeout(tick, 2000);
}
tick();
window.addEventListener("resize", () => {
  camera.aspect = innerWidth/innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(innerWidth, innerHeight);
});
</script>
</body>
</html>
"""

@router.get("/onfoot", response_class=HTMLResponse)
async def onfoot_hologram():
    return ON_FOOT_HTML

@router.get("/fleet", response_class=HTMLResponse)
async def fleet_hologram():
    return FLEET_HTML
