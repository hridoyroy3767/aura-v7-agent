/* AURA v13.1 — interactive 3D architecture, built from the real codebase layout:
 *   apps/desktop/src/gen1        → the UI you see (orb, chat, pages)
 *   apps/desktop/src/bridge      → the translators (shim, backend, VoiceEngine)
 *   ipc_call (Tauri Rust)        → the IPC door, 11 ops, local socket
 *   runtime/myagent              → the Python brain (intents, planner, policy, tasks)
 *   runtime/myagent/tools        → the hands (49 verbs, own browser, vision control)
 *   runtime/myagent/providers    → the AI eyes (Gemini / Groq / OpenRouter / Grok)
 */
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const BG = 0x070d12;
const scene = new THREE.Scene();
scene.background = new THREE.Color(BG);
scene.fog = new THREE.Fog(BG, 40, 90);

const camera = new THREE.PerspectiveCamera(50, innerWidth / innerHeight, 0.1, 200);
camera.position.set(10, 9, 24);

const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setSize(innerWidth, innerHeight);
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
document.getElementById('scene').appendChild(renderer.domElement);

const controls = new OrbitControls(camera, renderer.domElement);
controls.target.set(0, 0, 0);
controls.enableDamping = true;
controls.autoRotate = true;
controls.autoRotateSpeed = 0.7;

scene.add(new THREE.AmbientLight(0x88aaaa, 0.9));
const key = new THREE.PointLight(0x9fe8ee, 900, 80); key.position.set(12, 16, 14); scene.add(key);
const rim = new THREE.PointLight(0x31999d, 500, 70); rim.position.set(-14, -10, -10); scene.add(rim);

/* ---------- data: the real architecture ---------- */
const LAYERS = [
  { y: 8,  name: 'Desktop UI — তুমি যা দেখো',      color: 0x2f8f97 },
  { y: 4,  name: 'Bridge — দোভাষী (TS)',           color: 0x2f7fa0 },
  { y: 0,  name: 'IPC দরজা — ১১টি op (Tauri Rust)', color: 0x8a6bb0 },
  { y: -4, name: 'Runtime মস্তিষ্ক — Python',       color: 0xb08a4a },
  { y: -8, name: 'Tools + Providers — হাত-পা ও চোখ', color: 0x4aa06a },
];

const NODES = {
  chat:      { layer: 0, x: -8,  z: 0,  label: 'Chat + বাংলা কমান্ড', desc: 'তুমি চ্যাটে বাংলা বা ইংরেজি যা লেখো তা এখান থেকেই যাত্রা শুরু করে। বাংলা কমান্ড অফলাইনেও বোঝে।' },
  orb:       { layer: 0, x: -2.5, z: 1.5, label: 'Orb + Voice বাটন', desc: 'গোল অর্ব আর মাইক বাটন। START AI চাপলে ভয়েস ইঞ্জিন চালু হয়, কথা বললে live ক্যাপশন দেখায়।' },
  pages:     { layer: 0, x: 3,  z: 1.5, label: 'Skills / Tasks / Status', desc: 'আসল পেজগুলো: Skills পেজে ৪৯ ক্ষমতার তালিকা, Tasks পেজে রানটাইমের আসল কাজের রেকর্ড, Status পেজে ডিভাইস সেলফ-টেস্ট।' },
  settings:  { layer: 0, x: 8,  z: 0,  label: 'Settings → Providers', desc: 'এখানে Gemini / Groq / OpenRouter-এর API key বসাও, Test connection দিলে মডেলের তালিকা চিপ হয়ে আসে।' },

  shim:      { layer: 1, x: -8,  z: 0,  label: 'shim.ts — /v1 দোভাষী', desc: 'UI-র ভাষা আর ব্রিজের ভাষা মেলায়। /v1/tasks, /v1/tools — সব আসল রানটাইম থেকে আনে।' },
  backend:   { layer: 1, x: -2.5, z: 0,  label: 'backend.ts — রাউটার', desc: 'সব রিকোয়েস্ট এখান দিয়ে যায়। /registry, /records/tasks, /selftest রুট এখানে।' },
  voiceeng:  { layer: 1, x: 3,  z: 0,  label: 'VoiceEngine — Live', desc: 'AURA-র নিজের ভয়েস ইঞ্জিন। মাইকের আওয়াজ Gemini Live-এ পাঠায়, উত্তর শোনায়, Heard:/Speaking: ক্যাপশন দেখায়।' },
  approval:  { layer: 1, x: 8,  z: 0,  label: 'Allow / Deny কার্ড', desc: 'বিপজ্জনক কাজের (R2) আগে এই কার্ড আসে। তুমি Allow না দিলে কিছুই হয় না — এটাই AURA-র নিরাপত্তার মূল দরজা।' },
  cloud:     { layer: 1, x: 12.5, z: -2, label: 'Gemini Live (ক্লাউড)', desc: 'গুগলের লাইভ ভয়েস সার্ভিস। WebSocket-এ আওয়াজ যায় আর আসে। ভয়েস ছাড়া বাকি সব তোমার পিসিতেই চলে।', cloud: true },

  tauri:     { layer: 2, x: -4,  z: 0,  label: 'Tauri (Rust) — ipc_call', desc: 'UI আর রানটাইমের মাঝের মজবুত দরজা। API key কখনো UI-তে আসে না — Rust নিরাপদে রাখে।' },
  socket:    { layer: 2, x: 4,  z: 0,  label: 'লোকাল সকেট — ১১ op', desc: 'Ping, ChatSubmit, ToolInvoke, TaskList, CancelTask, ConfirmResult — এই ১১টি নির্দিষ্ট দরজা দিয়েই সব কাজ রানটাইমে ঢোকে।' },

  intents:   { layer: 3, x: -8,  z: 0,  label: 'local_intents — বাংলা বোঝে', desc: '"ভলিউম বাড়াও", "ক্লিক করো", "গান চালাও" — কমন কমান্ড AI ছাড়াই, সাথে সাথে বোঝে।' },
  planner:   { layer: 3, x: -2.5, z: 1.5, label: 'Planner — পরিকল্পনা', desc: 'বড় কাজকে ছোট ছোট ধাপে ভাঙে। দরকার হলে AI-কে দিয়ে প্ল্যান বানায়, নাহলে লোকাল প্ল্যান।' },
  policy:    { layer: 3, x: 3,  z: 1.5, label: 'Policy gate — নিরাপত্তা', desc: 'প্রতিটা কাজ এখানে পরীক্ষা হয়: R0/R1 নিজে হয়, R2 হলে Allow কারcard, DENY হলে কখনই না। ভয়েস কখনো R2 চালাতে পারে না।' },
  tasks:     { layer: 3, x: 8,  z: 0,  label: 'Tasks + Storage (SQLite)', desc: 'প্রতিটা কাজের আসল রেকর্ড — তোমার দেওয়া goal, অবস্থা, কোন টুল চলেছে — সব ডিস্কে সেভ থাকে।' },
  memory:    { layer: 3, x: -2.5, z: -1.5, label: 'Memory + Verifier', desc: 'সেভ করা তথ্য মনে রাখে। Verifier দেখে কাজ সত্যিই হয়েছে কিনা — মিথ্যা সফলতা বলে না।' },

  executor:  { layer: 4, x: -8,  z: 0,  label: 'Executor — ৪৯ verb', desc: '৪৯টি ক্ষমতার হাত। policy অনুমতি দিলে তবেই চলে। প্রতিটা ফলাফল সৎভাবে রিপোর্ট করে।' },
  browser:   { layer: 4, x: -2.5, z: 1.5, label: 'AURA-র নিজের ব্রাউজার', desc: 'ইউটিউব এখানেই খোলে — আলাদা কোনো ব্রাউজারে নয়। গান বাজছে কিনা ট্যাব দেখে কনফার্ম করে।' },
  vision:    { layer: 4, x: 3,  z: 1.5, label: 'Vision control — দেখে ক্লিক', desc: '৩ ধাপে খোঁজে: আগে UIA দিয়ে লেখা (AI লাগে না) → না পেলে AI চোখ → তাও না পারলে A1-H6 গ্রিড। কখনো আন্দাজে ক্লিক করে না।' },
  uia:       { layer: 4, x: 8,  z: 0,  label: 'UIA — লেখা খুঁজে ক্লিক', desc: 'উইন্ডোর নিজের অ্যাক্সেসিবিলিটি ট্রি থেকে বাটনের আসল জায়গা বের করে — নির্ভুল, অফলাইন, প্রাইভেট।' },
  providers: { layer: 4, x: -2.5, z: -1.5, label: 'AI: Gemini / Groq / OpenRouter / Grok', desc: 'তোমার দেওয়া key দিয়ে তোমার বেছে নেওয়া AI। চ্যাট, প্ল্যান, আর ছবি দেখার কাজে লাগে।', cloud: true },
};

const EDGES = [
  ['chat', 'shim'], ['orb', 'voiceeng'], ['pages', 'shim'], ['settings', 'backend'],
  ['shim', 'backend'], ['backend', 'approval'],
  ['backend', 'tauri'], ['voiceeng', 'tauri'], ['tauri', 'socket'],
  ['socket', 'intents'], ['socket', 'planner'], ['planner', 'policy'], ['intents', 'policy'],
  ['policy', 'tasks'], ['policy', 'memory'], ['policy', 'executor'],
  ['executor', 'browser'], ['executor', 'vision'], ['executor', 'uia'],
  ['vision', 'providers'], ['planner', 'providers'], ['voiceeng', 'cloud'],
  ['voiceeng', 'socket'],
];

const FLOWS = {
  cmd: {
    title: '① তুমি কমান্ড দিলে',
    steps: [
      { at: 'chat',    text: 'তুমি লেখো — যেমন "ভলিউম ৫০ করো" (বাংলায় বা ইংরেজিতে)' },
      { at: 'shim',    text: 'shim.ts কথাটা ব্রিজের ভাষায় অনুবাদ করে' },
      { at: 'backend', text: 'backend.ts বুঝে এটা কোন রিকোয়েস্ট — এখানে /chat' },
      { at: 'tauri',   text: 'Tauri-র ipc_call — Rust দরজা দিয়ে ভেতরে' },
      { at: 'socket',  text: 'লোকাল সকেট দিয়ে Python রানটাইমে পৌঁছায় (ChatSubmit op)' },
      { at: 'intents', text: 'local_intents বাংলা কমান্ডটা চেনে — AI লাগে না' },
      { at: 'policy',  text: 'Policy gate: এটা R1 (সহজ) — নিজেই অনুমোদন' },
      { at: 'executor', text: 'Executor ৪৯ হাতের ঠিক হাতটা চালায় — set_volume চলে' },
      { at: 'tasks',   text: 'কাজের রেকর্ড SQLite-এ সেভ হয় — Tasks পেজে দেখবে' },
      { at: 'chat',    text: 'ফলাফল UI-তে আসে: "ভলিউম ৫০% করা হয়েছে" ✅' },
    ],
  },
  voice: {
    title: '② ভয়েসে বললে',
    steps: [
      { at: 'orb',      text: 'তুমি START AI চাপো, মাইকে বলো — "গান চালাও"' },
      { at: 'voiceeng', text: 'VoiceEngine আওয়াজ Gemini Live-এ পাঠায় (WebSocket)' },
      { at: 'cloud',    text: 'গুগলের Live সার্ভিস কথাটা বোঝে — স্ক্রিনে দেখায় Heard: "গান চালাও"' },
      { at: 'voiceeng', text: 'AURA উত্তর দেয় গলায় — স্ক্রিনে Speaking: "চালাচ্ছি…"' },
      { at: 'socket',   text: 'কাজের কথা হলে ToolInvoke — শুধু নিরাপদ (R0/R1) কাজ ভয়েসে চলে' },
      { at: 'policy',   text: 'Policy gate আবারও পরীক্ষা করে — ভয়েস কখনো বিপজ্জনক কাজ চালাতে পারে না' },
      { at: 'executor', text: 'play_youtube চলে, গান বাজে — ফল ভয়েসেই শোনায় ✅' },
    ],
  },
  vision: {
    title: '③ স্ক্রিন দেখে ক্লিক',
    steps: [
      { at: 'chat',     text: 'তুমি বলো — "WiFi বাটনে ক্লিক করো" (বাংলায় বা ইংরেজিতে)' },
      { at: 'socket',   text: 'রানটাইম বোঝে এটা screen_click — R2, আগে অনুমতি লাগবে' },
      { at: 'approval', text: 'Allow/Deny কার্ড আসে — কী হবে তা দেখিয়ে। তুমি Allow দাও' },
      { at: 'policy',   text: 'Policy অনুমতি যাচাই করে টোকেন দিয়ে কাজ এগোতে দেয়' },
      { at: 'executor', text: 'Vision control প্রথম ধাপ: UIA দিয়ে স্ক্রিনে লেখা "WiFi" খোঁজে' },
      { at: 'uia',      text: 'পেলেই আসল জায়গা — AI লাগেনি, ছবি বাইরে যায়নি, নির্ভুল ক্লিক ✅' },
      { at: 'providers', text: 'না পেলে AI চোখে পর্দা দেখে; তাও না পারলে A1-H6 গ্রিডে ঘর চেনে' },
    ],
  },
  yt: {
    title: '④ ইউটিউবে গান',
    steps: [
      { at: 'chat',    text: 'তুমি বলো — "ফার্স্ট গানটি চালাও" বা "Deshgan chalao"' },
      { at: 'intents', text: 'local_intents বোঝে — অর্ডিনাল (ফার্স্ট/সেকেন্ড/থার্ড) কমান্ডও চেনে' },
      { at: 'policy',  text: 'play_youtube — R1, সরাসরি চলতে পারে' },
      { at: 'executor', text: 'Executor AURA-র নিজের ব্রাউজারে ইউটিউব খোলে, রেজাল্ট লিস্ট দেখায়' },
      { at: 'browser', text: 'ঠিক সেই গানটা নিজেই চালু করে — তোমাকে কিছু করতে বলে না' },
      { at: 'tasks',   text: 'ট্যাবের আসল টাইটেল দেখে কনফার্ম — playing_confirmed ✅' },
    ],
  },
};

/* ---------- build the scene ---------- */
const nodePos = {};   // id -> THREE.Vector3
const nodeMesh = {};  // id -> mesh
const baseColor = {};

function labelSprite(text, small) {
  const pad = 18, fs = small ? 30 : 40;
  const cv = document.createElement('canvas');
  const ctx = cv.getContext('2d');
  ctx.font = `600 ${fs}px "Hind Siliguri","Noto Sans Bengali","Segoe UI",sans-serif`;
  const w = Math.ceil(ctx.measureText(text).width) + pad * 2;
  cv.width = w; cv.height = fs + pad * 2;
  const c2 = cv.getContext('2d');
  c2.font = ctx.font;
  c2.fillStyle = '#0b181fcc';
  c2.strokeStyle = '#2a5a62'; c2.lineWidth = 3;
  c2.beginPath(); c2.roundRect(2, 2, cv.width - 4, cv.height - 4, 16); c2.fill(); c2.stroke();
  c2.fillStyle = '#dff6f8'; c2.textBaseline = 'middle';
  c2.fillText(text, pad, cv.height / 2 + 2);
  const tex = new THREE.CanvasTexture(cv);
  tex.colorSpace = THREE.SRGBColorSpace;
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, transparent: true, depthWrite: false }));
  const scale = small ? 0.016 : 0.02;
  sp.scale.set(cv.width * scale, cv.height * scale, 1);
  return sp;
}

// layer plates
LAYERS.forEach((L) => {
  const g = new THREE.BoxGeometry(22, 0.16, 7);
  const m = new THREE.Mesh(g, new THREE.MeshStandardMaterial({
    color: L.color, transparent: true, opacity: 0.16, roughness: 0.6, metalness: 0.2,
    emissive: L.color, emissiveIntensity: 0.25,
  }));
  m.position.y = L.y;
  scene.add(m);
  const edge = new THREE.LineSegments(new THREE.EdgesGeometry(g),
    new THREE.LineBasicMaterial({ color: L.color, transparent: true, opacity: 0.8 }));
  edge.position.y = L.y;
  scene.add(edge);
  const tag = labelSprite(L.name, true);
  tag.position.set(-13.6, L.y + 0.9, 0);
  scene.add(tag);
});

// nodes
for (const [id, n] of Object.entries(NODES)) {
  const y = LAYERS[n.layer].y + 0.75;
  const color = LAYERS[n.layer].color;
  const mesh = new THREE.Mesh(
    n.cloud ? new THREE.OctahedronGeometry(0.5) : new THREE.SphereGeometry(0.5, 32, 32),
    new THREE.MeshStandardMaterial({ color, emissive: color, emissiveIntensity: 0.55, roughness: 0.35, metalness: 0.35 }));
  mesh.position.set(n.x, y, n.z);
  mesh.userData.id = id;
  scene.add(mesh);
  const label = labelSprite(n.label);
  label.position.set(n.x, y + 1.15, n.z);
  scene.add(label);
  nodePos[id] = mesh.position.clone();
  nodeMesh[id] = mesh;
  baseColor[id] = color;
}

// edges
for (const [a, b] of EDGES) {
  const g = new THREE.BufferGeometry().setFromPoints([nodePos[a], nodePos[b]]);
  scene.add(new THREE.Line(g, new THREE.LineBasicMaterial({ color: 0x3a8a93, transparent: true, opacity: 0.55 })));
}

/* ---------- picking + info panel ---------- */
const ray = new THREE.Raycaster();
const mouse = new THREE.Vector2();
const info = document.getElementById('info');
let downAt = null;
renderer.domElement.addEventListener('pointerdown', (e) => { downAt = [e.clientX, e.clientY]; });
renderer.domElement.addEventListener('pointerup', (e) => {
  if (!downAt || Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]) > 6) return;
  mouse.set((e.clientX / innerWidth) * 2 - 1, -(e.clientY / innerHeight) * 2 + 1);
  ray.setFromCamera(mouse, camera);
  const hit = ray.intersectObjects(Object.values(nodeMesh))[0];
  if (!hit) return;
  const id = hit.object.userData.id;
  const n = NODES[id];
  const neighbors = EDGES.filter(([a, b]) => a === id || b === id)
    .map(([a, b]) => NODES[a === id ? b : a].label);
  info.querySelector('h2').textContent = n.label;
  info.querySelector('p').textContent = n.desc;
  info.querySelector('.links').textContent = 'যাদের সাথে যুক্ত: ' + neighbors.join(' · ');
  info.style.display = 'block';
});
info.querySelector('.close').onclick = () => { info.style.display = 'none'; };

/* ---------- flows: pulse of light travelling the real path ---------- */
const captionEl = document.getElementById('caption');
const stepEl = captionEl.querySelector('.step');
const txtEl = captionEl.querySelector('.txt');
let flow = null, pulse = null;

function clearFlow() {
  flow = null;
  if (pulse) { scene.remove(pulse); pulse = null; }
  captionEl.style.display = 'none';
  document.querySelectorAll('.flows button[data-flow]').forEach((b) => b.classList.remove('on'));
  for (const [id, m] of Object.entries(nodeMesh)) {
    m.material.emissive.setHex(baseColor[id]);
    m.material.emissiveIntensity = 0.55;
    m.scale.setScalar(1);
  }
}
document.getElementById('stopflow').onclick = clearFlow;

function startFlow(key) {
  clearFlow();
  const def = FLOWS[key];
  if (!def) return;
  document.querySelector(`.flows button[data-flow="${key}"]`)?.classList.add('on');
  pulse = new THREE.Mesh(new THREE.SphereGeometry(0.24, 20, 20),
    new THREE.MeshBasicMaterial({ color: 0xbffcff }));
  scene.add(pulse);
  flow = { def, i: 0, t: 0, from: nodePos[def.steps[0].at].clone(), to: null, done: false, hold: 0 };
  pulse.position.copy(flow.from);
  captionEl.style.display = 'block';
  showStep();
}
function showStep() {
  const s = flow.def.steps[flow.i];
  stepEl.textContent = `${flow.def.title} — ধাপ ${flow.i + 1}/${flow.def.steps.length}`;
  txtEl.textContent = s.text;
  for (const [id, m] of Object.entries(nodeMesh)) {
    m.material.emissive.setHex(id === s.at ? 0xbffcff : baseColor[id]);
    m.material.emissiveIntensity = id === s.at ? 1.6 : 0.55;
    m.scale.setScalar(id === s.at ? 1.35 : 1);
  }
}
document.querySelectorAll('.flows button[data-flow]').forEach((b) =>
  b.addEventListener('click', () => startFlow(b.dataset.flow)));

document.getElementById('rotate').onclick = (e) => {
  controls.autoRotate = !controls.autoRotate;
  e.target.textContent = 'অটো-ঘোরা: ' + (controls.autoRotate ? 'চালু' : 'বন্ধ');
};

const SPEED = 3.2; // units per second
function tickFlow(dt) {
  if (!flow || !pulse) return;
  if (flow.done) { flow.hold += dt; if (flow.hold > 2.2) clearFlow(); return; }
  const cur = flow.def.steps[flow.i];
  const nxt = flow.def.steps[flow.i + 1];
  if (!nxt) { flow.done = true; return; }
  const target = nodePos[nxt.at];
  const dist = pulse.position.distanceTo(target);
  if (dist < 0.05) {
    flow.i += 1;
    showStep();
  } else {
    const step = Math.min(dist, SPEED * dt);
    pulse.position.lerp(target, step / dist);
  }
  void cur;
}

/* ---------- main loop ---------- */
addEventListener('resize', () => {
  camera.aspect = innerWidth / innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(innerWidth, innerHeight);
});
let last = performance.now();
(function loop(now) {
  const dt = Math.min(0.05, (now - last) / 1000); last = now;
  controls.update();
  tickFlow(dt);
  renderer.render(scene, camera);
  requestAnimationFrame(loop);
})(last);
