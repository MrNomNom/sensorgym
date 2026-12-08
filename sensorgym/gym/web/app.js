// SensorGym page. Relative URLs only: inside Home Assistant it is served under an ingress path.
const $ = (sel) => document.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (x) => (x == null ? "—" : Math.round(x * 100) + " %");
const clock = (t) => new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const when = (t) => new Date(t * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
const dur = (s) => (s < 90 ? Math.round(s) + " s" : Math.round(s / 60) + " min");
const CANT = "cant_tell";
let timer = null;

async function api(path, method = "GET", body) {
  const r = await fetch("api/" + path, { method, headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body) });
  const out = await r.json();
  if (!r.ok) throw new Error(out.error || r.statusText);
  return out;
}

async function act(fn) {
  try { await fn(); } catch (e) { alert(e.message); }
  route();
}

async function status() {
  try {
    const s = await api("status");
    $("#status").textContent = [s.ha_error || "Home Assistant connected",
      s.mqtt === null ? "MQTT not set up" : s.mqtt ? "MQTT connected" : "MQTT not connected"].join(" · ");
  } catch (e) { $("#status").textContent = e.message; }
}

// ---------------------------------------------------------------- list
async function list() {
  const sensors = await api("sensors");
  $("#main").innerHTML = `
    <div class="row" style="margin-bottom:16px"><h2 style="margin:0">Smart sensors</h2>
      <button class="primary" style="margin-left:auto" onclick="location.hash='#/new'">New smart sensor</button></div>
    ${sensors.length ? "" : `<div class="card">No smart sensors yet. Make one, pick the Home Assistant entities that hint at it,
      and teach it what each state looks like.</div>`}
    <div class="grid">${sensors.map((s) => `
      <div class="card" tabindex="0" role="link" onclick="location.hash='#/s/${s.id}'"
           onkeydown="if(event.key==='Enter')location.hash='#/s/${s.id}'">
        <div class="muted">sensor.${esc(s.slug)}</div>
        <div class="big">${esc(s.live ? s.live.cls : "—")}</div>
        <div>${esc(s.name)}</div>
        <div class="muted">${s.live ? "confidence " + pct(s.live.conf) + " · " : ""}${s.model ? "accuracy " + pct(s.model.metrics.candidate.accuracy) : "not trained yet"}
          ${s.teaching ? " · teaching " + esc(s.teaching.cls) : ""}${s.open_questions.length ? " · " + s.open_questions.length + " question(s)" : ""}</div>
      </div>`).join("")}</div>`;
}

// ---------------------------------------------------------------- new / edit
let entities = null;
async function form(id) {
  const s = id ? await api("sensors/" + id) : { name: "", slug: "", classes: ["empty", "occupied"], hints: [], interval: 2, window: 120 };
  const chosen = new Set(s.hints);
  $("#main").innerHTML = `<div class="card"><h2>${id ? "Edit " + esc(s.name) : "New smart sensor"}</h2>
    <label class="field"><span>Name</span><input type="text" id="f-name" value="${esc(s.name)}" placeholder="Living room occupancy"></label>
    <label class="field"><span>Entity id: sensor.…</span><input type="text" id="f-slug" value="${esc(s.slug)}" placeholder="smart_occupancy"></label>
    <label class="field"><span>States it can be, comma separated</span><input type="text" id="f-classes" value="${esc(s.classes.join(", "))}"></label>
    <div class="row">
      <label class="field"><span>Sample every (s)</span><input type="number" id="f-interval" min="1" max="60" value="${s.interval}"></label>
      <label class="field"><span>Look back (s)</span><input type="number" id="f-window" min="8" max="3600" value="${s.window}"></label>
    </div>
    <label class="field"><span>Hints: the entities it learns from (<b id="f-count">${chosen.size}</b> chosen)</span>
      <input type="text" id="f-search" placeholder="Search entities" style="width:100%;margin-bottom:6px"></label>
    <div class="pick" id="f-pick">Loading entities…</div>
    <p class="err" id="f-err"></p>
    <div class="row"><button class="primary" id="f-save">${id ? "Save" : "Create"}</button>
      <button onclick="history.back()">Cancel</button></div></div>`;
  const slugify = (v) => v.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").replace(/^(\d)/, "s_$1");
  if (!id) $("#f-name").oninput = () => ($("#f-slug").value = slugify($("#f-name").value));
  const draw = () => {
    const q = $("#f-search").value.toLowerCase();
    const rows = (entities || []).filter((e) => chosen.has(e.entity_id) || !q || (e.entity_id + " " + e.name).toLowerCase().includes(q));
    rows.sort((a, b) => chosen.has(b.entity_id) - chosen.has(a.entity_id));
    $("#f-pick").innerHTML = rows.slice(0, 300).map((e) => `<label><input type="checkbox" value="${esc(e.entity_id)}"
      ${chosen.has(e.entity_id) ? "checked" : ""}><span>${esc(e.name)} <span class="muted">${esc(e.entity_id)} · ${esc(e.state)}</span></span></label>`).join("")
      || `<div class="muted" style="padding:8px">No entities match.</div>`;
    $("#f-count").textContent = chosen.size;
  };
  $("#f-pick").onchange = (ev) => { ev.target.checked ? chosen.add(ev.target.value) : chosen.delete(ev.target.value); $("#f-count").textContent = chosen.size; };
  $("#f-search").oninput = draw;
  try { entities = entities || await api("entities"); draw(); } catch (e) { $("#f-pick").textContent = e.message; }
  $("#f-save").onclick = async () => {
    const body = { name: $("#f-name").value, slug: $("#f-slug").value, hints: [...chosen],
      classes: $("#f-classes").value.split(",").map((c) => c.trim()).filter(Boolean),
      interval: +$("#f-interval").value, window: +$("#f-window").value };
    try {
      const out = await api(id ? "sensors/" + id : "sensors", id ? "PUT" : "POST", body);
      location.hash = "#/s/" + (id || out.id);
    } catch (e) { $("#f-err").textContent = e.message; }
  };
}

// ---------------------------------------------------------------- one sensor
function metrics(m) {
  if (!m) return "";
  const c = m.candidate;
  return `<table><tr><th>State</th><th>Found</th>${m.classes.map((k) => `<th>said ${esc(k)}</th>`).join("")}</tr>
    ${m.classes.map((k) => `<tr><td>${esc(k)}</td><td>${pct(c.recall[k])}</td>${m.classes.map((j) => `<td>${c.confusion[k][j]}</td>`).join("")}</tr>`).join("")}
  </table><p class="muted">On ${c.n} windows of held-out time it never learned from. Trees ${pct(m.trees.accuracy)}${m.cnn ? ", CNN " + pct(m.cnn.accuracy) : ""}${m.current ? ", the model running before " + pct(m.current.accuracy) : ""}.</p>`;
}

async function sensor(id) {
  const s = await api("sensors/" + id);
  const live = s.live, job = s.job, teach = s.teaching;
  $("#main").innerHTML = `
    <div class="card">
      <div class="row"><div><div class="muted">sensor.${esc(s.slug)}</div><h2 style="margin:0">${esc(s.name)}</h2></div>
        <span style="margin-left:auto"></span><button onclick="location.hash='#/s/${id}/edit'">Edit</button>
        <button class="danger" id="del">Delete</button></div>
      <div class="big" style="margin-top:12px">${esc(live ? live.cls : "—")}</div>
      <div class="muted">${live ? "confidence " + pct(live.conf) : s.model ? "waiting for a full window of hints" : "not trained yet: teach it, then train"}</div>
      ${live ? s.classes.map((c) => `<div class="row" style="margin-top:4px"><span style="width:120px">${esc(c)}</span>
        <div class="bar" style="flex:1"><div style="width:${(live.probs[c] || 0) * 100}%"></div></div><span style="width:48px">${pct(live.probs[c])}</span></div>`).join("") : ""}
    </div>

    <div class="card ${teach ? "teach" : ""}"><h2>Teach</h2>
      ${teach ? `<p>Teaching <b>${esc(teach.cls)}</b> for <span id="teach-t"></span>. Keep it that way, then stop.
        It stops by itself after 30 minutes.</p><button class="primary" id="stop">Stop teaching</button>` :
      `<p class="muted">Say what is happening now and keep it that way for a few minutes. Teach every state more than once,
        at different times of day: one time is kept back to test on.</p>
      <div class="row">${s.classes.map((c) => `<button data-teach="${esc(c)}">It is ${esc(c)} now</button>`).join("")}</div>`}
      <div class="row" style="margin-top:12px"><span>Or: the last</span><input type="number" id="m-min" value="10" min="1" max="1440" style="width:80px">
        <span>minutes were</span><select id="m-cls">${s.classes.map((c) => `<option>${esc(c)}</option>`).join("")}</select>
        <button id="mark">Save</button></div>
    </div>

    ${s.open_questions.length ? `<div class="card"><h2>Questions</h2><p class="muted">What was happening then? Your answers teach it,
      and one a day checks it honestly. What the sensor said is shown tomorrow.</p>
      ${s.open_questions.map((q) => `<div style="margin-bottom:12px"><b>${clock(q.at)}</b> <button data-q="${q.id}">Show the hints around it</button>
        <div id="q-${q.id}"></div></div>`).join("")}</div>` : ""}

    <div class="card"><h2>Train</h2>
      <div class="row"><button class="primary" id="train" ${job && job.running ? "disabled" : ""}>${job && job.running ? "Training…" : "Train now"}</button>
        <span class="muted">Accuracy ${pct(s.model && s.model.metrics.candidate.accuracy)} on held-out time ·
        checked ${pct(s.checked_accuracy)} on ${s.checked_answers} sealed answer(s)${s.model ? " · running " + esc(s.model.kind + " " + s.model.version) : ""}</span></div>
      ${job ? `<pre>${esc(job.log.join("\n"))}${job.error ? `\n<span class="err">${esc(job.error)}</span>` : ""}</pre>` : ""}
      ${s.model ? metrics(s.model.metrics) : ""}
      ${s.models.length ? `<details><summary>Models</summary><table><tr><th>Version</th><th>Kind</th><th>Held-out</th><th>Sealed</th><th></th></tr>
        ${s.models.map((m) => `<tr><td>${esc(m.version)}</td><td>${esc(m.kind)}</td><td>${pct(m.metrics.candidate.accuracy)}</td>
          <td>${m.metrics.sealed ? pct(m.metrics.sealed.accuracy) : "—"}</td><td>${m.deployed ? "running" : m.metrics.beats_current ? "" : "did worse"}</td></tr>`).join("")}</table></details>` : ""}
    </div>

    <div class="card"><h2>Labels</h2>${s.labels.length ? `<table><tr><th>From</th><th>For</th><th>State</th><th>How</th><th></th></tr>
      ${s.labels.map((l) => `<tr><td>${when(l.start)}</td><td>${l.end ? dur(l.end - l.start) : "teaching"}</td><td>${esc(l.cls)}</td>
        <td>${esc(l.how)}${l.sealed ? ", sealed" : ""}</td><td><button class="danger" data-del-label="${l.id}" aria-label="Delete label">✕</button></td></tr>`).join("")}</table>`
      : `<p class="muted">Nothing taught yet.</p>`}
      ${s.answered.length ? `<details><summary>Answered questions</summary><table><tr><th>When</th><th>Answer</th><th>Sensor said</th></tr>
        ${s.answered.map((q) => `<tr><td>${when(q.at)}</td><td>${esc(q.answer === CANT ? "can't tell" : q.answer)}</td><td>${q.guess === undefined ? "shown tomorrow" : esc(q.guess || "—")}${q.sealed ? " (sealed)" : ""}</td></tr>`).join("")}</table></details>` : ""}
    </div>
    <p class="muted">Hints: ${s.hints.map(esc).join(", ")}</p>`;

  $("#del").onclick = () => confirm(`Delete ${s.name}, with everything it recorded and learned? This cannot be undone.`) &&
    act(async () => { await api("sensors/" + id, "DELETE"); location.hash = "#/"; });
  document.querySelectorAll("[data-teach]").forEach((b) => (b.onclick = () => act(() => api(`sensors/${id}/teach`, "POST", { cls: b.dataset.teach }))));
  if (teach) {
    $("#stop").onclick = () => act(() => api(`sensors/${id}/teach`, "POST", { cls: null }));
    const tick = () => { const el = $("#teach-t"); if (el) el.textContent = dur(Date.now() / 1000 - teach.start); };
    tick();
  }
  $("#mark").onclick = () => act(() => {
    const now = Date.now() / 1000;
    return api(`sensors/${id}/labels`, "POST", { start: now - 60 * +$("#m-min").value, end: now, cls: $("#m-cls").value });
  });
  $("#train").onclick = () => act(() => api(`sensors/${id}/train`, "POST"));
  document.querySelectorAll("[data-del-label]").forEach((b) => (b.onclick = () => confirm("Delete this label?") &&
    act(() => api(`sensors/${id}/labels/${b.dataset.delLabel}`, "DELETE"))));
  document.querySelectorAll("[data-q]").forEach((b) => (b.onclick = () => question(s, +b.dataset.q)));
}

async function question(s, qid) {
  stop();   // keep the open question on screen while it is answered
  const { question: q, hints } = await api(`sensors/${s.id}/questions/${qid}`);
  const rows = Object.entries(hints).map(([e, seq]) => `<tr><td>${esc(e)}</td><td>${seq.map(([t, v]) =>
    `<span class="${t > q.at ? "muted" : ""}">${clock(t)} ${esc(v)}</span>`).join(" → ")}</td></tr>`).join("");
  $("#q-" + qid).innerHTML = `<table style="margin:8px 0"><tr><th>Hint</th><th>Around ${clock(q.at)} (later in grey)</th></tr>${rows}</table>
    <div class="row">${s.classes.map((c) => `<button data-a="${esc(c)}">${esc(c)}</button>`).join("")}<button data-a="${CANT}">Can't tell</button></div>`;
  $("#q-" + qid).querySelectorAll("[data-a]").forEach((b) => (b.onclick = () => act(() => api(`sensors/${s.id}/questions/${qid}`, "POST", { answer: b.dataset.a }))));
}

// ---------------------------------------------------------------- routing
function stop() { clearInterval(timer); timer = null; }
// a refresh would reset what is being typed, chosen or opened
const busy = () => document.activeElement?.matches("input, select") || document.querySelector("details[open]");

async function route() {
  stop();
  const h = location.hash || "#/";
  let m;
  try {
    if (h === "#/new") await form(null);
    else if ((m = h.match(/^#\/s\/(\d+)\/edit$/))) await form(+m[1]);
    else if ((m = h.match(/^#\/s\/(\d+)$/))) { await sensor(+m[1]); timer = setInterval(() => busy() || sensor(+m[1]).catch(() => {}), 3000); }
    else { await list(); timer = setInterval(() => list().catch(() => {}), 5000); }
  } catch (e) { $("#main").innerHTML = `<div class="card err">${esc(e.message)}</div>`; }
  status();
}

window.onhashchange = route;
route();
