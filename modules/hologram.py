"""
Hologram views (Spooner-style).
On-foot: suit + equipped guns.
Ship: party fleet with health/shields.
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
body { margin:0; background:#05070a; color:#7dd3fc; font-family:system-ui; overflow:hidden; }
#stage { width:100vw; height:100vh; }
.panel { position:absolute; top:12px; left:12px; background:rgba(10,15,26,0.9); padding:10px 14px; border-radius:8px; border:1px solid #1e293b; font-size:12px; }
</style>
<script src="https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js"></script>
</head>
<body>
<div id="stage"></div>
<div class="panel" id="info">On-foot hologram — waiting for telemetry</div>
<script>
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(50, innerWidth/innerHeight, 0.1, 100);
camera.position.set(0, 1.2, 3);
const renderer = new THREE.WebGLRenderer({antialias:true});
renderer.setSize(innerWidth, innerHeight);
document.getElementById("stage").appendChild(renderer.domElement);

// Simple suit body
const body = new THREE.Mesh(new THREE.CylinderGeometry(0.3, 0.4, 1.4, 16), new THREE.MeshBasicMaterial({color:0x1e3a5f, wireframe:true}));
body.position.y = 0.7;
scene.add(body);
const head = new THREE.Mesh(new THREE.SphereGeometry(0.2, 16, 16), new THREE.MeshBasicMaterial({color:0x7dd3fc, wireframe:true}));
head.position.y = 1.6;
scene.add(head);

// Gun slots
const backGun = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.6, 0.08), new THREE.MeshBasicMaterial({color:0x4ade80, wireframe:true}));
backGun.position.set(0.25, 1.1, -0.2);
scene.add(backGun);
const handGun = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.3, 0.06), new THREE.MeshBasicMaterial({color:0xf59e0b, wireframe:true}));
handGun.position.set(-0.35, 0.9, 0.3);
scene.add(handGun);

function animate() {
  requestAnimationFrame(animate);
  body.rotation.y += 0.005;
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
body { margin:0; background:#05070a; color:#e2e8f0; font-family:system-ui; overflow:hidden; }
#stage { width:100vw; height:100vh; }
.panel { position:absolute; top:12px; left:12px; background:rgba(10,15,26,0.9); padding:10px 14px; border-radius:8px; border:1px solid #1e293b; font-size:12px; max-width:280px; }
.ship { margin:4px 0; }
.bar { height:6px; background:#1e293b; border-radius:3px; overflow:hidden; }
.bar > div { height:100%; }
</style>
<script src="https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js"></script>
</head>
<body>
<div id="stage"></div>
<div class="panel" id="list">Party fleet — waiting</div>
<script>
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(60, innerWidth/innerHeight, 0.1, 200);
camera.position.set(0, 8, 18);
const renderer = new THREE.WebGLRenderer({antialias:true});
renderer.setSize(innerWidth, innerHeight);
document.getElementById("stage").appendChild(renderer.domElement);

const ships = [];
function makeShip(i, total) {
  const g = new THREE.Group();
  const hull = new THREE.Mesh(new THREE.ConeGeometry(0.4, 1.6, 8), new THREE.MeshBasicMaterial({color:0x7dd3fc, wireframe:true}));
  hull.rotation.x = Math.PI/2;
  g.add(hull);
  const angle = (i / Math.max(total,1)) * Math.PI * 2;
  g.position.set(Math.cos(angle)*4, 0, Math.sin(angle)*4);
  scene.add(g);
  ships.push(g);
  return g;
}

function animate() {
  requestAnimationFrame(animate);
  ships.forEach(s => s.rotation.y += 0.01);
  renderer.render(scene, camera);
}
animate();

async function tick() {
  try {
    const r = await fetch("/api/live/members");
    const d = await r.json();
    const members = d.members || [];
    // clear old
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
