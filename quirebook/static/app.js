// ============================================================ utilities
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const fmtUsd = n => "$" + (n || 0).toFixed(2);
const costOf = s => (s.cost_estimated ? "~" : "") + fmtUsd(s.cost_usd);   // ~ = estimate: session still open
const fmtTok = n => n >= 1e6 ? (n / 1e6).toFixed(1) + "M" : n >= 1e3 ? Math.round(n / 1e3) + "k" : String(n || 0);
const fmtSize = n => n >= 1048576 ? (n / 1048576).toFixed(1) + " MB" : n >= 1024 ? Math.round(n / 1024) + " KB" : (n || 0) + " B";
const fmtTs = ts => ts ? new Date(ts).toLocaleString("en-GB", {dateStyle: "short", timeStyle: "short"}) : "–";
const fmtDate = ts => ts ? new Date(ts).toLocaleDateString("en-GB", {day: "numeric", month: "short", year: "numeric"}) : "–";
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
const projName = s => s.cwd ? s.cwd.split("/").filter(Boolean).pop() : s.project;
// a project's display name (from .quirebook/project.json), learnt from the server's answers
const PNAMES = {};
const learnNames = m => Object.assign(PNAMES, m || {});
const pname = root => PNAMES[root] || (root || "").split("/").filter(Boolean).pop() || root;
const LABELS = {in_progress: "in progress", completed: "completed", blocked: "blocked", abandoned: "abandoned",
                exploratory: "exploratory", synced: "synced", stale: "needs update", archive_only: "archive only",
                backlog: "Backlog", todo: "To do", doing: "In progress", done: "Done"};
const label = v => LABELS[v] || v;                 // internal codes -> readable text
const stClass = st => "st-" + String(st || "").replace(/[^a-z_-]/gi, "");
const ICON = {"completed": "✓", "in_progress": "◐", "blocked": "✗", "abandoned": "~", "exploratory": "?"};
function ago(ts) {
  if (!ts) return "–";
  const m = (Date.now() - new Date(ts)) / 60000;
  if (m < 0) return "now";
  return m < 60 ? `${Math.max(1, Math.round(m))} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`;
}
async function api(path, opts = {}) {
  const r = await fetch(path, {headers: {"Content-Type": "application/json", "X-Quirebook": "1"}, ...opts});
  const body = await r.json().catch(() => ({}));
  if (!r.ok) {
    const d = body.detail, e = new Error((typeof d === "string" ? d : d?.message) || r.statusText);
    e.status = r.status; e.detail = d; throw e;
  }
  return body;
}
const post = (path, body = {}) => api(path, {method: "POST", body: JSON.stringify(body)});
function toast(msg) { const t = $("#toast"); t.textContent = msg; t.classList.add("on");
  clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("on"), 2600); }
function copy(text) { navigator.clipboard.writeText(text).then(() => toast("Copied to clipboard"), () => toast("Copy failed")); }
function busy(btn, label) { const old = btn.innerHTML; btn.disabled = true; btn.textContent = label;
  return () => { btn.disabled = false; btn.innerHTML = old; }; }

// ============================================================ confirmation dialog
// ask({title, html, ok, danger, word, input}) → Promise: true/false, or the text entered
function ask({title, html = "", ok = "OK", danger = false, word = null, input = null, onOpen = null, collect = null}) {
  const dlg = $("#askDlg");
  $("#askTitle").textContent = title;
  $("#askBody").innerHTML = html +
    (word ? `<label class="f">Type <b>${esc(word)}</b> to confirm</label><input id="askWord" autocomplete="off">` : "") +
    (input ? `<label class="f">${esc(input.label)}</label><input id="askInput" value="${esc(input.value || "")}" autocomplete="off">` : "");
  const okBtn = $("#askOk");
  okBtn.textContent = ok; okBtn.className = danger ? "danger primary" : "primary";
  const field = $("#askWord") || $("#askInput");
  okBtn.disabled = !!word;
  if (word) field.oninput = () => okBtn.disabled = field.value.trim() !== word;
  dlg.returnValue = "";
  dlg.showModal(); (field || okBtn).focus();
  if (onOpen) onOpen();
  return new Promise(res => dlg.addEventListener("close", () => {
    if (dlg.returnValue !== "ok") return res(false);
    res(collect ? collect() : input ? $("#askInput").value.trim() : true);
  }, {once: true}));
}

// ============================================================ markdown (safe: escape everything first)
function mdInline(s) {
  return s
    .replace(/`([^`]+)`/g, (_, c) => `<code>${c}</code>`)
    .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
    .replace(/(^|[^*\w])\*([^*\s][^*]*?)\*(?![\w*])/g, "$1<i>$2</i>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a class="link" href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
}
function md(src) {
  const lines = esc(src).split("\n"), out = [];
  const isTableRow = l => /^\s*\|.*\|\s*$/.test(l), isList = l => /^\s*([-*]|\d+\.)\s+/.test(l);
  let i = 0;
  while (i < lines.length) {
    const l = lines[i];
    if (/^\s*```/.test(l)) {
      const code = []; i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) code.push(lines[i++]);
      i++; out.push(`<pre><code>${code.join("\n")}</code></pre>`); continue;
    }
    if (isTableRow(l) && i + 1 < lines.length && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1])) {
      const cells = r => r.trim().replace(/^\||\|$/g, "").split("|").map(c => mdInline(c.trim()));
      const head = cells(l); i += 2; const rows = [];
      while (i < lines.length && isTableRow(lines[i])) rows.push(cells(lines[i++]));
      out.push(`<table><tr>${head.map(c => `<th>${c}</th>`).join("")}</tr>${rows.map(r => `<tr>${r.map(c => `<td>${c}</td>`).join("")}</tr>`).join("")}</table>`);
      continue;
    }
    const h = l.match(/^#{1,6}\s+(.*)/);
    if (h) { out.push(`<h4>${mdInline(h[1])}</h4>`); i++; continue; }
    if (isList(l)) {
      const ordered = /^\s*\d+\./.test(l), items = [];
      while (i < lines.length && isList(lines[i])) items.push(lines[i++].replace(/^\s*([-*]|\d+\.)\s+/, ""));
      const tag = ordered ? "ol" : "ul";
      out.push(`<${tag}>${items.map(x => `<li>${mdInline(x)}</li>`).join("")}</${tag}>`); continue;
    }
    if (!l.trim()) { i++; continue; }
    const para = [];
    while (i < lines.length && lines[i].trim() && !/^\s*```|^#{1,6}\s/.test(lines[i]) && !isList(lines[i]) && !isTableRow(lines[i])) para.push(lines[i++]);
    if (para.length) out.push(`<p>${mdInline(para.join("<br>"))}</p>`); else { out.push(`<p>${mdInline(l)}</p>`); i++; }
  }
  return `<div class="md">${out.join("")}</div>`;
}

// ============================================================ state and router
const S = {caps: {terminal: null}, sessions: [], q: "", filters: {project: "", status: "", tag: "", empty: false},
           tab: "conv", taskAbandoned: false, taskProject: "", projAll: false, current: null};

function route() {
  const h = location.hash.slice(1) || "/";
  const [, view = "", ...rest] = h.split("/");
  return {view: view || "home", arg: rest.length ? decodeURIComponent(rest.join("/")) || null : null};
}
function go(hash) { if (location.hash === hash) render(); else location.hash = hash; }
window.addEventListener("hashchange", render);

async function render() {
  const r = route();
  if (r.view !== "term") hideTerms();
  const navKey = {session: "sessions", project: "projects"}[r.view] || r.view;
  $$("#nav a, .navmore a").forEach(a => a.classList.toggle("sel", a.dataset.nav === navKey));
  const inMore = $(`.navmore a[data-nav="${CSS.escape(navKey)}"]`);   // a page of "More": its name on the button
  $("#navMoreBtn").textContent = (inMore ? inMore.textContent : "More") + " ▾";
  $("#navMoreBtn").classList.toggle("sel", !!inMore);
  closeMenus();
  try {
    if (r.view === "home") await viewHome();
    else if (r.view === "sessions" || r.view === "session") await viewSessions(r.view === "session" ? r.arg : null);
    else if (r.view === "tasks") await viewBoard();
    else if (r.view === "projects" || r.view === "project") await viewProjects(r.view === "project" ? r.arg : null);
    else if (r.view === "archive") await viewArchive();
    else if (r.view === "trash") await viewTrash();
    else if (r.view === "term") await viewTerm(r.arg);
    else if (r.view === "costs") await viewCosts();
    else if (r.view === "tree") await viewTree();
    else if (r.view === "reorg") await viewReorg();
    else if (r.view === "machines") await viewMachines();
    else if (r.view === "usage") await viewUsage();
    else go("#/");
  } catch (e) { $("#app").innerHTML = `<div class="page"><div class="box danger">${esc(e.message)}</div></div>`; }
}

async function loadSessions() { S.sessions = await api("/api/sessions?all=true"); return S.sessions; }
async function refreshBadge(tasks) {
  try {
    const t = tasks || await api("/api/tasks");
    const n = t.pending.filter(x => x.status !== "abandoned").length;
    const todo = t.needs_summary.filter(x => !x.listed).length;
    const b = $("#taskCount"); b.textContent = n; b.hidden = !n;
    b.title = `${plural(n, "session", "sessions")} with open steps` + (todo ? ` (+${todo} to summarise)` : "");
  } catch (e) {}
}
const projOfTask = t => t.cwd ? t.cwd.split("/").filter(Boolean).pop() : t.project;

function whereBadge(w) {
  if (!w) return `<span class="live" title="The file was written a few moments ago">● open</span>`;
  const busy = w.status === "busy";
  const tip = `${w.label}${w.tty ? " · terminal " + w.tty : ""} · process ${w.pid}\nopen ${ago(w.started)}, ${w.status_label} for ${ago(w.status_since).replace(" ago", "")}`;
  return `<span class="${busy ? "warn" : "live"}" title="${esc(tip)}" style="white-space:nowrap">● ${esc(w.label.replace(/^in (the |an? )?/, ""))} · ${esc(w.status_label)}</span>`;
}
function whereBox(s) {
  const w = s.where; if (!w || s.web_tid) return "";
  const busy = w.status === "busy";
  return `<div class="box info"><b>Open ${esc(w.label)}</b>${w.tty ? ` <span class="meta">· terminal ${esc(w.tty)}</span>` : ""}
      <span class="meta">· open ${ago(w.started)} · Claude has been ${esc(w.status_label)} for ${ago(w.status_since).replace(" ago", "")}${w.version ? " · v" + esc(w.version) : ""}</span>
      <div class="row" style="margin-top:8px">
        <button class="small primary" data-act="takeover" data-id="${s.session_id}" ${busy ? "disabled" : ""}
          title="${busy ? "Claude is working: wait for it to finish" : "Closes Claude in that terminal (like closing the window) and reopens it here"}">Move here</button>
        <button class="small" data-act="webterm-fork" data-id="${s.session_id}" title="Leaves that one open and opens a separate copy here">Open a copy here</button>
        ${busy ? `<span class="meta">Claude is working there: wait for it to finish to move it.</span>` : ""}
      </div></div>`;
}
function resumeButton(s, small = false, withExternal = false) {
  const cls = small ? "small" : "";
  if (s.archive_state === "archive_only") return `<button class="${cls}" data-act="arestore" data-id="${s.session_id}">Restore</button>`;
  if (s.web_tid) return `<a class="${cls}" href="#/term/${s.web_tid}"><button class="${cls} primary">▶ Back to the terminal</button></a>`;
  if (s.live) return whereBadge(s.where);
  return `<button class="${cls} primary" data-act="webterm" data-id="${s.session_id}" title="Resumes the session here, in the browser">▶ Open here</button>` +
    (withExternal ? (S.caps.terminal
      ? ` <button class="${cls}" data-act="open" data-id="${s.session_id}" title="Opens claude --resume in a new terminal tab">In the terminal</button>`
      : ` <button class="${cls}" data-act="copy-resume" data-id="${s.session_id}">Copy command</button>`) : "");
}

// ============================================================ TODAY
async function viewHome() {
  const [ss, tasks, ret, trash, health] = await Promise.all([loadSessions(), api("/api/tasks"), api("/api/retention"), api("/api/trash"),
    api("/api/format-health").catch(() => ({ok: true}))]);
  refreshBadge(tasks);
  const real = ss.filter(s => s.n_prompts > 0);
  const live = real.filter(s => s.live);
  const week = Date.now() - 7 * 86400000;
  const recent = real.filter(s => s.last_ts && new Date(s.last_ts) > week);
  const openItems = tasks.pending.reduce((a, t) => a + t.open_items, 0);
  const expiring = ret.soonest.filter(x => x.days_left < 30 && !x.archived);
  const onlyArch = ss.filter(s => s.archive_state === "archive_only");
  const attention = [];
  if (!health.ok) attention.push(`<div class="list-row"><div class="grow"><b>Claude Code's session format seems to have changed</b>
      <div class="meta">${health.problems.map(esc).join(" · ")}. Titles, prompts, costs or summaries may be incomplete: update Quirebook (details: <code>qb doctor</code>).</div></div></div>`);
  if (tasks.needs_summary.length) attention.push(`<div class="list-row"><div class="grow"><b>${plural(tasks.needs_summary.length, "session", "sessions")} without an up-to-date summary</b>
      <div class="meta">What is left in them is not known yet: they are listed on the Board under <i>To summarise</i>, and search finds less.</div></div>
      <button data-act="bulk-summary">Summarise (haiku)</button></div>`);
  if (expiring.length) attention.push(`<div class="list-row"><div class="grow"><b>${plural(expiring.length, "session expires", "sessions expire")} within 30 days</b>
      <div class="meta">Claude Code will delete them if they aren't used: archive them to keep them.</div></div><a class="link" href="#/archive">View</a></div>`);
  if (onlyArch.length) attention.push(`<div class="list-row"><div class="grow"><b>${plural(onlyArch.length, "session exists", "sessions exist")} only in the archive</b>
      <div class="meta">The original was deleted: you can put it back in Claude Code.</div></div><a class="link" href="#/archive">View</a></div>`);
  if (trash.length) attention.push(`<div class="list-row"><div class="grow"><b>${plural(trash.length, "session", "sessions")} in the trash</b>
      <div class="meta">${fmtSize(trash.reduce((a, m) => a + m.size, 0))}, still recoverable.</div></div><a class="link" href="#/trash">View</a></div>`);

  const sessionRow = s => `<div class="list-row">
      <div class="grow"><a class="link" href="#/session/${s.session_id}"><b>${esc(s.title)}</b></a>
        <div class="meta ellipsis">${esc(projName(s))} · ${ago(s.last_ts)} · ${costOf(s)}${s.ai_summary ? " · " + esc(s.ai_summary.goal) : ""}</div></div>
      ${resumeButton(s, true)}</div>`;
  const taskRow = t => {
    const next = t.items.find(i => i.kind === "step" && !i.done);
    return `<div class="list-row"><div class="grow">
        <div class="row" style="gap:6px;flex-wrap:nowrap"><span class="chip status ${stClass(t.status)}">${esc(label(t.status))}</span>
          <a class="link ellipsis" href="#/session/${t.session_id}"><b>${esc(t.title)}</b></a></div>
        <div class="meta ellipsis">${esc(projOfTask(t))} · ${ago(t.last_ts)} · ${plural(t.open_items, "open step", "open steps")}</div>
        ${next ? `<div class="next-step">→ ${esc(next.text)}</div>` : ""}</div>
        <button class="small" data-act="handoff" data-id="${t.session_id}" title="New session that starts from the summary and the open steps">↪ Continue</button></div>`;
  };
  $("#app").innerHTML = `<div class="page">
    <h1>Today</h1>
    <div class="meta">${new Date().toLocaleDateString("en-GB", {weekday: "long", day: "numeric", month: "long"})}</div>
    <div class="kpis">
      <div class="kpi click" data-go="#/sessions"><b>${live.length}</b><span>${live.length === 1 ? "session" : "sessions"} open now</span></div>
      <div class="kpi click" data-go="#/tasks"><b>${tasks.pending.length}</b><span>pending · ${plural(openItems, "step", "steps")}</span></div>
      <div class="kpi click" data-go="#/sessions"><b>${recent.length}</b><span>active in the last 7 days</span></div>
      <div class="kpi click" data-go="#/costs" title="Whole cost of each session whose last activity was in the last 7 days, as on the Costs page"><b>${fmtUsd(ss
        .filter(s => (s.n_prompts > 0 || s.cost_usd > 0) && s.last_ts && new Date(s.last_ts) > week).reduce((a, s) => a + s.cost_usd, 0))}</b><span>spent · last 7 days</span></div>
    </div>
    ${attention.length ? `<div class="card" style="margin-bottom:16px"><h2>Needs attention</h2>${attention.join("")}</div>` : ""}
    <div class="grid2">
      <div class="card"><div class="row"><h2>To resume</h2><span class="spacer"></span><a class="link" href="#/tasks">All</a></div>
        ${tasks.pending.slice(0, 5).map(taskRow).join("") || `<div class="empty">Nothing pending</div>`}</div>
      <div class="card"><div class="row"><h2>${live.length ? "Open now" : "Recent"}</h2><span class="spacer"></span><a class="link" href="#/sessions">All</a></div>
        ${(live.length ? live : real).slice(0, 6).map(sessionRow).join("") || `<div class="empty">No sessions</div>`}</div>
    </div></div>`;
}

// ============================================================ SESSIONS
function filtered() {
  const f = S.filters, q = S.q.toLowerCase().split(/\s+/).filter(Boolean);
  return S.sessions.filter(s => {
    if (!f.empty && s.n_prompts === 0 && s.archive_state !== "archive_only") return false;
    if (f.project && projName(s) !== f.project) return false;
    if (f.status && (s.ai_summary?.status || "no summary") !== f.status) return false;
    if (f.tag && s.tag !== f.tag) return false;
    if (q.length) {
      const sm = s.ai_summary || {};
      const hay = [s.title, s.cwd, s.tag, s.git_branch, s.first_prompt, s.last_prompt, sm.goal, sm.summary, sm.outcome, ...(sm.topics || [])].join(" ").toLowerCase();
      if (!q.every(w => hay.includes(w))) return false;
    }
    return true;
  });
}

async function viewSessions(id) {
  const fresh = !$(".split.sessions");
  if (fresh || !S.sessions.length) await loadSessions();
  if (fresh) $("#app").innerHTML = `<div class="split sessions"><section class="listcol"><div class="filters" id="filters"></div><div id="list"></div></section>
      <section class="detail" id="detail"></section></div>`;
  renderFilters(); renderList(id);
  $(".split").classList.toggle("has-detail", !!id);
  if (id) await renderDetail(id);
  else { S.current = null; $("#detail").innerHTML = `<div class="empty">Select a session</div>`; }
}

function renderFilters() {
  const ss = S.sessions, f = S.filters;
  const opts = (vals, cur, label) => `<option value="">${label}</option>` + [...new Set(vals)].filter(Boolean).sort()
    .map(v => `<option ${v === cur ? "selected" : ""}>${esc(v)}</option>`).join("");
  $("#filters").innerHTML = `
    <select data-filter="project" aria-label="Project">${opts(ss.map(projName), f.project, "All projects")}</select>
    <select data-filter="status" aria-label="Status">${opts(ss.map(s => s.ai_summary?.status || "no summary"), f.status, "Any status")}</select>
    ${ss.some(s => s.tag) ? `<select data-filter="tag" aria-label="Tag">${opts(ss.map(s => s.tag), f.tag, "Any tag")}</select>` : ""}
    <label class="meta row" style="gap:4px"><input type="checkbox" data-filter="empty" ${f.empty ? "checked" : ""}> empty</label>
    <span class="spacer"></span><span class="meta" id="count"></span>`;
}

function renderList(sel) {
  const list = filtered();
  $("#count").textContent = `${list.length} · ${fmtUsd(list.reduce((a, s) => a + s.cost_usd, 0))}`;
  $("#list").innerHTML = list.map(s => {
    const st = s.ai_summary?.status;
    const exp = s.days_left !== null && s.days_left < 7 && !s.archive_state;
    return `<a class="item ${s.session_id === sel ? "sel" : ""}" href="#/session/${s.session_id}">
      <div class="t ellipsis">${st ? `<span class="${stClass(st)}" style="background:none" title="${esc(label(st))}">${ICON[st] || ""}</span> ` : ""}${esc(s.title)}</div>
      ${s.ai_summary ? `<div class="goal">${esc(s.ai_summary.goal)}</div>` : ""}
      <div class="meta"><span>${ago(s.last_ts)}</span><span>${esc(projName(s))}</span><span>${s.n_prompts} prompt</span><span>${costOf(s)}</span>
        ${s.tag ? `<span class="chip">${esc(s.tag)}</span>` : ""}
        ${s.live ? `<span class="live">● open</span>` : ""}
        ${exp ? `<span class="warn">expires in ${Math.max(0, Math.floor(s.days_left))} d</span>` : ""}
        ${s.archive_state === "archive_only" ? `<span class="warn">archive only</span>` : s.archive_state ? `<span>archived</span>` : ""}</div>
    </a>`;
  }).join("") || `<div class="empty">No sessions${S.q ? ` for “${esc(S.q)}”` : ""}</div>`;
}

async function renderDetail(id) {
  const s = await api(`/api/sessions/${id}`);
  if (route().arg !== id) return;
  S.current = s;
  const t = s.task, m = s.ai_summary, onlyArch = s.archive_state === "archive_only";
  const steps = t.items.filter(i => i.kind === "step"), qs = t.items.filter(i => i.kind === "question");
  const item = i => `<label class="check ${i.done ? "done" : ""}"><input type="checkbox" data-item="${i.key}" data-sid="${s.session_id}" ${i.done ? "checked" : ""}>
      ${i.kind === "question" ? `<span class="q" title="open question">?</span>` : ""}<span>${esc(i.text)}</span></label>`;
  const statusSel = `<select data-setstatus="${s.session_id}" title="Let the summary decide or set the status yourself">
      <option value="">${t.status_source === "summary" ? `Status: ${esc(label(t.status))} (from the summary)` : "Status from the summary"}</option>
      ${["in_progress", "blocked", "completed", "abandoned", "exploratory"].map(o => `<option value="${o}" ${t.status_source === "manual" && t.status === o ? "selected" : ""}>Status: ${label(o)} (set by you)</option>`).join("")}</select>`;
  const summary = m ? `<div class="card summary">
      <div class="row"><span class="chip status ${stClass(t.status)}">${esc(label(t.status))}</span>
        ${m.stale ? `<span class="warn meta">there are messages newer than the summary</span>` : ""}
        <span class="spacer"></span><span class="meta">summary ${ago(m.created_at)} · ${esc(m.model)}</span></div>
      <div class="goal-line">${esc(m.goal)}</div>
      <p>${esc(m.summary)}</p>
      <div class="lbl">Outcome</div><p>${esc(m.outcome)}</p>
      ${steps.length ? `<div class="lbl">Next steps</div>${steps.map(item).join("")}` : ""}
      ${qs.length ? `<div class="lbl">Open questions</div>${qs.map(item).join("")}` : ""}
      <input data-note="${s.session_id}" value="${esc(t.note || "")}" placeholder="Personal note (Enter to save)" style="width:100%;margin-top:12px">
      <div class="row" style="margin-top:10px">${statusSel}
        ${(m.topics || []).map(x => `<span class="chip">${esc(x)}</span>`).join(" ")}
        <span class="spacer"></span>
        ${m.title && m.title !== s.custom_title && !onlyArch ? `<button class="small ghost" data-act="apply-title" data-title="${esc(m.title)}" title="${esc(m.title)}">Use the suggested title</button>` : ""}
      </div></div>`
    : `<div class="card"><div class="row"><div style="flex:1;min-width:220px"><b>No summary</b>
        <div class="meta">Claude reads the conversation and extracts the goal, outcome, next steps and open questions (about one cent with haiku).
          The prompts and shortened replies are sent to Claude through your Claude Code account, with no tools and without saving a session.</div></div>
        <button class="primary" data-act="summarize" data-id="${s.session_id}">Generate summary</button></div></div>`;
  const menu = `<div class="menu"><button class="ghost" data-act="menu" aria-label="More actions" title="More actions">⋯ More</button>
      <div class="menu-pop" hidden>
        ${!onlyArch ? `<button data-act="copy-resume" data-id="${s.session_id}">Copy the command to resume</button>
        <button data-act="webterm-fork" data-id="${s.session_id}">Open a copy here (fork)</button>
        ${S.caps.terminal ? `<button data-act="open-fork" data-id="${s.session_id}">Open a copy in the terminal (fork)</button>` : `<button data-act="copy-fork" data-id="${s.session_id}">Copy the command for the fork</button>`}
        <button data-act="webterm-remote" data-id="${s.session_id}" ${s.live ? "disabled" : ""} title="Opens it here and also makes it reachable from claude.ai/code and the Claude app">Open here with Remote Control</button>
        <button data-act="copy-remote" data-id="${s.session_id}">Copy the Remote Control command</button>
        <button data-act="tag" data-id="${s.session_id}" data-tag="${esc(s.tag || "")}">${s.tag ? "Change tag" : "Add tag"}</button>
        <button data-act="assign" data-id="${s.session_id}" data-root="${esc(s.assigned_root || "")}">Move to another project…</button>
        <button data-act="publish-preview" data-id="${s.session_id}" ${s.private ? "disabled" : ""}>Share with the team…</button>
        <button data-act="private" data-id="${s.session_id}" data-on="${!s.private}">${s.private ? "Allow sharing again" : "Keep private (never share)"}</button><hr>` : ""}
        ${m ? `<button data-act="summarize" data-id="${s.session_id}">Update the summary</button>
        <button data-act="summarize-force" data-id="${s.session_id}">Redo the summary from scratch (sonnet)</button><hr>` : ""}
        ${!onlyArch ? `<button data-act="aadd" data-id="${s.session_id}">${s.archive_state ? "Update the archive copy" : "Archive (backup copy)"}</button>` : ""}
        ${s.archive_state ? `<button data-act="arm" data-id="${s.session_id}" data-only="${onlyArch}">Remove from the archive</button>` : ""}
        ${!onlyArch ? `<hr><button class="danger" data-act="delete" data-id="${s.session_id}">Delete session…</button>` : ""}
      </div></div>`;
  const links = [...s.links.parents.map(l => ["continues from", l]), ...s.links.children.map(l => ["continued in", l])];
  $("#detail").innerHTML = `
    <a class="link back" href="#/sessions">← List</a>
    <input class="title-input" id="title" value="${esc(s.custom_title || s.ai_title || "")}" placeholder="${esc(s.title)}" ${onlyArch ? "disabled" : ""} title="Edit the title and press Enter" aria-label="Title">
    <div class="meta row" style="gap:10px">
      <span>${esc(projName(s))}</span>${s.git_branch ? `<span>${esc(s.git_branch)}</span>` : ""}
      <span>${ago(s.last_ts)}</span><span>${s.n_prompts} prompt</span><span>${costOf(s)}</span>
      ${s.tag ? `<span class="chip">${esc(s.tag)}</span>` : ""}
      ${s.archive_state && !onlyArch ? `<span>archived</span>` : ""}
      ${s.private ? `<span class="chip" title="Never written to the project's .quirebook/ folder">private</span>` : ""}
      ${s.assigned_root ? `<span title="Moved by you (only in Quirebook)">in ${esc(pname(s.assigned_root))}</span>` : ""}
      ${links.map(([lbl, l]) => `<span>${lbl} ${l.title ? `<a class="link" href="#/session/${l.id}">${esc(l.title)}</a>` : `${l.id.slice(0, 8)} (not created)`}</span>`).join("")}
    </div>
    ${whereBox(s)}
    ${onlyArch ? `<div class="box danger"><b>Exists only in the archive</b>: the original was deleted. You can read and summarise it; to resume it, put it back in Claude Code.</div>` : ""}
    <div class="actions">
      ${resumeButton(s, false, true)}
      ${m ? `<button data-act="handoff" data-id="${s.session_id}" title="New session that starts from the summary and the open steps">↪ Continue in a new session</button>` : ""}
      ${m?.stale ? `<button data-act="summarize" data-id="${s.session_id}">Update summary</button>` : ""}
      <span class="spacer"></span>${menu}
    </div>
    ${s.context_tokens >= 200000 && ["in_progress", "blocked"].includes(t.status) && !s.live ? `<div class="meta" style="margin:-6px 0 12px">
      Context of ${fmtTok(s.context_tokens)} tokens: after a pause, resuming it rewrites all of it to the cache. ${m ? "“Continue in a new session” restarts like a new session, plus ~3k tokens of summary." : ""}</div>` : ""}
    ${summary}
    <div id="lineage"></div>
    <div class="tabs" role="tablist">
      <button data-tab="conv">Conversation</button><button data-tab="prompts">Prompts (${s.n_prompts})</button>
      <button data-tab="files">Modified files (${s.files_edited.length})</button><button data-tab="info">Details</button>
    </div>
    <div id="tabBody"></div>`;
  $("#title").onkeydown = e => { if (e.key === "Enter") { e.target.blur(); act("rename", {id: s.session_id, title: e.target.value}); } };
  showTab(S.tab);
  renderLineage(s.session_id);
}

let timelineCache = {id: null, events: [], stamp: null}, timelineLimit = 150;
async function showTab(name) {
  S.tab = name;
  const s = S.current; if (!s) return;
  $$(".tabs button").forEach(b => b.classList.toggle("sel", b.dataset.tab === name));
  const body = $("#tabBody");
  if (name === "prompts") {
    body.innerHTML = s.prompts.length ? `<ol class="prompt-list">${s.prompts.map((p, i) => `<li data-jump="${i}">${esc(p)}</li>`).join("")}</ol>
      <div class="meta">Click a prompt to jump to that point in the conversation.</div>` : `<div class="empty">No prompts</div>`;
  } else if (name === "files") {
    body.innerHTML = s.files_edited.length ? `<ul class="mono">${s.files_edited.map(f => `<li>${esc(f)}</li>`).join("")}</ul>
      <div class="meta">Only files modified with Edit/Write, not those changed via Bash.</div>` : `<div class="empty">No modified files</div>`;
  } else if (name === "info") {
    const ctxPct = Math.min(100, 100 * s.context_tokens / 1e6);
    body.innerHTML = `<dl class="kv">
      <dt>ID</dt><dd class="mono">${s.session_id}</dd>
      <dt>Folder</dt><dd class="mono">${esc(s.cwd || s.project)}</dd>
      <dt>Period</dt><dd>${fmtTs(s.first_ts)} → ${fmtTs(s.last_ts)}</dd>
      <dt>Current context</dt><dd>${fmtTok(s.context_tokens)} tokens <span class="meta">(${ctxPct.toFixed(0)}% of 1M)</span> · ${plural(s.n_compactions, "compaction", "compactions")}</dd>
      <dt>Input from cache</dt><dd>${s.cache_ratio === null || s.cache_ratio === undefined ? "–" : Math.round(s.cache_ratio * 100) + "%"} <span class="meta">(the higher it is, the less each request costs)</span></dd>
      <dt>Tokens</dt><dd>input ${fmtTok(s.tokens_in)} · output ${fmtTok(s.tokens_out)} · cache read ${fmtTok(s.tokens_cache_read)} / written ${fmtTok(s.tokens_cache_write)}</dd>
      <dt>Lines</dt><dd>+${s.lines_added} / −${s.lines_removed}</dd>
      <dt>Models</dt><dd>${Object.entries(s.models).map(([k, n]) => `${esc(k)} ×${n}`).join(", ") || "–"}</dd>
      <dt>Tools</dt><dd>${Object.entries(s.tools).map(([k, n]) => `<span class="chip">${esc(k)} ${n}</span>`).join(" ") || "–"}</dd>
      <dt>Expiry</dt><dd>${s.expires_at ? `${fmtDate(s.expires_at)} <span class="meta">(in ${Math.max(0, Math.floor(s.days_left))} days without changes)</span>` : "not applicable"}</dd>
      <dt>Archive</dt><dd>${{"synced": "copy up to date", "stale": "copy needs updating", "archive_only": "archive only"}[s.archive_state] || "not archived"}</dd>
      <dt>File</dt><dd class="mono">${fmtSize(s.size)} · ${esc(s.path)}</dd>
      <dt>Resume manually</dt><dd><div class="cmd"><code>${esc(s.resume_command)}</code><button class="small" data-copy="${esc(s.resume_command)}">Copy</button></div></dd>
    </dl>`;
  } else {
    body.innerHTML = `<div class="meta" style="margin:14px 0">Loading the conversation…</div>`;
    if (timelineCache.id !== s.session_id) {
      const [stamp, events] = await Promise.all([api(`/api/sessions/${s.session_id}/stamp`), api(`/api/sessions/${s.session_id}/timeline`)]);
      timelineCache = {id: s.session_id, events, stamp};
    }
    if (S.current?.session_id !== s.session_id || S.tab !== "conv") return;
    renderTimeline(timelineCache.events, 150);
  }
}

function timelineBlocks(evs) {
  const blocks = []; let tools = [], promptN = 0;
  const flush = () => { if (tools.length) blocks.push({kind: "tools", tools}); tools = []; };
  for (const e of evs) {
    if (e.kind === "tool") { tools.push(e); continue; }
    flush();
    blocks.push(e.kind === "prompt" ? {...e, n: promptN++} : e);
  }
  flush();
  return blocks;
}
// Newest first reverses the exchanges (a prompt and what follows it), not the single
// messages: each question still comes before its answer.
const convNewest = () => localStorage.getItem("quirebook.convNewest") !== "0";
function orderedBlocks(evs) {
  const blocks = timelineBlocks(evs);
  if (!convNewest()) return blocks;
  const groups = [];
  for (const b of blocks) {
    if (b.kind === "prompt" || !groups.length) groups.push([]);
    groups[groups.length - 1].push(b);
  }
  return groups.reverse().flat();
}
function renderTimeline(evs, limit) {
  timelineLimit = limit;
  const blocks = orderedBlocks(evs), shown = blocks.slice(0, limit);
  const html = shown.map(b => {
    if (b.kind === "tools") {
      const counts = {}; b.tools.forEach(t => counts[t.name] = (counts[t.name] || 0) + 1);
      return `<details class="tools"><summary>${plural(b.tools.length, "tool", "tools")}: ${Object.entries(counts).map(([k, n]) => `${esc(k)}${n > 1 ? " ×" + n : ""}`).join(", ")}</summary>
        ${b.tools.map(t => `<div title="${esc(t.text)}">${esc(t.name)} ${esc(t.text)}</div>`).join("")}</details>`;
    }
    if (b.kind === "prompt") {
      const long = b.text.length > 1200;
      return `<div class="ev prompt" id="p-${b.n}"><div class="who">You · ${fmtTs(b.ts)}</div><div class="body">${esc(long ? b.text.slice(0, 1200) + "…" : b.text)}${
        long ? `<br><button class="more-text" data-fulltext="${b.n}">Show all (${Math.round(b.text.length / 1000)}k characters)</button>` : ""}</div></div>`;
    }
    if (b.kind === "answer") return `<div class="ev answer"><div class="who">Claude</div><div class="body">${md(b.text)}</div></div>`;
    const label = {compact: "context compacted", "custom-title": "title changed", tag: "tag"}[b.kind] || b.kind;
    return `<div class="ev marker">— ${label}${b.kind !== "compact" && b.text ? ": " + esc(b.text) : ""} —</div>`;
  }).join("");
  const newest = convNewest();
  $("#tabBody").innerHTML = (blocks.length ? `<div class="meta" style="margin:12px 0 -4px;text-align:right">
      <label title="Show the latest exchange at the top; each question still comes before its answer">
      <input type="checkbox" id="convNewest" ${newest ? "checked" : ""}> Newest first</label></div>` : "") +
    (html || `<div class="empty">Empty conversation</div>`) +
    (blocks.length > limit ? `<div style="text-align:center;margin:16px"><button data-more="${limit + 150}">Show ${Math.min(150, blocks.length - limit)} ${newest ? "older" : "more"} (${blocks.length - limit} remaining)</button></div>` : "");
  const cb = $("#convNewest");
  if (cb) cb.onchange = () => { localStorage.setItem("quirebook.convNewest", cb.checked ? "1" : "0"); renderTimeline(evs, 150); };
}
async function jumpToPrompt(n) {
  await showTab("conv");
  const blocks = orderedBlocks(timelineCache.events);
  const idx = blocks.findIndex(b => b.kind === "prompt" && b.n === n);
  if (idx >= 150) renderTimeline(timelineCache.events, idx + 50);
  const el = $(`#p-${n}`);
  if (el) { el.scrollIntoView({behavior: "smooth", block: "start"}); el.querySelector(".body").style.outline = "2px solid var(--accent)"; }
}

// ============================================================ PENDING
async function viewTasks(asTab = false, opts = {}) {
  const r = await api(`/api/tasks?abandoned=${S.taskAbandoned}`);
  refreshBadge(S.taskAbandoned ? null : r);
  const unlisted = r.needs_summary.filter(t => !t.listed);
  const projs = [...new Set([...r.pending, ...unlisted].map(projOfTask))].sort();
  const list = r.pending.filter(t => !S.taskProject || projOfTask(t) === S.taskProject);
  const toSum = unlisted.filter(t => !S.taskProject || projOfTask(t) === S.taskProject)
    .sort((a, b) => (b.last_ts || "").localeCompare(a.last_ts || ""));
  const item = (t, i) => `<label class="check ${i.done ? "done" : ""}"><input type="checkbox" data-item="${i.key}" data-sid="${t.session_id}" ${i.done ? "checked" : ""}>
      ${i.kind === "question" ? `<span class="q" title="open question">?</span>` : ""}<span>${esc(i.text)}</span></label>`;
  $("#app").innerHTML = `<div class="page tasks-page">
    <div class="row"><h1>Board</h1>
      <div class="tabs" role="tablist" style="margin:0 0 0 12px;border:0"><button data-btab="board">Board</button><button class="sel" data-btab="sessions">By session</button></div>
      <span class="meta">${plural(list.length, "session", "sessions")} · ${plural(list.reduce((a, t) => a + t.open_items, 0), "open step", "open steps")}</span>
      <span class="spacer"></span>
      <select id="tProj" aria-label="Project"><option value="">All projects</option>${projs.map(p => `<option ${p === S.taskProject ? "selected" : ""}>${esc(p)}</option>`).join("")}</select>
      <label class="meta row" style="gap:4px"><input type="checkbox" id="tAband" ${S.taskAbandoned ? "checked" : ""}> abandoned</label></div>
    ${opts.emptyBoard ? `<div class="box info row"><span>Your board has no cards yet: here is the work left in your sessions.${opts.proposals
        ? ` Its ${plural(opts.proposals, "open step", "open steps")} can become cards on the board.` : ""}</span>
      <span class="spacer"></span><button data-btab="board">Open the board</button></div>` : ""}
    ${toSum.length ? `<div class="card to-summarise"><div class="row"><b>To summarise</b>
        <span class="meta">${plural(toSum.length, "session", "sessions")} without an up-to-date summary: what is left in ${toSum.length === 1 ? "it is" : "them is"} not known yet</span>
        <span class="spacer"></span><button class="small primary" data-act="bulk-summary">Summarise all (haiku)</button></div>
      ${toSum.slice(0, S.sumAll ? 500 : 8).map(t => `<div class="row tsrow"><a class="link grow ellipsis" href="#/session/${esc(t.session_id)}">${esc(t.title)}</a>
          <span class="meta">${esc(projOfTask(t))} · ${ago(t.last_ts)} · ${t.stale ? "summary out of date" : "no summary"}</span>
          <button class="small" data-act="summarize" data-id="${esc(t.session_id)}">Summarise</button></div>`).join("")}
      ${toSum.length > 8 && !S.sumAll ? `<a class="link" data-act="sum-all">Show all ${toSum.length}</a>` : ""}</div>` : ""}
    <div style="margin-top:14px">${list.map(t => {
      const steps = t.items.filter(i => i.kind === "step"), qs = t.items.filter(i => i.kind === "question");
      return `<div class="card" style="${t.status === "blocked" ? "border-left:4px solid var(--danger)" : ""}">
        <div class="row"><span class="chip status ${stClass(t.status)}">${esc(label(t.status))}</span>
          <a class="link" href="#/session/${t.session_id}"><b>${esc(t.title)}</b></a>
          <span class="meta">${esc(projOfTask(t))} · ${ago(t.last_ts)} · ${fmtUsd(t.cost_usd)}${t.status_source === "manual" ? " · status set by you" : ""}</span>
          ${t.stale ? `<span class="warn meta">summary needs updating</span>` : ""}</div>
        ${t.goal ? `<div class="meta" style="margin:4px 0 6px;font-size:13.5px">${esc(t.goal)}</div>` : ""}
        ${steps.map(i => item(t, i)).join("")}
        ${qs.length ? `<div class="lbl">Open questions</div>${qs.map(i => item(t, i)).join("")}` : ""}
        <input data-note="${t.session_id}" value="${esc(t.note || "")}" placeholder="Personal note (Enter to save)" style="width:100%;margin-top:10px">
        <div class="actions" style="margin-bottom:0">
          ${resumeButton({...t, archive_state: null, live: false})}
          <button data-act="handoff" data-id="${t.session_id}">↪ Continue in a new session</button>
          <span class="spacer"></span>
          <button class="ghost" data-act="complete" data-id="${t.session_id}">✓ Mark as completed</button></div>
      </div>`;
    }).join("") || `<div class="empty">${toSum.length ? "Nothing pending among the summarised sessions" : "Nothing pending"}</div>`}</div></div>`;
  $("#tProj").onchange = e => { S.taskProject = e.target.value; viewTasks(true); };
  $("#tAband").onchange = e => { S.taskAbandoned = e.target.checked; viewTasks(true); };
}

// ============================================================ PROJECTS
async function viewProjects(root) {
  const rows = await api(`/api/project-groups?all=${S.projAll}`);
  learnNames(Object.fromEntries(rows.map(r => [r.root, r.name])));
  const explicit = !!root;
  if (!root && rows.length) root = rows[0].root;
  $("#app").innerHTML = `<div class="split ${explicit ? "has-detail" : ""}"><section class="listcol">
      <div class="filters"><label class="meta row" style="gap:4px"><input type="checkbox" id="projAll" ${S.projAll ? "checked" : ""}> also memory-only</label>
        <span class="spacer"></span><button class="small primary" data-act="init">+ New project</button></div>
      ${rows.map(r => `<a class="item ${r.root === root ? "sel" : ""}" href="#/project/${encodeURIComponent(r.root)}">
        <div class="t">${r.live ? `<span class="live">●</span> ` : ""}${esc(r.name)}</div>
        <div class="meta"><span>${plural(r.sessions, "session", "sessions")}</span>${r.live ? `<span>${r.live} open</span>` : ""}
          ${r.pending ? `<span>${r.pending} pending</span>` : ""}<span>${fmtUsd(r.cost_usd)}</span>
          <span>${r.last_ts ? ago(r.last_ts) : r.registered ? "new" : "memory only"}</span>${r.exists ? "" : `<span class="warn">folder missing</span>`}</div></a>`).join("")}
    </section><section class="detail" id="projDetail"></section></div>`;
  $("#projAll").onchange = e => { S.projAll = e.target.checked; viewProjects(explicit ? root : null); };
  if (!root) { $("#projDetail").innerHTML = `<div class="empty">No projects</div>`; return; }
  const d = await api(`/api/project?root=${encodeURIComponent(root)}`);
  const rel = c => c === d.root ? "main folder" : (c.startsWith(d.root + "/") ? c.slice(d.root.length + 1) : c);
  const kindLbl = {"claude-md": "CLAUDE.md", "claude-md-global": "Global CLAUDE.md", "memory": "memory"};
  $("#projDetail").innerHTML = `
    <a class="link back" href="#/projects">← Projects</a>
    <div class="row"><h1>${esc(d.name)}</h1>${d.branch ? `<span class="chip">${esc(d.branch)}</span>` : ""}<span class="spacer"></span>
      ${d.exists ? `<button data-act="new-in" data-cwd="${esc(d.root)}">+ New session here</button>` : ""}</div>
    <div class="meta mono">${esc(d.root)}</div>
    ${d.description ? `<p style="margin:8px 0 0">${esc(d.description)}</p>` : ""}
    <div class="meta">${d.project_id ? `project ${esc(d.project_id.slice(0, 8))}${d.template ? " · template " + esc(d.template) : ""} · <a class="link" data-act="proj-rename" data-root="${esc(d.root)}" data-name="${esc(d.name)}">rename</a>`
      : d.exists ? `not initialised with Quirebook · <a class="link" data-act="init" data-dir="${esc(d.root)}">initialise</a> (only adds the missing files)` : ""}</div>
    ${d.conflicts.length ? `<div class="box ${d.conflicts.some(c => c.level === "high") ? "danger" : "info"}">
      <b>Files modified by multiple sessions</b> <span class="meta">(it only sees Edit/Write, not changes via Bash)</span>
      ${d.conflicts.map(c => `<div style="margin-top:4px">${c.level === "high" ? "<b>open together</b>" : "last 24 hours"} ·
        <span class="mono">${esc(rel(c.file))}</span> ← ${c.sessions.map(x => `<a class="link" href="#/session/${x.session_id}">${esc(x.title.slice(0, 40))}</a>${x.live ? " ●" : ""}`).join(", ")}</div>`).join("")}</div>` : ""}
    ${d.worktrees.length > 1 ? `<h3>Worktree</h3><table class="plain">${d.worktrees.map(w => `<tr><td>${esc(w.branch || "?")}</td><td class="mono">${esc(rel(w.path))}</td></tr>`).join("")}</table>` : ""}
    ${d.groups.map(g => `<h3>Sessions · ${esc(rel(g.cwd))}</h3><table class="plain">${g.sessions.map(x => `
      <tr class="click" data-go="#/session/${x.session_id}"><td style="width:14px">${x.live ? `<span class="live">●</span>` : ""}</td>
        <td><b>${esc(x.title)}</b><div class="meta">${ago(x.last_ts)} · ${x.n_prompts} prompt · ${fmtUsd(x.cost_usd)}${x.git_branch ? " · " + esc(x.git_branch) : ""}${x.files_edited ? ` · ${plural(x.files_edited, "modified file", "modified files")}` : ""}</div></td>
        <td style="text-align:right">${x.status ? `<span class="chip status ${stClass(x.status)}">${esc(label(x.status))}</span>` : ""}
          ${x.open_items && ["in_progress", "blocked"].includes(x.status) ? `<div class="meta">${plural(x.open_items, "open step", "open steps")}</div>` : ""}</td></tr>`).join("")}</table>`).join("")
      || (d.project_id
        ? `<div class="box info">No sessions in this project yet. <button class="small primary" data-act="new-in" data-cwd="${esc(d.root)}">+ Start the first session</button></div>`
        : `<p class="meta">No sessions left: deleted by the automatic cleanup or by you. The memory below is still there, though.</p>`)}
    <div id="knowledge"></div>
    <h3>Shared context</h3>
    <p class="meta" style="margin-top:0">Every session in this project starts by reading these files: this is how sessions pass on what they know.</p>
    ${d.context.map(c => `<details class="ctx" data-path="${esc(c.path)}" data-root="${esc(d.root)}"><summary>
        <span class="chip">${kindLbl[c.kind]}</span> <b>${esc(c.kind === "memory" ? c.name : c.path)}</b>
        ${c.description ? `<span class="meta"> — ${esc(c.description)}</span>` : ""}<span class="meta"> · ${fmtSize(c.size)} · ${ago(c.mtime)}</span></summary><pre>…</pre></details>`).join("")
      || `<p class="meta">No CLAUDE.md or memory.</p>`}`;
  renderKnowledge(d);
  $$("details.ctx").forEach(det => det.addEventListener("toggle", async () => {
    if (!det.open || det.dataset.loaded) return;
    const r = await api(`/api/project/file?root=${encodeURIComponent(det.dataset.root)}&path=${encodeURIComponent(det.dataset.path)}`);
    det.querySelector("pre").textContent = r.content; det.dataset.loaded = "1";
  }));
}

// ============================================================ COSTS
async function viewCosts() {
  const c = await api("/api/costs");
  const max = Math.max(...c.projects.map(p => p.cost_usd), 0.01);
  const pct = v => v === null || v === undefined ? "–" : Math.round(v * 100) + "%";
  const tipAction = t => ({
    "handoff": `<button class="small primary" data-act="handoff" data-id="${t.session_id}">↪ Continue in a new session</button>
                <a class="link" href="#/session/${t.session_id}">open the session</a>`,
    "claude-md": `<a href="#/project/${encodeURIComponent(t.root)}"><button class="small">Open the project</button></a>
                  <span class="meta">${(t.files || []).map(f => esc(f.path.split("/").slice(-2).join("/")) + " ~" + fmtTok(f.tokens)).join(" · ")}</span>`,
    "home": `<button class="small" data-act="init">+ New project</button> <a class="link" href="#/session/${t.session_id}">open the session</a>`,
    "cache": `<a class="link" href="#/session/${t.session_id}">open the session</a>`,
  }[t.kind] || "");
  $("#app").innerHTML = `<div class="page">
    <h1>Costs and context</h1>
    <div class="meta">Costs recorded by Claude Code for each session, attributed to the day of its last activity.</div>
    <div class="kpis">
      <div class="kpi"><b>${fmtUsd(c.last_7_usd)}</b><span>last 7 days</span></div>
      <div class="kpi"><b>${fmtUsd(c.last_30_usd)}</b><span>last 30 days</span></div>
      <div class="kpi"><b>${fmtUsd(c.avg_usd)}</b><span>average per session (${c.sessions})</span></div>
      <div class="kpi"><b>${pct(c.cache_ratio)}</b><span>of input read from cache</span></div>
    </div>
    <div class="card"><div class="row"><h2>Tips to spend less</h2><span class="meta">${plural(c.advice.length, "tip", "tips")}</span></div>
      ${c.advice.map(t => `<div class="list-row tip-card" style="padding-left:12px;align-items:flex-start"><div class="grow">
          <b>${esc(t.title)}</b><div class="meta" style="font-size:13px;margin:2px 0 6px">${esc(t.detail)}</div>
          <div class="row">${tipAction(t)}</div></div></div>`).join("") || `<div class="empty">Nothing to report: contexts and cache are in good shape.</div>`}
    </div>
    <div class="card"><div class="row"><h2>Cost per project</h2><span class="meta">total ${fmtUsd(c.total_usd)}</span></div>
      <div class="bars" style="margin-top:12px">
        <span class="hd">Project</span><span class="hd">Cost</span><span class="hd" style="text-align:right">$</span>
        <span class="hd" style="text-align:right" title="CLAUDE.md and memory index tokens that go into every request">Fixed/request</span>
        ${c.projects.map(p => `<span class="name" title="${esc(p.root)}">${esc(p.name)}</span>
          <a class="track" href="#/project/${encodeURIComponent(p.root)}" data-tip="${esc(`${p.name}: ${fmtUsd(p.cost_usd)} in ${plural(p.sessions, "session", "sessions")} · ${(100 * p.cost_usd / (c.total_usd || 1)).toFixed(0)}% of the total`)}">
            <span class="bar" style="width:${(100 * p.cost_usd / max).toFixed(1)}%"></span></a>
          <span class="num">${fmtUsd(p.cost_usd)}</span><span class="num meta">${p.fixed.tokens ? "~" + fmtTok(p.fixed.tokens) : "–"}</span>`).join("")}
      </div>
      <div class="meta" style="margin-top:10px">“Fixed/request” only counts the project's part (CLAUDE.md and memory index): Claude Code's system instructions are added to everyone in the same way.</div>
    </div>
    <div class="card"><h2>By month</h2>
      <div class="kpis" style="margin-bottom:0">${Object.entries(c.by_month).map(([m, v]) => `<div class="kpi"><b>${fmtUsd(v)}</b><span>${esc(new Date(m + "-01T12:00:00").toLocaleDateString("en-GB", {month: "long", year: "numeric"}))}</span></div>`).join("")}</div>
    </div>
    <div class="card"><h2>Most expensive sessions</h2>
      <table class="plain" style="margin-top:8px"><tr class="meta"><td>Session</td><td style="text-align:right">Cost</td><td style="text-align:right">Context</td><td style="text-align:right">From cache</td><td style="text-align:right">Compact.</td></tr>
      ${c.top_sessions.map(s => `<tr class="click" data-go="#/session/${s.session_id}"><td><b>${esc(s.title)}</b>
          <div class="meta">${esc(s.cwd ? s.cwd.split("/").pop() : "")} · ${ago(s.last_ts)}${s.status ? " · " + esc(label(s.status)) : ""}</div></td>
        <td style="text-align:right">${costOf(s)}</td>
        <td style="text-align:right" class="${s.context_tokens >= 200000 && ["in_progress", "blocked"].includes(s.status) ? "warn" : ""}">${fmtTok(s.context_tokens)}</td>
        <td style="text-align:right">${pct(s.cache_ratio)}</td><td style="text-align:right">${s.n_compactions}</td></tr>`).join("")}
      </table></div>
  </div>`;
}
document.addEventListener("mousemove", e => {
  const t = e.target.closest?.("[data-tip]"), tip = $("#tip");
  if (!t) { tip.style.display = "none"; return; }
  tip.textContent = t.dataset.tip; tip.style.display = "block";
  tip.style.left = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8) + "px"; tip.style.top = (e.clientY + 16) + "px";
});

// ============================================================ ARCHIVE AND RETENTION
async function viewArchive() {
  const [r, t] = await Promise.all([api("/api/archive"), api("/api/retention")]);
  const tot = r.items.reduce((a, m) => a + m.size, 0);
  const presets = [[30, "30 days"], [90, "90 days"], [365, "1 year"], [3650, "10 years"]];
  $("#app").innerHTML = `<div class="page">
    <h1>Archive and retention</h1>
    <div class="card" style="margin-top:14px">
      <div class="row"><h2>Retention in Claude Code</h2><span class="meta">cleanupPeriodDays · ${t.explicit ? "set by you" : "default value"} · last cleanup ${t.last_cleanup ? ago(t.last_cleanup) : "never"}</span></div>
      ${t.error ? `<div class="box danger">${esc(t.error)}</div>` : ""}
      <p class="meta">Claude Code automatically deletes sessions whose file hasn't been modified for more than this many days. The value applies to all sessions: to keep one regardless, archive it.</p>
      <div class="row"><input id="retDays" type="number" min="1" value="${t.days}" style="width:110px" aria-label="Days"><span>days</span>
        ${presets.map(([d, l]) => `<button class="small ${d === t.days ? "primary" : ""}" data-retpreset="${d}">${l}</button>`).join("")}
        <button class="primary" id="retSave">Save</button></div>
      <div class="meta" style="margin-top:8px">Writes only this key in <span class="mono">${esc(t.settings_path)}</span>; backup copy in settings.json.bak-quirebook.</div>
      ${!t.soonest.some(x => x.days_left < 365) ? `<div class="meta" style="margin-top:10px">No sessions expire in the next 12 months${t.soonest[0] ? ` (the first: ${fmtDate(t.soonest[0].expires_at)})` : ""}.</div>` : ""}
      ${t.soonest.some(x => x.days_left < 365) ? `<div class="lbl">Upcoming expiries${t.within_30 ? ` · ${t.within_30} within 30 days` : ""}</div>
        ${t.soonest.filter(x => x.days_left < 365).map(x => `<div class="list-row"><span style="width:110px">${fmtDate(x.expires_at)}</span><span class="meta" style="width:90px">in ${Math.max(0, Math.floor(x.days_left))} d</span>
          <a class="link grow ellipsis" href="#/session/${x.session_id}">${esc(x.title)}</a>${x.archived ? `<span class="meta">archived</span>` : x.days_left < 30 ? `<button class="small" data-act="aadd" data-id="${x.session_id}">Archive</button>` : ""}</div>`).join("")}` : ""}
    </div>
    <div class="card">
      <div class="row"><h2>Archive</h2><span class="meta">${plural(r.items.length, "session", "sessions")} · ${fmtSize(tot)}</span><span class="spacer"></span>
        <button class="small" id="aSync">Update the copies</button></div>
      <label class="check" style="margin-top:8px"><input type="checkbox" id="aAuto" ${r.auto.enabled ? "checked" : ""}>
        <span><b>Automatic archive</b>: copies every session with at least one prompt and keeps the copies up to date when you use qb.</span></label>
      <div class="meta">Copies in <span class="mono">${esc(r.dir)}</span>, outside ~/.claude: Claude Code's automatic cleanup doesn't touch them.</div>
      ${r.items.map(m => `<div class="list-row"><div class="grow"><a class="link" href="#/session/${m.session_id}"><b>${esc(m.title)}</b></a>
          <div class="meta">${esc(m.cwd ? m.cwd.split("/").pop() : m.project)} · ${fmtSize(m.size)} · archived ${ago(m.archived_at)}${m.auto ? " (auto)" : ""}</div></div>
        <span class="chip status ${m.state === "archive_only" ? "st-blocked" : m.state === "synced" ? "st-completed" : "st-in_progress"}">${esc(label(m.state))}</span>
        ${m.state === "archive_only" ? `<button class="small primary" data-act="arestore" data-id="${m.session_id}">Restore</button>` : ""}
        <button class="small ghost danger" data-act="arm" data-id="${m.session_id}" data-only="${m.state === "archive_only"}">Remove</button></div>`).join("")
        || `<div class="empty">Archive empty: use “Archive” in a session's “More” menu, or turn on the automatic archive.</div>`}
    </div></div>`;
  $$("[data-retpreset]").forEach(b => b.onclick = () => { $("#retDays").value = b.dataset.retpreset; });
  $("#retSave").onclick = async () => {
    const days = parseInt($("#retDays").value, 10);
    if (!(days >= 1)) return toast("Enter a number of days, at least 1");
    if (days < 30 && !await ask({title: `Keep only ${days} days?`, danger: true, ok: "Save",
        html: `<p>At the next cleanup Claude Code will delete all sessions not modified for more than ${days} days.</p>`})) return;
    try { await post("/api/retention", {days}); toast(`Retention: ${days} days`); viewArchive(); } catch (e) { toast(e.message); }
  };
  $("#aAuto").onchange = async e => {
    try {
      const res = await post("/api/archive/auto", {enabled: e.target.checked});
      toast(e.target.checked ? `Automatic archive on${res.archived?.length ? ` · ${res.archived.length} archived` : ""}` : "Automatic archive off");
    } catch (err) { toast(err.message); }
    viewArchive();
  };
  $("#aSync").onclick = async () => { const x = await post("/api/archive/sync"); toast(plural(x.synced.length, "copy updated", "copies updated")); viewArchive(); };
}

// ============================================================ TRASH
async function viewTrash() {
  const items = await api("/api/trash");
  const tot = items.reduce((a, m) => a + m.size, 0);
  $("#app").innerHTML = `<div class="page">
    <div class="row"><h1>Trash</h1><span class="meta">${plural(items.length, "session", "sessions")} · ${fmtSize(tot)}</span><span class="spacer"></span>
      ${items.length ? `<button class="danger" data-act="purge-all">Empty trash…</button>` : ""}</div>
    <p class="meta">Sessions deleted with Quirebook end up here along with their summary, notes and ticks. Claude Code can't see them until you restore them.</p>
    ${items.map(m => `<div class="card"><div class="row"><div style="flex:1;min-width:220px"><b>${esc(m.title)}</b>
        <div class="meta">${esc(m.cwd ? m.cwd.split("/").pop() : m.project)} · ${m.n_prompts} prompt · ${fmtUsd(m.cost_usd)} · ${fmtSize(m.size)} · deleted ${ago(m.deleted_at)}</div></div>
      <button data-act="trestore" data-id="${m.session_id}">↩ Restore</button>
      <button class="ghost danger" data-act="purge" data-id="${m.session_id}" data-title="${esc(m.title)}">Delete permanently…</button></div></div>`).join("")
      || `<div class="empty">The trash is empty</div>`}</div>`;
}

// ============================================================ TERMINAL IN THE BROWSER
// ============================================================ terminals in the browser, in tabs
// One tab per terminal open on the server (GET /api/terminals). Each tab keeps its own xterm and
// WebSocket while you move between tabs or to other pages, so switching is instant and keeps the
// scrollback. A tab connects the first time it is shown; beyond MAX_LIVE_TABS the least recently
// used one is disconnected (Claude keeps running on the server, and the last output comes back
// when you return to it). Keeping a tab connected also keeps this browser the one that types in
// it, until another device takes control.
const MAX_LIVE_TABS = 8;
const TT = {tabs: new Map(), active: null, token: null, built: false, pollTimer: null,
            closed: new Set()};       // closed with ×: Claude may take a moment to exit, don't bring them back
function loadScript(src) { return new Promise((ok, ko) => { const el = document.createElement("script"); el.src = src; el.onload = ok; el.onerror = ko; document.head.appendChild(el); }); }
async function ensureXterm() {
  if (window.Terminal) return;
  const css = document.createElement("link"); css.rel = "stylesheet"; css.href = "/static/vendor/xterm.css"; document.head.appendChild(css);
  await loadScript("/static/vendor/xterm.js"); await loadScript("/static/vendor/addon-fit.js");
}
function guessTermSize() {   // initial estimate: xterm then corrects it with the fit
  return {cols: Math.max(80, Math.floor((window.innerWidth - 30) / 8.4)), rows: Math.max(20, Math.floor((window.innerHeight - 140) / 18))};
}
const TERM_KEYS = [["Esc", "\x1b", "Escape: stops Claude, closes menus"], ["Tab", "\t", "Tab: completes"],
  ["⇧Tab", "\x1b[Z", "Shift+Tab: changes mode"], ["↑", "\x1b[A", "Up"], ["↓", "\x1b[B", "Down"],
  ["←", "\x1b[D", "Left"], ["→", "\x1b[C", "Right"], ["^C", "\x03", "Ctrl+C"], ["⏎", "\r", "Enter"]];
const termFont = () => +localStorage.getItem("qbTermFont") || (innerWidth <= 760 ? 12.5 : 13.5);
const termShown = () => !$("#termview").hidden;
const activeTab = () => TT.tabs.get(TT.active);

// Leaving the terminal page: the tabs stay connected in the background.
function hideTerms() {
  clearTimeout(TT.pollTimer);
  if ($("#termview").hidden) return;
  $("#termview").hidden = true; $("#app").hidden = false;
  document.body.classList.remove("termmode");
}

function buildTermView() {
  if (TT.built) return;
  TT.built = true;
  $("#termview").innerHTML = `
    <div class="termtabs" id="termTabs" role="tablist" aria-label="Open terminals"></div>
    <div class="termbar" id="termBar"></div>
    <div class="termctl" id="termCtl" hidden></div>
    <div id="termStack"></div>
    <div class="termkeys" id="termKeys" aria-label="Keys">
      ${TERM_KEYS.map(([label, , title], i) => `<button class="small" data-k="${i}" title="${esc(title)}">${esc(label)}</button>`).join("")}
      <span class="sep"></span><button class="small" data-redraw title="Redraw the screen (Ctrl+L)">⟳</button>
      <button class="small" data-font="-1" title="Smaller text">A−</button><button class="small" data-font="1" title="Larger text">A+</button></div>`;
  $("#termBar").addEventListener("click", e => { if (e.target.closest("[data-tredraw]")) redrawTab(); });
  $("#termBar").addEventListener("change", e => {
    if (!e.target.matches("[data-tauto]")) return;
    localStorage.setItem("qbTermAutoRedraw", e.target.checked ? "1" : "");
    if (e.target.checked) redrawTab();
  });
  const tabs = $("#termTabs");
  tabs.addEventListener("click", e => {
    const x = e.target.closest("[data-tclose]"); if (x) return closeTab(x.dataset.tclose);
    if (e.target.closest("[data-tadd]")) return openPalette("term");
    const b = e.target.closest("[data-ttab]"); if (b) showTermTab(b.dataset.ttab);
  });
  tabs.addEventListener("wheel", e => {             // many tabs: the mouse wheel scrolls them sideways
    if (tabs.scrollWidth <= tabs.clientWidth || Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
    e.preventDefault(); tabs.scrollLeft += e.deltaY;
  }, {passive: false});
  tabs.addEventListener("auxclick", e => {           // middle click closes, as in a browser
    const b = e.target.closest("[data-ttab]"); if (b && e.button === 1) { e.preventDefault(); closeTab(b.dataset.ttab); }
  });
  tabs.addEventListener("keydown", e => {
    const b = e.target.closest("[data-ttab]"); if (b && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); showTermTab(b.dataset.ttab); }
  });
  $("#termCtl").addEventListener("click", e => {
    const t = activeTab();
    if (!e.target.closest("[data-take]") || !t?.ws || t.ws.readyState !== 1) return;
    t.ws.send(JSON.stringify({t: "take", cols: t.term.cols, rows: t.term.rows}));
    t.term.focus();
  });
  // keys a phone keyboard lacks: sent as the terminal would; pointerdown keeps the keyboard open
  $("#termKeys").addEventListener("pointerdown", e => {
    const f = e.target.closest("button[data-font]");
    if (f) {                                  // text size, remembered on this device, for every tab
      e.preventDefault();
      const size = Math.max(8, Math.min(24, termFont() + +f.dataset.font));
      localStorage.setItem("qbTermFont", size);
      for (const t of TT.tabs.values()) if (t.term) t.term.options.fontSize = size;
      fitActive();
      return;
    }
    if (e.target.closest("button[data-redraw]")) { e.preventDefault(); return redrawTab(); }
    const b = e.target.closest("button[data-k]"); if (!b) return;
    e.preventDefault();
    const t = activeTab(); if (!t?.term) return;
    if (t.ws?.readyState === 1 && !t.watching) t.ws.send(JSON.stringify({t: "i", d: TERM_KEYS[+b.dataset.k][1]}));
    t.term.focus();
  });
  window.addEventListener("resize", fitActive);
  new ResizeObserver(() => requestAnimationFrame(fitActive)).observe($("#termStack"));   // also when only the layout changes
}
// Fits the tab in front to its box. Sizes seen while a window is minimised, being moved or in the
// middle of a layout change (a few columns, or none) are ignored: sent to Claude they would make it
// redraw for a narrow screen, and those narrow lines would stay in the scrollback.
function fitActive() {
  const t = activeTab();
  if (!termShown() || !t?.fit) return;
  try {
    const d = t.fit.proposeDimensions();
    if (!d || !(d.cols >= 20) || !(d.rows >= 5)) return;
    // One column less than fits: the fit leaves no gap before the scrollbar, so Claude's full-width
    // lines would touch it (or slip under it by a pixel with display scaling).
    const cols = d.cols - 1;
    if (cols !== t.term.cols || d.rows !== t.term.rows) t.term.resize(cols, d.rows);
  } catch (e) {}
}
// Moving the window to a screen with another scale changes the size of a character, not of the box:
// no resize event comes, so fit again when the pixel ratio changes.
(function watchPixelRatio() {
  matchMedia(`(resolution: ${devicePixelRatio}dppx)`).addEventListener("change", () => {
    requestAnimationFrame(fitActive); watchPixelRatio();
  }, {once: true});
})();

// The server's list is the truth: tabs appear for terminals opened elsewhere (another device, the
// session page) and go when they are gone. An ended tab stays until you close it, to read the end.
// keep: the terminal being opened. If its Claude already exited (an error at start), it still gets a
// tab, so its last output and the end card can be read.
async function syncTabs(keep = null) {
  const list = await api("/api/terminals");
  const seen = new Set();
  for (const info of list) {
    const t = TT.tabs.get(info.tid);
    if (t && (info.running || t.term)) { seen.add(info.tid); t.info = {...t.info, ...info}; continue; }
    if (TT.closed.has(info.tid) && info.running) continue;
    if (!info.running && info.tid !== keep) {   // ended with no page attached: nothing to show, let the server forget it
      TT.closed.delete(info.tid);
      api(`/api/terminals/${info.tid}`, {method: "DELETE"}).catch(() => {});
      continue;
    }
    seen.add(info.tid);
    TT.tabs.set(info.tid, {tid: info.tid, info, term: null, ws: null, pane: null, unread: false, ended: false, used: 0});
  }
  for (const [tid, t] of TT.tabs) if (!seen.has(tid) && !t.ended) dropTab(tid);    // closed, or the server restarted
  renderTabs(); refreshTermNav(list);
}

function renderTabs() {
  const box = $("#termTabs"); if (!box) return;
  const html = [...TT.tabs.values()].map((t, i) => {
    const st = t.ended ? "ended" : t.info.status === "busy" ? "busy" : t.info.status === "idle" ? "idle" : "";
    const what = t.ended ? "ended" : t.lost ? "connection lost" : t.info.status_label || "running";
    const sel = t.tid === TT.active;
    return `<div class="ttab ${sel ? "sel" : ""} ${st} ${t.unread ? "unread" : ""}" role="tab" tabindex="0" aria-selected="${sel}"
        data-ttab="${esc(t.tid)}" title="${esc(t.info.title)} · ${esc(what)}${i < 9 ? ` · Alt+${i + 1}` : ""}">
      <i class="dot" aria-hidden="true"></i><span class="tl">${esc(t.info.title || "Claude")}</span>
      <button class="tx" data-tclose="${esc(t.tid)}" title="${t.ended ? "Remove the tab" : "Close Claude (the session stays saved)"}" aria-label="Close">×</button></div>`;
  }).join("") + `<button class="ttab add" data-tadd title="Open another session in a new tab">+</button>`;
  if (html === box._html) return;         // polled every few seconds: keep focus and hover when nothing changed
  box.innerHTML = box._html = html;
  box.querySelector(".sel")?.scrollIntoView({block: "nearest", inline: "nearest"});
}

function renderBar(t) {
  const i = t.info;
  const state = t.ended ? `<span id="termState" class="meta">ended</span>`
    : t.lost ? `<span id="termState" class="warn">connection lost: click its tab to reconnect</span>`
    : `<span id="termState" class="live">● running</span>`;
  $("#termBar").innerHTML = `
    ${i.session_id ? `<a class="link" href="#/session/${esc(i.session_id)}">← Session</a>` : `<a class="link" href="#/">← Today</a>`}
    <span class="t ellipsis" style="max-width:260px">${esc(i.title)}</span>${state}
    <span class="spacer"></span>
    <span class="tstats" id="tstats"></span>
    ${t.ended ? "" : `<button class="small" data-tredraw title="Redraw: fits the terminal to the window again and asks Claude to repaint the screen (Ctrl+L), keeping the conversation and what you are typing. Use it when the text looks squeezed into narrow columns or the cursor sits in the wrong place.">⟳<span class="x"> Redraw</span></button>
      <label class="tauto x" title="Redraw by itself every time the window changes size or moves to another screen"><input type="checkbox" data-tauto ${termAutoRedraw() ? "checked" : ""}> auto</label>`}
    ${t.ended ? "" : `<button class="small danger" data-act="termclose" data-id="${esc(t.tid)}" title="Closes Claude (the session stays saved). If you only leave the page, Claude stays active instead: its tab is still here when you come back.">Close<span class="x"> session</span></button>`}`;
  if (t.stats && !t.ended && !t.lost) renderTermStats(t.stats);
}

// Several browser tabs or devices on one terminal: the one opened last types, the others watch.
function renderCtl(t) {
  const box = $("#termCtl"), p = t.presence;
  $("#termKeys").classList.toggle("off", !!t.watching);
  if (!p || t.ended) { box.hidden = true; return; }
  const writer = p.tabs.find(x => x.id === p.writer), others = p.tabs.filter(x => x.id !== t.me);
  if (t.watching) {
    box.className = "termctl watch";
    box.innerHTML = `<span class="grow">Watching: typing on <b>${esc(writer ? writer.name : "another tab")}</b>.</span>
      <button class="small primary" data-take>Take control</button>`;
  } else if (others.length) {
    box.className = "termctl";
    box.innerHTML = `<span class="grow">Also open on ${others.map(x => `<b>${esc(x.name)}</b>`).join(", ")}, watching only.</span>`;
  }
  box.hidden = !t.watching && !others.length;
  requestAnimationFrame(fitActive);
}

function connectTab(t) {
  const live = [...TT.tabs.values()].filter(x => x.term && x !== t).sort((a, b) => a.used - b.used);
  while (live.length >= MAX_LIVE_TABS) {
    const old = live.shift();
    if (old.ended) dropTab(old.tid); else disconnectTab(old);   // an ended tab could not reconnect
  }
  const pane = document.createElement("div");
  pane.className = "termpane";
  $("#termStack").appendChild(pane);
  const term = new Terminal({fontFamily: "ui-monospace, 'Cascadia Mono', Menlo, Consolas, monospace", fontSize: termFont(), cursorBlink: true,
    scrollback: 10000, allowProposedApi: false,
    theme: {background: "#1b1a18", foreground: "#ecebe8", cursor: "#fb923c", selectionBackground: "#5a4a3a"}});
  const fit = new FitAddon.FitAddon(); term.loadAddon(fit);
  term.open(pane);
  term.attachCustomKeyEventHandler(e => !termShortcut(e));
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/term/${t.tid}?token=${encodeURIComponent(TT.token)}`);
  Object.assign(t, {pane, term, fit, ws, me: null, presence: null, watching: false, lost: false});
  // Only the tab on screen sends its size: a hidden one has none, and the server applies the
  // writer's size, so a background tab must not shrink the terminal.
  t.sendSize = () => { if (ws.readyState === 1 && t.tid === TT.active && termShown()) ws.send(JSON.stringify({t: "r", cols: term.cols, rows: term.rows})); };
  ws.onopen = t.sendSize;
  ws.onmessage = ev => {
    const m = JSON.parse(ev.data);
    if (m.t === "o") {
      term.write(m.d);
      if (m.d && t.tid !== TT.active && !t.unread) { t.unread = true; renderTabs(); }
    } else if (m.t === "x") tabEnded(t);
    else if (m.t === "hello") t.me = m.id;
    else if (m.t === "p") {
      t.presence = m;
      t.watching = !!t.me && m.writer !== t.me;
      term.options.disableStdin = t.watching;
      if (t.tid === TT.active) renderCtl(t);
    }
  };
  ws.onclose = () => {
    if (t.ws !== ws) return;
    t.lost = true;
    if (t.tid === TT.active && termShown()) renderBar(t);
    renderTabs();
  };
  term.onData(d => { if (ws.readyState === 1 && !t.watching) ws.send(JSON.stringify({t: "i", d})); });
  // While a window is being dragged to a new size the fit runs at every step: only the size it
  // settles on goes to Claude, which would otherwise redraw (and leave lines behind) at each step.
  term.onResize(() => {
    clearTimeout(t.sizeTimer);
    t.sizeTimer = setTimeout(() => { t.sendSize(); if (termAutoRedraw()) askRepaint(t); }, 250);
  });
}
// Redraw: the terminal is fitted to its box again (and repainted by xterm), its size goes to Claude, and
// Claude is asked to repaint with Ctrl+L, its documented "redraw the screen" key, which keeps the
// conversation and the input. Only the device that types can send Ctrl+L; a watching one only refits.
const termAutoRedraw = () => localStorage.getItem("qbTermAutoRedraw") === "1";
function askRepaint(t) {
  if (t.ended || t.watching || t.ws?.readyState !== 1) return;
  setTimeout(() => { if (t.ws?.readyState === 1 && !t.watching) t.ws.send(JSON.stringify({t: "i", d: "\x0c"})); }, 150);
}
function redrawTab(t = activeTab()) {
  if (!t?.term) return;
  fitActive();
  t.term.refresh(0, t.term.rows - 1);
  clearTimeout(t.sizeTimer); t.sendSize();
  askRepaint(t);
  t.term.focus();
}
function disconnectTab(t) {
  if (t.ws) { t.ws.onclose = null; t.ws.close(); }
  if (t.term) t.term.dispose();
  if (t.pane) t.pane.remove();
  Object.assign(t, {ws: null, term: null, fit: null, pane: null, me: null, presence: null, watching: false, lost: false});
}
function dropTab(tid) {
  const t = TT.tabs.get(tid); if (!t) return;
  disconnectTab(t);
  TT.tabs.delete(tid);
  if (TT.active === tid) TT.active = null;
}

// × on a tab: a running Claude is closed first (it asks, like "Close session"); an ended tab just goes.
async function closeTab(tid) {
  const t = TT.tabs.get(tid); if (!t) return;
  if (!t.ended) {
    if (!await ask({title: "Close Claude?", ok: "Close", html: `<p>Closes <b>${esc(t.info.title)}</b>, like closing the terminal window: the session stays saved and you can reopen it.</p>`})) return;
    try { await api(`/api/terminals/${tid}`, {method: "DELETE"}); } catch (e) { toast(e.message); return; }
  }
  TT.closed.add(tid);
  const ids = [...TT.tabs.keys()], i = ids.indexOf(tid);
  const wasActive = TT.active === tid;
  dropTab(tid);
  renderTabs();
  if (!wasActive || !termShown()) return;
  const next = ids[i + 1] ?? ids[i - 1];
  if (next && TT.tabs.has(next)) showTermTab(next);
  else go(t.info.session_id ? `#/session/${t.info.session_id}` : "#/");
}

function tabEnded(t) {
  if (t.ended) return;
  t.ended = true; t.info.running = false;
  renderTabs();
  if (t.tid === TT.active && termShown()) { renderBar(t); renderCtl(t); }
  t.pane?.insertAdjacentHTML("beforeend", `<div class="termend card">
    <b>Claude has closed</b><div class="meta" style="margin:4px 0 10px">Read the last message above. The conversation so far stays saved and you can reopen it.</div>
    <div class="row" style="justify-content:center">
      ${t.info.session_id ? `<button class="primary" data-act="webterm" data-id="${esc(t.info.session_id)}">Reopen here</button>
      <a href="#/session/${esc(t.info.session_id)}"><button>Go to the session</button></a>` : `<a href="#/sessions"><button>Go to sessions</button></a>`}
    </div></div>`);
  api(`/api/terminals/${t.tid}`, {method: "DELETE"}).catch(() => {});    // the server can forget it
}

function activate(t) {
  TT.active = t.tid; t.used = Date.now(); t.unread = false;
  // "Reopen here" on an ended tab opens a new terminal for the same session: the old tab goes
  for (const x of [...TT.tabs.values()])
    if (x !== t && x.ended && x.info.session_id && x.info.session_id === t.info.session_id) dropTab(x.tid);
  if (t.lost && !t.ended) disconnectTab(t);            // reconnect
  if (!t.term) connectTab(t);
  for (const x of TT.tabs.values()) if (x.pane) x.pane.hidden = x !== t;
  renderTabs(); renderBar(t); renderCtl(t);
  fitActive();
  t.term.refresh(0, t.term.rows - 1);                  // it may have been written to while hidden
  t.sendSize();         // the server redraws on the first size it gets from a new connection
  t.term.focus();
}
function showTermTab(tid) {
  if (tid === TT.active && termShown()) return viewTerm(tid);     // same tab: reconnects if needed
  location.replace(`#/term/${encodeURIComponent(tid)}`);         // switching tabs does not pile up history
}

async function viewTerm(tid) {
  buildTermView();
  $("#app").hidden = true; $("#termview").hidden = false;
  document.body.classList.add("termmode");
  try {
    const [, tok] = await Promise.all([syncTabs(tid), api("/api/token"), ensureXterm()]);
    TT.token = tok.token;               // new at each server start
  } catch (e) { hideTerms(); throw e; }
  const r = route();
  if (r.view !== "term" || r.arg !== tid) return;      // moved on meanwhile
  const t = tid && TT.tabs.get(tid);
  if (!t) return noActiveTab(tid ? "That terminal no longer exists (the server was restarted or it was closed)." : "");
  activate(t);
  clearTimeout(TT.pollTimer);
  TT.pollTimer = setTimeout(pollTerms, 4000);
}
// #/term with no tab, or a tab that is gone: another tab if there is one, otherwise a note.
function noActiveTab(why) {
  const next = (TT.active && TT.tabs.get(TT.active)) || [...TT.tabs.values()].find(x => !x.ended) || [...TT.tabs.values()][0];
  if (next) {
    if (why) toast(why.replace(/ \(.*\)\./, ": showing another one."));
    return location.replace(`#/term/${encodeURIComponent(next.tid)}`);
  }
  hideTerms();
  $("#app").innerHTML = `<div class="page"><div class="empty">${esc(why || "No terminal is open.")}<br><br>
    Open a session with <b>▶ Open here</b>.<br><br><a class="link" href="#/sessions">Go to sessions</a></div></div>`;
}

// While the terminals are on screen: the tab list (status, tabs opened elsewhere) and the
// statistics of the tab in front.
async function pollTerms() {
  clearTimeout(TT.pollTimer);
  if (!termShown()) return;
  try {
    await syncTabs();
    if (!TT.active) return noActiveTab("That terminal is no longer open.");
    const t = activeTab();
    if (!t.ended && !t.lost) {
      t.stats = await api(`/api/terminals/${t.tid}/stats`);
      if (t === activeTab() && termShown()) renderTermStats(t.stats);
    }
  } catch (e) { /* server down: retry on the next round */ }
  if (termShown()) TT.pollTimer = setTimeout(pollTerms, 4000);
}

// Alt+1…9 shows that tab, Alt+PageDown / Alt+PageUp the next / previous one. Alt is not Ctrl
// (Claude Code and the shell use Ctrl keys) and these Alt keys mean nothing to Claude Code.
// Returns true when the key was used here.
function termShortcut(e) {
  if (e.type !== "keydown" || !e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return false;
  const ids = [...TT.tabs.keys()], i = ids.indexOf(TT.active);
  const d = /^Digit([1-9])$/.exec(e.code);
  const to = d ? ids[+d[1] - 1]
    : e.code === "PageDown" ? ids[(i + 1) % ids.length]
    : e.code === "PageUp" ? ids[(i - 1 + ids.length) % ids.length] : undefined;
  if (to === undefined) return false;
  e.preventDefault();
  if (to !== TT.active) showTermTab(to);
  return true;
}
document.addEventListener("keydown", e => {           // the same keys when the focus is not in a terminal
  if (e.defaultPrevented || route().view !== "term" || $("dialog[open]") || document.activeElement?.closest?.(".xterm")) return;
  termShortcut(e);
});

// "Terminal" in the header while terminals are open, so you can go back to them from any page.
async function refreshTermNav(list) {
  const nav = $("#navTerm"); if (!nav) return;
  if (!list) try { list = await api("/api/terminals"); } catch (e) { return; }
  const n = list.filter(t => t.running).length;
  nav.hidden = !!S.readOnly || !n;
  $("#termCount").textContent = n;
}

// Open a session in a tab: the tab it already has, otherwise a new terminal.
async function openInTab(sid) {
  const t = [...TT.tabs.values()].find(x => !x.ended && x.info.session_id === sid);
  if (t) return showTermTab(t.tid);
  try { const r = await post("/api/terminals", {session_id: sid, ...guessTermSize()}); go(`#/term/${r.tid}`); }
  catch (e) { toast(e.message); }
}

function renderTermStats(s) {
  const box = $("#tstats"), st = $("#termState");
  if (!box || !s.session_id) return;
  if (st && s.status) {
    const busy = s.status === "busy";
    st.className = busy ? "warn" : "live";
    st.textContent = `● ${s.status_label}`;
    st.title = s.status_since ? `for ${ago(s.status_since).replace(" ago", "")}` : "";
  }
  if (s.total === undefined) { box.innerHTML = ""; return; }
  const pct = s.context_pct || 0, cls = pct >= 0.85 ? "high" : pct >= 0.6 ? "mid" : "";
  const limitLbl = s.compact_at && s.compact_at < s.window ? `automatic compaction at ${fmtTok(s.compact_at)}` : `window of ${fmtTok(s.window)}`;
  const since = s.since_open && s.since_open.turns > 0
    ? ` <span title="Since you opened this terminal: ${s.since_open.turns} replies, ${fmtTok(s.since_open.tokens_out)} output tokens">(+${fmtUsd(s.since_open.cost)} here)</span>` : "";
  const costTip = `Estimate from tokens using the official price lists (${esc(s.model || "?")}): it can differ by about 10% from the cost Claude Code records on closing.` +
    (s.recorded_cost ? ` Cost recorded by Claude Code up to the last close: ${fmtUsd(s.recorded_cost)}.` : "") +
    (s.inherited_cost > 0.005 ? ` Excludes ${fmtUsd(s.inherited_cost)} of replies copied from the original session (fork), already paid for by it.` : "");
  box.innerHTML = `
    <span title="Current context: ${s.context.toLocaleString("en-GB")} tokens · ${limitLbl}">context <b>${fmtTok(s.context)}</b>
      <span class="gauge ${cls}"><i style="width:${Math.min(100, pct * 100).toFixed(1)}%"></i></span>${Math.round(pct * 100)}% · <b>${fmtTok(s.context_left)}</b> left</span>
    <span title="${costTip}">cost <b>~${fmtUsd(s.total.cost)}</b>${since}</span>
    <span class="x" title="Tokens generated by Claude across the whole session">output <b>${fmtTok(s.total.tokens_out)}</b></span>
    <span class="x" title="Share of the input read from the cache (costs much less)">cache <b>${s.cache_ratio === null ? "–" : Math.round(s.cache_ratio * 100) + "%"}</b></span>
    <span class="meta x" title="Model of the last reply">${esc((s.model || "").replace("claude-", ""))}</span>`;
}

// ============================================================ ACTIONS
function closeMenus() { $$(".menu-pop").forEach(m => m.hidden = true); }
async function refreshCurrent() {
  const r = route();
  if (r.view === "session" || r.view === "sessions") {
    await loadSessions(); renderFilters(); renderList(r.arg);
    if (r.arg) { timelineCache.id = null; await renderDetail(r.arg); }
  } else await render();
  refreshBadge();
}

async function act(name, d) {
  try {
    switch (name) {
      case "open": case "open-fork": {
        const fork = name === "open-fork";
        const done = busy(d.el, "Opening…");
        try { await post(`/api/sessions/${d.id}/open`, {fork}); } finally { done(); }
        toast(fork ? "Copy (fork) opened in a new terminal" : "Opened in a new terminal");
        return setTimeout(refreshCurrent, 4000);
      }
      case "webterm": case "webterm-fork": {
        const done = busy(d.el, "Opening…");
        try {
          const size = guessTermSize();
          const t = await post("/api/terminals", {session_id: d.id, fork: name === "webterm-fork", ...size});
          go(`#/term/${t.tid}`);
        } finally { done(); }
        return;
      }
      case "takeover": {
        const w = S.current?.where;
        if (!await ask({title: "Move the session to the browser?", ok: "Move here",
            html: `<p>Claude will be closed ${esc(w?.label || "in the terminal where it is open")}${w?.tty ? ` (terminal ${esc(w.tty)})` : ""}, as if you closed the window, and reopened here with the whole conversation.</p>
                   <p class="meta">The terminal tab stays open with the shell.</p>`})) return;
        const done = busy(d.el, "Moving…");
        try { const t = await post(`/api/sessions/${d.id}/takeover`, guessTermSize()); go(`#/term/${t.tid}`); }
        finally { done(); }
        return;
      }
      case "copy-resume": case "copy-fork": case "copy-remote": {
        const s = await api(`/api/sessions/${d.id}`);
        return copy({"copy-fork": s.fork_command, "copy-remote": s.remote_command}[name] || s.resume_command);
      }
      case "webterm-remote": {
        const done = busy(d.el, "Opening…");
        try { const t = await post("/api/terminals", {session_id: d.id, remote: true, ...guessTermSize()}); go(`#/term/${t.tid}`); }
        finally { done(); }
        toast("Remote Control on: the session also shows up in claude.ai/code and in the Claude app");
        return;
      }
      case "rename":
        await post(`/api/sessions/${d.id}/title`, {title: d.title}); toast("Title saved"); return refreshCurrent();
      case "apply-title":
        await post(`/api/sessions/${S.current.session_id}/title`, {title: d.title}); toast("Title applied"); return refreshCurrent();
      case "tag": {
        const tag = await ask({title: "Session tag", ok: "Save", input: {label: "Tag (empty to remove it)", value: d.tag}});
        if (tag === false) return;
        await post(`/api/sessions/${d.id}/tag`, {tag}); toast(tag ? "Tag saved" : "Tag removed"); return refreshCurrent();
      }
      case "summarize": case "summarize-force": {
        const inMenu = d.el.closest(".menu-pop");
        const done = inMenu ? () => {} : busy(d.el, "Summarising…");
        toast("Summarising the session… it may take a few seconds");
        try { await post(`/api/sessions/${d.id}/summary`, name === "summarize-force" ? {force: true, model: "sonnet"} : {model: "haiku"}); }
        finally { done(); }
        toast("Summary ready"); return refreshCurrent();
      }
      case "bulk-summary": {
        const list = (await api("/api/tasks")).needs_summary;
        if (!list.length) return;
        if (!await ask({title: `Summarise ${plural(list.length, "session", "sessions")}?`, ok: "Summarise",
            html: `<p>Each conversation (prompts, shortened replies, tool names) is sent to Claude with haiku through your Claude Code account, like Claude Code itself does: no tools, no session saved. About one cent per session.</p>`})) return;
        let ok = 0; d.el.disabled = true;
        for (const [i, s] of list.entries()) {
          d.el.textContent = `Summarising ${i + 1}/${list.length}…`;
          try { await post(`/api/sessions/${s.session_id}/summary`, {model: "haiku"}); ok++; } catch (e) { console.warn(s.session_id, e); }
        }
        toast(`${ok}/${list.length} summaries done`); return refreshCurrent();
      }
      case "handoff": return openNew(await api(`/api/sessions/${d.id}/handoff`));
      case "new-in": $("#nCwd").value = d.cwd; return openNew();
      case "proj-rename": {
        const name = await ask({title: "Rename the project", ok: "Rename", input: {label: "Name", value: d.name},
          html: `<p>The name is kept in <span class="mono">.quirebook/project.json</span>: it travels with git, so your team sees it too. The folder is not touched.</p>`});
        if (!name || name === d.name) return;
        const r = await post("/api/project/name", {root: d.root, name});
        PNAMES[d.root] = r.name; toast(`Renamed to ${r.name}`); return refreshCurrent();
      }
      case "complete":
        await post(`/api/sessions/${d.id}/status`, {status: "completed"}); toast("Marked as completed"); return refreshCurrent();
      case "aadd": {
        const r = await post(`/api/sessions/${d.id}/archive`); toast(`Copy in archive (${fmtSize(r.size)})`); return refreshCurrent();
      }
      case "arestore":
        await post(`/api/sessions/${d.id}/archive/restore`); toast("Put back in Claude Code"); return refreshCurrent();
      case "arm": {
        const only = d.only === "true";
        const ok = await ask(only
          ? {title: "Remove the only copy?", danger: true, ok: "Remove", word: "delete", html: "<p>The original no longer exists: this is the only copy left of this session.</p>"}
          : {title: "Remove the copy from the archive?", ok: "Remove", html: "<p>The original stays where it is, in Claude Code.</p>"});
        if (!ok) return;
        await api(`/api/sessions/${d.id}/archive?confirm_only_copy=${only}`, {method: "DELETE"}); toast("Removed from the archive"); return refreshCurrent();
      }
      case "delete": return openDelete(d.id);
      case "init": return openInit(d.dir || "");
      case "termclose": {
        if (!await ask({title: "Close Claude?", ok: "Close", html: "<p>It's like closing the terminal window: the session stays saved and you can reopen it.</p>"})) return;
        await api(`/api/terminals/${d.id}`, {method: "DELETE"}); return;
      }
      case "trestore":
        await post(`/api/trash/${d.id}/restore`); toast("Restored"); return render();
      case "purge": case "purge-all": {
        const all = name === "purge-all";
        if (!await ask({title: all ? "Empty the trash?" : `Delete «${d.title}»?`, danger: true, ok: "Delete permanently", word: "delete",
            html: "<p>Deletion is permanent: it won't be possible to recover it.</p>"})) return;
        await api(all ? "/api/trash" : `/api/trash/${d.id}`, {method: "DELETE"}); toast("Permanently deleted"); return render();
      }
      case "publish-preview": return previewPublish(d.id);
      case "share-approve": return approvePush(d.root);
      case "share-revoke": {
        await post("/api/project/push-approval", {root: d.root});
        toast("Sending stopped: the next sync asks again"); return refreshCurrent();
      }
      case "share-sync": {
        const done = busy(d.el, "Syncing…");
        try { const r = await post("/api/project/sync", {root: d.root});
              toast(r.ok ? `Synced${r.written?.length ? ` · ${plural(r.written.length, "card", "cards")} sent` : ""}` : `Sync failed: ${r.error}`); }
        finally { done(); }
        return refreshCurrent();
      }
      default:
        if (ACT2[name]) return await ACT2[name](d);
    }
  } catch (e) { toast(e.message); }
}

async function openDelete(id) {
  const c = await api(`/api/sessions/${id}/delete-check`);
  if (c.blocked.length) return ask({title: "Cannot be deleted", ok: "Got it", html: `<div class="box danger">${c.blocked.map(esc).join("<br>")}</div>`});
  const ok = await ask({title: `Move «${c.title}» to the trash?`, danger: true, ok: "Move to the trash",
    word: c.warnings.length ? "delete" : null,
    html: `${c.warnings.length ? `<div class="box info">${c.warnings.map(w => "• " + esc(w)).join("<br>")}</div>` : ""}
      <div class="lbl">Files that will be moved (${fmtSize(c.size)})</div>
      <div class="files">${c.paths.map(p => esc(p.path)).join("<br>")}</div>
      <p class="meta">They go to the Quirebook trash with summary, notes and ticks: you can restore them whenever you like. Claude Code's prompt history is not touched.</p>`});
  if (!ok) return;
  try {
    await post(`/api/sessions/${id}/delete`, {confirm_warnings: true}); toast("Moved to the trash");
    S.current = null; await loadSessions(); go("#/sessions");
  } catch (e) { toast(e.message); }
}

// ============================================================ TREE (forks, handoffs, sessions started by others, subagents)
const KIND = {fork: "fork", handoff: "handoff", subprocess: "started by it"};
function treeHtml(n, cur) {
  const kids = n.children.map(c => treeHtml(c, cur)).join("");
  return `<li><span class="node ${n.session_id === cur ? "cur" : ""}">
      ${n.kind ? `<span class="kchip" title="${n.kind === "subprocess" ? "launched by the session above (e.g. claude -p)" : n.kind === "fork" ? "copy made with --fork-session" : "continues the session above, from its summary"}">${KIND[n.kind] || esc(n.kind)}</span>` : ""}
      ${n.live ? `<span class="live">●</span>` : ""}
      <a class="link" href="#/session/${n.session_id}">${esc(n.title)}</a>
      <span class="meta">${ago(n.last_ts)} · ${n.n_prompts} prompt · ${fmtUsd(n.cost_usd)}${n.subagents.length ? ` · ${plural(n.subagents.length, "subagent", "subagents")}` : ""}</span>
    </span>${kids ? `<ul>${kids}</ul>` : ""}</li>`;
}
async function viewTree() {
  const forest = await api("/api/tree");
  $("#app").innerHTML = `<div class="page">
    <div class="row"><h1>Session tree</h1><span class="spacer"></span><span class="meta">${plural(forest.length, "family", "families")}</span></div>
    <p class="meta" style="margin-top:0">How sessions descend from one another: <b>fork</b> (a copy, <code>--fork-session</code>), <b>handoff</b>
      (“Continue in a new session”), <b>started by it</b> (launched from inside another session), plus the <b>subagents</b> each session used.
      Single sessions with no relatives are not shown.</p>
    ${forest.map(r => `<div class="card"><ul class="tree">${treeHtml(r)}</ul>
      <div class="meta" style="margin-top:6px">${plural(r.size, "session", "sessions")} · last activity ${ago(r.last_ts)}</div></div>`).join("")
      || `<div class="empty">No related sessions yet. They appear when you fork a session, continue it in a new one, or a session uses subagents.</div>`}
  </div>`;
}
async function renderLineage(id) {
  const box = $("#lineage"); if (!box) return;
  let l; try { l = await api(`/api/sessions/${id}/lineage`); } catch (e) { return; }
  if (S.current?.session_id !== id) return;
  const size = n => 1 + n.children.reduce((a, c) => a + size(c), 0);
  if (!l.tree || (size(l.tree) < 2 && !l.tree.subagents.length)) { box.innerHTML = ""; return; }
  box.innerHTML = `<details class="card" style="margin-top:12px" ${size(l.tree) <= 6 ? "open" : ""}><summary><b>Family</b>
      <span class="meta">· ${plural(size(l.tree), "related session", "related sessions")}</span></summary>
      <ul class="tree" style="margin-top:8px">${treeHtml(l.tree, id)}</ul></details>`;
}

// ============================================================ SHARING in the project (.quirebook/)
async function renderKnowledge(d) {
  const box = $("#knowledge"); if (!box || !d.exists) return;
  let k; try { k = await api(`/api/project/knowledge?root=${encodeURIComponent(d.root)}`); } catch (e) { return; }
  const others = k.others.map(c => `<tr>
      <td><b>${esc(c.title || String(c.session_id).slice(0, 8))}</b>
        <div class="meta">${esc((c.machine || {}).name || "?")}${c.author ? " · " + esc(c.author) : ""} · ${ago(c.last_ts)}${c.branch ? " · " + esc(c.branch) : ""}
          ${c.open_steps?.length ? ` · ${plural(c.open_steps.length, "open step", "open steps")}` : ""}</div>
        ${c.goal ? `<div class="meta">${esc(c.goal)}</div>` : ""}</td>
      <td style="text-align:right;white-space:nowrap">${c.status ? `<span class="chip status ${stClass(c.status)}">${esc(label(c.status))}</span>` : ""}
        <button class="small" data-act="card-continue" data-root="${esc(d.root)}" data-id="${esc(c.session_id)}" title="New session here, starting from its summary and open steps">↪ Continue here</button></td></tr>`).join("");
  const review = k.to_review.length ? `<div class="lbl">Waiting for your review (${k.to_review.length})</div>
      <div class="meta" style="margin-bottom:4px">Sessions with a summary not shared yet: look at the card, then publish it or keep it private.</div>
      ${k.to_review.slice(0, 12).map(s => `<div class="list-row" style="padding:4px 0"><span class="grow"><a class="link" href="#/session/${esc(s.session_id)}">${esc(s.title)}</a> <span class="meta">${ago(s.last_ts)}</span></span>
        <button class="small" data-act="publish-preview" data-id="${esc(s.session_id)}">Look and publish…</button>
        <button class="small ghost" data-act="private" data-id="${esc(s.session_id)}" data-on="true">Keep private</button></div>`).join("")}` : "";
  box.innerHTML = `<h3>Sharing <span class="meta" style="font-weight:normal">· other machines and people</span></h3>
    ${!k.initialised ? `<p class="meta">To share, the project needs a stable id: <a class="link" data-act="init" data-dir="${esc(d.root)}">initialise it</a> first.</p>` : `
    <div class="row"><label class="check" style="margin:0"><input type="checkbox" data-share="1" data-root="${esc(d.root)}" ${k.shared ? "checked" : ""}>
      <span>Share with the team</span></label>
      <span class="meta">${k.shared ? plural(k.cards, "card", "cards") : "summaries, status and open steps; never transcripts or notes"}</span></div>
    ${k.shared && k.sync ? syncLine(k.sync, d.root) : ""}
    ${teamSettingsBox(k, d.root)}
    ${k.published.length && k.effective === "review" ? `<div class="meta">${plural(k.published.length, "session", "sessions")} published by you.</div>` : ""}
    ${review}
    ${k.private.length ? `<div class="meta">${plural(k.private.length, "session is", "sessions are")} private and never shared.</div>` : ""}
    ${k.machines.length ? `<div class="meta" style="margin-top:6px">Machines: ${k.machines.map(m => `<span title="${esc(m.folder ? "folder " + m.folder : "")}">${esc(m.name)}${m.this ? " (this one)" : ""}</span>`).join(" · ")}</div>` : ""}
    ${others ? `<div class="lbl">From other machines</div><table class="plain">${others}</table>` : ""}
    ${k.team.length > 1 ? `<div class="lbl">Who works on it</div><table class="plain"><tr><th>Person</th><th>Sessions</th><th>In progress</th><th>Open steps</th><th>Cost</th><th>Last</th></tr>
      ${k.team.map(r => `<tr><td>${esc(r.author)}<div class="meta">${esc(r.machines.join(", "))}</div></td><td>${r.sessions}</td><td>${r.in_progress}</td><td>${r.open_steps}</td><td>${r.cost_usd === undefined ? `<span class="meta" title="Hidden by the team rules">–</span>` : fmtUsd(r.cost_usd)}</td><td>${ago(r.last_ts)}</td></tr>`).join("")}</table>` : ""}`}`;
}

// ============================================================ TIDY UP
const REORG = {
  empty: {title: "Empty sessions", btn: "Move to the trash"},
  duplicate: {title: "Duplicates", btn: "Move the older ones to the trash"},
  stalled: {title: "Stalled", btn: null},
  misplaced: {title: "In the wrong project", btn: null},
  orphan: {title: "Folder deleted", btn: "Archive them"},
  unsummarized: {title: "Without a summary", btn: "Summarise them"},
};
async function viewReorg() {
  const list = await api("/api/reorg");
  S.reorg = list;
  const row = (x, i) => {
    const one = x.sessions[0];
    const buttons = {
      trash: `<button class="small" data-act="reorg-trash" data-i="${i}">${REORG[x.kind].btn}</button>`,
      archive: `<button class="small" data-act="reorg-archive" data-i="${i}">Archive them</button>`,
      summarize: `<button class="small" data-act="reorg-summarize" data-i="${i}">Summarise them (haiku)</button>`,
      assign: `<button class="small primary" data-act="reorg-assign" data-id="${one.session_id}" data-root="${esc(x.target || "")}">Move to ${esc(pname(x.target || ""))}</button>`,
      close_or_handoff: `<button class="small" data-act="complete" data-id="${one.session_id}">✓ Completed</button>
        <button class="small" data-act="reorg-abandon" data-id="${one.session_id}">Abandoned</button>
        <button class="small" data-act="handoff" data-id="${one.session_id}">↪ Continue in a new session</button>`,
    }[x.action];
    return `<div class="card"><div class="row"><b>${REORG[x.kind].title}</b><span class="meta">${esc(x.reason)}</span><span class="spacer"></span>${buttons}</div>
      ${x.sessions.slice(0, 12).map(s => `<div class="meta" style="margin-top:4px"><a class="link" href="#/session/${s.session_id}">${esc(s.title)}</a> · ${ago(s.last_ts)} · ${s.n_prompts} prompt</div>`).join("")}
      ${x.sessions.length > 12 ? `<div class="meta">… and ${x.sessions.length - 12} more</div>` : ""}</div>`;
  };
  $("#app").innerHTML = `<div class="page">
    <div class="row"><h1>Tidy up</h1></div>
    <p class="meta" style="margin-top:0">Suggestions to keep sessions and projects in order. Nothing happens by itself: deleting still goes through the trash (recoverable), and moving a session to another project only changes how Quirebook groups it.</p>
    ${list.map(row).join("") || `<div class="empty">All tidy: nothing to suggest.</div>`}</div>`;
}

// ============================================================ MACHINES (this one, remote access, other servers, team)
async function viewMachines() {
  const [me, acc, rem, team] = await Promise.all([api("/api/machine"), api("/api/remote-access"), api("/api/remotes"), api("/api/team-templates")]);
  const host = acc.hosts[0] || "NAME";
  $("#app").innerHTML = `<div class="page">
    <h1>Machines</h1>
    <div class="card"><div class="row"><div class="grow"><b>This machine: ${esc(me.name)}</b>
        <div class="meta">id ${esc(me.id.slice(0, 8))} · Quirebook ${esc(me.quirebook_version)} · its name appears on the cards shared in the projects</div></div>
      <button class="small" data-act="machine-rename" data-name="${esc(me.name)}">Rename</button></div></div>

    <div class="card"><h2>Reach this machine from elsewhere</h2>
      ${acc.remote_mode ? `<div class="box info">Remote access is <b>on</b>: a device asks to sign in and you approve it here, choosing read only or read and run (with the access key a device can only read).
          ${acc.allow_http_run ? "Running is allowed over plain HTTP too (the network must already be encrypted)." : "Over plain HTTP they can only read; running needs HTTPS."}</div>`
        : `<p class="meta">Off: Quirebook only answers this computer. To turn it on, restart with:</p>
           <div class="cmd"><code>qb serve --remote --host ADDRESS --allow-host ${esc(host)}</code><button class="small" data-copy="qb serve --remote --host ADDRESS --allow-host ${esc(host)}">Copy</button></div>
           <p class="meta"><code>ADDRESS</code>: this machine's address on the private network (with Tailscale, <code>tailscale ip -4</code>). Add <code>--tls-cert</code> and <code>--tls-key</code> for HTTPS.</p>`}
      <p class="meta">Only on a private network (Tailscale, WireGuard or an SSH tunnel: <code>ssh -L 8765:127.0.0.1:8765 server</code>). A device signed in to run has full control of Claude Code on this machine, terminal included. Devices are signed out after ${acc.idle_days} days without use.</p>
      ${!me.access.local ? `<div class="row"><span class="grow">This device: <b>${esc(me.access.device?.name || "another server")}</b> · ${me.access.scope === "run" ? "read and run" : "read only"}</span>
        ${me.access.device ? `<button class="small" data-act="sign-out">Sign out</button>` : ""}</div>` : ""}
      ${acc.local ? `<div class="lbl">Allowed host names</div>
        <div class="row">${acc.hosts.map(h => `<span class="chip">${esc(h)} <a class="link" data-act="host-rm" data-host="${esc(h)}" title="Remove">×</a></span>`).join(" ") || `<span class="meta">none</span>`}
          <button class="small" data-act="host-add">+ Add</button></div>
        <div class="lbl">Access key</div>
        <div class="row">${acc.key ? `<div class="cmd grow"><code id="accKey">••••••••••••</code><button class="small" data-act="key-show" data-key="${esc(acc.key)}">Show</button><button class="small" data-copy="${esc(acc.key)}">Copy</button></div>` : `<span class="meta">not created yet</span>`}
          <button class="small" data-act="key-new">${acc.key ? "New key" : "Create key"}</button></div>
        <div class="row"><div class="lbl grow">Linked devices</div>${acc.hosts.length ? `<button class="small" data-act="dev-qr">Link a device</button>` : ""}
          ${acc.devices.length > 1 ? `<button class="small" data-act="dev-revoke-all">Sign all out</button>` : ""}</div>
        ${acc.requests.map(r => `<div class="box info row" id="req-${esc(r.id)}"><span class="grow"><b>${esc(r.name)}</b> <span class="meta">${esc(r.agent)}</span>
            wants to sign in · code <b class="mono">${esc(r.code)}</b>
            <span class="meta">Approve only if the device shows this same code.${r.secure ? "" : " Plain HTTP: it can only read."}</span></span>
            <button class="small" data-act="req-ok" data-id="${esc(r.id)}" data-scope="read">Approve: read only</button>
            ${r.secure ? `<button class="small primary" data-act="req-ok" data-id="${esc(r.id)}" data-scope="run">Approve: read and run</button>` : ""}
            <button class="small" data-act="req-no" data-id="${esc(r.id)}" data-name="${esc(r.name)}">Deny</button></div>`).join("")}
        ${acc.devices.map(x => `<div class="row"><span class="grow"><b>${esc(x.name)}</b> <span class="meta">${esc(x.agent || "")}</span> <span class="chip">${x.scope === "run" ? "read and run" : "read only"}</span>
            <span class="meta">${x.active ? `<span class="live">● active now</span>` : `last used ${esc(ago(x.last_used))}`} · linked ${esc(ago(x.created_at))}</span></span>
            <button class="small" data-act="dev-scope" data-id="${esc(x.id)}" data-name="${esc(x.name)}" data-scope="${x.scope === "run" ? "read" : "run"}">${x.scope === "run" ? "Make read only" : "Allow run"}</button>
            <button class="small" data-act="dev-revoke" data-id="${esc(x.id)}" data-name="${esc(x.name)}">Sign out</button></div>`).join("") || `<p class="meta">None.</p>`}`
        : `<p class="meta">Key and allowed hosts can only be changed from this machine's own browser.</p>`}
    </div>

    <div class="card"><div class="row"><h2>Other machines</h2><span class="spacer"></span>${acc.local ? `<button class="small primary" data-act="remote-add">+ Add a machine</button>` : ""}</div>
      <p class="meta" style="margin-top:0">Other computers where Quirebook runs with <code>--remote</code>: their open sessions and pending tasks, here.</p>
      <div id="remotes">${rem.length ? rem.map(r => `<div class="remote" data-name="${esc(r.name)}"><b>${esc(r.name)}</b> <span class="meta">${esc(r.url)} · loading…</span></div>`).join("") : `<div class="empty">No other machines yet.</div>`}</div></div>

    <div class="card"><h2>Where your data goes</h2>
      <div class="kv-list">
        <p><b>Only here:</b> transcripts, the index, summaries, notes, personal cards, private sessions, the access key. Folders readable only by you.</p>
        <p><b>To Claude (Anthropic, through your Claude Code account):</b> a session's prompts and shortened replies, only when you ask for its summary.</p>
        <p><b>To your team:</b> only in projects you shared, and with the default rule only the cards you publish after reading them: goal, summary, open steps, files touched. Never prompts, replies or transcripts.</p>
        <p class="meta">Secrets in well-known formats are removed from shared cards, but that lowers the risk rather than removing it, and git keeps what was shared in its history. Details: the <i>Privacy</i> section of the README.</p></div></div>

    <div class="card"><h2>Team templates</h2>
      <p class="meta" style="margin-top:0">Folders of project templates shared with others (for example a git repository everyone clones): they show up in <b>+ New project</b>, next to the built-in ones and yours.</p>
      <div class="row">${team.dirs.map(d => `<span class="chip mono">${esc(d)}</span>`).join(" ") || `<span class="meta">none</span>`}
        <button class="small" data-act="team-dirs" data-dirs="${esc(team.dirs.join("\n"))}">Change</button></div></div>
  </div>`;
  for (const r of rem) loadRemote(r.name);
}
async function loadRemote(name) {
  const el = $(`.remote[data-name="${CSS.escape(name)}"]`); if (!el) return;
  let o; try { o = await api(`/api/remotes/${encodeURIComponent(name)}`); } catch (e) { o = {ok: false, error: e.message, url: ""}; }
  if (!o.ok) { el.innerHTML = `<b>${esc(name)}</b> <span class="meta">${esc(o.url)}</span> <span class="warn">✗ ${esc(o.error)}</span>
      <a class="link" data-act="remote-rm" data-name="${esc(name)}">remove</a>`; return; }
  const link = (s) => `<a class="link" href="${esc(o.url)}/#/session/${esc(encodeURIComponent(s.session_id))}" target="_blank" rel="noopener noreferrer">${esc(s.title || String(s.session_id).slice(0, 8))}</a>`;
  el.innerHTML = `<div class="row"><b>${esc(name)}</b><span class="meta">${esc(o.machine?.name || "")} · ${esc(o.url)}</span><span class="spacer"></span>
      <a class="link" href="${esc(o.url)}" target="_blank" rel="noopener noreferrer">open its Quirebook ↗</a> <a class="link" data-act="remote-rm" data-name="${esc(name)}">remove</a></div>
    ${o.live.length ? `<div class="meta">Open now: ${o.live.map(s => `<span class="live">●</span> ${link(s)}`).join(" · ")}</div>` : `<div class="meta">No sessions open.</div>`}
    ${o.pending.length ? `<div class="meta">Pending: ${o.pending.slice(0, 8).map(t => `${link(t)} <span class="chip status ${stClass(t.status)}">${esc(label(t.status))}</span>`).join(" · ")}</div>` : ""}
    <hr>`;
}

// ============================================================ actions of the new views
async function trashMany(ids) {
  let ok = 0, skipped = [];
  for (const id of ids) {
    try { await post(`/api/sessions/${id}/delete`, {confirm_warnings: false}); ok++; }
    catch (e) { skipped.push(e.message); }
  }
  toast(`${ok} moved to the trash${skipped.length ? `, ${skipped.length} skipped (they have warnings: delete them one by one)` : ""}`);
}
const ACT2 = {
  async assign(d) {
    const root = await ask({title: "Move to another project", ok: "Move", input: {label: "Project folder (empty = back to its own folder)", value: d.root || ""},
      html: `<p class="meta">Only changes how Quirebook groups the session: files are not touched, and resuming still happens in the folder where it was started.</p>`});
    if (root === false) return;
    await post(`/api/sessions/${d.id}/assign`, {root: root || null}); toast(root ? "Moved" : "Back in its own project"); return refreshCurrent();
  },
  async private(d) {
    const on = d.on === "true";
    await post(`/api/sessions/${d.id}/private`, {private: on});
    toast(on ? "Private: it won't be shared (its card, if any, was removed)" : "It can be shared again"); return refreshCurrent();
  },
  async share(d) {
    const on = d.el.checked;
    try { const r = await post("/api/project/share", {root: d.root, on}); toast(on ? `Sharing on: ${plural((r.written || []).length, "card", "cards")} written in .quirebook/sessions` : "Sharing off"); }
    catch (e) { d.el.checked = !on; throw e; }
    return render();
  },
  async "card-continue"(d) {
    return openNew(await api(`/api/project/handoff?root=${encodeURIComponent(d.root)}&id=${encodeURIComponent(d.id)}`));
  },
  async "reorg-trash"(d) {
    const x = S.reorg[+d.i];
    if (!await ask({title: `Move ${plural(x.sessions.length, "session", "sessions")} to the trash?`, ok: "Move to the trash", danger: true,
        html: `<p>${esc(x.reason)}</p><p class="meta">Recoverable from the trash. Sessions with warnings (summary, notes, cost…) are skipped.</p>`})) return;
    await trashMany(x.sessions.map(s => s.session_id)); return render();
  },
  async "reorg-archive"(d) {
    const x = S.reorg[+d.i]; let ok = 0;
    for (const s of x.sessions) { try { await post(`/api/sessions/${s.session_id}/archive`); ok++; } catch (e) {} }
    toast(`${ok} archived`); return render();
  },
  async "reorg-summarize"(d) {
    const x = S.reorg[+d.i]; let ok = 0; d.el.disabled = true;
    for (const [i, s] of x.sessions.entries()) {
      d.el.textContent = `Summarising ${i + 1}/${x.sessions.length}…`;
      try { await post(`/api/sessions/${s.session_id}/summary`, {model: "haiku"}); ok++; } catch (e) {}
    }
    toast(`${ok}/${x.sessions.length} summaries done`); return render();
  },
  async "reorg-assign"(d) { await post(`/api/sessions/${d.id}/assign`, {root: d.root}); toast("Moved"); return render(); },
  async "reorg-abandon"(d) { await post(`/api/sessions/${d.id}/status`, {status: "abandoned"}); toast("Marked as abandoned"); return render(); },
  async "machine-rename"(d) {
    const name = await ask({title: "Name of this machine", ok: "Save", input: {label: "Name", value: d.name}});
    if (!name) return; await post("/api/machine", {title: name}); return render();
  },
  async "host-add"() {
    const host = await ask({title: "Allowed host name", ok: "Add", input: {label: "The name used to reach this machine, e.g. box.tailnet.ts.net", value: ""}});
    if (!host) return; await post("/api/remote-access/hosts", {host}); return render();
  },
  async "host-rm"(d) { await api(`/api/remote-access/hosts/${encodeURIComponent(d.host)}`, {method: "DELETE"}); return render(); },
  async "key-show"(d) { $("#accKey").textContent = d.key; },
  async "key-new"() {
    if (!await ask({title: "New access key?", ok: "Create", html: "<p>The old key stops working and every device is signed out: other machines and browsers will have to sign in again.</p>"})) return;
    const r = await post("/api/remote-access/key"); copy(r.key); return render();
  },
  async "dev-qr"() {
    const r = await post("/api/remote-access/qr");
    await ask({title: "Link a device", ok: "Done", html: `<div class="qr">${r.svg}</div>
      <p>Scan it with the device's camera (or open <code>${esc(r.url)}</code>), press <b>Request access</b> there,
        then approve it here: the request appears on this page, with a code to compare.</p>
      <p class="meta">The QR code is only the address: nobody gets in without your approval. The device must be able to
        reach this machine (for example on the same Tailscale network).</p>`});
    return render();
  },
  async "req-ok"(d) {
    try { const r = await post(`/api/remote-access/requests/${encodeURIComponent(d.id)}`, {scope: d.scope});
      toast(`${r.name} approved: ${d.scope === "run" ? "read and run" : "read only"}`); }
    catch (e) { toast(e.message); }
    S.reqSeen = null; checkRequests(); return render();
  },
  async "req-no"(d) {
    try { await post(`/api/remote-access/requests/${encodeURIComponent(d.id)}`, {scope: null}); toast(`${d.name} denied`); }
    catch (e) { toast(e.message); }
    S.reqSeen = null; checkRequests(); return render();
  },
  async "dev-scope"(d) {
    if (d.scope === "run" && !await ask({title: `Let ${d.name} run?`, ok: "Allow run", html:
        "<p>It will be able to use the terminal and start Claude here: full control of Claude Code on this machine.</p>"})) return;
    await post(`/api/remote-access/devices/${encodeURIComponent(d.id)}/scope`, {scope: d.scope});
    toast(`${d.name}: ${d.scope === "run" ? "read and run" : "read only"}`); return render();
  },
  async "dev-revoke"(d) {
    if (!await ask({title: `Sign out ${d.name}?`, ok: "Sign out", danger: true, html: "<p>To come back, that device will have to ask again and be approved.</p>"})) return;
    await api(`/api/remote-access/devices/${encodeURIComponent(d.id)}`, {method: "DELETE"}); toast(`${d.name} signed out`); return render();
  },
  async "dev-revoke-all"() {
    if (!await ask({title: "Sign out every device?", ok: "Sign all out", danger: true, html: "<p>They will all have to sign in again. The key does not change.</p>"})) return;
    const r = await post("/api/remote-access/devices/revoke-all"); toast(`${plural(r.revoked.length, "device", "devices")} signed out`); return render();
  },
  async "sum-all"() { S.sumAll = true; return render(); },
  async "sign-out"() {
    await post("/logout"); location.href = "/login";
  },
  async "remote-add"() {
    const name = await ask({title: "Add a machine (1/3)", ok: "Next", input: {label: "Short name, e.g. office", value: ""}}); if (!name) return;
    const url = await ask({title: "Add a machine (2/3)", ok: "Next", input: {label: "Address of its Quirebook, e.g. http://office.tailnet.ts.net:8765", value: ""}}); if (!url) return;
    const key = await ask({title: "Add a machine (3/3)", ok: "Add", input: {label: "Its access key (on that machine: qb remote key)", value: ""}}); if (!key) return;
    await post("/api/remotes", {name, url, key}); toast(`${name} added`); return render();
  },
  async "remote-rm"(d) {
    if (!await ask({title: `Remove ${d.name}?`, ok: "Remove", html: "<p>Only removes it from this list: nothing changes on that machine.</p>"})) return;
    await api(`/api/remotes/${encodeURIComponent(d.name)}`, {method: "DELETE"}); return render();
  },
  async "team-dirs"(d) {
    const v = await ask({title: "Team template folders", ok: "Save", input: {label: "Folders, separated by commas (empty = none)", value: d.dirs.replace(/\n/g, ", ")}});
    if (v === false) return;
    await post("/api/team-templates", {dirs: v.split(",").map(x => x.trim()).filter(Boolean)}); return render();
  },
  async shortcuts() {
    $("#kDlg").close();
    return ask({title: "Keyboard shortcuts", ok: "Got it", html: `<table class="plain">
      <tr><td><kbd>Ctrl</kbd> <kbd>K</kbd></td><td>go to anything (sessions, projects, pages, actions)</td></tr>
      <tr><td><kbd>/</kbd></td><td>search sessions</td></tr>
      <tr><td><kbd>n</kbd></td><td>new session</td></tr>
      ${GOTO.map(([k, , lbl]) => `<tr><td><kbd>g</kbd> <kbd>${k}</kbd></td><td>${lbl}</td></tr>`).join("")}
      <tr><td><kbd>?</kbd></td><td>this help</td></tr></table>`});
  },
};

// ============================================================ COMMAND PALETTE (Ctrl+K) and shortcuts
const GOTO = [["h", "#/", "Today"], ["s", "#/sessions", "Sessions"], ["t", "#/tree", "Tree"], ["b", "#/tasks", "Board"],
              ["o", "#/projects", "Projects"], ["c", "#/costs", "Costs"], ["r", "#/reorg", "Tidy up"], ["m", "#/machines", "Machines"], ["u", "#/usage", "Usage"],
              ["a", "#/archive", "Archive"], ["x", "#/trash", "Trash"]];
let kItems = [], kSel = 0, kProjects = null;
// mode "term": the + of the terminal tabs, to pick a session to open in a new tab
let kMode = null;
async function openPalette(mode) {
  if ($("dialog[open]")) return;
  kMode = mode === "term" ? "term" : null;
  $("#kIn").placeholder = kMode ? "Open a session in a new tab…" : "Go to a session, project, page or action…";
  $("#kIn").value = ""; kSel = 0;
  $("#kDlg").showModal(); $("#kIn").focus();
  if (!S.sessions.length) loadSessions().then(paletteList).catch(() => {});
  if (!kProjects) api("/api/project-groups").then(r => { kProjects = r; learnNames(Object.fromEntries(r.map(x => [x.root, x.name]))); paletteList(); }).catch(() => {});
  paletteList();
}
function paletteList() {
  const q = $("#kIn").value.trim().toLowerCase();
  const words = q.split(/\s+/).filter(Boolean);
  const match = text => words.every(w => text.toLowerCase().includes(w));
  const actions = [
    {kind: "action", t: "New session", run: () => openNew()},
    {kind: "action", t: "New project", run: () => openInit("")},
    {kind: "action", t: "Summarise the sessions without a summary", run: () => go("#/tasks")},
    {kind: "action", t: "Keyboard shortcuts", run: () => ACT2.shortcuts()},
  ];
  const pages = GOTO.map(([k, h, lbl]) => ({kind: "page", t: lbl, sub: `g ${k}`, run: () => go(h)}));
  const projects = (kProjects || []).map(p => ({kind: "project", t: p.name, sub: p.root, run: () => go(`#/project/${encodeURIComponent(p.root)}`)}));
  const sessions = S.sessions.filter(s => s.n_prompts > 0).map(s => ({kind: "session", t: s.title, id: s.session_id,
    sub: `${projName(s)} · ${ago(s.last_ts)}${s.live ? " · open" : ""}`, hay: `${s.title} ${projName(s)} ${s.session_id} ${s.tag || ""} ${s.first_prompt || ""} ${s.last_prompt || ""}`,
    run: () => go(`#/session/${s.session_id}`)}));
  if (kMode === "term") {
    const inTab = new Set([...TT.tabs.values()].filter(t => !t.ended).map(t => t.info.session_id));
    for (const x of sessions) {
      x.run = () => openInTab(x.id);
      if (inTab.has(x.id)) { x.kind = "tab"; x.sub += " · in a tab"; }
    }
    const pick = [{kind: "action", t: "New session", run: () => openNew()}, ...sessions];
    kItems = (words.length ? pick.filter(x => match(x.hay || x.t)) : pick.slice(0, 12)).slice(0, 60);
  } else {
    const all = [...pages, ...actions, ...projects, ...sessions];
    kItems = (words.length ? all.filter(x => match(x.hay || `${x.t} ${x.sub || ""}`)) : [...pages, ...actions, ...sessions.slice(0, 8)]).slice(0, 60);
  }
  kSel = Math.min(kSel, Math.max(0, kItems.length - 1));
  $("#kList").innerHTML = kItems.map((x, i) => `<div class="k ${i === kSel ? "sel" : ""}" data-k="${i}" role="option">
      <span class="kind">${x.kind}</span><span class="t">${esc(x.t)}</span><span class="meta">${esc(x.sub || "")}</span></div>`).join("")
    || `<div class="empty">Nothing found</div>`;
  $("#kList .k.sel")?.scrollIntoView({block: "nearest"});
}
$("#kDlg").addEventListener("close", () => { if (route().view === "term") activeTab()?.term?.focus(); });
function paletteRun(i) { const x = kItems[i]; if (!x) return; $("#kDlg").close(); x.run(); }
$("#kIn").addEventListener("input", () => { kSel = 0; paletteList(); });
$("#kIn").addEventListener("keydown", e => {
  if (e.key === "ArrowDown") { e.preventDefault(); kSel = Math.min(kSel + 1, kItems.length - 1); paletteList(); }
  else if (e.key === "ArrowUp") { e.preventDefault(); kSel = Math.max(kSel - 1, 0); paletteList(); }
  else if (e.key === "Enter") { e.preventDefault(); paletteRun(kSel); }
});
$("#kList").addEventListener("click", e => { const k = e.target.closest("[data-k]"); if (k) paletteRun(+k.dataset.k); });
$("#kBtn").onclick = () => openPalette();
document.addEventListener("change", e => {
  const sh = e.target.closest("[data-share]");
  if (sh) ACT2.share({root: sh.dataset.root, el: sh}).catch(err => toast(err.message));
});
let gPending = 0;
document.addEventListener("keydown", e => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k" && route().view !== "term") { e.preventDefault(); return openPalette(); }
  const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName) || $("dialog[open]") || route().view === "term";
  if (typing || e.ctrlKey || e.metaKey || e.altKey) return;
  if (gPending && Date.now() - gPending < 1200) {
    gPending = 0;
    const g = GOTO.find(([k]) => k === e.key); if (g) { e.preventDefault(); go(g[1]); }
    return;
  }
  if (e.key === "g") { gPending = Date.now(); return; }
  if (e.key === "n") { e.preventDefault(); return openNew(); }
  if (e.key === "?") { e.preventDefault(); return ACT2.shortcuts(); }
});

// ============================================================ USAGE (what /status, /usage and /stats show)
const fmtDur = ms => { if (!ms) return "–"; const m = Math.floor(ms / 60000), d = Math.floor(m / 1440), h = Math.floor(m % 1440 / 60);
  return d ? `${d}d ${h}h ${m % 60}m` : h ? `${h}h ${m % 60}m` : `${m}m`; };
const fmtBig = n => n >= 1e9 ? (n / 1e9).toFixed(1) + "b" : n >= 1e6 ? (n / 1e6).toFixed(1) + "m" : n >= 1e3 ? (n / 1e3).toFixed(1) + "k" : String(n || 0);
const resetIn = iso => { if (!iso) return ""; const d = new Date(iso);
  const sameDay = d.toDateString() === new Date().toDateString();
  return "resets " + (sameDay ? d.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})
                              : d.toLocaleString([], {weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"})); };

async function refreshUsageChip() {
  try {
    const p = (await api("/api/claude-status/plan")).limits;
    const c = $("#usageChip"), s = p.find(l => l.key === "five_hour"), w = p.find(l => l.key === "seven_day");
    if (!s && !w) { c.hidden = true; return; }
    c.hidden = false;
    c.innerHTML = [s, w].filter(Boolean).map(l => `<span class="${l.used_pct >= 80 ? "warn" : ""}">${Math.round(l.used_pct)}%</span>`).join(" · ");
    c.title = [s, w].filter(Boolean).map(l => `${l.label}: ${Math.round(l.used_pct)}% used, ${resetIn(l.resets_at)}`).join("\n") + "\n(as last seen by Claude Code)";
  } catch (e) {}
}

function heatmap(daily) {
  const by = Object.fromEntries(daily.map(d => [d.date, d]));
  const vals = daily.map(d => d.messages).filter(Boolean).sort((a, b) => a - b);
  const q = f => vals[Math.floor((vals.length - 1) * f)] || 0;
  const cuts = [q(.25), q(.5), q(.75)];
  const lvl = n => !n ? 0 : n <= cuts[0] ? 1 : n <= cuts[1] ? 2 : n <= cuts[2] ? 3 : 4;
  const end = new Date(); end.setHours(12, 0, 0, 0);
  const start = new Date(end); start.setDate(start.getDate() - 7 * 52 - ((end.getDay() + 6) % 7));   // a Monday, ~1 year back
  const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  let cells = "", months = "", lastMonth = -1, col = 0;
  for (const d = new Date(start); d <= end; d.setDate(d.getDate() + 1)) {
    const k = iso(d), x = by[k];
    if (d.getDay() === 1) { col++; if (d.getMonth() !== lastMonth) { months += `<span style="grid-column:${col}">${d.toLocaleString([], {month: "short"})}</span>`; lastMonth = d.getMonth(); } }
    cells += `<i class="h${lvl(x?.messages)}" title="${k}: ${x ? `${x.messages} messages, ${plural(x.sessions, "session", "sessions")}, ${x.tools} tool calls` : "no activity"}"></i>`;
  }
  return `<div class="heat"><div class="heat-m">${months}</div><div class="heat-g">${cells}</div>
    <div class="meta row" style="gap:4px;margin-top:6px">Less <i class="h0"></i><i class="h1"></i><i class="h2"></i><i class="h3"></i><i class="h4"></i> More</div></div>`;
}

async function viewUsage() {
  const r = await api("/api/claude-status");
  const p = r.plan, a = r.activity, e = r.environment;
  const bar = l => `<div class="limit"><div class="row"><b>${esc(l.label)}</b><span class="spacer"></span>
      <span class="${l.used_pct >= 80 ? "warn" : ""}">${Math.round(l.used_pct)}% used</span></div>
      <div class="lbar"><span style="width:${Math.min(100, l.used_pct)}%" class="${l.used_pct >= 80 ? "hot" : ""}"></span></div>
      <div class="meta">${esc(resetIn(l.resets_at))}</div></div>`;
  const kpi = (v, t) => `<div class="kpi"><b>${v}</b><span>${t}</span></div>`;
  const ls = a.longest_session;
  $("#app").innerHTML = `<div class="page">
    <h1>Usage</h1>
    <div class="meta">What Claude Code's /usage, /stats and /status show, read from its local files${p.plan ? ` · plan: <b>${esc(p.plan)}</b>` : ""}.</div>
    <div class="card"><div class="row"><h2>Plan limits</h2><span class="spacer"></span>
      <span class="meta">${p.as_of ? `as last seen by Claude Code, ${ago(p.as_of)}` : ""}</span></div>
      ${p.limits.length ? p.limits.map(bar).join("") : `<div class="empty">Not available: Claude Code hasn't recorded them yet (they appear after /usage or a while of use).</div>`}
      <div class="meta" style="margin-top:8px">Updated when Claude Code checks them; open <code>/usage</code> in a session for the exact value right now.</div></div>
    <div class="card"><div class="row"><h2>Activity</h2><span class="spacer"></span>
      <span class="meta">${a.computed_on ? `computed by Claude Code up to ${esc(a.computed_on)}` : ""}</span></div>
      ${a.daily.length ? heatmap(a.daily) : `<div class="empty">No statistics yet: run <code>/stats</code> once in Claude Code.</div>`}
      <div class="kpis">
        ${kpi(`<span style="font-size:15px;overflow-wrap:anywhere">${esc(a.favorite_model || "–")}</span>`, "favorite model")}
        ${kpi(fmtBig(a.total_tokens), "total tokens")}
        ${kpi(a.sessions ?? "–", "sessions")}
        ${kpi(ls ? fmtDur(ls.duration_ms) : "–", ls?.session_id ? `<a class="link" href="#/session/${ls.session_id}">longest session</a>` : "longest session")}
        ${kpi(a.span_days ? `${a.active_days}/${a.span_days}` : a.active_days, "active days")}
        ${kpi(`${a.longest_streak} d`, "longest streak")}
        ${kpi(`${a.current_streak} d`, "current streak")}
        ${kpi(a.busiest_day ? new Date(a.busiest_day + "T12:00").toLocaleDateString([], {day: "numeric", month: "short"}) : "–", "most active day")}
      </div>
      <div class="meta">Input ${fmtBig(a.tokens.input)} · Output ${fmtBig(a.tokens.output)} · Cache read ${fmtBig(a.tokens.cache_read)} · Cache write ${fmtBig(a.tokens.cache_write)}</div>
      ${Object.keys(a.models).length ? `<table class="plain" style="margin-top:10px">${Object.entries(a.models).map(([m, n]) =>
        `<tr><td class="mono">${esc(m)}</td><td style="text-align:right">${fmtBig(n)}</td><td style="width:50%"><div class="lbar"><span style="width:${100 * n / a.total_tokens}%"></span></div></td></tr>`).join("")}</table>` : ""}
    </div>
    <div class="card"><h2>Claude Code</h2>
      <dl class="kv">
        <dt>Version</dt><dd>${esc(e.version || "–")}${e.install ? ` <span class="meta">(${esc(e.install)})</span>` : ""}</dd>
        <dt>Default model</dt><dd>${esc(e.model || "default")}</dd>
        <dt>User settings</dt><dd class="mono">${esc(e.settings_file)}</dd>
        ${Object.entries(e.settings).map(([k, v]) => `<dt class="mono">${esc(k)}</dt><dd>${esc(String(v))}</dd>`).join("")}
      </dl>
      <div class="meta" style="margin-top:8px">Read only: change them with <code>/config</code> in Claude Code. Values that may hold secrets are hidden.</div></div>
  </div>`;
}

// ============================================================ BOARD (cards fed by the sessions)
S.boardProject = S.boardProject || "";
S.boardTab = S.boardTab || null;          // null: the board if it has cards, else By session
S.boardGroup = localStorage.getItem("quirebook.boardGroup") || "columns";   // columns | people
S.boardAllDone = false;
let boardData = null;

// A change the server wants confirmed first (409 with "ask"): over the WIP limit, someone else's card
// Each question is asked on its own (someone else's card, then the limit): one OK covers one.
async function postAsk(path, body = {}) {
  for (let i = 0; i < 3; i++) {
    try { return await post(path, body); }
    catch (e) {
      if (e.status !== 409 || !e.detail?.ask || !e.detail.flag) throw e;
      if (!confirm(e.detail.ask)) return null;
      body = {...body, [e.detail.flag]: true};
    }
  }
  return null;
}

const initials = n => (n || "?").split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0].toUpperCase()).join("");
const avatar = (p, cls = "") => p ? `<span class="avatar ${cls}" title="${esc(p.name || "")}">${esc(initials(p.name))}</span>` : "";

function boardCard(c) {
  return `<div class="bcard ${c.live ? "is-live" : ""} ${c.team ? "is-team" : ""}" draggable="true" data-card="${esc(c.id)}" tabindex="0" title="Drag to another column · click to open">
      <div class="bt">${c.live ? `<span class="live" title="A session on this card is open now">●</span> ` : ""}${esc(c.title)}</div>
      <div class="meta row" style="gap:6px;margin-top:4px">
        ${c.team ? `<span class="chip team" title="On the team board: the team sees it">team</span>` : ""}
        ${c.project ? `<span class="chip">${esc(c.project)}</span>` : ""}
        ${c.sessions.length ? `<span title="Your sessions that worked on it">${plural(c.sessions.length, "session", "sessions")}</span>` : ""}
        ${c.team_sessions?.length ? `<span title="${esc(c.team_sessions.map(s => (s.title || s.session_id) + (s.author ? " · " + s.author : "")).join("\n"))}">+${c.team_sessions.length} by the team</span>` : ""}
        ${c.cost_usd ? `<span>${fmtUsd(c.cost_usd)}</span>` : ""}
        ${c.source && !c.sessions.length ? `<span title="The session it came from">from “${esc(c.source.title.slice(0, 30))}”</span>` : ""}
        ${c.team ? `<span class="spacer"></span>${c.assignee ? avatar(c.assignee, c.mine ? "me" : "") : ""}` : ""}
      </div>
      ${c.changed_by_other ? `<div class="meta" style="margin-top:3px">changed by ${esc(c.changed_by_other)} ${ago(c.updated_at)}</div>` : ""}
      ${c.suggest && c.mine ? `<div class="bsug">→ <b>${esc(label(c.suggest.col))}</b>? <span class="meta">${esc(c.suggest.reason)}</span>
        <button class="small" data-bmove="${esc(c.id)}" data-col="${esc(c.suggest.col)}">Move</button></div>` : ""}
      ${c.col !== "done" ? `<div class="row" style="margin-top:6px;gap:6px">
        ${c.live && c.sessions.length ? `<a class="link" href="#/session/${esc(c.sessions.find(s => s.live)?.session_id || c.sessions[0].session_id)}">open its session</a>`
          : `<button class="small primary" data-bstart="${esc(c.id)}" title="Opens Claude on this task: the first message has the task and the context of its previous sessions">▶ Start</button>`}
        ${c.team && !c.assignee ? `<button class="small" data-bclaim="${esc(c.id)}" title="Take this card: the team sees it is yours">I'll take it</button>` : ""}
        ${c.team && c.taken_by_other ? `<span class="meta">${esc(c.assignee.name)} is on it</span>` : ""}
      </div>` : ""}
    </div>`;
}

async function viewBoard() {
  if (S.boardTab === "sessions") return viewTasks(true);
  const v = boardData = await api(`/api/board?all_done=${S.boardAllDone}`);
  learnNames(v.project_names);
  const hasCards = v.columns.some(col => col.key !== "done" && col.cards.length);
  if (!S.boardTab && !hasCards) return viewTasks(true, {emptyBoard: true, proposals: v.proposals.length});
  const proj = S.boardProject;
  const inProj = c => !proj || c.root === proj;
  const projs = v.projects;
  const props = v.proposals.filter(p => !proj || p.root === proj);
  const anyTeam = v.columns.some(col => col.cards.some(c => c.team));
  const people = S.boardGroup === "people";
  const bySession = {};
  props.forEach(p => (bySession[p.session_id] = bySession[p.session_id] || []).push(p));
  $("#app").innerHTML = `<div class="page board-page">
    <div class="row"><h1>Board</h1>
      <div class="tabs" role="tablist" style="margin:0 0 0 12px;border:0"><button class="sel" data-btab="board">Board</button><button data-btab="sessions">By session</button></div>
      <span class="spacer"></span>
      <div class="seg" role="group" aria-label="Group by"><button data-bgroup="columns" class="${people ? "" : "sel"}">Columns</button><button data-bgroup="people" class="${people ? "sel" : ""}" title="One lane per person: who is doing what">People</button></div>
      <select id="bProj" aria-label="Project"><option value="">All projects</option>${projs.map(p => `<option value="${esc(p)}" ${p === proj ? "selected" : ""}>${esc(pname(p))}</option>`).join("")}</select>
      <button class="primary" data-bnew="backlog">+ New card</button></div>
    <div class="meta">${anyTeam
      ? "Your cards and your team's: <b>team</b> cards are synced with the people of their project, the others only you see. Drag cards between columns (and lanes, to give a card to someone); ▶ Start opens Claude on a card."
      : "Your work, fed by your sessions: accept the proposals, drag cards between columns, ▶ Start opens Claude on a card. In a shared project you can put cards on the team board."}</div>
    ${props.length ? `<details class="card proposals" ${S.propsOpen ? "open" : ""}><summary><b>${plural(props.length, "proposal", "proposals")}</b> from the open steps of your sessions</summary>
      ${Object.values(bySession).map(ps => `<div class="psess"><a class="link" href="#/session/${esc(ps[0].session_id)}">${esc(ps[0].session_title)}</a>
        ${ps[0].root ? `<span class="meta"> · ${esc(pname(ps[0].root))}</span>` : ""}
        ${ps.map(p => `<div class="prow"><span class="grow">${esc(p.text)}</span>
          <button class="small" data-baccept="${esc(p.key)}" data-sid="${esc(p.session_id)}" data-col="backlog">+ Backlog</button>
          <button class="small" data-baccept="${esc(p.key)}" data-sid="${esc(p.session_id)}" data-col="todo">+ To do</button>
          <button class="small ghost" data-bdismiss="${esc(p.key)}" data-sid="${esc(p.session_id)}" title="Not a task: hide it">✕</button></div>`).join("")}</div>`).join("")}
    </details>` : ""}
    ${people ? boardLanes(v, inProj, proj) : boardColumns(v, inProj)}</div>`;
  $("#bProj").onchange = e => { S.boardProject = e.target.value; viewBoard(); };
  const det = $("details.proposals"); if (det) det.ontoggle = () => { S.propsOpen = det.open; };
  boardDnD();
}

function boardColumns(v, inProj) {
  return `<div class="board">${v.columns.map(col => {
    const cards = col.cards.filter(inProj);
    const mineDoing = cards.filter(c => c.mine).length;
    const over = col.key === "doing" && v.wip_limit && mineDoing > v.wip_limit;
    return `<section class="bcol" data-col="${col.key}">
      <div class="bhead"><b>${esc(col.label)}</b> <span class="meta">${cards.length}</span>
        <span class="spacer"></span><button class="ghost small" data-bnew="${col.key}" title="New card in ${esc(col.label)}">+</button></div>
      ${col.key === "doing" && v.wip_limit ? `<div class="meta ${over ? "warn" : ""}" style="margin:-4px 4px 6px" title="Your cards in progress / your own limit">yours: ${mineDoing} / ${v.wip_limit}</div>` : ""}
      ${over ? `<div class="meta warn" style="margin-bottom:6px">More cards in progress than your limit: finish or park one.</div>` : ""}
      <div class="bcards">${cards.map(boardCard).join("") || `<div class="meta bempty">${col.key === "backlog" ? "Accept proposals or add cards" : "Drop cards here"}</div>`}</div>
      ${col.key === "done" && v.hidden_done && !S.boardAllDone ? `<a class="link meta" data-bshowdone="1">${v.hidden_done} older</a>` : ""}
    </section>`;
  }).join("")}</div>`;
}

// One lane per person: you, the people of the team cards, and the team cards nobody has taken.
function boardLanes(v, inProj, proj) {
  const all = v.columns.flatMap(col => col.cards.filter(inProj));
  const lanes = [{key: "me", name: `${v.me.name} (you)`, test: c => c.mine},
                 ...v.people.map(p => ({key: p.id, name: p.name, person: p, test: c => c.team && c.assignee?.id === p.id})),
                 {key: "nobody", name: "Nobody yet", test: c => c.team && !c.assignee}];
  const limitOf = root => v.team_limits?.[root] || 0;
  const overFor = cards => {        // per project: in progress over the team's limit
    const per = {};
    cards.filter(c => c.col === "doing" && c.team).forEach(c => per[c.root] = (per[c.root] || 0) + 1);
    return Object.entries(per).filter(([r, n]) => limitOf(r) && n > limitOf(r)).map(([r]) => pname(r));
  };
  const head = `<div class="lhead"></div>` + v.columns.map(col => `<div class="lhead"><b>${esc(col.label)}</b></div>`).join("");
  const rows = lanes.map(l => {
    const cards = all.filter(l.test);
    if (!cards.length && l.key !== "me" && l.key !== "nobody") return "";
    const doing = cards.filter(c => c.col === "doing").length;
    const over = l.key !== "nobody" ? overFor(cards) : [];
    const lim = proj ? limitOf(proj) : 0;
    return `<div class="lname">${l.key === "nobody" ? "" : avatar(l.person || {name: v.me.name}, l.key === "me" ? "me" : "")}
        <div><b>${esc(l.name)}</b><div class="meta ${over.length ? "warn" : ""}" title="Cards in progress${lim ? ` (team limit ${lim} per person)` : ""}">${l.key === "nobody" ? `${cards.length} to take` : `${doing} in progress${lim ? ` / ${lim}` : ""}`}</div>
        ${over.length ? `<div class="meta warn">over the limit in ${esc(over.join(", "))}</div>` : ""}</div></div>` +
      v.columns.map(col => `<section class="bcol lcell" data-col="${col.key}" data-lane="${esc(l.key)}">
        <div class="bcards">${cards.filter(c => c.col === col.key).map(boardCard).join("")}</div></section>`).join("");
  }).join("");
  return `<div class="lanes">${head}${rows}</div>
    <div class="meta" style="margin-top:6px">Drop a team card in someone's lane to give it to them, in “Nobody yet” to give it back.${v.hidden_done && !S.boardAllDone ? ` <a class="link" data-bshowdone="1">Show ${v.hidden_done} older done</a>` : ""}</div>`;
}

function boardDnD() {
  let dragId = null;
  $$(".bcard").forEach(el => {
    el.ondragstart = e => { dragId = el.dataset.card; el.classList.add("dragging"); e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", dragId); };
    el.ondragend = () => { el.classList.remove("dragging"); $$(".bcol").forEach(c => c.classList.remove("drop")); };
    el.onkeydown = e => { if (e.key === "Enter") openCard(el.dataset.card); };
  });
  $$(".bcol").forEach(col => {
    col.ondragover = e => { e.preventDefault(); col.classList.add("drop"); };
    col.ondragleave = e => { if (!col.contains(e.relatedTarget)) col.classList.remove("drop"); };
    col.ondrop = async e => {
      e.preventDefault(); col.classList.remove("drop");
      const id = dragId || e.dataTransfer.getData("text/plain"); if (!id) return;
      const after = [...col.querySelectorAll(".bcard:not(.dragging)")].find(c => e.clientY < c.getBoundingClientRect().top + c.offsetHeight / 2);
      const body = {col: col.dataset.col, before: after?.dataset.card || null};
      const lane = col.dataset.lane;
      const c = boardData.columns.flatMap(x => x.cards).find(x => x.id === id);
      if (lane && c) {                               // dropped in a lane: maybe a new owner
        const now = c.mine ? "me" : c.team && !c.assignee ? "nobody" : c.assignee?.id;
        if (lane !== now) {
          if (!c.team && lane !== "me") { toast("Personal cards are only yours: put it on the team board first (open the card)"); return viewBoard(); }
          body.assign = true;
          body.assignee = lane === "nobody" ? null : lane === "me" ? null : boardData.people.find(p => p.id === lane);
          if (lane === "me") { try { await postAsk(`/api/board/cards/${encodeURIComponent(id)}/claim`, {}); } catch (err) { toast(err.message); return viewBoard(); } delete body.assign; delete body.assignee; }
        }
      }
      try { await postAsk(`/api/board/cards/${encodeURIComponent(id)}/move`, body); }
      catch (err) { toast(err.message); }
      viewBoard();
    };
  });
}

async function openCard(id) {
  const c = boardData?.columns.flatMap(x => x.cards).find(x => x.id === id);
  if (!c) return;
  const projOpts = `<option value="">No project</option>` + boardData.projects.map(p => `<option value="${esc(p)}" ${p === c.root ? "selected" : ""}>${esc(pname(p))}</option>`).join("");
  const tp = c.root ? boardData.team_projects?.[c.root] : null;
  const res = await ask({title: c.team ? "Team card" : "Card", ok: "Save", html: `
    <label class="f">Title</label><input id="cTitle" value="${esc(c.title)}" style="width:100%">
    <label class="f">Notes</label><textarea id="cNotes" rows="4" style="width:100%">${esc(c.notes || "")}</textarea>
    <label class="f">Project</label><select id="cRoot" ${c.team ? "disabled title='A team card stays in its project'" : ""}>${projOpts}</select>
    <label class="f">Column</label><select id="cCol">${boardData.columns.map(x => `<option value="${x.key}" ${x.key === c.col ? "selected" : ""}>${esc(x.label)}</option>`).join("")}</select>
    ${c.team || tp?.shareable ? `<label class="check"><input type="checkbox" id="cTeam" ${c.team ? "checked" : ""}><span>On the team board <span class="meta">(the people of the project see it: title, notes, column, who has it. Never conversations or costs)</span></span></label>` : ""}
    ${c.team ? `<p class="meta">${c.assignee ? `${avatar(c.assignee, c.mine ? "me" : "")} ${c.mine ? "<b>You</b> have it" : `<b>${esc(c.assignee.name)}</b> has it`}` : "Nobody has taken it yet."}
      ${!c.assignee || !c.mine ? `<button type="button" class="small" id="cClaim">I'll take it</button>` : `<button type="button" class="small" id="cUnclaim">Give it back</button>`}
      ${c.author ? `<br>Created by ${esc(c.author.name)}${c.updated_by ? ` · last change by ${esc(c.updated_by.name)} ${ago(c.updated_at)}` : ""}` : ""}</p>` : ""}
    ${c.source ? `<p class="meta">Came from the session <a class="link" href="#/session/${esc(c.source.session_id)}">${esc(c.source.title)}</a>.</p>` : ""}
    ${c.sessions.length ? `<p class="meta">Your sessions on it: ${c.sessions.map(s => `<a class="link" href="#/session/${esc(s.session_id)}">${s.live ? "● " : ""}${esc(s.title)}</a>`).join(" · ")}</p>` : ""}
    ${c.team_sessions?.length ? `<p class="meta">The team's sessions on it: ${c.team_sessions.map(s => esc((s.title || s.session_id.slice(0, 8)) + (s.author ? ` (${s.author})` : ""))).join(" · ")}</p>` : ""}
    ${c.missing_sessions ? `<p class="meta">${plural(c.missing_sessions, "session was", "sessions were")} started but ${c.missing_sessions === 1 ? "has" : "have"} no messages yet.</p>` : ""}
    <p><button type="button" class="danger small" id="cDel">Delete card</button></p>`,
    onOpen: () => {
      $("#cDel").onclick = async () => {
        if (!confirm(c.team ? "Delete this card for the whole team? Its sessions are not touched." : "Delete this card? Its sessions are not touched.")) return;
        await post(`/api/board/cards/${encodeURIComponent(id)}/delete`, {}); $("#askDlg").close(); viewBoard(); };
      const claim = async take => { try { await postAsk(`/api/board/cards/${encodeURIComponent(id)}/claim`, {take}); $("#askDlg").close(); viewBoard(); } catch (e) { toast(e.message); } };
      if ($("#cClaim")) $("#cClaim").onclick = () => claim(true);
      if ($("#cUnclaim")) $("#cUnclaim").onclick = () => claim(false);
    },
    collect: () => ({title: $("#cTitle").value, notes: $("#cNotes").value, root: $("#cRoot").value, col: $("#cCol").value,
                     team: $("#cTeam") ? $("#cTeam").checked : null})});
  if (!res) return;
  if (c.team && res.team === false && !confirm("Take it off the team board? It is deleted for the others; you keep it as a personal card.")) return;
  try {
    const body = {title: res.title, notes: res.notes};
    if (!c.team) Object.assign(body, {root: res.root || null, clear_root: !res.root});
    if (res.team !== null && res.team !== c.team) body.team = res.team;
    const it = await post(`/api/board/cards/${encodeURIComponent(id)}`, body);
    if (res.col !== c.col) await postAsk(`/api/board/cards/${encodeURIComponent(it.id)}/move`, {col: res.col});
  } catch (e) { toast(e.message); }
  viewBoard();
}

async function newCard(col) {
  const projOpts = `<option value="">No project</option>` + (boardData?.projects || []).map(p => `<option value="${esc(p)}" ${p === S.boardProject ? "selected" : ""}>${esc(pname(p))}</option>`).join("");
  const teamBox = () => {
    const tp = boardData?.team_projects?.[$("#cRoot").value];
    $("#cTeamRow").innerHTML = tp?.shareable ? `<label class="check"><input type="checkbox" id="cTeam" ${tp.default_team ? "checked" : ""}><span>On the team board <span class="meta">(the people of the project see it)</span></span></label>` : "";
  };
  const res = await ask({title: "New card", ok: "Add", html: `
    <label class="f">Title</label><input id="cTitle" style="width:100%" placeholder="e.g. Migrate the database">
    <label class="f">Notes (optional)</label><textarea id="cNotes" rows="3" style="width:100%"></textarea>
    <label class="f">Project</label><select id="cRoot">${projOpts}</select>
    <div id="cTeamRow"></div>`,
    onOpen: () => { $("#cTitle").focus(); teamBox(); $("#cRoot").onchange = teamBox; },
    collect: () => ({title: $("#cTitle").value, notes: $("#cNotes").value, root: $("#cRoot").value, team: $("#cTeam") ? $("#cTeam").checked : false})});
  if (!res) return;
  try { await post("/api/board/cards", {...res, root: res.root || null, col}); } catch (e) { return toast(e.message); }
  viewBoard();
}

async function startCard(id, el) {
  const done = busy(el, "…");
  try {
    const d = await api(`/api/board/cards/${encodeURIComponent(id)}/start`);
    if (d.taken_by && !confirm(`${d.taken_by} has taken this card. Start a session on it anyway?`)) return;
    if (d.wip && !confirm(d.wip + " (Start anyway?)")) return;
    await openNew({...d, intro: `▶ Start the card <b>${esc(d.name)}</b>: the first message has the task and the context of its previous sessions. You can edit it. The card moves to <i>In progress</i>${d.taken_by ? "" : " and, if it is a team card nobody has, becomes yours"}.`});
  } catch (e) { toast(e.message); }
  finally { done(); }
}

document.addEventListener("click", async e => {
  const el = e.target.closest("[data-btab],[data-bgroup],[data-bnew],[data-bstart],[data-bclaim],[data-bmove],[data-baccept],[data-bdismiss],[data-bshowdone],.bcard");
  if (!el || !el.closest(".board-page, .tasks-page")) return;
  if (el.dataset.btab) { S.boardTab = el.dataset.btab; return viewBoard(); }
  if (el.dataset.bgroup) { S.boardGroup = el.dataset.bgroup; localStorage.setItem("quirebook.boardGroup", S.boardGroup); return viewBoard(); }
  if (el.dataset.bnew) return newCard(el.dataset.bnew);
  if (el.dataset.bstart) { e.stopPropagation(); return startCard(el.dataset.bstart, el); }
  if (el.dataset.bshowdone) { S.boardAllDone = true; return viewBoard(); }
  try {
    if (el.dataset.bclaim) { e.stopPropagation(); if (await postAsk(`/api/board/cards/${encodeURIComponent(el.dataset.bclaim)}/claim`, {})) toast("It's yours: the team will see it"); return viewBoard(); }
    if (el.dataset.bmove) { e.stopPropagation(); await postAsk(`/api/board/cards/${encodeURIComponent(el.dataset.bmove)}/move`, {col: el.dataset.col}); return viewBoard(); }
    if (el.dataset.baccept) { await post("/api/board/proposals/accept", {session_id: el.dataset.sid, key: el.dataset.baccept, col: el.dataset.col}); toast(`Added to ${label(el.dataset.col)}`); return viewBoard(); }
    if (el.dataset.bdismiss) { await post("/api/board/proposals/dismiss", {session_id: el.dataset.sid, key: el.dataset.bdismiss}); return viewBoard(); }
  } catch (err) { return toast(err.message); }
  if (el.classList.contains("bcard") && !e.target.closest("a,button")) openCard(el.dataset.card);
});

// ============================================================ TEAM SETTINGS and PUBLISHING
async function approvePush(root) {
  let t; try { t = await api(`/api/project/push-target?root=${encodeURIComponent(root)}`); } catch (e) { return toast(e.message); }
  if (!t.url) return;
  const vis = {public: `<div class="box danger"><b>This repository is public</b>: anyone can read the cards (titles, goals, summaries, open steps).</div>`,
               private: `<p class="meta">The repository is <b>private</b>: only people with access to it see the cards.</p>`,
               unknown: `<p class="meta">Quirebook cannot tell whether this repository is public: check who can read it.</p>`}[t.visibility];
  const ok = await ask({title: "Send the cards to the team?", ok: "Send and keep syncing", danger: t.visibility === "public",
    html: `<p>The cards you publish go to the branch <code>quirebook</code> of <code>${esc(t.url)}</code>, the project's own remote. Never the code, the conversations or your notes.</p>${vis}
           <p class="meta">You confirm this once per project (and again if its remote changes). Until then everything stays on this machine. “stop sending” withdraws it.</p>`});
  if (!ok) return toast("Not sent: the cards stay on this machine");
  try { const r = await post("/api/project/sync", {root, approve: true}); toast(r.ok ? "Sent: the team will see the cards" : `Sync failed: ${r.error}`); }
  catch (e) { toast(e.message); }
  refreshCurrent();
}

function syncLine(sy, root) {
  if (sy.storage === "folder") return `<div class="meta">Cards in <code>.quirebook/</code>: commit and push them with git to share them.</div>`;
  const when = sy.at ? `synced ${ago(sy.at)}` : "not synced yet";
  const pending = sy.ahead ? ` · ${sy.ahead} change${sy.ahead > 1 ? "s" : ""} to send` : "";
  return `<div class="row meta" style="gap:8px;margin:4px 0">
      <span>Cards on the git branch <code>quirebook</code>${sy.remote ? ` (${esc(sy.remote)})` : " · no remote: only on this machine"} · ${sy.running ? "syncing…" : esc(when)}${pending}${sy.mode === "manual" ? " · manual sync" : ""}</span>
      ${sy.remote ? `<button class="small" data-act="share-sync" data-root="${esc(root)}">Sync now</button>` : ""}
      ${sy.push?.approved ? `<a class="link" data-act="share-revoke" data-root="${esc(root)}" title="The next sync will ask again before sending">stop sending</a>` : ""}</div>
    ${sy.needs_approval || (sy.ahead && sy.push && sy.push.url && !sy.push.approved) ? `<div class="box info row" style="margin:4px 0">
      <span>Cards ready to send to <code>${esc(sy.push?.url || sy.remote_url || "")}</code>: nothing has left this machine yet.</span>
      <span class="spacer"></span><button class="small primary" data-act="share-approve" data-root="${esc(root)}">Review and send…</button></div>` : ""}
    ${sy.error ? `<div class="box danger" style="margin:4px 0">Sync failed: ${esc(sy.error)}<br><span class="meta">Your cards are saved on the local branch and will be sent at the next sync.</span></div>` : ""}`;
}

function teamSettingsBox(k, root) {
  if (!k.initialised) return "";
  const t = k.settings;
  const pol = {off: "Off: nothing is shared", review: "Review: only the sessions you publish", auto: "Automatic: every session"};
  return `<details class="team-settings" ${S.teamOpen ? "open" : ""}><summary><b>Team rules</b> <span class="meta">· saved in <code>.quirebook/project.json</code>, the team can change them</span></summary>
    <div class="grid2" style="margin-top:8px">
      <label class="f">Sharing (project rule)<select data-team="share_policy" data-root="${esc(root)}">${Object.entries(pol).map(([v, l]) => `<option value="${v}" ${t.share_policy === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
      <label class="f">For me <span class="meta">(only on this machine; stricter, never looser)</span><select data-team="personal" data-root="${esc(root)}">
        <option value="">Follow the project rule</option>${["review", "off"].map(v => `<option value="${v}" ${k.personal === v ? "selected" : ""}>${pol[v]}</option>`).join("")}</select></label>
    </div>
    <label class="f">Where the cards live<select data-team="storage" data-root="${esc(root)}">
      <option value="branch" ${t.storage === "branch" ? "selected" : ""}>Git branch “quirebook”: Quirebook syncs it, the code stays clean</option>
      <option value="folder" ${t.storage === "folder" ? "selected" : ""}>Folder .quirebook/ in the code: you commit and push</option></select></label>
    <label class="check"><input type="checkbox" data-team="sync_mode" data-root="${esc(root)}" ${k.sync?.mode !== "manual" ? "checked" : ""}><span>Sync automatically <span class="meta">(yours, all projects: fetch and push the branch by itself)</span></span></label>
    <label class="f">Team board: cards in progress per person <span class="meta">(0 = no limit; going over it is asked, never blocked)</span>
      <input type="number" min="0" max="50" style="width:80px" data-team="wip_limit" data-root="${esc(root)}" value="${esc(t.wip_limit ?? 3)}"></label>
    <label class="check"><input type="checkbox" data-team="show_costs" data-root="${esc(root)}" ${t.show_costs ? "checked" : ""}><span>Show cost and tokens on the cards and per person</span></label>
    <label class="check"><input type="checkbox" data-team="allow_transcripts" data-root="${esc(root)}" ${t.allow_transcripts ? "checked" : ""}><span>Allow sharing whole conversations on request <span class="meta">(not available yet: no effect for now)</span></span></label>
    <div class="meta">Now in effect for you: <b>${esc(k.effective)}</b>.</div></details>`;
}

async function previewPublish(sid) {
  let p; try { p = await api(`/api/sessions/${encodeURIComponent(sid)}/card`); } catch (e) { return toast(e.message); }
  const c = p.card, li = xs => xs?.length ? `<ul>${xs.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : `<span class="meta">none</span>`;
  const html = `<p class="meta">This is exactly what the team will see: anyone who can read the project's git remote. Never the conversation, your notes or paths outside the project.
      Check it for anything private: once sent, it stays in the git history even if you stop sharing later.</p>
    <dl class="kv">
      <dt>Title</dt><dd>${esc(c.title)}</dd><dt>Author</dt><dd>${esc(c.author || "(git user.name not set)")}</dd>
      <dt>Status</dt><dd>${esc(label(c.status))}</dd><dt>Goal</dt><dd>${esc(c.goal || "")}</dd>
      <dt>Summary</dt><dd>${esc(c.summary || "")}</dd><dt>Outcome</dt><dd>${esc(c.outcome || "")}</dd>
      <dt>Open steps</dt><dd>${li(c.open_steps)}</dd><dt>Open questions</dt><dd>${li(c.open_questions)}</dd>
      <dt>Files</dt><dd class="mono">${c.files?.length ? esc(c.files.slice(0, 20).join(", ")) + (c.files.length > 20 ? ` … +${c.files.length - 20}` : "") : "none"}</dd>
      <dt>Cost</dt><dd>${c.cost_usd !== undefined ? fmtUsd(c.cost_usd) : `<span class="meta">hidden (team rule)</span>`}</dd>
    </dl>
    ${/\[redacted\]/.test(JSON.stringify(c)) ? `<div class="box info">Some text looked like a secret and was replaced with [redacted].</div>` : ""}
    ${p.policy === "off" ? `<div class="box danger">Sharing is off for this project.</div>` : ""}`;
  const ok = await ask({title: p.published ? "Shared with the team" : "Share with the team?", ok: p.published ? "Stop sharing" : "Publish", html});
  if (!ok) return;
  try {
    var r = await post(`/api/sessions/${encodeURIComponent(sid)}/publish`, {published: !p.published});
    toast(p.published ? "No longer shared: the card was removed"
      : p.storage === "folder" ? "Published: commit and push .quirebook/ to share it" : "Published: the team sees it after the sync (a few seconds)");
    if (!p.published && r?.push?.url && !r.push.approved) await approvePush(r.push.root);
  } catch (e) { return toast(e.message); }
  refreshCurrent();
}

document.addEventListener("change", async e => {
  const el = e.target.closest("[data-team]"); if (!el) return;
  const key = el.dataset.team, body = {root: el.dataset.root};
  body[key] = key === "sync_mode" ? (el.checked ? "auto" : "manual") : el.type === "checkbox" ? el.checked
    : el.type === "number" ? parseInt(el.value || "0", 10) : el.value;
  try { await post("/api/project/team", body); toast("Team rules saved"); } catch (err) { toast(err.message); }
  S.teamOpen = true; refreshCurrent();
});

// ============================================================ NEW PROJECT
let initTpls = {}, initTimer, lastInit = null;
async function openInit(dir) {
  initTpls = await api("/api/project-templates");
  $("#iTpl").innerHTML = Object.values(initTpls).map(t => `<option value="${esc(t.name)}">${esc(t.name)}${t.origin === "user" ? " (yours)" : t.origin === "team" ? " (team)" : ""}</option>`).join("");
  $("#iDir").value = dir; $("#iName").value = ""; $("#iDesc").value = ""; $("#iGit").checked = true;
  $("#iOut").innerHTML = ""; $("#iFoot").hidden = false; lastInit = null;
  $("#initDlg").showModal(); previewInit();
}
const initBody = dry => ({target: $("#iDir").value.trim(), name: $("#iName").value.trim() || null, template: $("#iTpl").value,
  description: $("#iDesc").value.trim(), git: $("#iGit").checked, dry_run: dry});
async function previewInit() {
  const t = initTpls[$("#iTpl").value]; $("#iTplDesc").textContent = t ? t.description : "";
  if (!$("#iDir").value.trim()) { $("#iPlan").innerHTML = `<span class="meta">Specify a folder.</span>`; $("#iCreate").disabled = true; return; }
  try {
    const p = await post("/api/projects/init", initBody(true));
    const mark = {crea: "+", completa: "~", salta: "·"};
    $("#iPlan").innerHTML = p.steps.map(s => `${mark[s.action]} ${esc(s.action)} <b>${esc(s.path.startsWith("/") ? "folder" : s.path)}</b> — ${esc(s.detail)}`).join("<br>");
    $("#iCreate").disabled = !p.steps.some(s => s.action !== "skip");
  } catch (e) { $("#iPlan").innerHTML = `<span style="color:var(--danger)">${esc(e.message)}</span>`; $("#iCreate").disabled = true; }
}
["#iDir", "#iName", "#iDesc"].forEach(s => $(s).addEventListener("input", () => { clearTimeout(initTimer); initTimer = setTimeout(previewInit, 350); }));
["#iTpl", "#iGit"].forEach(s => $(s).addEventListener("change", previewInit));
$("#iCancel").onclick = () => $("#initDlg").close();
$("#iCreate").onclick = async e => {
  const done = busy(e.currentTarget, "Creating…");
  try {
    lastInit = await post("/api/projects/init", initBody(false));
    $("#iFoot").hidden = true;
    $("#iOut").innerHTML = `<div class="box info"><b>Project «${esc(lastInit.name)}» ready.</b> Do you want to open the first session right away? Claude will read CLAUDE.md and propose a plan.
      <div class="row" style="margin-top:10px"><button class="primary" data-initstart="web">▶ Open here</button>
      ${S.caps.terminal ? `<button data-initstart="terminal">In the terminal</button>` : ""}
      <button data-initstart="edit">Edit the first message…</button>
      <button class="ghost" data-initstart="later">Later</button></div></div>`;
  } catch (err) { $("#iOut").innerHTML = `<div class="box danger">${esc(err.message)}</div>`; }
  finally { done(); }
};
document.addEventListener("click", async e => {
  const b = e.target.closest("[data-initstart]"); if (!b || !lastInit) return;
  const how = b.dataset.initstart, p = lastInit;
  $("#initDlg").close();
  const session = {cwd: p.target, name: `${p.name} – start`, prompt: p.first_prompt};
  if (how === "later") return go(`#/project/${encodeURIComponent(p.target)}`);
  if (how === "edit") { $("#nCwd").value = p.target; await openNew(); $("#nName").value = session.name; $("#nPrompt").value = session.prompt; $("#nPrompt").rows = 10; return; }
  try {
    const r = await post("/api/new", {...session, mode: how, ...guessTermSize()});
    if (how === "web") go(`#/term/${r.tid}`); else { toast("Opened in a new terminal"); go(`#/project/${encodeURIComponent(p.target)}`); }
  } catch (err) { toast(err.message); }
});

// ============================================================ NEW SESSION
let handoffParent = null, handoffRemote = null, handoffWork = null, templates = {};
async function openNew(draft = null) {
  const [projs, tpls] = await Promise.all([api("/api/projects"), api("/api/templates")]);
  templates = tpls; handoffParent = draft?.parent_id || null; handoffRemote = draft?.parent_remote || null;
  handoffWork = draft?.work_item || null;
  $("#cwds").innerHTML = projs.map(p => `<option value="${esc(p.cwd)}">`).join("");
  $("#nTpl").innerHTML = `<option value="">No template</option>` + Object.keys(tpls).map(k => `<option>${esc(k)}</option>`).join("");
  $("#nParent").hidden = !draft; $("#nCloseWrap").hidden = !draft?.parent_id; $("#nClose").checked = false;
  if (draft) {
    $("#nParent").innerHTML = draft.intro || `↪ Continue from <b>${esc(draft.parent_title)}</b>: the first message contains its summary, the steps still open and your notes. You can edit it.${draft.stale ? "<br>The summary doesn't include the latest messages: if needed, update it first." : ""}`;
    $("#nCwd").value = draft.cwd; $("#nName").value = draft.name; $("#nPrompt").value = draft.prompt; $("#nSys").value = ""; $("#nModel").value = "";
  } else if ($("#nPrompt").value.startsWith("Continuo un lavoro")) { $("#nName").value = $("#nPrompt").value = ""; }
  if (!$("#nCwd").value && projs[0]) $("#nCwd").value = projs[0].cwd;
  $("#nPrompt").rows = draft ? 14 : 5;
  $("#nTerm").hidden = !S.caps.terminal;
  $("#nCmd").className = "";
  $("#nOut").innerHTML = "";
  $("#newDlg").showModal();
}
$("#nTpl").onchange = e => { const t = templates[e.target.value]; if (!t) return;
  $("#nCwd").value = t.cwd || $("#nCwd").value; $("#nName").value = t.name || ""; $("#nPrompt").value = t.prompt || "";
  $("#nSys").value = t.append_system_prompt || ""; $("#nModel").value = t.model || ""; };
const newBody = mode => ({cwd: $("#nCwd").value.trim(), name: $("#nName").value.trim() || null, prompt: $("#nPrompt").value.trim() || null,
  append_system_prompt: $("#nSys").value.trim() || null, model: $("#nModel").value.trim() || null, mode,
  parent_id: handoffParent, parent_remote: handoffRemote, work_item: handoffWork, close_parent: $("#nClose").checked && !!handoffParent});
async function createNew(mode, btn) {
  const done = busy(btn, "…");
  try {
    const r = await post("/api/new", {...newBody(mode), ...guessTermSize()});
    if (handoffWork && route().view === "tasks" && mode !== "web") setTimeout(viewBoard, 300);
    if (mode === "web") { $("#newDlg").close(); return go(`#/term/${r.tid}`); }
    if (mode === "terminal") { $("#newDlg").close(); toast("Session opened in a new terminal"); setTimeout(refreshCurrent, 4000); return; }
    const cmd = r.command || r.resume_command;
    if (mode === "command") copy(cmd);
    $("#nOut").innerHTML = `<label class="f">${mode === "bg" ? "Started in the background. To open it:" : "Command copied to the clipboard:"}</label>
      <div class="cmd"><code>${esc(cmd)}</code><button class="small" data-copy="${esc(cmd)}">Copy</button></div>
      ${r.output ? `<pre class="files">${esc(r.output)}</pre>` : ""}`;
    if (mode === "bg") setTimeout(refreshCurrent, 3000);
  } catch (e) { $("#nOut").innerHTML = `<div class="box danger">${esc(e.message)}</div>`; }
  finally { done(); }
}
$("#nCmd").onclick = e => createNew("command", e.currentTarget);
$("#nBg").onclick = e => createNew("bg", e.currentTarget);
$("#nTerm").onclick = e => createNew("terminal", e.currentTarget);
$("#nWeb").onclick = e => createNew("web", e.currentTarget);
$("#nCancel").onclick = () => $("#newDlg").close();
$("#nSaveTpl").onclick = async () => {
  $("#newDlg").close();
  const key = await ask({title: "Save as template", ok: "Save", input: {label: "Template name", value: ""}});
  $("#newDlg").showModal();
  if (!key) return;
  const b = newBody(); ["mode", "parent_id", "parent_remote", "work_item", "close_parent"].forEach(k => delete b[k]);
  templates = await post("/api/templates", {key, ...b}); toast(`Template «${key}» saved`);
  $("#nTpl").innerHTML = `<option value="">No template</option>` + Object.keys(templates).map(k => `<option ${k === key ? "selected" : ""}>${esc(k)}</option>`).join("");
};
$("#newBtn").onclick = () => openNew();

// ============================================================ GLOBAL EVENTS
document.addEventListener("click", e => {
  const el = e.target;
  const c = el.closest("[data-copy]"); if (c) return copy(c.dataset.copy);
  const m = el.closest('[data-act="menu"]');
  if (m) { const pop = m.nextElementSibling; const was = pop.hidden; closeMenus(); pop.hidden = !was; return; }
  if (!el.closest(".menu")) closeMenus();
  const a = el.closest("[data-act]");
  if (a) { e.preventDefault(); closeMenus(); return act(a.dataset.act, {...a.dataset, el: a}); }
  const g = el.closest("[data-go]"); if (g) return go(g.dataset.go);
  const t = el.closest("[data-tab]"); if (t) return showTab(t.dataset.tab);
  const j = el.closest("[data-jump]"); if (j) return jumpToPrompt(+j.dataset.jump);
  const ft = el.closest("[data-fulltext]");
  if (ft) { const b = timelineBlocks(timelineCache.events).find(x => x.kind === "prompt" && x.n === +ft.dataset.fulltext);
            if (b) { ft.parentElement.classList.add("expanded"); ft.parentElement.textContent = b.text; } return; }
  if (el.closest("[data-conv-new]")) return followConversation(true);
  const more = el.closest("[data-more]"); if (more) return renderTimeline(timelineCache.events, +more.dataset.more);
});
document.addEventListener("change", async e => {
  const it = e.target.closest("[data-item]");
  if (it) {
    try { await post(`/api/sessions/${it.dataset.sid}/items/${it.dataset.item}`, {done: it.checked});
          it.closest(".check").classList.toggle("done", it.checked); refreshBadge(); }
    catch (err) { it.checked = !it.checked; toast(err.message); }
    return;
  }
  const ss = e.target.closest("[data-setstatus]");
  if (ss) { try { await post(`/api/sessions/${ss.dataset.setstatus}/status`, {status: ss.value || null}); toast("Status updated"); refreshCurrent(); } catch (err) { toast(err.message); } return; }
  const f = e.target.closest("[data-filter]");
  if (f) { S.filters[f.dataset.filter] = f.type === "checkbox" ? f.checked : f.value; renderList(route().arg); }
});
document.addEventListener("keydown", e => {
  const n = e.target.closest?.("[data-note]");
  if (n && e.key === "Enter") { post(`/api/sessions/${n.dataset.note}/note`, {note: n.value}).then(() => toast("Note saved")).catch(err => toast(err.message)); return; }
  const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName) || $("dialog[open]") || route().view === "term";
  if (e.key === "/" && !typing) { e.preventDefault(); $("#q").focus(); }
  if (e.key === "Escape") closeMenus();
});
let qTimer;
$("#q").addEventListener("input", () => {
  clearTimeout(qTimer);
  qTimer = setTimeout(async () => {
    S.q = $("#q").value.trim();
    const r = route();
    const listHidden = r.view === "session" && matchMedia("(max-width: 1000px)").matches;   // only the detail is shown
    if ((r.view !== "sessions" && r.view !== "session") || listHidden) go("#/sessions");
    else renderList(r.arg);
  }, 200);
});

// The conversation you are reading follows the session: every 5 s a cheap check (file
// size and time); only when it changed is the conversation reloaded. Your place is kept:
// with newest first the new exchange appears above without moving what you are reading.
// If you opened something (tools, a long prompt) a "new messages" bar appears instead.
let following = false;
async function followConversation(force = false) {
  const cur = S.current;
  if (following || route().view !== "session" || !cur || S.tab !== "conv" || timelineCache.id !== cur.session_id) return;
  if (!force && (document.hidden || $("dialog[open]") || !$$(".menu-pop").every(m => m.hidden))) return;
  following = true;
  try {
    const stamp = await api(`/api/sessions/${cur.session_id}/stamp`);
    const old = timelineCache.stamp;
    if (!force && old && stamp.mtime === old.mtime && stamp.size === old.size) return;
    const body = $("#tabBody");
    if (!force && body && body.querySelector("details.tools[open], .expanded")) {
      if (!$("#convNew")) body.insertAdjacentHTML("afterbegin", `<div class="box" id="convNew" style="text-align:center">
        The session went on. <button class="small" data-conv-new>Show the new messages</button></div>`);
      return;
    }
    const events = await api(`/api/sessions/${cur.session_id}/timeline`);
    if (S.current?.session_id !== cur.session_id || S.tab !== "conv") return;
    const det = $("#detail"), b = $("#tabBody");
    const before = b.scrollHeight, top = det.scrollTop;
    const atStart = b.getBoundingClientRect().top >= det.getBoundingClientRect().top - 40;
    timelineCache = {id: cur.session_id, events, stamp};
    renderTimeline(events, timelineLimit);
    if (convNewest() && !atStart && !force) det.scrollTop = top + (b.scrollHeight - before);
  } catch (e) { /* server down: retry on the next round */ }
  finally { following = false; }
}
setInterval(followConversation, 5000);

// automatic refresh: every 30 s, only if the page is visible and you're not typing
setInterval(async () => {
  if (document.hidden || $("dialog[open]") || !$$(".menu-pop").every(m => m.hidden)
      || (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)
          && !["checkbox", "radio"].includes(document.activeElement.type))) return;
  const r = route();
  try {
    if (r.view === "sessions" || r.view === "session") { await loadSessions(); renderFilters(); renderList(r.arg); }
    else if (r.view === "home" || r.view === "tasks") await render();
    refreshBadge(); refreshUsageChip(); if (r.view !== "term") refreshTermNav();
  } catch (e) { /* server down: retry on the next round */ }
}, 30000);

function showAccess(acc) {
  S.readOnly = !!acc && acc.scope === "read" && !acc.local;     // cannot open terminals
  const bar = $("#roBar");
  if (!acc || acc.scope !== "read" || acc.local) { bar.hidden = true; return; }
  bar.hidden = false;
  bar.innerHTML = acc.downgraded
    ? `Read only: this connection is not encrypted, so this device cannot run or change anything here. <a class="link" href="#/machines">Details</a>`
    : `Read only: this device (${esc(acc.device?.name || "browser")}) was signed in to read. <a class="link" data-act="sign-out">Sign out</a> and in again to run.`;
}

// Sign-in requests from other devices: a notice on every page of this machine's own browser.
async function checkRequests() {
  if (!S.me || !S.me.remote_mode || !S.me.access.local) return;
  let rs = [];
  try { rs = await api("/api/remote-access/requests"); } catch (e) { return; }
  const bar = $("#reqBar"), key = rs.map(r => r.id).join(",");
  bar.hidden = !rs.length;
  bar.innerHTML = rs.map(r => `<b>${esc(r.name)}</b> (${esc(r.agent)}) wants to sign in · code <b class="mono">${esc(r.code)}</b>`).join("<br>")
    + (rs.length ? ` · <a class="link" href="#/machines">Review</a>` : "");
  if (S.reqSeen !== null && S.reqSeen !== undefined && key !== S.reqSeen && route().view === "machines" && !$("dialog[open]")) render();
  S.reqSeen = key;
}
setInterval(() => { if (!document.hidden) checkRequests(); }, 3000);

(async () => {
  try { S.caps = await api("/api/capabilities"); } catch (e) {}
  try { S.me = await api("/api/machine"); showAccess(S.me.access); checkRequests(); } catch (e) {}
  await render(); refreshBadge(); refreshUsageChip(); refreshTermNav();
})();
