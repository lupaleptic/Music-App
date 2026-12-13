// Riffsmith front end: plain JavaScript, no build step.
"use strict";

const state = {
  meta: null,
  projects: [],
  project: null,
  createTab: "compose",
  polling: new Map(), // job id -> {onDone}
  form: {},            // remembered create-form values per project
};

const $ = (sel, root = document) => root.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fileUrl = (pid, rel) => `/files/${pid}/${rel}`;

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: opts.body && !(opts.body instanceof FormData) ? { "Content-Type": "application/json" } : {},
    ...opts,
    body: opts.body && !(opts.body instanceof FormData) ? JSON.stringify(opts.body) : opts.body,
  });
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).detail || msg; } catch (_) { /* keep status text */ }
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return res.json();
}

// Messages appear in a banner inside the page (pop-up alerts are unreliable in the desktop window).
function toast(msg, kind = "error") {
  const bar = $("#banner");
  bar.className = `banner ${kind}`;
  bar.innerHTML = `<span>${esc(msg)}</span><button class="small" aria-label="Dismiss">Close</button>`;
  bar.querySelector("button").onclick = () => bar.classList.add("hidden");
  bar.classList.remove("hidden");
  if (kind !== "error") setTimeout(() => bar.classList.add("hidden"), 5000);
}

function reportError(message, detail = "") {
  toast(`Something went wrong in the interface: ${message}`);
  fetch("/api/client-log", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message: String(message), detail: String(detail) }) }).catch(() => {});
}
window.addEventListener("error", (e) => reportError(e.message, `${e.filename}:${e.lineno} ${e.error?.stack || ""}`));
window.addEventListener("unhandledrejection", (e) => reportError(e.reason?.message || String(e.reason), e.reason?.stack || ""));

// Dropping a file anywhere must not navigate the window away from the app.
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => e.preventDefault());

// ---------------------------------------------------------------- meta / caps

async function loadMeta() {
  state.meta = await api("/api/meta");
  const c = state.meta.capabilities;
  const badge = (on, label, title) => `<span class="badge ${on ? "on" : "off"}" title="${esc(title)}">${on ? "✓" : "–"} ${label}</span>`;
  $("#caps").innerHTML = [
    badge(c.demucs, "Stem separation", c.demucs ? "Demucs installed" : "Install the AI extras to split stems"),
    badge(c.render_engine === "fluidsynth", c.render_engine === "fluidsynth" ? "SoundFont audio" : "Built-in synth", "How compose takes are turned into audio"),
    badge(c.rubberband, "Rubber Band", "Higher-quality tempo changes"),
    badge(c.claude, "Claude composer", "Anthropic API credentials"),
    ...state.meta.generators.filter((g) => g.available).map((g) => badge(true, g.label.replace(/ \(.*\)/, ""), g.reason)),
  ].join("");
  fillTuningSelect($("#upload-tuning"), "auto", "guitar");
  $("#upload-isolate").disabled = !c.demucs;
  if (!c.demucs) $("#upload-isolate").parentElement.title = "Demucs is not installed";
}

function tuningOptions(kind, selected) {
  const ts = state.meta.tunings.filter((t) => (kind === "bass" ? t.instrument.startsWith("bass") : !t.instrument.startsWith("bass")));
  const sel = typeof selected === "object" && selected ? "custom" : selected;
  return [`<option value="auto"${sel === "auto" ? " selected" : ""}>Auto-detect</option>`]
    .concat(ts.map((t) => `<option value="${t.id}"${t.id === sel ? " selected" : ""}>${esc(t.label)}</option>`))
    .concat([`<option value="custom"${sel === "custom" ? " selected" : ""}>Custom…</option>`]).join("");
}

function fillTuningSelect(select, selected, kind) {
  select.innerHTML = tuningOptions(kind, selected);
  attachCustomTuning(select, typeof selected === "object" ? selected : null);
}

function attachCustomTuning(select, current) {
  let box = select.parentElement.parentElement.querySelector(`.custom-tuning[data-for="${select.name || select.id}"]`);
  const update = () => {
    if (select.value === "custom") {
      if (!box) {
        box = $("#tpl-custom-tuning").content.firstElementChild.cloneNode(true);
        box.dataset.for = select.name || select.id;
        select.parentElement.insertAdjacentElement("afterend", box);
      }
      if (current) box.querySelector("input").value = (current.strings || []).join(" ");
    } else if (box) { box.remove(); box = null; }
  };
  select.addEventListener("change", update);
  update();
}

function readTuning(select) {
  if (select.value !== "custom") return select.value;
  const box = select.parentElement.parentElement.querySelector(`.custom-tuning[data-for="${select.name || select.id}"]`);
  const strings = (box?.querySelector("input").value || "").trim().split(/[\s,]+/).filter(Boolean);
  if (strings.length < 4) throw new Error("A custom tuning needs at least 4 strings, e.g. C2 G2 C3 F3 A3 D4");
  return { strings, label: "Custom " + strings.join(" ") };
}

// ---------------------------------------------------------------- projects

async function loadProjects() {
  state.projects = await api("/api/projects");
  const ul = $("#project-list");
  if (!state.projects.length) { ul.innerHTML = `<li class="muted">No projects yet</li>`; return; }
  ul.innerHTML = state.projects.map((p) => `
    <li data-id="${p.id}" class="${state.project?.id === p.id ? "active" : ""}">
      <span>${esc(p.name)} <span class="pill">${p.kind}</span></span>
      <span class="meta">${p.bpm ? Math.round(p.bpm) + " BPM" : esc(p.status)}${p.takes ? ` · ${p.takes} takes` : ""}</span>
    </li>`).join("");
  ul.querySelectorAll("li[data-id]").forEach((li) => li.addEventListener("click", () => openProject(li.dataset.id)));
}

async function openProject(pid) {
  $("#banner").classList.add("hidden");
  state.project = await api(`/api/projects/${pid}`);
  location.hash = pid;
  renderProject();
  loadProjects();
  if (state.project.job && ["queued", "analysing"].includes(state.project.status)) watchJob(state.project.job, () => openProject(pid));
  for (const t of state.project.takes) if (t.status === "working" && t.job) watchJob(t.job, () => refreshProject());
}

async function refreshProject() {
  if (!state.project) return;
  const keep = captureCreateForm();
  state.project = await api(`/api/projects/${state.project.id}`);
  renderProject(keep);
}

// ---------------------------------------------------------------- jobs

function watchJob(jobId, onDone) {
  if (state.polling.has(jobId)) return;
  state.polling.set(jobId, { onDone });
  const tick = async () => {
    let job;
    try { job = await api(`/api/jobs/${jobId}`); } catch (e) { state.polling.delete(jobId); onDone(); return; }
    document.querySelectorAll(`[data-job="${jobId}"]`).forEach((el) => {
      el.querySelector(".progress div").style.width = `${Math.round(job.progress * 100)}%`;
      el.querySelector(".status-line").textContent = job.message;
    });
    if (job.status === "done" || job.status === "error") {
      state.polling.delete(jobId);
      if (job.status === "error") console.warn(job.error);
      onDone(job);
    } else setTimeout(tick, 1200);
  };
  tick();
}

const progressBox = (jobId, text = "Working…") => `
  <div data-job="${jobId || ""}"><div class="progress"><div style="width:3%"></div></div>
  <div class="status-line">${esc(text)}</div></div>`;

// ---------------------------------------------------------------- project view

const SECTION_COLORS = ["#e0a04a", "#6cb2c2", "#a88be0", "#6cc28a", "#e5675f", "#d9d36b", "#5f8fe5", "#e58fc4"];

function renderProject(keepForm) {
  const p = state.project;
  const a = p.analysis;
  const main = $("#main");
  const busy = ["queued", "analysing"].includes(p.status);
  const sketch = p.kind === "sketch";
  let html = `<section class="card">
    <div class="take-head"><h1>${esc(p.name)} <span class="pill">${sketch ? "from a prompt" : p.kind}</span></h1>
      <div class="actions" style="margin:0">
        ${sketch ? "" : `<button class="small" id="btn-reanalyse">Re-analyse</button>`}
        <button class="small danger" id="btn-delete">Delete project</button></div></div>`;
  if (p.reference?.wav || p.reference?.file) html += `<audio controls preload="none" src="${fileUrl(p.id, p.reference.wav || p.reference.file)}"></audio>`;
  if (busy) html += progressBox(p.job, "Analysing…");
  if (p.status === "error") html += `<p class="error">${esc(p.error)}</p>`;
  if (a && !sketch) html += analysisHtml(p);
  if (sketch) html += `<div class="stats">
      <div class="stat"><div class="k">Tempo</div><div class="v">${a.bpm} <small>BPM</small></div></div>
      <div class="stat"><div class="k">Key</div><div class="v">${esc(a.key)}</div></div>
      <div class="stat"><div class="k">Time</div><div class="v">${a.time_sig.join("/")}</div></div>
      <div class="stat"><div class="k">Guitar tuning</div><div class="v" style="font-size:13px">${esc(tuningLabel(p.settings?.tuning))}</div></div></div>
    ${p.settings?.style ? `<div class="kv"><b>Idea</b>${esc(p.settings.style)}</div>` : ""}`;
  html += `</section>`;

  if (p.status === "ready") {
    if (!sketch) html += referenceTabHtml(p);
    html += `<section class="card" id="create">${createHtml(p)}</section>`;
    html += `<section class="card"><h2>Takes</h2><div class="takes">${p.takes.length ? p.takes.map((t) => takeHtml(p, t)).join("") : `<p class="muted">Nothing yet. Compose or generate above.</p>`}</div></section>`;
  }
  main.innerHTML = html;
  bindProject(keepForm);
}

function analysisHtml(p) {
  const a = p.analysis;
  const s = p.settings || {};
  const tr = p.tuning_resolved || {};
  const bpm = s.bpm || a.bpm;
  const alt = (a.bpm_alternatives || []).map((b) => `<a href="#" class="bpm-alt" data-bpm="${b}">${b}</a>`).join(" / ");
  const sections = a.sections || [];
  const dur = a.duration_s || 1;
  const letters = [...new Set(sections.map((x) => x.label))];
  const timeline = sections.map((x) => `<div style="flex:${Math.max(0.5, x.end_s - x.start_s)};background:${SECTION_COLORS[letters.indexOf(x.label) % SECTION_COLORS.length]}" title="${x.label}: ${x.start_s}s - ${x.end_s}s">${x.end_s - x.start_s > dur / 25 ? x.label : ""}</div>`).join("");
  const chords = (p.chords_by_bar || []).map((c, i) => `<span><b>${i + 1}</b>${esc(c)}</span>`).join("");
  return `
  <div class="stats">
    <div class="stat"><div class="k">Tempo</div><div class="v">${Math.round(bpm * 10) / 10} <small>BPM</small></div>${alt ? `<div class="muted" style="font-size:11px">or ${alt}</div>` : ""}</div>
    <div class="stat"><div class="k">Key</div><div class="v">${esc(s.key || a.key)}</div><div class="muted" style="font-size:11px">or ${esc(a.key_runner_up)}</div></div>
    <div class="stat"><div class="k">Time</div><div class="v">${(s.time_sig || a.time_sig).join("/")}</div></div>
    <div class="stat"><div class="k">Length</div><div class="v">${Math.floor(dur / 60)}:${String(Math.round(dur % 60)).padStart(2, "0")} <small>${p.n_bars || "?"} bars</small></div></div>
    <div class="stat"><div class="k">Guitar tuning</div><div class="v" style="font-size:13px">${esc(tuningLabel(s.tuning && s.tuning !== "auto" ? s.tuning : tr.guitar?.id))}${s.capo ? `, capo ${s.capo}` : ""}</div><div class="muted" style="font-size:11px">${esc(tr.guitar?.reason || "")}</div></div>
    <div class="stat"><div class="k">A4 offset</div><div class="v">${a.a4_offset_cents > 0 ? "+" : ""}${a.a4_offset_cents} <small>cents</small></div></div>
  </div>
  ${sections.length > 1 ? `<h3>Sections</h3><div class="timeline">${timeline}</div>` : ""}
  ${chords ? `<h3>Chords by bar</h3><div class="chords">${chords}</div>` : ""}
  <details ${p.status === "ready" ? "" : "open"}><summary>Correct the analysis (tempo, key, tuning, bar lines)</summary>
    <form id="settings-form" class="grid-form" style="margin-top:10px">
      <label>Tempo (BPM) <input type="number" step="0.1" name="bpm" value="${Math.round(bpm * 10) / 10}"></label>
      <label>Key <input type="text" name="key" value="${esc(s.key || a.key)}" placeholder="E minor"></label>
      <label>Time signature <input type="text" name="time_sig" value="${(s.time_sig || a.time_sig).join("/")}" placeholder="4/4"></label>
      <label>Shift bar lines (beats) <input type="number" name="downbeat_offset" min="0" max="7" value="${s.downbeat_offset ?? a.downbeat_offset ?? 0}"></label>
      <label>Note grid <select name="grid"><option value="0.25">16th notes</option><option value="0.125"${s.grid == 0.125 ? " selected" : ""}>32nd notes</option><option value="0.5"${s.grid == 0.5 ? " selected" : ""}>8th notes</option></select></label>
      <label>Guitar tuning <select name="tuning">${tuningOptions("guitar", s.tuning || "auto")}</select></label>
      <label>Capo <input type="number" name="capo" min="0" max="12" value="${s.capo || 0}"></label>
      <label>Bass tuning <select name="bass_tuning">${tuningOptions("bass", s.bass_tuning || "auto")}</select></label>
      <label class="wide"><span class="help">Changes re-write the tab from the stored transcription in a second or two.</span><button type="submit">Apply</button></label>
    </form>
  </details>`;
}

function tuningLabel(id) {
  if (!id) return "-";
  if (typeof id === "object") return id.label || "Custom";
  return state.meta.tunings.find((t) => t.id === id)?.label || id;
}

function issuesHtml(issuesByTrack) {
  const rows = [];
  for (const [track, list] of Object.entries(issuesByTrack || {})) {
    for (const i of list) rows.push(`<li class="${i.severity}-i">Bar ${i.bar}${i.beat_in_bar ? `, beat ${i.beat_in_bar}` : ""} · ${esc(track)}: ${esc(i.message)}</li>`);
  }
  return rows.length ? `<ul class="issues">${rows.join("")}</ul>` : `<p class="muted" style="font-size:12px">No physically impossible passages found.</p>`;
}

function countIssues(issuesByTrack, sev) {
  return Object.values(issuesByTrack || {}).reduce((n, l) => n + l.filter((i) => i.severity === sev).length, 0);
}

function exportLinks(pid, exports, base) {
  const label = { gp5: "Guitar Pro (.gp5)", musicxml: "MusicXML", mid: "MIDI" };
  return Object.entries(exports || {}).filter(([k]) => label[k])
    .map(([k, rel]) => `<a class="button small" href="${fileUrl(pid, rel)}?download=${encodeURIComponent(base + "." + k)}">${label[k]}</a>`).join("");
}

function referenceTabHtml(p) {
  const stems = Object.entries(p.reference_stems || {});
  const errs = countIssues(p.issues, "error"), warns = countIssues(p.issues, "warning");
  return `<section class="card">
    <h2>Reference transcription</h2>
    <div class="kv">${(p.reference_tracks || []).map((t) => `<span class="pill">${esc(t.name)}: ${t.notes} notes${t.tuning ? ", " + esc(t.tuning) : ""}</span>`).join(" ")}</div>
    <div class="actions">
      ${p.exports?.gp5 ? `<button class="primary small" data-open-tab="${p.exports.gp5}" data-title="${esc(p.name)} (reference)">View tab & play</button>` : ""}
      ${exportLinks(p.id, p.exports, p.name + " - reference")}
    </div>
    <p class="help" style="margin-top:8px">Tabs worked out from a recording are a starting point: effects and overlapping instruments confuse note detection, so expect to tidy them.</p>
    <details><summary>Playability: ${errs} impossible, ${warns} hard</summary>${issuesHtml(p.issues)}</details>
    ${stems.length ? `<details><summary>Separated stems (${stems.length})</summary><div class="stems">${stems.map(([n, rel]) => stemHtml(p.id, n, rel, p.name)).join("")}</div></details>` : ""}
  </section>`;
}

function stemHtml(pid, name, rel, base) {
  return `<div class="stem"><div class="name"><span>${esc(name)}</span><a href="${fileUrl(pid, rel)}?download=${encodeURIComponent(`${base} - ${name}.wav`)}">Download WAV</a></div>
    <audio controls preload="none" src="${fileUrl(pid, rel)}"></audio></div>`;
}

// ---------------------------------------------------------------- create panel

function instrumentChecks(selected) {
  const groups = {};
  for (const i of state.meta.instruments) (groups[i.group] ||= []).push(i);
  return `<div class="inst-groups">${Object.entries(groups).map(([g, list]) => `
    <div class="inst-group"><h4>${esc(g)}</h4>${list.map((i) => `
      <label class="check"><input type="checkbox" name="instruments" value="${i.id}"${selected.includes(i.id) ? " checked" : ""}> ${esc(i.label)}</label>`).join("")}</div>`).join("")}</div>`;
}

function createHtml(p) {
  const a = p.analysis || {};
  const s = p.settings || {};
  const f = state.form[p.id] || {};
  const bpm = f.bpm ?? Math.round((s.bpm || a.bpm || 120) * 10) / 10;
  const key = f.key ?? (s.key || a.key || "E minor");
  const ts = f.time_sig ?? (s.time_sig || a.time_sig || [4, 4]).join("/");
  const selected = f.instruments || ["guitar_distorted", "bass_electric", "drums_rock"];
  const nBars = p.n_bars || 4;
  const gens = state.meta.generators;
  const claude = state.meta.capabilities.claude;
  const sketch = p.kind === "sketch";
  const common = `
    <label class="wide">Describe the music you want
      <textarea name="style" rows="3" placeholder="e.g. dark post-rock, slow build, reverb-heavy clean guitars, palm-muted verse, big open chorus">${esc(f.style ?? (s.style || ""))}</textarea></label>
    <p class="help">Used as the prompt for AI audio models and by the Claude composer. The built-in composer works from the settings below.</p>
    <h3>Instruments</h3>${instrumentChecks(selected)}
    <div class="grid-form">
      <label>Tempo (BPM) <input type="number" step="0.1" name="bpm" value="${bpm}"></label>
      <label>Key <input type="text" name="key" value="${esc(key)}"></label>
      <label>Time signature <input type="text" name="time_sig" value="${esc(ts)}"></label>
      <label>Section <select name="section">${state.meta.sections.map((x) => `<option${(f.section || "verse") === x ? " selected" : ""}>${x}</option>`).join("")}</select></label>
      <label>Take name <input type="text" name="name" value="" placeholder="Optional"></label>
    </div>`;
  const compose = `
    <p class="help">${sketch ? "With no reference, the built-in composer invents a riff in your key and tempo; Claude follows your description. " : ""}Writes the parts as notes first, so tabs are exact and every guitar and bass part is checked for playability, then turns them into audio (each instrument is its own stem).</p>
    <div class="grid-form">
      <label>Composer <select name="engine"><option value="rules">Built-in (instant, free)</option><option value="claude"${claude ? "" : " disabled"}${f.engine === "claude" ? " selected" : ""}>Claude${claude ? "" : " (not set up)"}</option></select></label>
      <label${sketch ? ' class="hidden"' : ""}>What to write <select name="mode">
        <option value="continuation"${f.mode === "continuation" ? " selected" : ""}>Continue the riff</option>
        <option value="variation"${f.mode === "variation" ? " selected" : ""}>Variation of the riff</option>
        <option value="new_section"${f.mode === "new_section" ? " selected" : ""}>New contrasting section</option></select></label>
      <label>Length (bars) <input type="number" name="bars" min="1" max="64" value="${f.bars || 8}"></label>
      ${sketch ? "" : `<label>Seed: from bar <input type="number" name="seed_from" min="1" max="${nBars}" value="${f.seed_from || 1}"></label>
      <label>to bar <input type="number" name="seed_to" min="1" max="${nBars}" value="${f.seed_to || Math.min(4, nBars)}"></label>`}
      <label>Guitar tuning <select name="tuning">${tuningOptions("guitar", f.tuning || s.tuning || "auto")}</select></label>
      <label>Bass tuning <select name="bass_tuning">${tuningOptions("bass", f.bass_tuning || s.bass_tuning || "auto")}</select></label>
      <label>Random seed <input type="number" name="random_seed" placeholder="random" value="${f.random_seed ?? ""}"></label>
      ${sketch ? "" : `<label class="check"><input type="checkbox" name="follow_reference_chords"${f.follow_reference_chords === false ? "" : " checked"}> Follow the reference's chords</label>`}
    </div>
    <button class="primary" id="btn-compose">Compose</button>`;
  const genOptions = gens.map((g) => `<option value="${g.id}"${g.available ? "" : " disabled"}${f.model === g.id ? " selected" : ""}>${esc(g.label)}${g.available ? "" : " - " + esc(g.reason)}</option>`).join("");
  const generate = `
    <p class="help">Generates a recording with an AI model, then checks its tempo (and stretches it if it drifted), splits it into stems, and transcribes the guitar to tab with a playability report.</p>
    <div class="grid-form">
      <label class="wide">Model <select name="model">${genOptions}</select></label>
      <label>Duration (s) <input type="number" name="duration" min="5" max="300" value="${f.duration || 30}"></label>
      ${sketch ? "" : `<label class="check"><input type="checkbox" name="use_reference"${f.use_reference === false ? "" : " checked"}> Use the reference audio as a style guide</label>
      <label>How far from the reference <input type="range" name="strength" min="0.1" max="1" step="0.05" value="${f.strength || 0.6}"></label>`}
      <label class="check"><input type="checkbox" name="fix_tempo"${f.fix_tempo === false ? "" : " checked"}> Fix the tempo if it drifts</label>
      <label>Tab tuning <select name="gen_tuning">${tuningOptions("guitar", f.gen_tuning || s.tuning || "auto")}</select></label>
    </div>
    <p class="help" id="gen-note"></p>
    <button class="primary" id="btn-generate"${gens.some((g) => g.available) ? "" : " disabled"}>Generate</button>`;
  return `<h2>${sketch ? "Create" : "Create from this reference"}</h2>
    <div class="tabs"><button data-tab="compose" class="${state.createTab === "compose" ? "active" : ""}">Compose (notes first)</button>
      <button data-tab="generate" class="${state.createTab === "generate" ? "active" : ""}">Generate audio (AI model)</button></div>
    <form id="create-form">${common}
      <div class="pane-compose ${state.createTab === "compose" ? "" : "hidden"}">${compose}</div>
      <div class="pane-generate ${state.createTab === "generate" ? "" : "hidden"}">${generate}</div>
    </form>`;
}

function captureCreateForm() {
  const form = $("#create-form");
  if (!form || !state.project) return null;
  const fd = new FormData(form);
  const v = Object.fromEntries(fd.entries());
  v.instruments = fd.getAll("instruments");
  for (const name of ["follow_reference_chords", "use_reference", "fix_tempo"]) {
    if (form.elements[name]) v[name] = form.elements[name].checked;
  }
  state.form[state.project.id] = v;
  return v;
}

function parseTimeSig(text) {
  const m = String(text).trim().match(/^(\d+)\s*\/\s*(\d+)$/);
  if (!m) throw new Error("Time signature must look like 4/4");
  return [parseInt(m[1], 10), parseInt(m[2], 10)];
}

// ---------------------------------------------------------------- takes

function takeHtml(p, t) {
  const r = t.report || {};
  const errs = countIssues(r.playability, "error"), warns = countIssues(r.playability, "warning");
  const engine = t.mode === "compose" ? (t.params.engine === "claude" ? "Claude" : "built-in composer") : (r.model || t.params.model);
  const status = t.status === "ready" ? "" : t.status === "error" ? `<span class="pill err">failed</span>` : `<span class="pill warn">working</span>`;
  let body = "";
  if (t.status === "working") body = progressBox(t.job, "Working…");
  if (t.status === "error") body = `<p class="error">${esc(t.error)}</p>`;
  if (t.status === "ready") {
    const stems = Object.entries(t.stems || {});
    const sim = r.similarity;
    const tempoRep = r.tempo;
    body = `
      <audio controls preload="none" src="${fileUrl(p.id, t.audio)}?v=${t.bpm}"></audio>
      ${r.idea ? `<div class="kv"><b>Idea</b>${esc(r.idea)}</div>` : ""}
      ${r.progression?.length ? `<div class="kv"><b>Chords</b>${r.progression.map(esc).join(" · ")}</div>` : ""}
      <div class="kv"><b>Tempo</b>${t.bpm} BPM ${tempoRep ? (tempoRep.ok ? `<span class="pill ok">checked: ${tempoRep.measured_after_bpm || tempoRep.measured_bpm} BPM${tempoRep.stretched ? ", corrected" : ""}</span>` : `<span class="pill warn">measured ${tempoRep.measured_bpm} BPM</span>`) : ""}</div>
      ${sim ? `<div class="kv"><b>Similarity to reference</b>${sim.melodic}% melodic, ${sim.rhythmic}% rhythmic: ${esc(sim.verdict)}</div>` : ""}
      ${r.stems_note ? `<div class="kv muted">${esc(r.stems_note)}</div>` : ""}
      <div class="kv"><b>Playability</b>${errs ? `<span class="pill err">${errs} impossible</span>` : `<span class="pill ok">all playable</span>`}${warns ? `<span class="pill warn">${warns} hard</span>` : ""}
        ${r.fixed ? `<span class="muted"> (fixed ${r.fixed.errors_before - r.fixed.errors_after} problems)</span>` : ""}</div>
      ${r.fixed?.note ? `<div class="kv muted">${esc(r.fixed.note)}</div>` : ""}
      <div class="actions">
        ${t.exports?.gp5 ? `<button class="primary small" data-open-tab="${t.exports.gp5}" data-title="${esc(t.name)}">View tab & play</button>` : ""}
        ${exportLinks(p.id, t.exports, t.name)}
        <a class="button small" href="${fileUrl(p.id, t.audio)}?download=${encodeURIComponent(t.name + " - mix.wav")}">Mix (WAV)</a>
      </div>
      <div class="actions">
        <label style="flex-direction:row;align-items:center;margin:0">New tempo <input type="number" class="new-bpm" style="width:80px" value="${t.bpm}"></label>
        <button class="small" data-retempo="${t.id}">Change tempo</button>
        ${errs ? `<button class="small" data-playable="${t.id}">Fix impossible parts</button>` : ""}
        <button class="small danger" data-delete-take="${t.id}">Delete</button>
      </div>
      ${stems.length ? `<h3>Solo instruments</h3><div class="stems">${stems.map(([n, rel]) => stemHtml(p.id, n, rel, t.name)).join("")}</div>` : ""}
      ${errs + warns ? `<details><summary>Playability details</summary>${issuesHtml(r.playability)}</details>` : ""}
      ${r.prompt ? `<details><summary>Prompt sent to the model</summary><p class="kv">${esc(r.prompt)}</p></details>` : ""}`;
  }
  return `<div class="take" data-take="${t.id}">
    <div class="take-head"><div><span class="title">${esc(t.name)}</span><span class="pill">${esc(engine)}</span>
      ${t.params.mode ? `<span class="pill">${esc(t.params.mode.replace("_", " "))}</span>` : ""}
      ${t.params.section ? `<span class="pill">${esc(t.params.section)}</span>` : ""}${status}</div>
      <span class="muted" style="font-size:12px">${new Date(t.created * 1000).toLocaleString()}</span></div>
    ${body}
    ${t.status === "error" ? `<div class="actions"><button class="small danger" data-delete-take="${t.id}">Delete</button></div>` : ""}
  </div>`;
}

// ---------------------------------------------------------------- bindings

function bindProject(keepForm) {
  const p = state.project;
  $("#btn-delete")?.addEventListener("click", async () => {
    if (!confirm(`Delete "${p.name}" and all its takes?`)) return;
    await api(`/api/projects/${p.id}`, { method: "DELETE" });
    state.project = null;
    location.hash = "";
    $("#main").innerHTML = "";
    loadProjects();
  });
  $("#btn-reanalyse")?.addEventListener("click", async () => {
    const { job } = await api(`/api/projects/${p.id}/reanalyse`, { method: "POST" });
    await openProject(p.id);
    watchJob(job, () => openProject(p.id));
  });
  document.querySelectorAll(".bpm-alt").forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault();
    $("#settings-form [name=bpm]").value = a.dataset.bpm;
    $("#settings-form").requestSubmit();
  }));
  const sf = $("#settings-form");
  if (sf) {
    sf.querySelectorAll("select[name=tuning], select[name=bass_tuning]").forEach((sel) => attachCustomTuning(sel, typeof p.settings?.[sel.name] === "object" ? p.settings[sel.name] : null));
    sf.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const body = {
          bpm: parseFloat(sf.bpm.value), key: sf.key.value.trim(), time_sig: parseTimeSig(sf.time_sig.value),
          downbeat_offset: parseInt(sf.downbeat_offset.value || "0", 10), grid: parseFloat(sf.grid.value),
          tuning: readTuning(sf.tuning), capo: parseInt(sf.capo.value || "0", 10), bass_tuning: readTuning(sf.bass_tuning),
        };
        sf.querySelector("button[type=submit]").disabled = true;
        state.project = await api(`/api/projects/${p.id}`, { method: "PATCH", body });
        renderProject();
      } catch (err) { toast(err.message); sf.querySelector("button[type=submit]").disabled = false; }
    });
  }
  document.querySelectorAll(".tabs button[data-tab]").forEach((b) => b.addEventListener("click", () => {
    state.createTab = b.dataset.tab;
    document.querySelectorAll(".tabs button").forEach((x) => x.classList.toggle("active", x === b));
    $(".pane-compose").classList.toggle("hidden", state.createTab !== "compose");
    $(".pane-generate").classList.toggle("hidden", state.createTab !== "generate");
  }));
  const form = $("#create-form");
  if (form) {
    form.querySelectorAll("select[name=tuning], select[name=bass_tuning], select[name=gen_tuning]").forEach((sel) => {
      const remembered = (state.form[p.id] || {})[sel.name];
      attachCustomTuning(sel, null);
      if (remembered && typeof remembered === "string" && [...sel.options].some((o) => o.value === remembered)) sel.value = remembered;
    });
    const updateGenNote = () => {
      const g = state.meta.generators.find((x) => x.id === form.model.value);
      $("#gen-note").textContent = g ? g.notes : "";
      if (form.use_reference) form.use_reference.disabled = !(g && g.uses_reference_audio);
    };
    form.model?.addEventListener("change", updateGenNote);
    if (form.model) updateGenNote();
    $("#btn-compose").addEventListener("click", (e) => { e.preventDefault(); submitCompose(); });
    $("#btn-generate").addEventListener("click", (e) => { e.preventDefault(); submitGenerate(); });
  }
  document.querySelectorAll("[data-open-tab]").forEach((b) => b.addEventListener("click", () => openTab(p.id, b.dataset.openTab, b.dataset.title)));
  document.querySelectorAll("[data-delete-take]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm("Delete this take?")) return;
    await api(`/api/projects/${p.id}/takes/${b.dataset.deleteTake}`, { method: "DELETE" });
    refreshProject();
  }));
  document.querySelectorAll("[data-retempo]").forEach((b) => b.addEventListener("click", async () => {
    const bpm = parseFloat(b.closest(".take").querySelector(".new-bpm").value);
    try {
      const { job } = await api(`/api/projects/${p.id}/takes/${b.dataset.retempo}/tempo`, { method: "POST", body: { bpm } });
      await refreshProject();
      watchJob(job, () => refreshProject());
    } catch (err) { toast(err.message); }
  }));
  document.querySelectorAll("[data-playable]").forEach((b) => b.addEventListener("click", async () => {
    const { job } = await api(`/api/projects/${p.id}/takes/${b.dataset.playable}/playable`, { method: "POST" });
    await refreshProject();
    watchJob(job, () => refreshProject());
  }));
  for (const t of p.takes || []) if (t.status === "working" && t.job) watchJob(t.job, () => refreshProject());
  if (keepForm) restoreScroll();
}

let lastScroll = 0;
function restoreScroll() { window.scrollTo(0, lastScroll); }
window.addEventListener("scroll", () => { lastScroll = window.scrollY; });

function commonCreateParams(form) {
  const v = captureCreateForm();
  if (!v.instruments.length) throw new Error("Tick at least one instrument");
  return {
    v,
    base: {
      instruments: v.instruments, bpm: parseFloat(v.bpm), key: v.key.trim(), time_sig: parseTimeSig(v.time_sig),
      section: v.section, name: v.name.trim(),
    },
  };
}

async function submitCompose() {
  const form = $("#create-form");
  try {
    const { v, base } = commonCreateParams(form);
    const sketch = state.project.kind === "sketch";
    const body = {
      ...base, engine: v.engine, mode: sketch ? "new_section" : v.mode, bars: parseInt(v.bars, 10),
      seed_bars: sketch ? null : [parseInt(v.seed_from, 10), parseInt(v.seed_to, 10)], use_seed: !sketch,
      tuning: readTuning(form.tuning), bass_tuning: readTuning(form.bass_tuning),
      follow_reference_chords: v.follow_reference_chords, style: v.style,
      random_seed: v.random_seed === "" ? null : parseInt(v.random_seed, 10),
    };
    const { job } = await api(`/api/projects/${state.project.id}/compose`, { method: "POST", body });
    await refreshProject();
    watchJob(job, () => refreshProject());
  } catch (err) { toast(err.message); }
}

async function submitGenerate() {
  const form = $("#create-form");
  try {
    const { v, base } = commonCreateParams(form);
    const body = {
      ...base, model: v.model, duration: parseFloat(v.duration), use_reference: v.use_reference,
      strength: parseFloat(v.strength || "0.6"), fix_tempo: v.fix_tempo, tuning: readTuning(form.gen_tuning), style: v.style,
    };
    if (typeof body.tuning === "object") throw new Error("Custom tunings are only supported for compose takes and the reference for now");
    const { job } = await api(`/api/projects/${state.project.id}/generate`, { method: "POST", body });
    await refreshProject();
    watchJob(job, () => refreshProject());
  } catch (err) { toast(err.message); }
}

// ---------------------------------------------------------------- tab viewer (alphaTab)

let at = null;

function ensureAlphaTab() {
  if (at) return at;
  if (!window.alphaTab) { toast("The tab viewer could not load. Run scripts/setup_mac.sh (it installs alphaTab)."); return null; }
  at = new alphaTab.AlphaTabApi($("#alphatab"), {
    core: { fontDirectory: "/vendor/alphatab/font/", engine: "svg" },
    display: { staveProfile: "Default", scale: 0.95 },
    player: {
      playerMode: alphaTab.PlayerMode.EnabledSynthesizer,
      soundFont: "/vendor/alphatab/soundfont/sonivox.sf2",
      scrollElement: $("#tab-scroll"),
    },
  });
  const play = $("#tab-play");
  at.playerReady.on(() => { play.disabled = false; play.textContent = "Play"; });
  at.playerStateChanged.on((e) => { play.textContent = e.state === 1 ? "Pause" : "Play"; });
  at.scoreLoaded.on((score) => {
    $("#tab-track").innerHTML = `<option value="all">All tracks</option>` +
      score.tracks.map((t, i) => `<option value="${i}">${esc(t.name)}</option>`).join("");
  });
  at.error.on((e) => console.error("alphaTab", e));
  play.addEventListener("click", () => at.playPause());
  $("#tab-stop").addEventListener("click", () => at.stop());
  $("#tab-speed").addEventListener("change", (e) => { at.playbackSpeed = parseFloat(e.target.value); });
  $("#tab-track").addEventListener("change", (e) => {
    const tracks = e.target.value === "all" ? at.score.tracks : [at.score.tracks[parseInt(e.target.value, 10)]];
    at.renderTracks(tracks);
  });
  $("#tab-close").addEventListener("click", () => { at.stop(); $("#tab-modal").classList.add("hidden"); });
  return at;
}

function openTab(pid, rel, title) {
  $("#tab-modal").classList.remove("hidden");
  const api_ = ensureAlphaTab();
  if (!api_) return;
  $("#tab-title").textContent = title || "Tab";
  $("#tab-download").href = `${fileUrl(pid, rel)}?download=${encodeURIComponent((title || "tab") + ".gp5")}`;
  api_.load(fileUrl(pid, rel));
}

// ---------------------------------------------------------------- upload

function bindUpload() {
  const drop = $("#drop"), file = $("#file"), text = $("#drop-text");
  drop.addEventListener("click", (e) => { if (e.target !== file) { e.preventDefault(); file.click(); } });
  drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); file.click(); } });
  const show = () => { text.textContent = file.files[0] ? file.files[0].name : "Drop a song or riff here, or click to choose"; };
  file.addEventListener("change", show);
  ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => { if (e.dataTransfer.files.length) { file.files = e.dataTransfer.files; show(); } });
  document.querySelectorAll("#upload-form [name=kind]").forEach((r) => r.addEventListener("change", () => {
    if (state.meta.capabilities.demucs) $("#upload-isolate").checked = r.value === "song";
  }));
  $("#upload-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.target;
    const fd = new FormData();
    if (!file.files[0]) return toast("Choose an audio file first");
    try {
      const tuning = readTuning(form.tuning);
      fd.append("file", file.files[0]);
      fd.append("kind", form.kind.value);
      fd.append("name", form.name.value);
      fd.append("tuning", typeof tuning === "object" ? "auto" : tuning);
      fd.append("capo", form.capo.value || "0");
      fd.append("isolate", form.isolate.checked ? "true" : "false");
      form.querySelector("button[type=submit]").disabled = true;
      const { project, job } = await api("/api/projects", { method: "POST", body: fd });
      if (typeof tuning === "object") await api(`/api/projects/${project.id}`, { method: "PATCH", body: { tuning } }).catch(() => {});
      form.reset(); show();
      await loadProjects();
      await openProject(project.id);
      watchJob(job, () => openProject(project.id));
    } catch (err) { toast(err.message); }
    finally { form.querySelector("button[type=submit]").disabled = false; }
  });
}

function bindNewProjectTabs() {
  document.querySelectorAll("[data-newtab]").forEach((b) => b.addEventListener("click", () => showNewTab(b.dataset.newtab)));
  fillTuningSelect($("#sketch-tuning"), "standard", "guitar");
  $("#sketch-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    const btn = f.querySelector("button[type=submit]");
    try {
      const body = {
        name: f.name.value.trim(), description: f.description.value.trim(), bpm: parseFloat(f.bpm.value),
        key: f.key.value.trim() || "E minor", time_sig: parseTimeSig(f.time_sig.value),
        tuning: readTuning(f.tuning), capo: parseInt(f.capo.value || "0", 10),
      };
      if (body.tuning === "auto") body.tuning = "standard";
      btn.disabled = true;
      const proj = await api("/api/projects/sketch", { method: "POST", body });
      f.reset();
      await loadProjects();
      await openProject(proj.id);
      $("#create")?.scrollIntoView({ behavior: "smooth" });
    } catch (err) { toast(err.message); }
    finally { btn.disabled = false; }
  });
}

function showNewTab(which) {
  document.querySelectorAll("[data-newtab]").forEach((x) => x.classList.toggle("active", x.dataset.newtab === which));
  $("#upload-form").classList.toggle("hidden", which !== "upload");
  $("#sketch-form").classList.toggle("hidden", which !== "prompt");
}

// ---------------------------------------------------------------- boot

(async function boot() {
  try { await loadMeta(); } catch (e) {
    $("#main").innerHTML = `<section class="card"><p class="error">Could not reach the app's server: ${esc(e.message)}</p>
      <p class="muted">Quit Riffsmith and open it again. If this keeps happening, send the end of ~/Library/Logs/Riffsmith.log.</p></section>`;
    return;
  }
  bindUpload();
  bindNewProjectTabs();
  document.querySelectorAll("[data-start]").forEach((b) => b.addEventListener("click", () => {
    showNewTab(b.dataset.start);
    (b.dataset.start === "prompt" ? $("#sketch-form [name=description]") : $("#drop")).focus();
  }));
  await loadProjects();
  const pid = location.hash.slice(1);
  if (pid && state.projects.some((p) => p.id === pid)) openProject(pid);
})();
