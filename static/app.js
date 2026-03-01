let plan = null;
let builtSet = new Set();

const svg = document.getElementById("wallSvg");
const progress = document.getElementById("progress");
const resetBtn = document.getElementById("resetBtn");
const legend = document.getElementById("strideLegend");

function hslColor(i, n) {
  const hue = Math.round((i * 360) / Math.max(n, 1));
  return `hsl(${hue} 65% 55%)`;
}

function darkenHsl(hsl) {
  // Simple: reduce lightness in "hsl(H S% L%)"
  return hsl.replace(/(\d+)%\)$/, (_m, l) => `${Math.max(25, parseInt(l, 10) - 22)}%)`);
}

async function fetchJson(url, options) {
  const res = await fetch(url, options);
  if (!res.ok) throw new Error(`HTTP ${res.status} for ${url}`);
  return await res.json();
}

function setProgress(state) {
  progress.textContent = `${state.built_count} / ${state.total_bricks} bricks built`;
}

function buildLegend() {
  legend.innerHTML = "";
  const total = plan.strides.length;

  for (const s of plan.strides) {
    const base = hslColor(s.stride_id, total);
    const el = document.createElement("div");
    el.className = "legendItem";
    el.innerHTML = `
      <span class="swatch" style="background:${base}"></span>
      <span class="label">#${s.stride_id}</span>
      <span class="meta">${s.brick_ids.length} bricks</span>
    `;
    legend.appendChild(el);
  }
}

function render() {
  if (!plan) return;

  const wallW = plan.meta.wall.width_mm;
  const wallH = plan.meta.wall.height_mm;
  const totalStrides = plan.strides.length;

  const maxSvgWidthPx = Math.min(window.innerWidth - 60, 1200);
  const scale = maxSvgWidthPx / wallW;

  const viewW = Math.ceil(wallW * scale);
  const viewH = Math.ceil(wallH * scale);

  svg.setAttribute("viewBox", `0 0 ${viewW} ${viewH}`);
  svg.setAttribute("width", viewW);
  svg.setAttribute("height", viewH);

  while (svg.firstChild) svg.removeChild(svg.firstChild);

  // background
  const bg = document.createElementNS("http://www.w3.org/2000/svg", "rect");
  bg.setAttribute("x", "0");
  bg.setAttribute("y", "0");
  bg.setAttribute("width", viewW);
  bg.setAttribute("height", viewH);
  bg.setAttribute("class", "wallBg");
  svg.appendChild(bg);

  // Draw bricks
  for (const b of plan.bricks) {
    const strideColor = hslColor(b.stride_id, totalStrides);
    const fill = builtSet.has(b.id) ? darkenHsl(strideColor) : strideColor;
    const opacity = builtSet.has(b.id) ? 1.0 : 0.35;

    const x = b.x_left * scale;
    const w = (b.x_right - b.x_left) * scale;

    // Flip y (SVG origin is top-left)
    const y = viewH - b.y_top * scale;
    const h = (b.y_top - b.y_bottom) * scale;

    const r = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    r.setAttribute("x", x);
    r.setAttribute("y", y);
    r.setAttribute("width", w);
    r.setAttribute("height", h);
    r.setAttribute("rx", 2);
    r.setAttribute("ry", 2);
    r.setAttribute("fill", fill);
    r.setAttribute("opacity", opacity);
    r.setAttribute("class", "brickStroke");
    svg.appendChild(r);

    // Stride number on brick (if brick is large enough)
    if (w > 28 && h > 18) {
      const t = document.createElementNS("http://www.w3.org/2000/svg", "text");
      t.setAttribute("x", x + w / 2);
      t.setAttribute("y", y + h / 2 + 4);
      t.setAttribute("text-anchor", "middle");
      t.setAttribute("class", builtSet.has(b.id) ? "brickTextBuilt" : "brickTextDesign");
      t.textContent = `${b.stride_id}`;
      svg.appendChild(t);
    }
  }
}

async function refreshState() {
  const state = await fetchJson("/api/state");
  builtSet = new Set(state.built_ids);
  setProgress(state);
  render();
}

async function step() {
  await fetchJson("/api/step", { method: "POST" });
  await refreshState();
}

async function reset() {
  await fetchJson("/api/reset", { method: "POST" });
  await refreshState();
}

function onKeyDown(e) {
  if (e.key === "Enter") {
    e.preventDefault();
    step();
  } else if (e.key === "r" || e.key === "R") {
    e.preventDefault();
    reset();
  }
}

async function init() {
  plan = await fetchJson("/api/plan");
  buildLegend();
  await refreshState();

  window.addEventListener("keydown", onKeyDown);
  window.addEventListener("resize", render);
  resetBtn.addEventListener("click", reset);
}

init().catch((err) => {
  progress.textContent = `Error: ${err.message}`;
});