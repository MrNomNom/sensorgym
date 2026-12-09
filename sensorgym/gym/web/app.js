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
    $("#status").textContent = s.demo ? "Demo: a made-up living room, not your Home Assistant" : [s.ha_error || "Home Assistant connected",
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

// ---------------------------------------------------------------- help
// Each drawing is a sketch of what the model looks at, not of real data.
const FIG = (body) => `<svg class="fig" viewBox="0 0 400 130" role="img">${body}</svg>`;
const hint = (y, d, cls = "ln") => `<path class="${cls}" d="M10 ${y} ${d}"/>`;
const HELP = [
  ["window", "What every model is given", FIG(`
    <rect class="win" x="170" y="8" width="150" height="104" rx="4"/>
    <text x="245" y="124" class="lbl" text-anchor="middle">look back</text>
    <text x="14" y="20" class="lbl">power</text>${hint(40, "L60 40 L70 18 L140 18 L150 40 L210 40 L220 14 L300 14 L310 40 L320 40")}
    <text x="14" y="70" class="lbl">motion</text>${hint(98, "L40 98 L40 78 L55 78 L55 98 L230 98 L230 78 L260 78 L260 98 L320 98")}
    <line class="now" x1="320" y1="4" x2="320" y2="112"/><text x="326" y="58" class="lbl">now</text>
    <text x="326" y="74" class="lbl b">“Home”</text>`),
    `<p>Every few seconds (<b>Sample every</b>) SensorGym reads the hints you picked. A model sees the last
     <b>Look back</b> seconds of them, the shaded box, and says what the smart sensor's state is at its right edge.
     Your labels are the right answers it learns from. The models differ in how they read the box.</p>`],
  ["linear", "Linear", FIG(`
    ${["power: mean 820 W", "motion: last on", "TV: on 40 % of it"].map((t, i) => `
      <rect class="box" x="10" y="${12 + i * 38}" width="130" height="28" rx="4"/><text x="18" y="${31 + i * 38}" class="lbl">${t}</text>
      <line class="ar" x1="140" y1="${26 + i * 38}" x2="200" y2="65"/><text x="${[150, 160, 150][i]}" y="${[36, 60, 100][i]}" class="lbl b">${["+1.2", "+0.8", "−0.3"][i]}</text>`).join("")}
    <circle class="box" cx="215" cy="65" r="16"/><text x="215" y="71" class="lbl b" text-anchor="middle" style="font-size:16px">Σ</text>
    <line class="ar" x1="231" y1="65" x2="260" y2="65"/>
    <rect class="box" x="262" y="40" width="88" height="14" rx="3"/><rect class="fill" x="262" y="40" width="70" height="14" rx="3"/>
    <text x="264" y="36" class="lbl">Home 80 %</text>
    <rect class="box" x="262" y="80" width="88" height="14" rx="3"/><rect class="fill" x="262" y="80" width="18" height="14" rx="3"/>
    <text x="264" y="108" class="lbl">Away 20 %</text>`),
    `<p>It boils each hint's box down to five numbers (the last value, average, lowest, highest and how much it moved),
     weighs each one and adds them up. A hint that points to “Home” pushes the total one way, and one that points
     to “Away” pushes it the other.</p>
     <p><b>Good for:</b> few labels, and hints that each say something on their own. It changes least on a day
     unlike the ones it learned from. <b>Misses:</b> combinations, such as “power is high only matters when the TV is off”.</p>`],
  ["trees", "Trees", FIG(`
    <rect class="box" x="120" y="6" width="120" height="26" rx="4"/><text x="180" y="23" class="lbl" text-anchor="middle">power over 50 W?</text>
    <line class="ar" x1="150" y1="32" x2="80" y2="54"/><text x="98" y="44" class="lbl">yes</text>
    <line class="ar" x1="210" y1="32" x2="280" y2="54"/><text x="252" y="44" class="lbl">no</text>
    <rect class="box" x="20" y="54" width="120" height="26" rx="4"/><text x="80" y="71" class="lbl" text-anchor="middle">TV on?</text>
    <rect class="leaf" x="230" y="54" width="100" height="26" rx="4"/><text x="280" y="71" class="lbl b" text-anchor="middle">Away</text>
    <line class="ar" x1="55" y1="80" x2="40" y2="100"/><line class="ar" x1="105" y1="80" x2="120" y2="100"/>
    <rect class="leaf" x="5" y="100" width="70" height="24" rx="4"/><text x="40" y="116" class="lbl b" text-anchor="middle">Home</text>
    <rect class="leaf" x="90" y="100" width="70" height="24" rx="4"/><text x="125" y="116" class="lbl b" text-anchor="middle">Cooking</text>
    <text x="190" y="112" class="lbl">… and 99 more trees, each one</text><text x="190" y="125" class="lbl">fixing the mistakes of those before it</text>`),
    `<p>The same five numbers per hint, but asked as yes/no questions, one after another, like a flow chart.
     A hundred small trees vote, each one built to fix what the trees before it got wrong.</p>
     <p><b>Good for:</b> thresholds and combinations (“power over 50 W and the TV off”). A good all-rounder, and the one to try first.
     <b>Misses:</b> the order things happened in the box: it only sees the summary numbers.</p>`],
  ["cnn", "CNN", FIG(`
    <text x="14" y="18" class="lbl">motion</text>
    ${hint(70, "L70 70 L70 40 L78 40 L78 70 L86 70 L86 34 L94 34 L94 70 L102 70 L102 44 L110 44 L110 70 L350 70")}
    <rect class="flt" x="62" y="26" width="90" height="52" rx="4"/><text x="107" y="92" class="lbl b" text-anchor="middle">match</text>
    <rect class="flt off" x="220" y="26" width="90" height="52" rx="4"/><text x="265" y="92" class="lbl" text-anchor="middle">no match</text>
    <line class="ar" x1="160" y1="52" x2="212" y2="52"/><text x="186" y="46" class="lbl" text-anchor="middle">slides</text>
    <text x="10" y="118" class="lbl">16 shapes, like “a burst of movement, then quiet”, slide along each hint</text>`),
    `<p>A small neural network that looks at the whole box, not a summary. It learns short shapes in time and
     slides each one along the box, so a shape counts wherever it happens: at the start of the look back or just now.</p>
     <p><b>Good for:</b> shapes the summary numbers hide: a burst of motion then quiet, a spike in power that drops back.
     <b>Needs:</b> 200 windows or more, and a look back of at least 16 samples. It trains slower than the two above.</p>`],
  ["gru", "Sequence (GRU)", FIG(`
    ${["fill", "wash", "rinse", "spin"].map((t, i) => `
      <rect class="box" x="${12 + i * 88}" y="54" width="62" height="34" rx="6"/>
      <text x="${43 + i * 88}" y="75" class="lbl" text-anchor="middle">${t}</text>
      <line class="ar" x1="${43 + i * 88}" y1="118" x2="${43 + i * 88}" y2="90"/>
      ${i < 3 ? `<line class="ar mem" x1="${74 + i * 88}" y1="71" x2="${98 + i * 88}" y2="71"/>` : ""}`).join("")}
    <text x="12" y="30" class="lbl">it reads the box in order and keeps a memory of what came before:</text>
    <text x="12" y="44" class="lbl b">“it filled, washed and rinsed, so now it is spinning”</text>
    <text x="12" y="128" class="lbl">each step's hints go in →</text>`),
    `<p>A neural network that reads the box one sample at a time, from oldest to newest, carrying a memory forward.
     What it says at the end depends on what it saw, and in what order.</p>
     <p><b>Good for:</b> things that happen in phases: a wash cycle, a cooking routine, someone coming home
     (door, then hall, then living room). <b>Needs:</b> 200 windows or more. It is the slowest to train, so with a look back
     over 300 samples Auto skips it: pick it in the sensor's settings to use it.</p>`],
  ["auto", "Auto", "",
    `<p>Trains every model that can train, simplest first, and scores each on the same held-out time: half hours it did not learn from.
     A more complex model is kept only when it is at least 2 points more accurate than a simpler one. You can see every score
     in the sensor's <b>Training</b> card, and run any of them from its list of models.</p>
     <p>A new model goes live only when it does at least as well as the one already running.</p>`],
];
function help() {
  $("#main").innerHTML = `
    <div style="margin-bottom:12px"><a href="javascript:history.back()">← Back</a></div>
    <h1 style="font-size:22px;margin:0 0 16px">The models</h1>
    ${HELP.map(([k, title, fig, text]) => `<div class="card" id="help-${k}"><h2>${title}</h2>${fig}${text}</div>`).join("")}`;
}

// ---------------------------------------------------------------- new / edit
const LEARNERS = {
  auto: ["Auto", "Tries every model and keeps the simplest one that does best on held-out time."],
  linear: ["Linear", "Each hint adds its evidence. Needs the fewest labels and copes best with days unlike the ones it saw."],
  trees: ["Trees", "Thresholds and combinations: power above 50 W while the TV plays. A good all-rounder."],
  cnn: ["CNN", "Shapes in time anywhere in the look back: a burst of motion, then quiet. Needs 200 windows or more."],
  gru: ["Sequence (GRU)", "Things that happen in order, in phases: a wash cycle, a cooking routine. Needs 200 windows or more."],
};
let entities = null;
async function form(id) {
  const s = id ? await api("sensors/" + id) : { name: "", slug: "", classes: ["empty", "occupied"], hints: [], interval: 2, window: 120,
    block: 1800, edge: 10, teach_max: 1800, learner: "auto" };
  const chosen = new Set(s.hints);
  $("#main").innerHTML = `<div class="card"><h2>${id ? "Edit " + esc(s.name) : "New smart sensor"}</h2>
    <label class="field"><span>Name</span><input type="text" id="f-name" value="${esc(s.name)}" placeholder="Living room occupancy"></label>
    <label class="field"><span>Entity id: sensor.…</span><input type="text" id="f-slug" value="${esc(s.slug)}" placeholder="smart_occupancy"></label>
    <label class="field"><span>States it can be, comma separated</span><input type="text" id="f-classes" value="${esc(s.classes.join(", "))}"></label>
    <div class="row">
      <label class="field"><span>Sample every (s)</span><input type="number" id="f-interval" min="1" max="60" value="${s.interval}"></label>
      <label class="field"><span>Look back (s)</span><input type="number" id="f-window" min="8" max="3600" value="${s.window}"></label>
    </div>
    <label class="field"><span>Model</span><select id="f-learner">${Object.entries(LEARNERS).map(([k, [n]]) =>
      `<option value="${k}" ${s.learner === k ? "selected" : ""}>${n}</option>`).join("")}</select>
      <span class="muted" style="display:block;margin-top:3px"><span id="f-learner-why">${LEARNERS[s.learner || "auto"][1]}</span>
        <a href="#/help">How the models work</a></span></label>
    <details style="margin-bottom:12px"><summary>Timing</summary><div class="row" style="margin-top:8px">
      <label class="field"><span>Test blocks (min)</span><input type="number" id="f-block" min="5" max="1440" value="${s.block / 60}"></label>
      <label class="field"><span>Label edges left out (s)</span><input type="number" id="f-edge" min="0" max="600" value="${s.edge}"></label>
      <label class="field"><span>Teaching stops after (min)</span><input type="number" id="f-teach" min="1" max="720" value="${s.teach_max / 60}"></label>
    </div><p class="muted">Training holds out whole blocks of time to test on, so each state needs labels in two
      different blocks. Shorter blocks need less labelling, but the score is less honest about other days.</p></details>
    <label class="field"><span>Hints: the entities it learns from (<b id="f-count">${chosen.size}</b> chosen)</span>
      <input type="text" id="f-search" placeholder="Search entities" style="width:100%;margin-bottom:6px"></label>
    <div class="pick" id="f-pick">Loading entities…</div>
    <p class="err" id="f-err"></p>
    <div class="row"><button class="primary" id="f-save">${id ? "Save" : "Create"}</button>
      <button onclick="history.back()">Cancel</button></div></div>`;
  const slugify = (v) => v.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").replace(/^(\d)/, "s_$1");
  $("#f-learner").onchange = () => ($("#f-learner-why").textContent = LEARNERS[$("#f-learner").value][1]);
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
      interval: +$("#f-interval").value, window: +$("#f-window").value,
      block: $("#f-block").value * 60, edge: +$("#f-edge").value, teach_max: $("#f-teach").value * 60,
      learner: $("#f-learner").value };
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
  </table><p class="muted">On ${c.n} windows of held-out time it never learned from${m.current ? "; the model running before got " + pct(m.current.accuracy) : ""}.</p>`;
}

// each model a training made and its score; `now` is the one still training, `mark` the one to star
function results(scores, now, mark) {
  const name = (k) => esc((LEARNERS[k] || [k])[0]);
  const rows = Object.entries(scores || {}).filter(([, v]) => v).map(([k, v]) =>
    `<tr><td>${name(k)}</td><td>${pct(v.accuracy)}</td><td>${k === mark[0] ? mark[1] : ""}</td></tr>`);
  if (now) rows.push(`<tr><td>${name(now)}</td><td class="muted">training…</td><td></td></tr>`);
  return rows.length ? `<table><tr><th>Model</th><th>Accuracy on held-out time</th><th></th></tr>${rows.join("")}</table>` : "";
}

const labelTable = (labels) => `<table><tr><th>From</th><th>For</th><th>State</th><th>How</th><th></th></tr>
  ${labels.map((l) => `<tr><td>${when(l.start)}</td><td>${l.end ? dur(l.end - l.start) : "teaching"}</td><td>${esc(l.cls)}</td>
    <td>${esc(l.how)}${l.sealed ? ", sealed" : ""}</td><td><button class="danger" data-del-label="${l.id}" aria-label="Delete label">✕</button></td></tr>`).join("")}</table>`;

async function sensor(id) {
  const s = await api("sensors/" + id);
  const live = s.live, job = s.job, teach = s.teaching;
  $("#main").innerHTML = `
    <div style="margin-bottom:12px"><a href="#/">← All sensors</a></div>
    <div class="card">
      <div class="row"><div><div class="muted">sensor.${esc(s.slug)}</div><h2 style="margin:0">${esc(s.name)}</h2></div>
        <span style="margin-left:auto"></span><button onclick="location.hash='#/s/${id}/edit'">Edit</button>
        <button class="danger" id="del">Delete</button></div>
      <div class="big" style="margin-top:12px">${esc(live ? live.cls : "—")}</div>
      <div class="muted ${s.retrain ? "err" : ""}">${live ? "confidence " + pct(live.conf) : s.retrain ? esc(s.retrain) :
        s.model ? "waiting for a full window of hints" : "not trained yet: label some time, then train"}</div>
      ${live ? s.classes.map((c) => `<div class="row" style="margin-top:4px"><span style="width:120px">${esc(c)}</span>
        <div class="bar" style="flex:1"><div style="width:${(live.probs[c] || 0) * 100}%"></div></div><span style="width:48px">${pct(live.probs[c])}</span></div>`).join("") : ""}
    </div>

    <div class="card ${teach ? "teach" : ""}"><h2>Teach</h2>
      ${teach ? `<p>Teaching <b>${esc(teach.cls)}</b> for <span id="teach-t"></span>. Keep it that way, then stop.
        It stops by itself after ${s.teach_max / 60} minutes.</p><button class="primary" id="stop">Stop teaching</button>` :
      `<p class="muted">Say what is happening now and keep it that way for a few minutes. Teach every state more than once,
        ${s.block / 60} minutes or more apart: one time is kept back to test on.</p>
      <div class="row">${s.classes.map((c) => `<button data-teach="${esc(c)}">It is ${esc(c)} now</button>`).join("")}</div>`}
      <div class="row" style="margin-top:12px"><button onclick="location.hash='#/s/${id}/timeline'">Label past time on the timeline</button>
        <span class="muted">${s.history && s.history.running ? `loading history: day ${s.history.done} of ${s.history.days}` :
          s.first_sample ? "hints recorded since " + when(s.first_sample) : ""}</span></div>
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
        checked ${pct(s.checked_accuracy)} on ${s.checked_answers} sealed answer(s)${s.model ? " · running " + esc((LEARNERS[s.model.kind] || [s.model.kind])[0] + " " + s.model.version) : ""}</span></div>
      ${job && job.running ? `<div class="row" style="margin-top:12px"><div class="bar" style="flex:1"><div style="width:${job.total ? 100 * job.done / job.total : 0}%"></div></div>
        <span class="muted">${job.total ? `model ${Math.min(job.done + 1, job.total)} of ${job.total}` : "getting the windows ready"}</span></div>` : ""}
      ${job ? job.log.map((l) => `<p class="muted" style="margin:8px 0 0">${esc(l)}</p>`).join("") + (job.error ? `<p class="err">${esc(job.error)}</p>` : "") : ""}
      ${job && (job.running || job.metrics) ? results(job.scores, job.running && job.now, [job.metrics && job.metrics.kind, "★ picked"])
        : s.model ? results(s.model.metrics.scores || { trees: s.model.metrics.trees, cnn: s.model.metrics.cnn }, null, [s.model.kind, "running"]) : ""}
      ${s.model && !(job && job.running) ? metrics(s.model.metrics) : ""}
      ${s.models.length ? `<details><summary>Models</summary><p class="muted">Every training keeps each model it made.
        Run another one if it suits you better: within one training, all are scored on the same held-out time.
        ★ marks the one it picked.</p>
        <table><tr><th>Version</th><th>Model</th><th>Held-out</th><th>Sealed</th><th></th></tr>
        ${s.models.map((m) => `<tr><td>${esc(m.version)}</td><td>${esc((LEARNERS[m.kind] || [m.kind])[0])}${m.metrics.best ? " ★" : ""}</td>
          <td>${pct(m.metrics.candidate.accuracy)}</td><td>${m.metrics.sealed ? pct(m.metrics.sealed.accuracy) : "—"}</td>
          <td>${m.deployed ? "running" : `<button data-run-model="${m.id}">Run this</button>
            <button class="danger" data-del-model="${m.id}" aria-label="Delete model">✕</button>`}</td></tr>`).join("")}</table></details>` : ""}
    </div>

    <div class="card"><h2>Labels</h2>${s.labels.length ? labelTable(s.labels.slice(0, 8)) + (s.labels.length > 8 ?
      `<details><summary>${s.labels.length - 8} older label(s)</summary>${labelTable(s.labels.slice(8))}</details>` : "")
      : `<p class="muted">Nothing labelled yet.</p>`}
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
  document.querySelectorAll("[data-del-model]").forEach((b) => (b.onclick = () => confirm("Delete this model?") &&
    act(() => api(`sensors/${id}/models/${b.dataset.delModel}`, "DELETE"))));
  document.querySelectorAll("[data-run-model]").forEach((b) => (b.onclick = () =>
    act(() => api(`sensors/${id}/models/${b.dataset.runModel}`, "POST"))));
  document.querySelectorAll("[data-q]").forEach((b) => (b.onclick = () => question(s, +b.dataset.q)));
}

async function question(s, qid) {
  stop();   // keep the open question on screen while it is answered
  const { question: q, hints, side } = await api(`sensors/${s.id}/questions/${qid}`);
  const start = q.at - side, end = q.at + side, { x, hintRows, hover } = strip(start, end, Math.min(end, Date.now() / 1000));
  // the moment asked about, and what came after it greyed out
  const over = `<div style="left:${x(q.at)}%;right:0;background:var(--card);opacity:.55"></div><div style="left:${x(q.at)}%;width:2px;background:var(--fg)"></div>`;
  const rows = Object.entries(hints).map(([e, seq]) => `<tr><td>${esc(e)}</td><td>${seq.map(([t, v]) =>
    `<span class="${t > q.at ? "muted" : ""}">${clock(t)} ${esc(v)}</span>`).join(" → ")}</td></tr>`).join("");
  $("#q-" + qid).innerHTML = `<div class="tl" style="margin:8px 0;cursor:default">${hintRows(hints, over)}
      <div class="tl-row tl-axis"><div class="tl-name"></div><div class="tl-track"><span style="left:0;transform:none">${clock(start)}</span>
        <span style="left:50%"><b>${clock(q.at)}</b></span><span style="left:auto;right:0;transform:none">${clock(end)}</span></div></div></div>
    <details><summary class="muted">The changes as text</summary><table style="margin:8px 0"><tr><th>Hint</th><th>Around ${clock(q.at)} (later in grey)</th></tr>${rows}</table></details>
    <div class="row">${s.classes.map((c) => `<button data-a="${esc(c)}">${esc(c)}</button>`).join("")}<button data-a="${CANT}">Can't tell</button></div>`;
  hover($("#q-" + qid));
  $("#q-" + qid).querySelectorAll("[data-a]").forEach((b) => (b.onclick = () => act(() => api(`sensors/${s.id}/questions/${qid}`, "POST", { answer: b.dataset.a }))));
}

// ---------------------------------------------------------------- timeline: label the past
const PALETTE = ["#03a9f4", "#ff9800", "#8bc34a", "#e91e63", "#9c27b0", "#795548", "#009688", "#607d8b"];
const QUIET = new Set(["off", "unavailable", "unknown", "not_home", "idle", "closed", "standby", "clear"]);
const hue = (v) => [...String(v)].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7);
const stateColor = (v) => (QUIET.has(v) ? "var(--line)" : `hsl(${hue(v)} 55% 48%)`);
const isNum = (v) => v !== null && v !== "" && isFinite(+v);
const SPANS = [[900, "15 min"], [3600, "1 h"], [3 * 3600, "3 h"], [6 * 3600, "6 h"], [86400, "24 h"]];
let tl = { span: 6 * 3600, end: null, sel: null };

// hint rows drawn between start and end, as on the timeline; `over` is drawn on top of every row
function strip(start, end, until) {
  const x = (t) => (Math.min(Math.max(t, start), end) - start) / (end - start) * 100;
  const segs = (seq) => seq.map(([t, v], i) => [t, i + 1 < seq.length ? seq[i + 1][0] : until, v]).filter(([a, b, v]) => v !== null && b > a);
  const row = (name, inner, title = name, attr = "") => `<div class="tl-row"><div class="tl-name" title="${esc(title)}">${esc(name)}</div><div class="tl-track" ${attr}>${inner}</div></div>`;
  const numRows = {};   // the number rows' changes, to read their value under the mouse
  const band = (a, b, color, text, title, attr = "") => `<div style="left:${x(a)}%;width:${Math.max(0.15, x(b) - x(a))}%;background:${color}" title="${esc(title)}" ${attr}>${esc(text)}</div>`;
  const hintRows = (hints, over = "") => Object.entries(hints).map(([e, seq], i) => {
    const vals = seq.map(([, v]) => v).filter((v) => v !== null && !QUIET.has(v));
    if (vals.length && vals.filter(isNum).length >= 0.9 * vals.length) {
      const nums = seq.filter(([, v]) => isNum(v)).map(([, v]) => +v);
      const lo = Math.min(...nums), hi = Math.max(...nums), y = (v) => (18 - (v - lo) / (hi - lo || 1) * 16).toFixed(1);
      let path = "", prev = false;
      for (const [a, b, v] of segs(seq)) {
        if (!isNum(v)) { prev = false; continue; }
        path += `${prev ? "L" : "M"}${(x(a) * 10).toFixed(1)} ${y(+v)}H${(x(b) * 10).toFixed(1)}`;
        prev = true;
      }
      numRows[i] = seq;
      return row(e, `<svg viewBox="0 0 1000 20" preserveAspectRatio="none"><path d="${path}" fill="none" stroke="var(--accent)" stroke-width="1.5" vector-effect="non-scaling-stroke"/></svg>${over}`,
        `${e}: ${lo} – ${hi}`, `data-num="${i}"`);
    }
    return row(e, segs(seq).map(([a, b, v]) => band(a, b, stateColor(v), QUIET.has(v) ? "" : v, `${v} from ${when(a)}`)).join("") + over);
  }).join("");
  // show the value under the mouse on the number rows drawn into root
  const hover = (root) => (tip.hidden = true) && root.querySelectorAll("[data-num]").forEach((el) => {
    const seq = numRows[el.dataset.num];
    el.onmousemove = (ev) => {
      const r = el.getBoundingClientRect(), t = start + (ev.clientX - r.left) / r.width * (end - start);
      const at = seq.findLast(([t0]) => t0 <= t);
      tip.hidden = !at || t > until;
      tip.textContent = at ? `${clock(t)} · ${at[1] ?? "no data"}` : "";
      Object.assign(tip.style, { left: ev.clientX + 12 + "px", top: ev.clientY - 28 + "px" });
    };
    el.onmouseleave = () => (tip.hidden = true);
  });
  return { x, row, band, hintRows, hover };
}
const tip = document.body.appendChild(Object.assign(document.createElement("div"), { className: "tip", hidden: true }));

async function timeline(id) {
  const now = Date.now() / 1000;
  const end = tl.end || now, start = end - tl.span;
  const [s, d] = await Promise.all([api("sensors/" + id), api(`sensors/${id}/timeline?start=${start}&end=${end}`)]);
  const { x, row, band, hintRows, hover } = strip(start, end, d.until || start);

  const labels = d.labels.map((l) => band(l.start, l.end || now, PALETTE[s.classes.indexOf(l.cls) % PALETTE.length], l.cls,
    `${l.cls} (${l.how}) ${when(l.start)} – ${l.end ? clock(l.end) : "now"}. Click to delete it.`, `data-label="${l.id}"`)).join("");
  const hints = hintRows(d.hints);
  const ticks = [1, 2, 3, 4, 5].map((k) => `<span style="left:${k * 100 / 6}%">${clock(start + k * tl.span / 6)}</span>`).join("");
  const h = s.history;

  $("#main").innerHTML = `<div class="card">
    <div class="row"><a href="#/s/${id}">← ${esc(s.name)}</a>
      <span style="margin-left:auto"></span><button id="tl-prev" aria-label="Earlier">‹</button>
      <span>${when(start)} – ${tl.span >= 86400 ? when(end) : clock(end)}</span><button id="tl-next" aria-label="Later" ${tl.end ? "" : "disabled"}>›</button>
      <button id="tl-in" aria-label="Zoom in" ${tl.span <= SPANS[0][0] ? "disabled" : ""}>+</button>
      <button id="tl-out" aria-label="Zoom out" ${tl.span >= SPANS.at(-1)[0] ? "disabled" : ""}>−</button>
      <select id="tl-span">${SPANS.map(([v, n]) => `<option value="${v}" ${v === tl.span ? "selected" : ""}>${n}</option>`).join("")}</select>
      <button id="tl-now" ${tl.end ? "" : "disabled"}>Now</button></div>
    <p class="muted">Drag across the hints over a stretch of time you remember, then say what it was.
      Label each state at a few different times.</p>
    <div class="tl" id="tl">${row("Labels", labels)}${hints}<div class="tl-row tl-axis"><div class="tl-name"></div><div class="tl-track">${ticks}</div></div>
      <div class="tl-sel" id="tl-sel" hidden></div></div>
    <div class="row" id="tl-pick" style="margin-top:12px;min-height:36px"></div>
    <p class="muted">${h && h.running ? `Loading history from Home Assistant: day ${h.done} of ${h.days}…` :
      `${d.first ? "Hints recorded since " + when(d.first) + "." : "Nothing recorded yet."}
      ${h && h.error ? `<span class="err">${esc(h.error)}</span>` : ""}
      <button id="tl-load">Load more history from Home Assistant</button>`}</p></div>`;

  hover($("#tl"));
  const go = (e) => { tl.end = e && e < now ? e : null; tl.sel = null; route(); };
  $("#tl-prev").onclick = () => go(end - tl.span / 2);
  $("#tl-next").onclick = () => go(end + tl.span / 2);
  $("#tl-now").onclick = () => go(null);
  // zoom about the middle of the view; a view that follows now keeps following it
  const zoom = (d) => { const mid = end - tl.span / 2, i = SPANS.findIndex(([v]) => v === tl.span) + d;
    if (SPANS[i]) { tl.span = SPANS[i][0]; go(tl.end && mid + tl.span / 2); } };
  $("#tl-in").onclick = () => zoom(-1);
  $("#tl-out").onclick = () => zoom(1);
  $("#tl-span").onchange = (ev) => { tl.span = +ev.target.value; go(tl.end); };
  if ($("#tl-load")) $("#tl-load").onclick = () => act(() => api(`sensors/${id}/history`, "POST", {}));

  const box = $("#tl"), track = box.querySelector(".tl-track");
  const at = (ev) => { const r = track.getBoundingClientRect(); return start + Math.min(1, Math.max(0, (ev.clientX - r.left) / r.width)) * tl.span; };
  const show = () => {
    const el = $("#tl-sel"), pick = $("#tl-pick");
    if (!tl.sel) { el.hidden = true; pick.innerHTML = ""; return; }
    const [a, b] = [Math.min(...tl.sel), Math.max(...tl.sel)], r = track.getBoundingClientRect(), o = box.getBoundingClientRect();
    Object.assign(el.style, { left: r.left - o.left + x(a) / 100 * r.width + "px", width: Math.max(1, (x(b) - x(a)) / 100 * r.width) + "px" });
    el.hidden = false;
    pick.innerHTML = `<span>${when(a)} – ${clock(b)} (${dur(b - a)}) was</span>${s.classes.map((c) => `<button data-cls="${esc(c)}">${esc(c)}</button>`).join("")}
      <button id="tl-clear">Clear</button>`;
    pick.querySelectorAll("[data-cls]").forEach((btn) => (btn.onclick = () => act(() => { tl.sel = null; return api(`sensors/${id}/labels`, "POST", { start: a, end: b, cls: btn.dataset.cls }); })));
    $("#tl-clear").onclick = () => { tl.sel = null; show(); };
  };
  box.onpointerdown = (ev) => {
    if (ev.target.closest(".tl-name")) return;
    const lab = ev.target.closest("[data-label]");
    if (lab) {
      if (confirm("Delete this label?")) act(() => api(`sensors/${id}/labels/${lab.dataset.label}`, "DELETE"));
      return;
    }
    box.setPointerCapture(ev.pointerId);
    tl.sel = [at(ev), at(ev)];
    box.onpointermove = (m) => { tl.sel[1] = at(m); show(); };
  };
  box.onpointerup = () => {
    box.onpointermove = null;
    if (tl.sel && Math.abs(tl.sel[1] - tl.sel[0]) < tl.span / 500) tl.sel = null;
    show();
  };
  show();
  return h && h.running;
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
    if (h === "#/help") help();
    else if (h === "#/new") await form(null);
    else if ((m = h.match(/^#\/s\/(\d+)\/edit$/))) await form(+m[1]);
    else if ((m = h.match(/^#\/s\/(\d+)\/timeline$/))) {
      if (tl.id !== +m[1]) tl = { span: 6 * 3600, end: null, sel: null, id: +m[1] };
      // refresh only while history loads, and never over a selection
      if (await timeline(+m[1])) timer = setInterval(() => tl.sel || timeline(+m[1]).then((on) => on || stop()).catch(() => {}), 3000);
    }
    else if ((m = h.match(/^#\/s\/(\d+)$/))) { await sensor(+m[1]); timer = setInterval(() => busy() || sensor(+m[1]).catch(() => {}), 3000); }
    else { await list(); timer = setInterval(() => list().catch(() => {}), 5000); }
  } catch (e) { $("#main").innerHTML = `<div class="card err">${esc(e.message)}</div>`; }
  status();
}

window.onhashchange = route;
route();
