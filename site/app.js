import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

const TYPE_COLORS = {
  decision: 0x67e8f9,
  architecture: 0x818cf8,
  bugfix: 0xfb7185,
  fact: 0x94a3b8,
  preference: 0xfbbf24,
  episode: 0x34d399,
  tool_outcome: 0x38bdf8,
  guardrail: 0xf472b6,
};

const KIND_COLORS = {
  repo: 0xc4b5fd,
  file: 0xa5b4fc,
  service: 0x67e8f9,
  person: 0xfda4af,
  concept: 0xddd6fe,
  tool: 0x6ee7b7,
  bug: 0xfca5a5,
};

const SNIPPETS = {
  cursor: `{
  "mcpServers": {
    "agent-memory": {
      "command": "agent-memory-mcp",
      "args": ["serve"]
    }
  }
}`,
  claude: `{
  "mcpServers": {
    "agent-memory": {
      "type": "stdio",
      "command": "agent-memory-mcp",
      "args": ["serve"]
    }
  }
}`,
  codex: `[mcp_servers.agent-memory]
command = "agent-memory-mcp"
args = ["serve"]`,
  gemini: `{
  "mcpServers": {
    "agent-memory": {
      "command": "agent-memory-mcp",
      "args": ["serve"]
    }
  }
}`,
};

const SESSION_STEPS = [
  {
    text: "New Cursor session starts. The agent asks memory_context_pack for standing guardrails.",
    match: ["guardrail", "Local-first", "Never require cloud"],
  },
  {
    text: "Recall architecture: WAL SQLite + FTS5 + entity graph, without the user restating it.",
    match: ["architecture", "WAL", "MemoryStore", "FTS5"],
  },
  {
    text: "A search bug appears. Hybrid recall surfaces the FTS5 sanitizer bugfix from last week.",
    match: ["bugfix", "Sanitize FTS5", "bug-fts5"],
  },
  {
    text: "The agent stores a new decision and links Cursor → MCP → MemoryStore.",
    match: ["decision", "newline-delimited", "Cursor", "MCP"],
  },
  {
    text: "Session ends as an episode. The next chat can recall this run across clients.",
    match: ["episode", "Session:", "agent-memory-mcp"],
  },
];

const canvas = document.getElementById("graph");
const tooltip = document.getElementById("tooltip");
const inspector = document.getElementById("inspector");
const statsEl = document.getElementById("stats");
const searchEl = document.getElementById("search");
const banner = document.getElementById("session-banner");
const snippetEl = document.getElementById("snippet");

const state = {
  graph: { nodes: [], edges: [] },
  details: new Map(),
  typeFilter: new Set(),
  kindFilter: new Set(),
  query: "",
  highlightIds: new Set(),
  simulating: false,
  positions: new Map(),
};

const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
const scene = new THREE.Scene();
scene.fog = new THREE.FogExp2(0x050814, 0.035);
const camera = new THREE.PerspectiveCamera(55, 1, 0.1, 200);
camera.position.set(0, 4, 18);
const controls = new OrbitControls(camera, canvas);
controls.enableDamping = true;
controls.autoRotate = true;
controls.autoRotateSpeed = 0.45;

scene.add(new THREE.AmbientLight(0x9fb4d8, 0.55));
const key = new THREE.PointLight(0x67e8f9, 40, 80);
key.position.set(8, 10, 12);
scene.add(key);
const fill = new THREE.PointLight(0xc4b5fd, 28, 80);
fill.position.set(-10, -4, -8);
scene.add(fill);

const stars = new THREE.Points(
  new THREE.BufferGeometry(),
  new THREE.PointsMaterial({ color: 0x93c5fd, size: 0.035, transparent: true, opacity: 0.7 })
);
{
  const positions = [];
  for (let i = 0; i < 900; i += 1) {
    positions.push((Math.random() - 0.5) * 80, (Math.random() - 0.5) * 80, (Math.random() - 0.5) * 80);
  }
  stars.geometry.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
}
scene.add(stars);

const nodeGroup = new THREE.Group();
const edgeGroup = new THREE.Group();
scene.add(edgeGroup);
scene.add(nodeGroup);

const raycaster = new THREE.Raycaster();
const pointer = new THREE.Vector2();
let hovered = null;
let selected = null;

function nodeColor(node) {
  if (node.kind === "memory") return TYPE_COLORS[node.memory_type] || 0x67e8f9;
  return KIND_COLORS[node.entity_kind] || 0xc4b5fd;
}

function nodeRadius(node) {
  if (node.kind === "memory") return 0.28 + (node.importance || 0.5) * 0.18;
  return 0.18;
}

function layout(nodes, edges) {
  const byId = new Map(nodes.map((node, index) => [node.id, index]));
  const cached = nodes.every((node) => state.positions.has(node.id));
  if (cached) {
    nodes.forEach((node) => {
      const pos = state.positions.get(node.id);
      node.x = pos.x;
      node.y = pos.y;
      node.z = pos.z;
    });
    return;
  }
  nodes.forEach((node, index) => {
    const phi = Math.acos(-1 + (2 * index) / Math.max(nodes.length, 1));
    const theta = Math.sqrt(nodes.length * Math.PI) * phi;
    const radius = node.kind === "memory" ? 5.2 : 7.4;
    node.x = radius * Math.cos(theta) * Math.sin(phi);
    node.y = radius * Math.sin(theta) * Math.sin(phi);
    node.z = radius * Math.cos(phi);
    node.vx = 0;
    node.vy = 0;
    node.vz = 0;
  });

  for (let step = 0; step < 90; step += 1) {
    for (let i = 0; i < nodes.length; i += 1) {
      for (let j = i + 1; j < nodes.length; j += 1) {
        const a = nodes[i];
        const b = nodes[j];
        let dx = a.x - b.x;
        let dy = a.y - b.y;
        let dz = a.z - b.z;
        const dist = Math.hypot(dx, dy, dz) || 0.01;
        const force = 0.55 / (dist * dist);
        dx = (dx / dist) * force;
        dy = (dy / dist) * force;
        dz = (dz / dist) * force;
        a.vx += dx;
        a.vy += dy;
        a.vz += dz;
        b.vx -= dx;
        b.vy -= dy;
        b.vz -= dz;
      }
    }
    edges.forEach((edge) => {
      const a = nodes[byId.get(edge.source)];
      const b = nodes[byId.get(edge.target)];
      if (!a || !b) return;
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const dz = b.z - a.z;
      const dist = Math.hypot(dx, dy, dz) || 0.01;
      const pull = (dist - 2.4) * 0.02 * (edge.weight || 1);
      a.vx += (dx / dist) * pull;
      a.vy += (dy / dist) * pull;
      a.vz += (dz / dist) * pull;
      b.vx -= (dx / dist) * pull;
      b.vy -= (dy / dist) * pull;
      b.vz -= (dz / dist) * pull;
    });
    nodes.forEach((node) => {
      node.vx += -node.x * 0.01;
      node.vy += -node.y * 0.01;
      node.vz += -node.z * 0.01;
      node.x += node.vx;
      node.y += node.vy;
      node.z += node.vz;
      node.vx *= 0.72;
      node.vy *= 0.72;
      node.vz *= 0.72;
    });
  }
  nodes.forEach((node) => {
    state.positions.set(node.id, { x: node.x, y: node.y, z: node.z });
  });
}

function visibleNode(node) {
  if (node.kind === "memory" && state.typeFilter.size && !state.typeFilter.has(node.memory_type)) {
    return false;
  }
  if (node.kind === "entity" && state.kindFilter.size && !state.kindFilter.has(node.entity_kind)) {
    return false;
  }
  return true;
}

function matchesQuery(node) {
  if (!state.query) return true;
  const detail = state.details.get(node.id) || {};
  const tags = Array.isArray(detail.tags) ? detail.tags.join(" ") : "";
  const hay = `${node.label} ${node.memory_type || ""} ${node.entity_kind || ""} ${node.project || ""} ${detail.content || ""} ${detail.description || ""} ${tags}`.toLowerCase();
  return hay.includes(state.query);
}

function rebuildScene() {
  tooltip.classList.add("hidden");
  hovered = null;
  while (nodeGroup.children.length) nodeGroup.remove(nodeGroup.children[0]);
  while (edgeGroup.children.length) edgeGroup.remove(edgeGroup.children[0]);

  const nodes = state.graph.nodes.filter(visibleNode);
  const ids = new Set(nodes.map((node) => node.id));
  const edges = state.graph.edges.filter((edge) => ids.has(edge.source) && ids.has(edge.target));
  layout(nodes, edges);

  const nodeById = new Map();
  nodes.forEach((node) => {
    const highlight = state.highlightIds.has(node.id) || (state.query && matchesQuery(node));
    const dim = state.query && !matchesQuery(node) && !state.highlightIds.has(node.id);
    const material = new THREE.MeshStandardMaterial({
      color: nodeColor(node),
      emissive: nodeColor(node),
      emissiveIntensity: highlight ? 1.15 : dim ? 0.08 : 0.45,
      roughness: 0.35,
      metalness: 0.2,
      transparent: true,
      opacity: dim ? 0.18 : 1,
    });
    const mesh = new THREE.Mesh(new THREE.SphereGeometry(nodeRadius(node), 24, 24), material);
    mesh.position.set(node.x, node.y, node.z);
    mesh.userData = { node, highlight };
    nodeGroup.add(mesh);
    nodeById.set(node.id, mesh);

    if (node.kind === "memory") {
      const glow = new THREE.Mesh(
        new THREE.SphereGeometry(nodeRadius(node) * 1.55, 16, 16),
        new THREE.MeshBasicMaterial({
          color: nodeColor(node),
          transparent: true,
          opacity: highlight ? 0.22 : 0.08,
        })
      );
      glow.position.copy(mesh.position);
      glow.userData = { ignore: true };
      nodeGroup.add(glow);
    }
  });

  edges.forEach((edge) => {
    const a = nodeById.get(edge.source);
    const b = nodeById.get(edge.target);
    if (!a || !b) return;
    const geometry = new THREE.BufferGeometry().setFromPoints([a.position, b.position]);
    const material = new THREE.LineBasicMaterial({
      color: edge.relation === "mentions" ? 0x334155 : 0x67e8f9,
      transparent: true,
      opacity: edge.relation === "mentions" ? 0.28 : 0.55,
    });
    const line = new THREE.Line(geometry, material);
    line.userData = { edge, a, b, pulse: Math.random() };
    edgeGroup.add(line);
  });

  renderStats();
}

function renderStats() {
  const nodes = state.graph.nodes;
  const memories = nodes.filter((node) => node.kind === "memory").length;
  const entities = nodes.filter((node) => node.kind === "entity").length;
  statsEl.innerHTML = `
    <dt>Nodes</dt><dd>${nodes.length}</dd>
    <dt>Edges</dt><dd>${state.graph.edges.length}</dd>
    <dt>Memories</dt><dd>${memories}</dd>
    <dt>Entities</dt><dd>${entities}</dd>
  `;
}

function fillFilters() {
  const types = [...new Set(state.graph.nodes.filter((n) => n.kind === "memory").map((n) => n.memory_type))];
  const kinds = [...new Set(state.graph.nodes.filter((n) => n.kind === "entity").map((n) => n.entity_kind))];
  const typeRoot = document.getElementById("type-filters");
  const kindRoot = document.getElementById("kind-filters");
  typeRoot.innerHTML = "";
  kindRoot.innerHTML = "";
  types.forEach((type) => {
    const btn = document.createElement("button");
    btn.className = "chip";
    btn.type = "button";
    btn.textContent = type;
    btn.addEventListener("click", () => {
      if (state.typeFilter.has(type)) state.typeFilter.delete(type);
      else state.typeFilter.add(type);
      btn.classList.toggle("active");
      rebuildScene();
    });
    typeRoot.appendChild(btn);
  });
  kinds.forEach((kind) => {
    const btn = document.createElement("button");
    btn.className = "chip";
    btn.type = "button";
    btn.textContent = kind;
    btn.addEventListener("click", () => {
      if (state.kindFilter.has(kind)) state.kindFilter.delete(kind);
      else state.kindFilter.add(kind);
      btn.classList.toggle("active");
      rebuildScene();
    });
    kindRoot.appendChild(btn);
  });
}

function showInspector(node) {
  const detail = state.details.get(node.id) || {};
  if (node.kind === "memory") {
    inspector.classList.remove("empty");
    inspector.innerHTML = `
      <h3>${escapeHtml(node.label)}</h3>
      <div class="meta">${escapeHtml(node.memory_type)} · ${escapeHtml(node.id)}</div>
      <p>${escapeHtml(detail.content || "Memory node from the exported graph.")}</p>
      <div class="meta">project ${escapeHtml(node.project || "—")} · importance ${(node.importance ?? 0).toFixed(2)}</div>
    `;
  } else {
    inspector.classList.remove("empty");
    inspector.innerHTML = `
      <h3>${escapeHtml(node.label)}</h3>
      <div class="meta">${escapeHtml(node.entity_kind || "entity")} · ${escapeHtml(node.id)}</div>
      <p>${escapeHtml(detail.description || "Entity in the knowledge graph. Edges show typed relations and memory mentions.")}</p>
    `;
  }
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

function loadGraph(payload) {
  const nodes = payload.nodes || [];
  const edges = payload.edges || [];
  if (!nodes.length) throw new Error("Graph JSON needs a nodes array.");
  state.graph = { nodes, edges };
  state.details = new Map();
  (payload.memories || []).forEach((memory) => state.details.set(memory.id, memory));
  (payload.entities || []).forEach((entity) => state.details.set(entity.id, entity));
  state.highlightIds = new Set();
  state.positions = new Map();
  fillFilters();
  rebuildScene();
}

async function loadDemo() {
  const response = await fetch("./demo-graph.json");
  const payload = await response.json();
  loadGraph(payload);
}

function resize() {
  const { clientWidth, clientHeight } = canvas.parentElement;
  renderer.setSize(clientWidth, clientHeight, false);
  camera.aspect = clientWidth / Math.max(clientHeight, 1);
  camera.updateProjectionMatrix();
}

function onPointer(event) {
  const rect = canvas.getBoundingClientRect();
  pointer.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
  pointer.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;
  raycaster.setFromCamera(pointer, camera);
  const hits = raycaster.intersectObjects(nodeGroup.children.filter((child) => child.userData.node));
  hovered = hits[0]?.object || null;
  controls.autoRotate = !hovered && !selected && !state.simulating;
  if (hovered) {
    const node = hovered.userData.node;
    tooltip.classList.remove("hidden");
    tooltip.style.left = `${event.clientX - rect.left + 12}px`;
    tooltip.style.top = `${event.clientY - rect.top + 12}px`;
    tooltip.innerHTML = `<strong>${escapeHtml(node.label)}</strong><br>${escapeHtml(node.memory_type || node.entity_kind || node.kind)}`;
    canvas.style.cursor = "pointer";
  } else {
    tooltip.classList.add("hidden");
    canvas.style.cursor = "grab";
  }
}

canvas.addEventListener("pointermove", onPointer);
canvas.addEventListener("pointerleave", () => {
  hovered = null;
  tooltip.classList.add("hidden");
  canvas.style.cursor = "grab";
});
canvas.addEventListener("click", () => {
  if (!hovered) return;
  selected = hovered.userData.node;
  showInspector(selected);
  tooltip.classList.add("hidden");
  controls.autoRotate = false;
});

searchEl.addEventListener("input", () => {
  state.query = searchEl.value.trim().toLowerCase();
  rebuildScene();
});

document.getElementById("client-tabs").addEventListener("click", (event) => {
  const btn = event.target.closest(".tab");
  if (!btn) return;
  document.querySelectorAll(".tab").forEach((tab) => tab.classList.toggle("active", tab === btn));
  snippetEl.textContent = SNIPPETS[btn.dataset.client];
});
snippetEl.textContent = SNIPPETS.cursor;

document.getElementById("btn-copy").addEventListener("click", async () => {
  await navigator.clipboard.writeText(snippetEl.textContent);
  document.getElementById("btn-copy").textContent = "Copied";
  setTimeout(() => {
    document.getElementById("btn-copy").textContent = "Copy snippet";
  }, 1200);
});

document.getElementById("file-input").addEventListener("change", async (event) => {
  const file = event.target.files?.[0];
  if (!file) return;
  loadGraph(JSON.parse(await file.text()));
});

async function readDropped(file) {
  loadGraph(JSON.parse(await file.text()));
}

["dragenter", "dragover"].forEach((name) => {
  window.addEventListener(name, (event) => {
    event.preventDefault();
    document.body.classList.add("dragging");
  });
});
["dragleave", "drop"].forEach((name) => {
  window.addEventListener(name, (event) => {
    event.preventDefault();
    document.body.classList.remove("dragging");
  });
});
window.addEventListener("drop", async (event) => {
  const file = event.dataTransfer?.files?.[0];
  if (file) await readDropped(file);
});

document.getElementById("btn-simulate").addEventListener("click", async () => {
  if (state.simulating) return;
  state.simulating = true;
  controls.autoRotate = false;
  banner.classList.remove("hidden");
  for (const step of SESSION_STEPS) {
    banner.textContent = step.text;
    state.highlightIds = new Set(
      state.graph.nodes
        .filter((node) => step.match.some((token) => `${node.label} ${node.memory_type || ""}`.includes(token)))
        .map((node) => node.id)
    );
    rebuildScene();
    await new Promise((resolve) => setTimeout(resolve, 1800));
  }
  await new Promise((resolve) => setTimeout(resolve, 1800));
  banner.textContent = "Simulation complete. Active memories stay available to the next session.";
  state.highlightIds = new Set();
  rebuildScene();
  state.simulating = false;
  controls.autoRotate = !selected;
});

function animate(time) {
  requestAnimationFrame(animate);
  controls.update();
  stars.rotation.y = time * 0.00002;
  edgeGroup.children.forEach((line) => {
    line.material.opacity = 0.25 + Math.abs(Math.sin(time * 0.002 + line.userData.pulse * 6)) * 0.45;
  });
  nodeGroup.children.forEach((mesh) => {
    if (mesh.userData.highlight) {
      const scale = 1 + Math.sin(time * 0.006) * 0.08;
      mesh.scale.setScalar(scale);
    }
  });
  renderer.render(scene, camera);
}

window.addEventListener("resize", resize);
resize();
loadDemo().catch((error) => {
  inspector.textContent = `Could not load demo graph: ${error.message}`;
});
animate(0);
