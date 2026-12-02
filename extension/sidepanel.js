// Side panel: find the chess.com game in the active tab, ask the local
// server to review it, and show the report. The server only finds finished
// games (it reads the public archive), so nothing works during a live game.
// Two more views: the blind-spot profile, and puzzles from the player's own
// mistakes with spaced repetition.

const SERVER = "http://127.0.0.1:8000";
const GAME_URL_RE = /chess\.com\/(?:analysis\/)?game\/(?:live\/|daily\/)?(\d{5,})/;

const $ = (id) => document.getElementById(id);
const statusEl = $("status");
const reportEl = $("report");

const I = globalThis.ChessCoachI18n;
let username = "";
let lang = I.detect();
const t = (key, vars) => I.t(lang, key, vars);
let currentGameId = null;
let busy = false;
let picked = null;      // a game opened from the home list (not from the tab)
let detected = "";      // who is signed in to chess.com, read by the content script
let welcomeTyping = false; // "Not me": type a name instead
let homeN = 25;         // how many games the home lists
let homeTimer = null;
let homeSpot = null;
let pzFirst = null;     // a puzzle to open first (the home's spotlight)

function show(html) {
  const back = picked ? `<button class="back" type="button" data-home="back"><span class="arr">←</span> ${escapeHtml(t("home_back"))}</button>` : "";
  statusEl.innerHTML = back + (html ? `<div class="card">${html}</div>` : "");
}

function showReport(url) {
  show("");
  reportEl.src = SERVER + url + (url.includes("?") ? "" : `?lang=${lang}`);
  reportEl.hidden = false;
}

function hideReport() {
  reportEl.hidden = true;
  reportEl.removeAttribute("src");
}

async function activeGameId() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const match = tab?.url?.match(GAME_URL_RE);
  return match ? match[1] : null;
}

async function refresh(force = false) {
  if (busy) return;
  const gameId = (await activeGameId()) || picked;
  if (!force && gameId && gameId === currentGameId && !reportEl.hidden) return;
  // The home is already up: a tab switch to a page without a game leaves it as it is.
  if (!force && !gameId && currentGameId === null && statusEl.querySelector(".home, .welcome")) return;
  currentGameId = gameId;
  hideReport();

  if (!username) return renderWelcome();
  if (!gameId) return loadHome();
  stopHome();

  // Already reviewed? Show it right away.
  try {
    const r = await fetch(`${SERVER}/reviews/${gameId}?lang=${lang}`, { method: "HEAD" });
    if (r.ok) return showReport(`/reviews/${gameId}?lang=${lang}`);
  } catch {
    return showServerDown();
  }

  if (gameId === picked) return analyze(gameId); // picked from the list: that click was the ask

  show(`
    <p>${escapeHtml(t("game_n", { id: gameId }))}</p>
    <p class="muted">${escapeHtml(t("will_find"))}</p>
    <button id="analyze" class="btn" type="button">${escapeHtml(t("analyse"))}</button>`);
  $("analyze").addEventListener("click", () => analyze(gameId));
}

function showServerDown() {
  show(`
    <p class="error">${escapeHtml(t("server_down_title"))}</p>
    <p class="muted">${escapeHtml(t("run_in_terminal"))}</p>
    <code>.venv/Scripts/python -m coach.server</code>
    <button id="retry" class="btn" type="button">${escapeHtml(t("retry"))}</button>`);
  $("retry").addEventListener("click", () => { currentGameId = null; refresh(); });
}

async function analyze(gameId) {
  busy = true;
  const started = Date.now();
  show(`<div class="spinner" role="status" aria-label="${escapeHtml(t("analysing"))}"></div><p id="elapsed" class="muted">${escapeHtml(t("analysing_n", { n: 0 }))}</p>`);
  const timer = setInterval(() => {
    const el = $("elapsed");
    if (el) el.textContent = t("analysing_n", { n: Math.round((Date.now() - started) / 1000) });
  }, 1000);

  try {
    // The analysis runs in the background on the server; start it, then poll.
    let r = await fetch(`${SERVER}/api/reviews`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, game_id: gameId, lang }),
    });
    let body = await r.json();
    while (r.ok && body.status === "running" && currentGameId === gameId) {
      await new Promise((resolve) => setTimeout(resolve, 2000));
      r = await fetch(`${SERVER}/api/reviews/${gameId}?lang=${lang}`);
      body = await r.json();
    }
    if (currentGameId !== gameId) return; // the player went back; the server keeps analysing
    if (r.ok && body.status === "ready") {
      showReport(body.url || `/reviews/${gameId}`);
    } else if (r.status === 404) {
      show(`
        <p class="error">${escapeHtml(t("not_found_title"))}</p>
        <p class="muted">${escapeHtml(t("not_found_text"))}</p>
        <button id="retry" class="btn" type="button">${escapeHtml(t("retry"))}</button>`);
      $("retry").addEventListener("click", () => analyze(gameId));
    } else {
      show(`<p class="error">${escapeHtml(t("failed", { error: body.error || body.detail || r.statusText }))}</p>`);
    }
  } catch {
    if (currentGameId === gameId) showServerDown();
  } finally {
    clearInterval(timer);
    if (currentGameId === gameId) busy = false;
  }
}

// ---------- home: the welcome, then the player's own games ----------
// Listing is instant (the public archive); analysis takes seconds a game, so the server analyses them
// in the background, newest first, and the home polls to watch them fill in. The costliest mistake of
// the latest game sits on top as a puzzle: something to train within seconds of opening.

function stopHome() { clearTimeout(homeTimer); homeTimer = null; }

function renderWelcome(error = "") {
  stopHome();
  const me = detected && !welcomeTyping;
  statusEl.innerHTML = `<div class="welcome">
    <img class="wl-logo" src="icons/logo.png" alt="">
    <h1>${escapeHtml(t("wl_title"))}</h1>
    <p class="wl-sub">${escapeHtml(t("wl_sub"))}</p>
    ${me ? `<div class="card wl-card focus">
        <p class="muted">${escapeHtml(t("wl_is_you"))}</p>
        <p class="wl-name" dir="ltr">@${escapeHtml(detected)}</p>
        <button class="btn wl-go" type="button" data-home="me">${escapeHtml(t("wl_yes"))}</button>
        <button class="linkish" type="button" data-home="other">${escapeHtml(t("wl_not_me"))}</button></div>`
      : `<form class="card wl-card" id="wlForm">
        <label for="wlName">${escapeHtml(t("wl_label"))}</label>
        <input id="wlName" dir="ltr" autocomplete="off" spellcheck="false" required placeholder="username">
        <button class="btn wl-go" type="submit">${escapeHtml(t("wl_load"))}</button></form>`}
    ${error ? `<p class="error">${escapeHtml(error)}</p>` : ""}
    <p class="wl-fine">${escapeHtml(t("wl_fine"))}</p></div>`;
  $("wlName")?.focus();
}

async function chooseUser(name) {
  name = String(name || "").trim().replace(/^@/, "");
  if (!/^[A-Za-z0-9_-]{2,50}$/.test(name)) { welcomeTyping = true; return renderWelcome(t("wl_not_found")); }
  statusEl.innerHTML = `<div class="welcome"><div class="spinner"></div><p class="muted">${escapeHtml(t("wl_loading"))}</p></div>`;
  let r;
  try { r = await fetch(`${SERVER}/api/games/${encodeURIComponent(name)}?n=${homeN}&lang=${lang}`); } catch { return showServerDown(); }
  if (r.status === 404 || r.status === 400) { welcomeTyping = true; return renderWelcome(t("wl_not_found")); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) return show(`<p class="error">${escapeHtml(t("failed", { error: d.detail || r.statusText }))}</p>`);
  username = name;
  await chrome.storage.sync.set({ username });
  updatePuzzleBadge();
  currentGameId = null;
  renderHome(d);
}

async function loadHome() {
  stopHome();
  if (!statusEl.querySelector(".home")) statusEl.innerHTML = `<div class="home"><div class="spinner"></div></div>`;
  let r, d;
  try {
    r = await fetch(`${SERVER}/api/games/${encodeURIComponent(username)}?n=${homeN}&lang=${lang}`);
    d = await r.json().catch(() => ({}));
  } catch { return showServerDown(); }
  if (view !== "game" || picked || !reportEl.hidden || currentGameId) return; // the player moved on
  if (!r.ok) return show(`<p class="error">${escapeHtml(t("failed", { error: d.detail || r.statusText }))}</p>`);
  renderHome(d);
}

const relTime = (ts) => {
  const rtf = new Intl.RelativeTimeFormat(lang, { numeric: "auto" });
  const s = (ts * 1000 - Date.now()) / 1000;
  if (s > -3600) return rtf.format(Math.round(s / 60), "minute");
  if (s > -86400) return rtf.format(Math.round(s / 3600), "hour");
  return rtf.format(Math.round(s / 86400), "day");
};

function clockLabel(g) {
  const kind = g.time_class ? g.time_class[0].toUpperCase() + g.time_class.slice(1) : "";
  const m = /^(\d+)(?:\+(\d+))?$/.exec(g.time_control || "");
  if (!m) return kind;
  const base = +m[1] >= 60 ? String(+m[1] / 60) : `${m[1]}s`;
  return `${kind} ${base}${m[2] !== undefined ? `+${m[2]}` : ""}`;
}

function gameRow(g) {
  const mistakes = g.mistakes === undefined ? "" : g.mistakes === 0 ? t("gm_clean") : g.mistakes === 1 ? t("gm_mistake") : t("gm_mistakes", { n: g.mistakes });
  const state = g.state === "pending" ? `<span class="st pending"><i class="dot"></i>${escapeHtml(t("gm_pending"))}</span>`
    : `<span class="st ${g.mistakes === 0 ? "clean" : g.blunders ? "bad" : ""}">${g.state === "reviewed" ? "✓ " : ""}${escapeHtml(mistakes || t("gm_reviewed"))}</span>`;
  return `<li><button class="gm" type="button" data-game="${escapeHtml(g.id)}">
    <span class="res ${escapeHtml(g.outcome)}">${escapeHtml(t(`gm_${g.outcome}`))}</span>
    <span class="who"><span class="nm"><b>${escapeHtml(t("gm_vs", { name: g.opponent }))}</b>${g.opponent_rating ? ` <span class="num muted">${escapeHtml(g.opponent_rating)}</span>` : ""}</span>
      <small class="muted">${escapeHtml(relTime(g.end_time))} · ${escapeHtml(clockLabel(g))}</small></span>
    ${state}</button></li>`;
}

function renderHome(d) {
  stopHome();
  const b = d.build, running = b?.status === "running";
  const games = d.games || [];
  const pending = games.some((g) => g.state === "pending");
  homeSpot = d.spotlight;
  const spot = homeSpot;
  const spotHtml = spot
    ? `<section class="card focus spot">
        <small class="muted">${escapeHtml(t("home_spot_from", { source: spot.source, move: String(spot.move_label || "").replace(/\.+$/, "") }))}</small>
        <p class="spot-q">${escapeHtml(spot.prompt)}</p>
        <div class="spot-row"><div class="pz-board spot-board" aria-hidden="true">${boardHtml(spot).replace(/<button type="button"([^>]*)>/g, "<i$1>").replace(/<\/button>/g, "</i>")}</div>
          <button class="btn" type="button" data-home="spot">${escapeHtml(t("home_spot_go"))}</button></div></section>`
    : running || pending
      ? `<section class="card spot wait"><div class="spinner"></div><p class="muted">${escapeHtml(t("home_spot_wait"))}</p></section>` : "";
  const progress = running ? (b.total ? t("home_analysing", { done: b.done, total: b.total }) : t("home_preparing")) : "";
  const pct = running && b.total ? Math.round((b.done / b.total) * 100) : 0;
  statusEl.innerHTML = `<div class="home">${spotHtml}
    <div class="home-head"><h2>${Sg.svg("board")} ${escapeHtml(t("home_games"))}</h2>${progress ? `<span class="muted num">${escapeHtml(progress)}</span>` : ""}</div>
    ${running && b.total ? `<div class="bar"><i style="width:${pct}%"></i></div>` : ""}
    ${games.length ? `<ul class="games">${games.map(gameRow).join("")}</ul>` : `<p class="muted">${escapeHtml(t("home_empty"))}</p>`}
    ${games.length >= homeN && homeN < 50 ? `<button class="ghost more" type="button" data-home="more">${escapeHtml(t("home_more"))}</button>` : ""}
    <p class="muted small">${escapeHtml(t("home_open_page"))}</p></div>`;
  if (running) homeTimer = setTimeout(loadHome, 4000);
}

statusEl.addEventListener("click", (e) => {
  const game = e.target.closest("[data-game]")?.dataset.game;
  if (game) { picked = game; stopHome(); return refresh(true); }
  const act = e.target.closest("[data-home]")?.dataset.home;
  if (act === "back") { picked = null; currentGameId = null; busy = false; refresh(true); }
  if (act === "me") chooseUser(detected);
  if (act === "other") { welcomeTyping = true; renderWelcome(); }
  if (act === "more") { homeN = 50; loadHome(); }
  if (act === "spot" && homeSpot) { pzFirst = homeSpot; setView("puzzles"); }
});
statusEl.addEventListener("submit", (e) => {
  if (e.target.id !== "wlForm") return;
  e.preventDefault();
  chooseUser($("wlName").value);
});

function escapeHtml(s) {
  return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
}

// The panel's own words, and its direction, in the chosen language.
function applyLang() {
  document.documentElement.lang = lang;
  document.documentElement.dir = I.rtl(lang) ? "rtl" : "ltr";
  document.querySelectorAll("[data-t]").forEach((el) => { el.textContent = t(el.dataset.t); });
  $("lang").innerHTML = I.languages().map((l) => `<option value="${l.code}">${escapeHtml(l.name)}</option>`).join("");
  $("lang").value = lang;
  $("settingsBtn").title = t("settings");
  $("settingsBtn").setAttribute("aria-label", t("settings"));
}

// ---------- views: the game, the profile, puzzles ----------

let view = "game";

function setView(next) {
  view = view === next ? "game" : next; // the active button takes you back to the game
  document.body.dataset.view = view;
  $("profile").hidden = view !== "profile";
  $("puzzles").hidden = view !== "puzzles";
  $("flash").hidden = view !== "flash";
  $("flashBtn").setAttribute("aria-pressed", String(view === "flash"));
  $("profileBtn").setAttribute("aria-pressed", String(view === "profile"));
  $("puzzlesBtn").setAttribute("aria-pressed", String(view === "puzzles"));
  $("gameBtn").setAttribute("aria-pressed", String(view === "game"));
  if (view === "game") { if (reportEl.hidden) refresh(true); } else stopHome();
  if (view === "profile") loadProfile();
  if (view === "puzzles") loadPuzzles();
  if (view === "flash") loadFlash();
  else clearTimeout(fl?.timer);
}

// ---------- personal puzzles: your own mistakes, until they stick ----------

const GLYPH = { K: "♔", Q: "♕", R: "♖", B: "♗", N: "♘", P: "♙", k: "♚", q: "♛", r: "♜", b: "♝", n: "♞", p: "♟" };
const Av = globalThis.ChessCoachAvatar;
const Sg = globalThis.ChessCoachSigils;
const Pc = globalThis.ChessCoachPieces;  // BlintChess's own pieces
Sg.fill();  // the tab and settings icons, each with the gold curl
const blint = new Av.Blint(64);
document.head.insertAdjacentHTML("beforeend", `<style>${Av.CSS}</style>`);
let pz = null; // {list, i, right, tries, selected, solved, data}

async function updatePuzzleBadge() {
  if (!username) return;
  fetch(`${SERVER}/api/gear/${encodeURIComponent(username)}?lang=${lang}`).then((r) => r.json())
    .then((d) => blint.wear(d.gear.filter((g) => g.earned).map((g) => g.id))).catch(() => {});
  try {
    const r = await fetch(`${SERVER}/api/puzzles/${encodeURIComponent(username)}?lang=${lang}`);
    const d = await r.json();
    $("puzzlesBtn").innerHTML = `<img class="ti" src="icons/tiles/puzzle.png" alt="">${escapeHtml(t("puzzles"))}` + (d.due ? `<span class="n">${d.due}</span>` : "");
  } catch { /* server off: the plain label stays */ }
}

async function loadPuzzles() {
  const box = $("puzzles");
  if (!username) { box.innerHTML = `<p class="muted">${escapeHtml(t("enter_username"))}</p>`; return; }
  let d;
  try {
    d = await (await fetch(`${SERVER}/api/puzzles/${encodeURIComponent(username)}?lang=${lang}`)).json();
  } catch {
    box.innerHTML = `<p class="error">${escapeHtml(t("server_down_title"))}</p><code>.venv/Scripts/python -m coach.server</code>`;
    return;
  }
  const first = pzFirst;
  pzFirst = null;
  // Opened from the home's spotlight: that puzzle first, then the day's set.
  pz = { list: first ? [first, ...d.puzzles.filter((p) => p.id !== first.id)] : d.puzzles, i: 0, right: 0, data: d };
  if (!d.puzzles.length) return renderEmpty();
  renderPuzzle();
}

function whenText(ts) {
  const days = Math.max(1, Math.round((ts * 1000 - Date.now()) / 86400000));
  return days === 1 ? t("pz_tomorrow") : t("pz_in_days", { n: days });
}

function renderEmpty() {
  const d = pz.data;
  const text = d.total === 0 ? t("pz_none_yet") : t("pz_none_today", { when: d.next_due ? whenText(d.next_due) : t("pz_tomorrow") });
  $("puzzles").innerHTML = `<div class="pz-head"><span id="pzFace"></span><div class="bubble"><p>${escapeHtml(text)}</p></div></div>`;
  $("pzFace").append(blint.set("idle").el);
}

function boardHtml(p, arrow = null) {
  const [placement, side] = p.fen.split(" ");
  const rows = placement.split("/").map((row) => row.replace(/\d/g, (n) => ".".repeat(+n)).split(""));
  const flip = side === "b"; // seen from the side to move: the one you play
  let cells = "";
  for (let r = 0; r < 8; r++) {
    for (let f = 0; f < 8; f++) {
      const rank = flip ? 7 - r : r, file = flip ? 7 - f : f;
      const ch = rows[rank][file];
      const sq = "abcdefgh"[file] + (8 - rank);
      const cls = `${(r + f) % 2 ? "d" : "l"}${ch === "." ? "" : ch === ch.toUpperCase() ? " w" : " b"}`;
      cells += `<button type="button" class="${cls}" data-sq="${sq}" aria-label="${sq}">${ch === "." ? "" : Pc.svg(ch)}</button>`;
    }
  }
  let svg = "";
  if (arrow) {
    const at = (sq) => {
      const f = "abcdefgh".indexOf(sq[0]), r = +sq[1] - 1;
      return flip ? [7 - f + 0.5, r + 0.5] : [f + 0.5, 7 - r + 0.5];
    };
    const [x1, y1] = at(arrow.from), [x2, y2] = at(arrow.to);
    const k = 0.3 / Math.hypot(x2 - x1, y2 - y1);
    svg = `<svg viewBox="0 0 8 8"><defs><marker id="ph" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="3" markerHeight="3" orient="auto"><path d="M0 0L10 5L0 10z" fill="${arrow.color}"/></marker></defs>
      <line x1="${x1}" y1="${y1}" x2="${x2 - (x2 - x1) * k}" y2="${y2 - (y2 - y1) * k}" stroke="${arrow.color}" stroke-width=".16" stroke-linecap="round" marker-end="url(#ph)"/></svg>`;
  }
  return cells + svg;
}

function renderPuzzle() {
  const p = pz.list[pz.i];
  Object.assign(pz, { tries: 0, selected: null, solved: false });
  const d = pz.data;
  $("puzzles").innerHTML = `
    <p class="muted">${escapeHtml(t("pz_intro", { due: d.due, total: d.total, learned: d.learned }))}</p>
    <div class="pz-head"><span id="pzFace"></span><div class="bubble"><small>${Sg.svg(Sg.category(p.category))}${escapeHtml(p.source)} · ${escapeHtml(p.name)}</small><p>${escapeHtml(p.prompt)}</p></div></div>
    <div class="pz-board" id="pzBoard">${boardHtml(p)}</div>
    <div id="pzFb"></div>
    <div class="row" id="pzRow"><button class="ghost" type="button" data-pz="hint">${escapeHtml(t("hint"))}</button>
      <button class="ghost" type="button" data-pz="skip">${escapeHtml(t("pz_skip"))}</button>
      <span class="muted">${pz.i + 1}/${pz.list.length}</span></div>`;
  $("pzFace").append(blint.set("thinking").el);
}

function sideToMove(p) {
  return p.fen.split(" ")[1] === "w" ? "w" : "b";
}

function pieceSide(p, sq) {
  const el = $("pzBoard").querySelector(`[data-sq="${sq}"]`);
  return el.classList.contains("w") ? "w" : el.classList.contains("b") ? "b" : null;
}

function onSquare(sq) {
  const p = pz.list[pz.i];
  if (pz.solved) return;
  const mine = pieceSide(p, sq) === sideToMove(p);
  const board = $("pzBoard");
  board.querySelectorAll(".sel, .wrong").forEach((el) => el.classList.remove("sel", "wrong"));
  if (!pz.selected || (mine && sq !== pz.selected)) {
    if (mine) { pz.selected = sq; board.querySelector(`[data-sq="${sq}"]`).classList.add("sel"); }
    return;
  }
  if (sq === pz.selected) { pz.selected = null; return; }
  attempt(pz.selected, sq);
}

async function attempt(from, to) {
  const p = pz.list[pz.i];
  pz.selected = null;
  const right = from === p.answer.from && to === p.answer.to;
  if (!right && pz.tries === 0) {
    pz.tries = 1;
    $("pzBoard").querySelector(`[data-sq="${to}"]`).classList.add("wrong");
    $("pzFb").innerHTML = `<p class="pz-fb">${escapeHtml(t("not_this_one"))} ${escapeHtml(p.hint)}</p>`;
    blint.set("gentle");
    return;
  }
  pz.solved = true;
  const firstTry = right && pz.tries === 0;
  if (firstTry) pz.right += 1;
  $("pzBoard").innerHTML = boardHtml(p, { ...p.answer, color: right ? "#4fc39d" : "#f0b440" });
  blint.set(right ? "cheer" : "gentle");
  let schedule = null;
  try {
    const r = await fetch(`${SERVER}/api/puzzles/${encodeURIComponent(username)}/${p.id}`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ correct: firstTry, lang }),
    });
    schedule = await r.json();
  } catch { /* the answer still shows; only the schedule is lost */ }
  $("pzFb").innerHTML = `<p class="pz-fb ${right ? "good gold" : ""}">${escapeHtml(right ? p.solved : t("pz_was", { san: p.answer.san }))}
    <span id="pzWhy" class="muted">…</span>
    ${schedule?.text ? `<br><span class="muted">${escapeHtml(schedule.text)}</span>` : ""}</p>`;
  if (right) goldBurst($("pzFb").firstElementChild);
  // Why the answer works, a few moves into the engine's line.
  fetch(`${SERVER}/api/explain?fen=${encodeURIComponent(p.fen)}&san=${encodeURIComponent(p.answer.san)}&lang=${lang}`)
    .then((r) => (r.ok ? r.json() : null)).catch(() => null).then((w) => {
      const el = $("pzWhy");
      if (!el) return;
      el.classList.remove("muted");
      el.textContent = w ? ["", w.now, w.later].filter((x) => x !== undefined && x !== null).join(" ").trim() : "";
    });
  $("pzRow").innerHTML = `<button class="btn" type="button" data-pz="next">${escapeHtml(t("next"))}</button>
    <span class="muted">${pz.i + 1}/${pz.list.length}</span>`;
  updatePuzzleBadge();
}

// A small burst of gold from the middle of an element, inside the puzzle view.
function goldBurst(el) {
  if (!el || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const box = $("puzzles").getBoundingClientRect(), r = el.getBoundingClientRect();
  const colors = ["#e9b04f", "#a49ad4", "#5fbf9f", "#ef7c6c"];
  for (let i = 0; i < 18; i++) {
    const a = (i / 18) * Math.PI * 2, d = 46 + (i % 3) * 16;
    const bit = document.createElement("i");
    bit.className = "confetti";
    bit.style.cssText = `left:${r.left - box.left + r.width / 2}px;top:${r.top - box.top + r.height / 2}px;background:${colors[i % 4]};--dx:${Math.cos(a) * d}px;--dy:${Math.sin(a) * d * 0.7}px`;
    $("puzzles").append(bit);
    setTimeout(() => bit.remove(), 1100);
  }
}

function nextPuzzle() {
  pz.i += 1;
  if (pz.i < pz.list.length) return renderPuzzle();
  const more = pz.data.due > pz.list.length;
  $("puzzles").innerHTML = `
    <div class="pz-head"><span id="pzFace"></span><div class="bubble"><b>${escapeHtml(t("pz_done_title"))}</b>
      <p>${escapeHtml(t("pz_done_score", { right: pz.right, n: pz.list.length }))}</p></div></div>
    ${more ? `<div class="row"><button class="ghost" type="button" data-pz="more">${escapeHtml(t("pz_more"))}</button></div>` : ""}`;
  $("pzFace").append(blint.set(pz.right >= pz.list.length / 2 ? "happy" : "idle").el);
}

$("puzzles").addEventListener("click", (e) => {
  const sq = e.target.closest("[data-sq]")?.dataset.sq;
  if (sq) return onSquare(sq);
  const act = e.target.closest("[data-pz]")?.dataset.pz;
  const p = pz?.list[pz.i];
  if (act === "hint" && p) { $("pzFb").innerHTML = `<p class="pz-fb">${escapeHtml(p.hint)}</p>`; blint.set("idle"); }
  if (act === "skip" || act === "next") nextPuzzle();
  if (act === "more") loadPuzzles();
});

$("puzzlesBtn").addEventListener("click", () => setView("puzzles"));
$("flashBtn").addEventListener("click", () => { flashPattern = null; setView("flash"); });

// ---------- flash drills: see the danger, name the threat, find the defence ----------
// A position from the player's own games shows for a few seconds and is gone; the player taps the
// piece in danger (see it). Then they play the opponent's punishing move on the full board (name it),
// and the board shrinks to the kernel with the pattern's name. Last, one move back, they play a move
// that would have held (stop it). Every answer the engine rates as good counts, so none is unfair.
// Accuracy and time to see are the score; the other two stages are kept with each answer.

// How long a position stays before it's gone; 0 keeps it on the board until the answer.
const PACES = [4000, 10000, 15000, 0];
let showMs = 10000;
try { const v = localStorage.getItem("flashPace"); if (v !== null && PACES.includes(+v)) showMs = +v; } catch { /* default */ }
let fl = null; // {drills, i, right, times, t0, answered, timer, score}
let flashPattern = null; // practise one pattern only (from the atlas)

const secs = (ms) => (ms / 1000).toFixed(1);

async function loadFlash() {
  const box = $("flash");
  if (!username) { box.innerHTML = `<p class="muted">${escapeHtml(t("enter_username"))}</p>`; return; }
  let d;
  try {
    const only = flashPattern ? `&pattern=${encodeURIComponent(flashPattern)}` : "";
    d = await (await fetch(`${SERVER}/api/flash/${encodeURIComponent(username)}?lang=${lang}${only}`)).json();
  } catch {
    box.innerHTML = `<p class="error">${escapeHtml(t("server_down_title"))}</p><code>.venv/Scripts/python -m coach.server</code>`;
    return;
  }
  const building = d.build?.status === "running";
  if (building && !d.drills.length) {
    const text = d.build.total == null ? t("flash_building_start") : t("flash_building", { done: d.build.done, total: d.build.total });
    box.innerHTML = `<div class="card"><div class="building"><div class="spinner" role="status"></div><p class="muted">${escapeHtml(text)}</p></div></div>`;
    setTimeout(() => { if (view === "flash" && !fl?.running) loadFlash(); }, 1500);
    return;
  }
  if (!d.drills.length) { box.innerHTML = `<div class="card"><p>${escapeHtml(t("flash_empty"))}</p></div>`; return; }
  fl = { drills: d.drills, i: 0, right: 0, times: [], score: d.score, running: false };
  renderFlashIntro();
}

function scoreHtml(score) {
  const r = score?.recent;
  if (!r?.n) return `<p class="muted">${escapeHtml(t("flash_none_yet"))}</p>`;
  const bars = score.history.map((h) => `<i style="height:${Math.max(4, Math.round((h.accuracy ?? 0) * 100))}%" title="${Math.round((h.accuracy ?? 0) * 100)}%"></i>`).join("");
  return `<div class="fl-stats"><div><b>${Math.round(r.accuracy * 100)}%</b><span>${escapeHtml(t("flash_acc"))}</span></div>
    <div><b>${r.median_ms ? escapeHtml(t("clock_secs", { s: secs(r.median_ms) })) : "-"}</b><span>${escapeHtml(t("flash_time"))}</span></div></div>
    <p class="muted fl-hl">${escapeHtml(t("flash_hist"))}</p><div class="fl-hist">${bars}</div>`;
}

function renderFlashIntro() {
  const title = flashPattern && fl.drills[0] ? t("flash_title_pattern", { name: fl.drills[0].name }) : t("flash_title");
  $("flash").innerHTML = `<section class="card focus"><h2>${escapeHtml(title)}</h2><p>${escapeHtml(flashPattern ? t("flash_intro_pattern", { n: fl.drills.length }) : t("flash_intro"))}</p>
    <p class="fl-pl">${escapeHtml(t("flash_pace"))}</p>
    <div class="fl-pace" role="radiogroup">${PACES.map((ms) => `<button type="button" role="radio" aria-checked="${ms === showMs}" data-pace="${ms}">${escapeHtml(ms ? t("flash_pace_secs", { s: ms / 1000 }) : t("flash_pace_free"))}</button>`).join("")}</div>
    <p class="muted fl-ph">${escapeHtml(t("flash_pace_hint"))}</p>
    <button class="btn" type="button" data-fl="start">${escapeHtml(t("flash_start"))}</button></section>
    <section class="card">${scoreHtml(fl.score)}</section>`;
}

const parseFen = (fen) => {
  const map = {};
  fen.split(" ")[0].split("/").forEach((row, r) => {
    let f = 0;
    for (const ch of row) {
      if (/\d/.test(ch)) { f += +ch; continue; }
      map["abcdefgh"[f] + (8 - r)] = ch;
      f += 1;
    }
  });
  return map;
};
const ARROW = { punish: "#ef7c6c", good: "#5fbf9f", mine: "#e9b04f" };

// The board from the player's side. `fen` defaults to the drill's position; `kernel` fades the pieces
// outside the kernel; `ring` circles squares; `tapped` marks the square the player chose (green when
// it's ringed); `sel` is the piece picked up; `arrows` are moves ({from, to, kind: punish|good|mine}).
function flashBoard(dr, { fen = dr.fen, kernel = false, ring = [], covered = [], tapped = null, sel = null, arrows = [] } = {}) {
  const pieces = parseFen(fen), core = kernel ? parseFen(dr.kernel) : null;
  const flip = dr.orientation === "black";
  let cells = "";
  for (let r = 0; r < 8; r++) {
    for (let f = 0; f < 8; f++) {
      const rank = flip ? r + 1 : 8 - r, file = flip ? 7 - f : f;
      const sq = "abcdefgh"[file] + rank, ch = pieces[sq];
      const cls = [(r + f) % 2 ? "d" : "l", ch ? (ch === ch.toUpperCase() ? "w" : "b") : "",
        ring.includes(sq) ? "danger" : "", covered.includes(sq) ? "covered" : "", tapped === sq ? (ring.includes(sq) ? "ok" : "hit") : "", sel === sq ? "sel" : "",
        arrows.some((a) => a.kind !== "mine" && (sq === a.from || sq === a.to)) ? "move" : ""];
      const ghost = core && ch && !core[sq] ? " ghost" : "";
      cells += `<button type="button" class="${cls.join(" ")}" data-fsq="${sq}" aria-label="${sq}">${ch ? `<span class="pc${ghost}">${Pc.svg(ch)}</span>` : ""}</button>`;
    }
  }
  if (!arrows.length) return cells;
  const at = (sq) => { const fi = "abcdefgh".indexOf(sq[0]), ri = +sq[1] - 1; return flip ? [7 - fi + 0.5, ri + 0.5] : [fi + 0.5, 7 - ri + 0.5]; };
  const marks = Object.entries(ARROW).map(([k, c]) => `<marker id="fh-${k}" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="3" markerHeight="3" orient="auto"><path d="M0 0L10 5L0 10z" fill="${c}"/></marker>`).join("");
  const lines = arrows.map((a) => {
    const [x1, y1] = at(a.from), [x2, y2] = at(a.to);
    const k = 0.3 / Math.hypot(x2 - x1, y2 - y1);
    return `<line x1="${x1}" y1="${y1}" x2="${x2 - (x2 - x1) * k}" y2="${y2 - (y2 - y1) * k}" stroke="${ARROW[a.kind]}" stroke-width=".16" stroke-linecap="round" marker-end="url(#fh-${a.kind})"/>`;
  }).join("");
  return `${cells}<svg viewBox="0 0 8 8"><defs>${marks}</defs>${lines}</svg>`;
}

const flBtn = (act, key, cls = "btn") => `<button class="${cls}" type="button" data-fl="${act}">${escapeHtml(t(key))}</button>`;
const flNext = () => (fl.i === fl.drills.length - 1 ? flBtn("finish", "flash_finish") : flBtn("next", "flash_next"));
const asMove = (m) => ({ from: m.slice(0, 2), to: m.slice(2, 4) });

function renderDrill() {
  const dr = fl.drills[fl.i];
  const turn = dr.fen.split(" ")[1] === "w" ? "white" : "black";
  fl.running = true;
  $("flash").innerHTML = `<div class="fl-top"><span class="muted">${fl.i + 1}/${fl.drills.length}</span>${showMs ? `<div class="fl-timer" style="--pace:${showMs}ms"></div>` : ""}</div>
    <p class="fl-q" id="flQ">${escapeHtml(t(turn === "white" ? "flash_q_white" : "flash_q_black"))}</p>
    <div class="pz-board fl-board" id="flBoard">${flashBoard(dr)}</div>
    <div id="flFb"><div class="row">${flBtn("safe", "flash_safe", "ghost")}${flBtn("unsure", "flash_unsure", "ghost")}</div></div>`;
  Object.assign(fl, { answered: false, stage: "spot", sel: null, cur: null, posted: false, t0: performance.now() });
  clearTimeout(fl.timer);
  if (showMs) fl.timer = setTimeout(() => $("flBoard")?.classList.add("gone"), showMs);
}

// Stage 1: see it. Which of your pieces is in danger? (Or none: some positions only look dangerous.)
function answerDrill(sq, saidSafe = false) {
  if (fl.answered) return;
  fl.answered = true;
  clearTimeout(fl.timer);
  const dr = fl.drills[fl.i];
  const ms = Math.round(performance.now() - fl.t0);
  const correct = dr.safe ? saidSafe : !!sq && dr.danger.includes(sq);
  fl.cur = { correct, ms, threat: null, defend: null };
  if (correct) { fl.right += 1; fl.times.push(ms); }
  const board = $("flBoard");
  board.classList.remove("gone");
  if (dr.safe) return judgeSafe(sq, correct, ms);
  board.innerHTML = flashBoard(dr, { ring: dr.danger, tapped: sq });
  const res = `<b class="fl-res">${escapeHtml(correct ? t("flash_right", { s: secs(ms) }) : t(saidSafe ? "flash_not_safe" : "flash_wrong"))}</b>`;
  if (!dr.punish?.length) return judgeThreat(null, res);  // an older analysis: straight to the shape
  fl.stage = "threat";
  $("flQ").textContent = `${t("flash_threat_q")} ${t("flash_move_hint")}`;
  $("flFb").innerHTML = `<div class="pz-fb ${correct ? "good" : ""}">${res}</div><div class="row">${flBtn("show-threat", "flash_show", "ghost")}</div>`;
}

// A decoy: something is attacked, nothing is in danger. The attacked pieces are shown as covered.
function judgeSafe(sq, correct, ms) {
  const dr = fl.drills[fl.i];
  fl.stage = "done";
  $("flBoard").innerHTML = flashBoard(dr, { covered: dr.lure, tapped: sq });
  $("flQ").textContent = "";
  $("flFb").innerHTML = `<div class="pz-fb ${correct ? "good" : ""}"><b class="fl-res">${escapeHtml(correct ? t("flash_safe_right", { s: secs(ms) }) : t("flash_safe_wrong"))}</b>
      <p class="fl-name">${escapeHtml(dr.name)}</p><span class="muted">${escapeHtml(dr.source)}</span></div>
    <div class="row">${flNext()}</div>`;
  completeDrill();
}

// Tap a piece of the side to move, then a square.
function pickMove(sq) {
  const dr = fl.drills[fl.i], fen = fl.stage === "defend" ? dr.before : dr.fen;
  const pieces = parseFen(fen), white = fen.split(" ")[1] === "w";
  const own = (ch) => !!ch && (ch === ch.toUpperCase()) === white;
  if (own(pieces[sq]) || !fl.sel) {
    fl.sel = own(pieces[sq]) && fl.sel !== sq ? sq : null;
    $("flBoard").innerHTML = fl.stage === "defend"
      ? flashBoard(dr, { fen, sel: fl.sel, arrows: [{ ...dr.played, kind: "mine" }] })
      : flashBoard(dr, { ring: dr.danger, sel: fl.sel });
    return;
  }
  const move = fl.sel + sq;
  fl.sel = null;
  return fl.stage === "defend" ? judgeDefend(move) : judgeThreat(move);
}

// Stage 2: the opponent's punishing move. Then the shape: only the kernel's pieces stay.
function judgeThreat(move, head = null) {
  const dr = fl.drills[fl.i];
  const ok = !!move && dr.punish.includes(move);
  if (dr.punish?.length) fl.cur.threat = ok;
  fl.stage = "shape";
  const arrows = [{ ...dr.killer, kind: "punish" }];
  if (move && !ok) arrows.push({ ...asMove(move), kind: "mine" });
  $("flBoard").innerHTML = flashBoard(dr, { kernel: true, ring: dr.danger, arrows });
  $("flQ").textContent = "";
  head ??= `<b class="fl-res">${escapeHtml(ok ? t("flash_threat_right", { move: dr.killer.san }) : t("flash_threat_wrong", { move: dr.killer.san }))}</b>`;
  const more = dr.defend && dr.before && dr.played;
  $("flFb").innerHTML = `<div class="pz-fb ${ok || (!dr.punish?.length && fl.cur.correct) ? "good" : ""}">${head}
      <p class="fl-name">${escapeHtml(dr.name)}</p><span class="muted">${escapeHtml(dr.source)}</span></div>
    <div class="row">${more ? flBtn("back", "flash_back") : afterDrill()}</div>`;
  if (!more && !dr.transfer) completeDrill();
}

// Stage 3: one move back. What would have held instead of the move that was played?
function startDefend() {
  const dr = fl.drills[fl.i];
  fl.stage = "defend";
  fl.sel = null;
  $("flQ").textContent = `${t("flash_defend_q", { move: dr.played.san })} ${t("flash_move_hint")}`;
  $("flBoard").innerHTML = flashBoard(dr, { fen: dr.before, arrows: [{ ...dr.played, kind: "mine" }] });
  $("flFb").innerHTML = `<div class="row">${flBtn("show-defend", "flash_show", "ghost")}</div>`;
}

function judgeDefend(move) {
  const dr = fl.drills[fl.i];
  const ok = !!move && dr.defend.ok.includes(move);
  fl.cur.defend = ok;
  fl.stage = "done";
  const good = ok ? asMove(move) : dr.defend.best;
  $("flBoard").innerHTML = flashBoard(dr, { fen: dr.before, arrows: [{ ...dr.played, kind: "punish" }, { ...good, kind: "good" }] });
  $("flQ").textContent = "";
  $("flFb").innerHTML = `<div class="pz-fb ${ok ? "good" : ""}"><b class="fl-res">${escapeHtml(ok ? t("flash_defend_right") : t("flash_defend_wrong", { move: dr.defend.best.san }))}</b></div>
    <div class="row">${afterDrill()}</div>`;
  if (!dr.transfer) completeDrill();
}

// The last stage, when there is one: the same pattern in a position the player has never seen.
const afterDrill = () => (fl.drills[fl.i].transfer ? flBtn("transfer", "flash_transfer_go") : flNext());

function startTransfer() {
  const tr = fl.drills[fl.i].transfer;
  fl.stage = "transfer";
  fl.t0 = performance.now();
  const turn = tr.fen.split(" ")[1] === "w" ? "white" : "black";
  $("flQ").textContent = `${t("flash_transfer_q")} ${t(turn === "white" ? "flash_q_white" : "flash_q_black")}`;
  $("flBoard").innerHTML = flashBoard(tr);
  $("flFb").innerHTML = `<div class="row">${flBtn("show-transfer", "flash_unsure", "ghost")}</div>`;
  clearTimeout(fl.timer);
  if (showMs) fl.timer = setTimeout(() => $("flBoard")?.classList.add("gone"), showMs);
}

function judgeTransfer(sq) {
  const dr = fl.drills[fl.i], tr = dr.transfer;
  clearTimeout(fl.timer);
  const ok = !!sq && tr.danger.includes(sq);
  fl.cur.transfer = ok;
  fl.stage = "done";
  const board = $("flBoard");
  board.classList.remove("gone");
  board.innerHTML = flashBoard(tr, { ring: tr.danger, tapped: sq, arrows: [{ ...tr.killer, kind: "punish" }] });
  $("flQ").textContent = "";
  $("flFb").innerHTML = `<div class="pz-fb ${ok ? "good" : ""}"><b class="fl-res">${escapeHtml(ok ? t("flash_transfer_right", { move: tr.killer.san }) : t("flash_transfer_wrong", { move: tr.killer.san }))}</b>
      <p class="fl-name">${escapeHtml(dr.name)}</p><span class="muted">${escapeHtml(t("flash_transfer_source", { r: tr.rating }))}</span></div>
    <div class="row">${flNext()}</div>`;
  completeDrill();
}

// One answer per drill, with every stage the player reached.
async function completeDrill() {
  if (fl.posted || !fl.cur) return;
  fl.posted = true;
  const dr = fl.drills[fl.i], c = fl.cur;
  fl.log.push({ dr, c });
  for (const k of ["threat", "defend", "transfer"]) if (c[k] != null) { fl.tally[k][1] += 1; if (c[k]) fl.tally[k][0] += 1; }
  try {
    const r = await fetch(`${SERVER}/api/flash/${encodeURIComponent(username)}/${dr.id}`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(c),
    });
    fl.score = await r.json();
  } catch { /* the round goes on; only this answer is not saved */ }
}

function renderFlashDone() {
  fl.running = false;
  const avg = fl.times.length ? fl.times.reduce((a, b) => a + b, 0) / fl.times.length : null;
  const { threat, defend, transfer } = fl.tally;
  const stages = (threat[1] || defend[1] ? `<p class="muted">${escapeHtml(t("flash_done_stages", { t: threat[0], tn: threat[1], d: defend[0], dn: defend[1] }))}</p>` : "")
    + (transfer[1] ? `<p class="muted">${escapeHtml(t("flash_done_transfer", { x: transfer[0], xn: transfer[1] }))}</p>` : "");
  $("flash").innerHTML = `<section class="card focus"><h2>${escapeHtml(t("flash_done", { right: fl.right, n: fl.drills.length }))}</h2>
    ${avg ? `<p>${escapeHtml(t("flash_avg", { s: secs(avg) }))}</p>` : ""}${stages}
    <button class="btn" type="button" data-fl="again">${escapeHtml(t("flash_again"))}</button></section>
    <section class="card" id="receipt"></section>
    <section class="card">${scoreHtml(fl.score)}</section>`;
  renderReceipt();
}

// The learning receipt: what this round trained, stage by stage, and what the games say so far.
async function renderReceipt() {
  const box = $("receipt");
  const byPattern = new Map();
  for (const { dr, c } of fl.log) {
    if (dr.safe) continue;
    if (!byPattern.has(dr.pattern)) byPattern.set(dr.pattern, { name: dr.name, rows: [] });
    byPattern.get(dr.pattern).rows.push(c);
  }
  if (!box || !byPattern.size) return box?.remove();
  let tr = null;
  try { tr = await (await fetch(`${SERVER}/api/transfer/${encodeURIComponent(username)}`)).json(); } catch { /* the receipt without the games */ }
  const mark = (v) => (v == null ? "" : v ? "✓" : "✗");
  const lines = [...byPattern].map(([p, { name, rows }]) => {
    const stages = rows.map((c) => ["correct", "threat", "defend", "transfer"].map((k) => `<i class="${c[k] ? "y" : c[k] == null ? "" : "n"}">${mark(c[k])}</i>`).join("")).join(" ");
    const games = gamesLine(tr?.patterns?.[p]);
    return `<li><b>${escapeHtml(name)}</b><span class="marks" title="${escapeHtml(t("receipt_marks"))}">${stages}</span>${games ? `<span class="muted">${escapeHtml(games)}</span>` : ""}</li>`;
  }).join("");
  if (!$("receipt")) return;
  box.innerHTML = `<h2>${Sg.svg("chart")}${escapeHtml(t("receipt_title"))}</h2><p class="muted">${escapeHtml(t("receipt_marks"))}</p><ul class="receipt">${lines}</ul>`;
}

// What the games say about one pattern: misses per opportunity, and since its first drill.
function gamesLine(row) {
  if (!row) return "";
  const n = row.before[0] + row.after[0], m = row.before[1] + row.after[1];
  if (!n) return "";
  let s = t("tr_games", { m, n });
  if (row.trained && row.after[0]) {
    s += ` · ${t("tr_since", { m: row.after[1], n: row.after[0] })}`;
    s += ` · ${t(`tr_${row.verdict}`)}`;
  } else if (row.trained) s += ` · ${t("tr_no_games_yet")}`;
  return s;
}

function transferSummary(sum) {
  if (!sum) return `<p class="muted tr-sum">${escapeHtml(t("tr_sum_none"))}</p>`;
  const pct = (x) => (x == null ? "–" : `${Math.round(x * 100)}%`);
  const tr = sum.trained, c = sum.control;
  if (tr.verdict === "early") return `<p class="muted tr-sum">${escapeHtml(t("tr_sum_early", { n: tr.after[0] }))}</p>`;
  return `<p class="tr-sum">${escapeHtml(t("tr_sum", { b: pct(tr.rate_before), a: pct(tr.rate_after) }))}${c ? ` ${escapeHtml(t("tr_sum_control", { b: pct(c.rate_before), a: pct(c.rate_after) }))}` : ""}</p>`;
}

$("flash").addEventListener("click", (e) => {
  const sq = e.target.closest("[data-fsq]")?.dataset.fsq;
  if (sq && fl?.running) {
    if (!fl.answered) return answerDrill(sq);
    if (fl.stage === "threat" || fl.stage === "defend") return pickMove(sq);
    if (fl.stage === "transfer") return judgeTransfer(sq);
  }
  const act = e.target.closest("[data-fl]")?.dataset.fl;
  const pace = e.target.closest("[data-pace]")?.dataset.pace;
  if (pace != null) {
    showMs = +pace;
    try { localStorage.setItem("flashPace", pace); } catch { /* this session only */ }
    return renderFlashIntro();
  }
  if (act === "start") { Object.assign(fl, { i: 0, right: 0, times: [], tally: { threat: [0, 0], defend: [0, 0], transfer: [0, 0] }, log: [] }); renderDrill(); }
  if (act === "unsure") answerDrill(null);
  if (act === "safe") answerDrill(null, true);
  if (act === "show-threat") judgeThreat(null);
  if (act === "back") startDefend();
  if (act === "show-defend") judgeDefend(null);
  if (act === "transfer") startTransfer();
  if (act === "show-transfer") judgeTransfer(null);
  if (act === "next") { completeDrill(); fl.i += 1; renderDrill(); }
  if (act === "finish") { completeDrill(); renderFlashDone(); }
  if (act === "again") loadFlash();
});
$("gameBtn").addEventListener("click", () => setView("game"));

// ---------- the profile: blind spots across games ----------

let profileTimer = null;

function showProfile(html) {
  $("profile").innerHTML = html;
}

async function loadProfile() {
  clearTimeout(profileTimer);
  if (view !== "profile") return;
  if (!username) return showProfile(`<p class="muted">${escapeHtml(t("enter_username"))}</p>`);
  let p;
  try {
    const r = await fetch(`${SERVER}/api/profile/${encodeURIComponent(username)}?lang=${lang}`);
    p = await r.json();
  } catch {
    return showProfile(`<p class="error">${escapeHtml(t("server_down_title"))}</p><code>.venv/Scripts/python -m coach.server</code>`);
  }
  const building = p.build?.status === "running";
  const spots = p.blind_spots.map((s) => `
    <li>
      <div class="spot-head"><b>${Sg.svg(Sg.category(s.category))}${escapeHtml(s.name)}</b>${s.trend ? `<span class="chip ${s.trend}">${escapeHtml(t(`trend_${s.trend}`))}</span>` : ""}</div>
      <div class="bar"><i style="width:${Math.round(s.share * 100)}%"></i></div>
      <p class="muted">${escapeHtml(t("in_games", { n: s.games, g: p.games }))} · ${escapeHtml(s.last_seen === 0 ? t("seen_last_game") : s.last_seen === 1 ? t("seen_prev") : t("seen_ago", { n: s.last_seen }))}</p>
    </li>`).join("");
  const progress = building
    ? `<div class="building"><div class="spinner" role="status"></div><p class="muted">${escapeHtml(p.build.total == null
      ? t("building_start") : t("building", { done: p.build.done, total: p.build.total }))}</p></div>`
    : `<button id="buildProfile" class="${p.games ? "ghost" : "btn"}" type="button">${escapeHtml(t(p.games ? "update_profile" : "build_profile"))}</button>
       <p class="muted">${escapeHtml(t("build_note"))}</p>`;
  const week = p.week?.lines?.length ? `<section class="card week"><h2>${escapeHtml(t("week_title"))}</h2>
    <ul>${p.week.lines.map((l) => `<li class="${l.kind}">${escapeHtml(l.text)}</li>`).join("")}</ul></section>` : "";
  // What to do next comes first; what it's based on follows; the rest is context.
  showProfile(`
    ${p.focus ? `<section class="card focus"><span class="eyebrow">${Sg.svg(Sg.category(p.focus.category))}${escapeHtml(t("next_game_focus"))}</span><p>${escapeHtml(p.focus.text)}</p></section>` : ""}
    <section class="card"><h2>${escapeHtml(t("blind_spots_title"))}</h2>
      ${p.games ? `<p class="muted">${escapeHtml(t("profile_summary", { g: p.games, m: p.mistakes }))}</p>` : `<p>${escapeHtml(t("profile_empty"))}</p>`}
      ${spots ? `<ol class="spots">${spots}</ol>` : ""}
      ${p.insights.length ? `<ul class="insights">${p.insights.map((x) => `<li>${escapeHtml(x)}</li>`).join("")}</ul>` : ""}</section>
    <section class="card" id="atlasBox"><h2>${Sg.svg("atlas")}${escapeHtml(t("atlas_title"))}</h2><p class="muted">${escapeHtml(t("atlas_building"))}</p></section>
    ${week}
    ${clockHtml(p.clock)}
    ${p.build?.status === "error" ? `<p class="error">${escapeHtml(t("failed", { error: p.build.error }))}</p>` : ""}
    <div class="build">${progress}</div>`);
  $("buildProfile")?.addEventListener("click", async () => {
    await fetch(`${SERVER}/api/profile/${encodeURIComponent(username)}/build`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ games: 20 }),
    }).catch(() => null);
    loadProfile();
  });
  if (p.gear) {
    const earned = p.gear.filter((g) => g.earned).map((g) => g.id);
    blint.wear(earned);
    $("profile").querySelector(".build").insertAdjacentHTML("beforebegin", `<section class="card"><h2>${escapeHtml(t("gear_title"))}</h2>
      <div class="wardrobe"><span id="wardrobeFace"></span><ul>${p.gear.map((g) => `
        <li class="${g.earned ? "earned" : ""}"><b>${g.earned ? "✓ " : ""}${escapeHtml(g.name)}</b>
          <span class="muted">${escapeHtml(g.why)}${!g.earned && g.progress ? ` (${g.progress})` : ""}</span></li>`).join("")}</ul></div>
      <p class="muted">${escapeHtml(t("gear_note"))}</p></section>`);
    $("wardrobeFace").append(new Av.Blint(64).wear(earned).set("happy").el);
  }
  if (building) profileTimer = setTimeout(loadProfile, 2000);
  loadAtlas();
}

// ---------- the atlas: the player's patterns, how often they cost a game, how well they're seen now ----------

let atlasTimer = null;

// A small board with only the kernel: the shape itself, from the player's side, the punishing move marked.
function kernelThumb(ex) {
  const map = {};
  ex.kernel.split(" ")[0].split("/").forEach((row, r) => {
    let f = 0;
    for (const ch of row) {
      if (/\d/.test(ch)) { f += +ch; continue; }
      map["abcdefgh"[f] + (8 - r)] = ch;
      f += 1;
    }
  });
  const flip = ex.orientation === "black";
  let cells = "";
  for (let r = 0; r < 8; r++) {
    for (let f = 0; f < 8; f++) {
      const sq = "abcdefgh"[flip ? 7 - f : f] + (flip ? r + 1 : 8 - r), ch = map[sq];
      const cls = [(r + f) % 2 ? "d" : "l", ch ? (ch === ch.toUpperCase() ? "w" : "b") : "",
        sq === ex.killer.from || sq === ex.killer.to ? "mv" : "", ex.danger.includes(sq) ? "dg" : ""];
      cells += `<i class="${cls.join(" ")}">${ch ? Pc.svg(ch) : ""}</i>`;
    }
  }
  return `<div class="thumb">${cells}</div>`;
}

async function loadAtlas() {
  clearTimeout(atlasTimer);
  const box = $("atlasBox");
  if (!box || !username) return;
  let d;
  try {
    d = await (await fetch(`${SERVER}/api/atlas/${encodeURIComponent(username)}?lang=${lang}`)).json();
    d.transfer = await fetch(`${SERVER}/api/transfer/${encodeURIComponent(username)}`).then((r) => r.json()).catch(() => null);
  } catch {
    box.remove();
    return;
  }
  if (!$("atlasBox")) return;
  if (!d.patterns.length) {
    const building = d.build?.status === "running";
    box.innerHTML = `<h2>${Sg.svg("atlas")}${escapeHtml(t("atlas_title"))}</h2><p class="muted">${escapeHtml(t(building ? "atlas_building" : "atlas_empty"))}</p>`;
    if (building) atlasTimer = setTimeout(loadAtlas, 2000);
    return;
  }
  const row = (p) => {
    const rec = p.recognition;
    const seen = p.last_seen <= 0 ? t("atlas_seen_today") : t("atlas_seen_days", { n: p.last_seen });
    const known = rec.n ? `<span class="rec"><i style="width:${Math.round((rec.right / rec.n) * 100)}%"></i></span>${escapeHtml(t("atlas_rec", { right: rec.right, n: rec.n }))}`
      : escapeHtml(t("atlas_not_trained"));
    return `<li class="pat">${kernelThumb(p.example)}
      <div class="pinfo"><b>${escapeHtml(p.name)}</b>
        <span class="muted">${escapeHtml(p.count === 1 ? t("atlas_once") : t("atlas_count", { n: p.count }))} · ${escapeHtml(seen)}</span>
        <span class="known">${known}</span>${gamesLine(d.transfer?.patterns?.[p.pattern]) ? `<span class="muted">${escapeHtml(gamesLine(d.transfer.patterns[p.pattern]))}</span>` : ""}</div>
      <button class="ghost" type="button" data-train="${escapeHtml(p.pattern)}">${escapeHtml(t("atlas_train"))}</button></li>`;
  };
  // the most frequent five up front; the rest one tap away
  const top = d.patterns.slice(0, 5).map(row).join(""), rest = d.patterns.slice(5);
  const more = rest.length ? `<details class="pats-more"><summary>${escapeHtml(t("atlas_more", { n: rest.length }))}</summary>
    <ol class="pats">${rest.map(row).join("")}</ol></details>` : "";
  box.innerHTML = `<h2>${Sg.svg("atlas")}${escapeHtml(t("atlas_title"))}</h2><p class="muted">${escapeHtml(t("atlas_sub"))}</p>${transferSummary(d.transfer?.summary)}<ol class="pats">${top}</ol>${more}`;
}

// Practise one pattern: a flash round with only its drills.
$("profile").addEventListener("click", (e) => {
  const pattern = e.target.closest("[data-train]")?.dataset.train;
  if (!pattern) return;
  flashPattern = pattern;
  setView("flash");
});

// Think time on usual moves against the moves that decided games, as two bars.
function clockHtml(c) {
  if (!c) return "";
  const top = Math.max(c.usual_s, c.mistake_s) || 1;
  const bar = (label, s, cls) => `<div class="tbar"><span>${escapeHtml(label)}</span>
    <div class="track"><i class="${cls}" style="width:${Math.round((s / top) * 100)}%"></i></div><b>${escapeHtml(t("clock_secs", { s }))}</b></div>`;
  return `<section class="card clockbox"><h2>${escapeHtml(t("clock_title"))}</h2>
    ${bar(t("clock_usual"), c.usual_s, "usual")}${bar(t("clock_mistake"), c.mistake_s, "mistake")}
    <ul class="insights">${c.lines.slice(1).map((x) => `<li>${escapeHtml(x)}</li>`).join("")}</ul></section>`;
}

$("profileBtn").addEventListener("click", () => setView("profile"));

$("settingsBtn").addEventListener("click", () => {
  $("settings").hidden = !$("settings").hidden;
  $("settingsBtn").setAttribute("aria-pressed", String(!$("settings").hidden));
  $("username").value = username;
  chrome.storage.sync.get(["autoOpen", "briefing", "layout", "talk"]).then((s) => {
    $("layout").value = s.layout === "card" ? "card" : "stage";
    $("autoOpen").checked = s.autoOpen !== false;
    $("briefing").checked = s.briefing !== false;
    $("talk").checked = s.talk !== false;
  });
});

$("settings").addEventListener("submit", async (e) => {
  e.preventDefault();
  username = $("username").value.trim();
  lang = $("lang").value;
  await chrome.storage.sync.set({ username, autoOpen: $("autoOpen").checked, briefing: $("briefing").checked, lang, layout: $("layout").value, talk: $("talk").checked });
  applyLang();
  loadProfile();
  updatePuzzleBadge();
  if (view === "puzzles") loadPuzzles();
  $("settings").hidden = true;
  $("settingsBtn").setAttribute("aria-pressed", "false");
  currentGameId = null;
  picked = null;
  homeN = 25;
  refresh(true);
});

// A new game in the tab resets the panel, so an old review never sits
// next to a game that is being played.
chrome.tabs.onActivated.addListener(() => refresh());
chrome.tabs.onUpdated.addListener((_id, change, tab) => {
  if (tab.active && change.url) refresh();
});
// The content script saw who is signed in to chess.com: the welcome can ask "Is this you?".
chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== "local" || !changes.detectedUser) return;
  detected = changes.detectedUser.newValue || "";
  if (!username && statusEl.querySelector(".welcome") && !welcomeTyping) renderWelcome();
});

Promise.all([chrome.storage.sync.get(["username", "lang"]), chrome.storage.local.get(["detectedUser"])]).then(([stored, local]) => {
  username = stored.username || "";
  lang = stored.lang || lang;
  detected = local.detectedUser || "";
  applyLang();
  refresh(true);
  updatePuzzleBadge();
});
