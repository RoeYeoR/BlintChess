// BlintChess, the web app: the player's chess.com games, a review of any of them, flash drills,
// personal puzzles and the blind-spot profile. Served by the coach server, so the API is on this
// origin. The server only finds finished games (it reads the public archive), so nothing here works
// during a live game. Where you are lives in the URL: #/games, #/game/<id>, #/drills, #/puzzles, #/profile.

const SERVER = "";
const GAME_URL_RE = /chess\.com\/(?:analysis\/)?game\/(?:live\/|daily\/)?(\d{5,})/;

const $ = (id) => document.getElementById(id);
const statusEl = $("status");
const reportEl = $("report");

const I = globalThis.ChessCoachI18n;
// Settings live in this browser (the name and the language); every read and write may fail (private mode).
const store = {
  get(key) { try { return localStorage.getItem(`blint.${key}`) || ""; } catch { return ""; } },
  set(items) { for (const [k, v] of Object.entries(items)) { try { localStorage.setItem(`blint.${k}`, v); } catch { /* not kept */ } } },
};
let username = "";
let lang = I.detect();
const t = (key, vars) => I.t(lang, key, vars);
let currentGameId = null;
let busy = false;
let picked = null;      // a game opened from the home list (not from the tab)
let pickedPly = null;   // and the moment in it to open at (#/game/<id>/<ply>)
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
  reportEl.src = SERVER + url + (url.includes("?") ? "" : `?lang=${lang}`) + (pickedPly ? `#m${pickedPly}` : "");
  reportEl.hidden = false;
}

// The review is part of the page, not a window inside it: it takes its content's full height (so the
// page's own scroll is the only one) and its background is the app's, not its own.
let reportSize = null;
reportEl.addEventListener("load", () => {
  reportSize?.disconnect();
  let doc;
  try { doc = reportEl.contentDocument; } catch { return; }
  if (!doc?.documentElement) return;
  doc.documentElement.classList.add("embedded");
  const fit = () => { reportEl.style.height = `${doc.documentElement.scrollHeight}px`; };
  reportSize = new ResizeObserver(fit);
  reportSize.observe(doc.body);
  fit();
});

function hideReport() {
  reportEl.hidden = true;
  reportEl.removeAttribute("src");
}

// A chess.com game link (or just its number), or a Lichess game link -> the game id.
function gameIdFrom(text) {
  const s = String(text || "").trim();
  return s.match(GAME_URL_RE)?.[1] || s.match(/lichess\.org\/([A-Za-z0-9]{8})/)?.[1] || (/^\d{5,20}$/.test(s) ? s : null);
}

// A player inside the app: a chess.com username as it is, a Lichess one as lichess.<name> (sources.py).
const isLichess = (u) => /^lichess\./i.test(u || "");
const bareName = (u) => (isLichess(u) ? u.slice(8) : u || "");
const nameHtml = (u) => `<b dir="ltr">${escapeHtml(bareName(u))}</b>${isLichess(u) ? ' <span class="site-tag">Lichess</span>' : ""}`;
let wlSite = "chess.com";

async function refresh(force = false) {
  if (busy) return;
  const gameId = picked;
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
  $("retry").addEventListener("click", () => { currentGameId = null; refresh(true); });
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
  statusEl.innerHTML = `<div class="welcome">
    <img class="wl-logo" src="icons/logo.png" alt="">
    <h1>${escapeHtml(t("wl_title"))}</h1>
    <p class="wl-sub">${escapeHtml(t("wl_sub"))}</p>
    <form class="card wl-card focus" id="wlForm">
        <div class="wl-site" role="radiogroup" aria-label="${escapeHtml(t("wl_site"))}">${["chess.com", "lichess"].map((s) =>
          `<button type="button" role="radio" data-site="${s}" aria-checked="${wlSite === s}">${s === "lichess" ? "Lichess" : "chess.com"}</button>`).join("")}</div>
        <label for="wlName">${escapeHtml(t(wlSite === "lichess" ? "wl_label_li" : "wl_label"))}</label>
        <input id="wlName" dir="ltr" autocomplete="username" spellcheck="false" required placeholder="username">
        <button class="btn wl-go" type="submit">${escapeHtml(t("wl_load"))}</button>
        <div id="wlMine"></div></form>
    ${error ? `<p class="error">${escapeHtml(error)}</p>` : ""}
    <p class="wl-fine">${escapeHtml(t("wl_fine"))}</p></div>`;
  $("wlName")?.focus();
  fetch(`${SERVER}/api/me`).then((r) => r.json()).then((me) => {
    if (me.lichess && $("wlMine")) $("wlMine").innerHTML = `<button class="ghost wl-mine" type="button" data-mine="${escapeHtml(me.lichess)}">${t("wl_mine_li", { name: `<b dir="ltr">${escapeHtml(me.lichess)}</b>` })}</button>`;
  }).catch(() => {});
}

statusEl.addEventListener("click", (e) => {
  const site = e.target.closest("[data-site]")?.dataset.site;
  if (site) { const typed = $("wlName")?.value || ""; wlSite = site; renderWelcome(); $("wlName").value = typed; return; }
  const mine = e.target.closest("[data-mine]")?.dataset.mine;
  if (mine) { wlSite = "lichess"; chooseUser(mine, "lichess"); }
});

async function chooseUser(name, site = wlSite) {
  name = String(name || "").trim();
  const li = name.match(/lichess\.org\/@\/([A-Za-z0-9_-]+)/);  // a pasted profile link says which site
  if (li) { name = li[1]; site = wlSite = "lichess"; }
  name = name.replace(/^@/, "");
  const missing = t(site === "lichess" ? "wl_not_found_li" : "wl_not_found");
  if (!/^[A-Za-z0-9_-]{2,50}$/.test(name)) { return renderWelcome(missing); }
  if (site === "lichess") name = `lichess.${name.toLowerCase()}`;
  statusEl.innerHTML = `<div class="welcome"><div class="spinner"></div><p class="muted">${escapeHtml(t("wl_loading"))}</p></div>`;
  let r;
  try { r = await fetch(`${SERVER}/api/games/${encodeURIComponent(name)}?n=${homeN}&lang=${lang}`); } catch { return showServerDown(); }
  if (r.status === 404 || r.status === 400) { return renderWelcome(missing); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) return homeError(r.status, d);
  username = name;
  store.set({ username });
  updatePuzzleBadge();
  const waiting = store.get("joinCode");
  currentGameId = null;
  go(waiting ? `#/join/${waiting}` : "#/today");
}

// The list could not load: chess.com not answering (502) gets its own words and a retry.
function homeError(status, d) {
  const text = status === 502 ? t("home_cc_down", { site: isLichess(username) ? "Lichess" : "chess.com" }) : t("home_failed", { error: d.detail || status });
  show(`<p class="error">${escapeHtml(text)}</p><button class="btn" type="button" data-home="retry">${escapeHtml(t("retry"))}</button>`);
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
  if (d.detail === "excluded") { statusEl.innerHTML = excludedCard(); return; }
  if (!r.ok) return homeError(r.status, d);
  renderHome(d);
}

const relTime = (ts) => {
  const rtf = new Intl.RelativeTimeFormat(lang, { numeric: "auto" });
  const s = (ts * 1000 - Date.now()) / 1000;
  if (s > -3600) return rtf.format(Math.round(s / 60), "minute");
  if (s > -86400) return rtf.format(Math.round(s / 3600), "hour");
  return rtf.format(Math.round(s / 86400), "day");
};

// A status icon from the family (a light tile with the gold curl); the word stays as its alt and title.
const tile = (name, label, cls = "") => `<img class="ic ${cls}" src="icons/tiles/${name}.png" alt="${escapeHtml(label)}" title="${escapeHtml(label)}">`;
const KINDS = ["bullet", "blitz", "rapid", "daily"];

// Which game a position comes from: the result's tile, the opponent, when, and the move. Shown above
// every board from the player's games, so a drill is a moment of their own game, not a random position.
function gameLine(g, extra = "", tools = "") {
  if (!g?.game_id) return "";
  const move = String(g.move || "").replace(/\.+$/, "");
  const who = g.opponent ? `<b class="rival">${escapeHtml(g.opponent)}</b>` : `<span>${escapeHtml(t("src_yours"))}</span>`;
  const open = g.ply != null ? `<a class="src-open" href="#/game/${g.game_id}/${g.ply}" target="_blank" rel="noopener" hidden>${escapeHtml(t("src_open"))} →</a>` : "";
  // which pieces the player had in that game: not obvious from a board shown from their side
  const side = g.color === "white" || g.color === "black"
    ? `<span class="sp side ${g.color}">${tile(g.color, t(`src_${g.color}`), "xs")}<b>${escapeHtml(t(`src_${g.color}_short`))}</b></span>` : "";
  return `<p class="src">${side}<span class="sp who">${g.outcome ? tile(`res-${g.outcome}`, t(`gm_${g.outcome}`), "xs") : ""}${who}</span>
    ${move ? `<span class="sp mv" title="${escapeHtml(t("src_move", { move }))}">${Sg.svg("pawn")}<b class="num">${escapeHtml(move)}</b></span>` : ""}
    ${extra ? `<span class="sp">${escapeHtml(extra)}</span>` : ""}${tools}${open}</p>`;
}

// Once answered, the moment in the game is one click away (a new tab, so the round goes on here).
const revealOpen = (root) => root.querySelector(".src-open")?.removeAttribute("hidden");

// The time control as an icon (bullet, blitz, rapid, daily) and its numbers ("1+1", "3", "10+5").
function timeControlHtml(g) {
  const kind = KINDS.includes(g.time_class) ? tile(g.time_class, t(`tc_${g.time_class}`), "sm") : "";
  const m = /^(\d+)(?:\+(\d+))?$/.exec(g.time_control || "");
  const nums = m ? `${+m[1] >= 60 ? String(+m[1] / 60) : `${m[1]}s`}${m[2] !== undefined ? `+${m[2]}` : ""}` : "";
  return `<span class="tc">${kind}${escapeHtml(nums)}</span>`;
}

function gameRow(g) {
  // Mistakes: the blunder icon when there was one, else the mistake icon, with the count; a clean game has its own.
  let mistakes = "";
  if (g.mistakes === 0) mistakes = tile("fill-clean", t("gm_clean"));
  else if (g.mistakes) {
    const words = g.mistakes === 1 ? t("gm_mistake") : t("gm_mistakes", { n: g.mistakes });
    const label = g.blunders ? `${words} · ${t("gm_blunders", { n: g.blunders })}` : words;
    mistakes = `<span class="cnt ${g.blunders ? "bad" : ""}" title="${escapeHtml(label)}">${tile(g.blunders ? "fill-blunder" : "fill-mistake", label)}<b class="num">${g.mistakes}</b></span>`;
  }
  const state = g.state === "pending" ? `<span class="st pending">${tile("analysing", t("gm_pending"), "spin")}</span>`
    : `<span class="st">${mistakes}${g.state === "reviewed" ? tile("reviewed", t("gm_reviewed"), "sm") : ""}</span>`;
  return `<li><button class="gm ${escapeHtml(g.outcome)}" type="button" data-game="${escapeHtml(g.id)}" aria-label="${escapeHtml(`${t(`gm_${g.outcome}`)} ${t("gm_vs", { name: g.opponent })}`)}">
    ${tile(`res-${g.outcome}`, t(`gm_${g.outcome}`), `res ${g.outcome}`)}
    <span class="who"><span class="nm"><b>${escapeHtml(t("gm_vs", { name: g.opponent }))}</b>${g.opponent_rating ? ` <span class="num muted">${escapeHtml(g.opponent_rating)}</span>` : ""}</span>
      <small class="muted meta">${tile(g.color, t(`gm_played_${g.color}`), "xs")}${escapeHtml(relTime(g.end_time))} · ${timeControlHtml(g)}</small></span>
    ${state}</button></li>`;
}

function renderHome(d) {
  stopHome();
  const b = d.build, running = b?.status === "running";
  const games = d.games || [];
  const pending = games.some((g) => g.state === "pending");
  homeSpot = d.spotlight;
  const spot = homeSpot;
  const spotHtml = "";
  const _unused = spot
    ? `<section class="card focus spot">
        ${spot.game ? gameLine(spot.game) : `<small class="muted">${escapeHtml(t("home_spot_from", { source: spot.source, move: String(spot.move_label || "").replace(/\.+$/, "") }))}</small>`}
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
    <form class="link-form" id="linkForm"><label for="gameLink">${escapeHtml(t("home_link_label"))}</label>
      <div class="row"><input id="gameLink" dir="ltr" autocomplete="off" spellcheck="false" placeholder="https://www.chess.com/game/live/…">
      <button class="ghost" type="submit">${escapeHtml(t("home_link_go"))}</button></div><p class="error" id="linkErr" hidden></p></form></div>`;
  if (running) homeTimer = setTimeout(loadHome, 4000);
}

statusEl.addEventListener("click", (e) => {
  const game = e.target.closest("[data-game]")?.dataset.game;
  if (game) { stopHome(); return go(`#/game/${game}`); }
  const act = e.target.closest("[data-home]")?.dataset.home;
  if (act === "back") { busy = false; go("#/games"); }
  if (act === "retry") { statusEl.innerHTML = ""; username ? loadHome() : renderWelcome(); }
  if (act === "more") { homeN = 50; loadHome(); }
  if (act === "spot" && homeSpot) { pzFirst = homeSpot; setView("puzzles"); }
});
statusEl.addEventListener("submit", (e) => {
  if (e.target.id === "wlForm") { e.preventDefault(); chooseUser($("wlName").value); }
  if (e.target.id === "linkForm") {
    e.preventDefault();
    const id = gameIdFrom($("gameLink").value);
    if (id) return go(`#/game/${id}`);
    $("linkErr").textContent = t("home_link_bad");
    $("linkErr").hidden = false;
  }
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

// The board's colours (Settings): applied at once and kept in this browser.
const BOARD_THEMES = ["cobalt", "orchard", "inktide", "cocoa", "garnet", "teal", "navy", "walnut", "honey"];
function applyBoardTheme(name) {
  const theme = BOARD_THEMES.includes(name) ? name : "cobalt";  // Cobalt unless the player chose another
  document.documentElement.dataset.board = theme;
  document.querySelectorAll("[data-board-theme]").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.boardTheme === theme)));
}
applyBoardTheme(store.get("boardTheme"));
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-board-theme]");
  if (!b) return;
  store.set({ boardTheme: b.dataset.boardTheme });
  applyBoardTheme(b.dataset.boardTheme);
});

// The pieces (Settings): Metal or Porcelain & Ink, applied at once and kept in this browser.
function applyPieceSet(name) {
  const set = globalThis.ChessCoachPieces.use(name);
  document.querySelectorAll("[data-piece-set]").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.pieceSet === set)));
}
applyPieceSet(store.get("pieceSet"));
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-piece-set]");
  if (!b) return;
  store.set({ pieceSet: b.dataset.pieceSet });
  applyPieceSet(b.dataset.pieceSet);
});

// ---------- views: the game, the profile, puzzles ----------

let view = "game";

const ROUTES = { today: "#/today", game: "#/games", train: "#/train", flash: "#/drills", puzzles: "#/puzzles", profile: "#/progress" };
const go = (hash) => { if (location.hash === hash) route(); else location.hash = hash; };

// Where the URL says: a view, or one game (#/game/<id>).
function route() {
  const h = location.hash || "#/today";
  const gm = h.match(/^#\/game\/(\d{5,20}|[A-Za-z0-9]{8})(?:\/(\d{1,4}))?$/);
  const game = gm?.[1] || null;
  pickedPly = gm?.[2] || null;
  const cm = h.match(/^#\/coach(?:\/([a-f0-9]{16}))?$/), jm = h.match(/^#\/join\/([A-Za-z0-9_-]{16,40})$/);
  coachLink = cm?.[1] || null;
  joinCode = jm?.[1] || null;
  let next = game ? "game" : cm ? "coach" : jm ? "join" : h === "#/profile" ? "profile" : Object.keys(ROUTES).find((k) => ROUTES[k] === h) || "today";
  if (!username && !cm && !jm) next = "game";  // the welcome is on the games page until there is a name (a coach needs none)
  if (next === "train" && !run) return go("#/today");
  if (game !== picked) { picked = game; currentGameId = undefined; }
  showView(next);
  if (next === "game") refresh(true);
}

function setView(next) {
  go(ROUTES[next]);
}

function showView(next) {
  view = next;
  document.body.dataset.view = view;
  $("today").hidden = view !== "today";
  $("profile").hidden = view !== "profile";
  $("puzzles").hidden = view !== "puzzles";
  $("flash").hidden = view !== "flash";
  $("coach").hidden = !["coach", "join"].includes(view);
  $("runBar").hidden = view !== "train";
  $("todayBtn").setAttribute("aria-pressed", String(view === "today" || view === "train"));
  $("gameBtn").setAttribute("aria-pressed", String(view === "game"));
  // focused practice (a pattern's flash drills, the puzzle list) belongs to Progress
  $("profileBtn").setAttribute("aria-pressed", String(["profile", "flash", "puzzles"].includes(view)));
  if (view !== "game") stopHome();
  if (view !== "today") clearTimeout(todayTimer);
  renderWho();
  if (view === "today") loadToday();
  if (view === "train") { runItem(); return; }
  if (view === "profile") loadProfile();
  if (view === "puzzles") loadPuzzles();
  if (view === "coach") loadCoach();
  if (view === "join") loadJoin();
  if (view === "flash") loadFlash();
  else clearTimeout(fl?.timer);
}

// ---------- today: one session, one button ----------
// The home. What is due (puzzles from your mistakes, flash positions) runs as one sequence with the
// screens you know; a bar on top says how far you are, and every answer ends in Continue, not a menu.

let run = null;        // {items, i, results}
let todayTimer = null;
const dayKey = () => new Date().toDateString();

function noBoardButtons(html) {
  return html.replace(/<button type="button"([^>]*)>/g, "<i$1>").replace(/<\/button>/g, "</i>");
}

async function loadToday() {
  clearTimeout(todayTimer);
  if (view !== "today") return;
  const box = $("today");
  let d;
  try {
    d = await (await fetch(`${SERVER}/api/today/${encodeURIComponent(username)}?lang=${lang}&tz=${new Date().getTimezoneOffset()}`)).json();
  } catch {
    box.innerHTML = `<div class="card"><p class="error">${escapeHtml(t("server_down_title"))}</p><code>.venv/Scripts/python -m coach.server</code></div>`;
    return;
  }
  if (view !== "today") return;
  if (d.detail === "excluded") { box.innerHTML = excludedCard(); return; }
  const items = d.items || [], n = items.length;
  const building = d.build?.status === "running" || d.flash_build?.status === "running";
  const doneToday = store.get("runDay") === dayKey();
  let main;
  if (!n && (building || !d.games)) {
    const b = d.build;
    const prog = b?.total ? t("home_analysing", { done: b.done, total: b.total }) : "";
    main = `<div class="today-wait"><div class="spinner"></div><h1>${escapeHtml(t(d.games ? "today_preparing" : "today_first"))}</h1>
      ${prog ? `<p class="muted num">${escapeHtml(prog)}</p>` : ""}</div>`;
  } else if (!n) {
    main = `<h1>${escapeHtml(t("today_done_title"))}</h1><p class="today-sub">${escapeHtml(t("today_none"))}</p>`;
  } else {
    main = `<h1>${escapeHtml(t(doneToday ? "today_more_title" : "today_title"))}</h1>
      <p class="today-sub">${escapeHtml(planText(d.plan, n))}</p>
      <button class="btn today-go" type="button" data-today="start">${escapeHtml(t(doneToday ? "today_more" : "today_start"))}</button>`;
  }
  const s = d.spot;
  // the week's pattern takes the focus card's place (a coach's pattern has the coach's own card)
  const focus = d.week && d.week.by !== "coach" ? weekCard(d.week) : s ? `<section class="card today-focus"><span class="eyebrow">${escapeHtml(t("today_focus"))}</span>
      <b>${Sg.svg(Sg.category(s.category))}${escapeHtml(s.name)}</b>
      <p class="muted">${escapeHtml(t("in_games", { n: s.games, g: d.window || d.games }))}</p>
      <a class="today-link" href="#/progress">${escapeHtml(t("today_focus_more"))} →</a></section>` : "";
  const m = d.moment;
  const moment = m?.game ? `<a class="card today-moment" href="#/game/${m.game.game_id}/${m.game.ply}">
      <div class="pz-board spot-board" aria-hidden="true">${noBoardButtons(boardHtml(m))}</div>
      <div><span class="eyebrow">${escapeHtml(t("today_moment"))}</span>${gameLine(m.game).replace(/<a class="src-open"[\s\S]*?<\/a>/, "")}<p class="muted">${escapeHtml(m.prompt)}</p></div></a>` : "";
  const c = d.coach;
  const coach = c ? `<section class="card focus today-coach"><span class="eyebrow">${Sg.svg("eye")}${escapeHtml(t("today_coach", { coach: c.coach }))}</span>
      <b>${escapeHtml(c.name)}</b>${c.note ? `<p class="c-note">“${escapeHtml(c.note)}”</p>` : ""}
      <p class="muted">${escapeHtml(c.progress.n ? t("today_coach_prog", { right: c.progress.right, n: c.progress.n }) : t("today_coach_first"))}</p></section>` : "";
  box.innerHTML = `<div class="today">${main}${coach}${focus}${moment}</div>`;
  box.querySelector("[data-today=start]")?.addEventListener("click", () => {
    run = { items, i: 0, results: [] };
    go("#/train");
  });
  if (!n && building) todayTimer = setTimeout(loadToday, 3000);
}

// "4 coming back · 6 new from your games · about 7 min": what the day holds, reviews first.
function planText(plan, n) {
  const m = Math.max(1, Math.round(n * 0.7));
  if (!plan) return t("today_sub", { n, m });
  return [plan.focus ? t("today_plan_focus", { n: plan.focus }) : "", plan.weak ? t("today_plan_weak", { n: plan.weak }) : "",
    plan.due ? t("today_plan_due", { n: plan.due }) : "",
    plan.new ? t("today_plan_new", { n: plan.new }) : "", t("today_min", { m })]
    .filter(Boolean).join(" · ");
}

// Why this position is in today's session, beside the steps.
const whyChip = (it) => (it?.why === "weak" && it.focus_theme ? `<span class="why-chip weak">${escapeHtml(t("why_weak", { name: it.focus_theme.name }))}</span>`
  : it?.why && ["due", "new", "coach", "week"].includes(it.why) ? `<span class="why-chip ${it.why}">${escapeHtml(t(`why_${it.why}`))}</span>` : "");

// After a puzzle: how its theme goes in practice so far.
const themeHtml = (th) => (th?.tries ? `<p class="fb-level">${escapeHtml(th.name)} · <span class="muted">${escapeHtml(t("theme_practice", { r: th.right, n: th.tries }))}</span></p>` : "");

// A pattern's level after an answer: a level reached is said out loud; otherwise where it stands and what's next.
function masteryHtml(m) {
  if (!m?.pattern_name) return "";
  if (m.up) return `<p class="fb-level up"><span class="lvl ${m.level}">${escapeHtml(m.name)}</span>${escapeHtml(t("level_up", { pattern: m.pattern_name, level: m.name }))}</p>`;
  return `<p class="fb-level"><span class="lvl ${m.level}">${escapeHtml(m.name)}</span>${escapeHtml(m.pattern_name)}${m.next ? ` · <span class="muted">${escapeHtml(m.next)}</span>` : ""}</p>`;
}

// The week's pattern: its level, the week's goal, the days trained and how this week's answers went.
function weekCard(w) {
  const lv = w.level || {};
  const goal = !w.goal ? t("week_sharp") : w.reached ? t("week_reached", { level: w.goal_name }) : t("week_goal", { level: w.goal_name });
  // the week's days, Sunday first in Hebrew and Monday first otherwise (the server counts the same way)
  const first = new Date(Date.UTC(2026, 10, lang === "he" ? 29 : 30));
  const names = Array.from({ length: 7 }, (_, i) => new Intl.DateTimeFormat(lang, { weekday: "narrow", timeZone: "UTC" })
    .format(new Date(first.getTime() + i * 86400000)));
  const days = names.map((n, i) => `<i class="${w.days?.[i] ? "on" : ""}${i === w.today ? " now" : ""}">${escapeHtml(n)}</i>`).join("");
  return `<section class="card week-card${w.reached ? " reached" : ""}">${w.example ? `<div class="wk-thumb">${kernelThumb(w.example)}</div>` : ""}
    <div class="wk-body"><span class="eyebrow">${escapeHtml(t("week_title"))}</span>
      <b>${escapeHtml(w.name)} <span class="lvl ${lv.level || "new"}">${escapeHtml(lv.name || "")}</span></b>
      <p class="wk-goal">${escapeHtml(goal)}</p>
      ${!w.reached && lv.next && lv.level !== "new" ? `<p class="muted wk-next">${escapeHtml(lv.next)}</p>` : ""}
      <div class="wk-days" role="img" aria-label="${escapeHtml(t("week_days"))}">${days}</div>
      <p class="muted">${escapeHtml(w.n ? t("week_progress", { right: w.right, n: w.n }) : t("week_start"))}</p></div></section>`;
}

// The run's bar: Previous, one segment per position (its state in shape as well as colour: correct, wrong,
// skipped, now), Skip (Next once the position is answered), the count, the timer and Exit. Every segment
// is a button: the player may go to any position at any time, and a jump can always be undone.
function runState(k) {
  const r = run.results[k];
  return k === run.i ? "now" : !r ? "" : r.skipped ? "skip" : r.correct ? "done" : "wrong";
}
function paintRunBar() {
  const n = run.items.length, i = run.i, rtl = document.documentElement.dir === "rtl";
  const steps = run.items.map((_, k) => {
    const st = runState(k);
    const label = `${t("seg_go", { n: k + 1 })}${st ? ` · ${t(`seg_${st}`)}` : ""}`;
    return `<button type="button" class="seg ${st}" data-go="${k}" aria-label="${escapeHtml(label)}" title="${escapeHtml(label)}"${k === i ? ' aria-current="step"' : ""}><i></i></button>`;
  }).join("");
  const answered = !!runOutcome();
  $("runBar").innerHTML = `<div class="run-top">
    <button class="run-nav" type="button" data-run="back"${i ? "" : " disabled"}><span aria-hidden="true">${rtl ? "→" : "←"}</span> ${escapeHtml(t("step_back"))}</button>
    <div class="run-steps">${steps}</div>
    <button class="run-nav" type="button" data-run="skip">${escapeHtml(t(answered ? "run_next" : "run_skip"))} <span aria-hidden="true">${rtl ? "←" : "→"}</span></button>
    <b class="num">${i + 1}/${n}</b>${timerBtn()}<button class="linkish run-exit" type="button" data-run="exit" title="${escapeHtml(t("today_exit"))}" aria-label="${escapeHtml(t("today_exit"))}">✕</button></div>`;
}

// Whether the position on screen has been answered (and how), so leaving it keeps that answer.
function runOutcome() {
  const it = run?.items[run.i];
  if (!it) return null;
  if (it.kind === "puzzle") return pz?.solved ? { correct: pz.right > 0 } : null;
  return fl?.cur ? { correct: !!fl.cur.correct } : null;
}

function runGo(k) {
  if (!run || k < 0 || k >= run.items.length || k === run.i) return;
  keepOutcome();
  clearTimeout(fl?.timer);
  run.i = k;
  runItem();
}

// An answered position keeps its answer when the player moves on (a drill's answer is sent then).
function keepOutcome() {
  const out = runOutcome();
  if (!out) return;
  if (run.items[run.i].kind === "drill") completeDrill();
  run.results[run.i] = { kind: run.items[run.i].kind, correct: out.correct };
}

// Skip: a skipped position is not a wrong one. It stays in the bar, so the player can come back to it.
function runSkip() {
  if (!run) return;
  const at = run.i;
  if (runOutcome()) keepOutcome();
  else {
    run.results[at] = { kind: run.items[at].kind, skipped: true };
    if (at < run.items.length - 1) toast(t("run_skipped"), { label: t("undo"), act: () => { if (run) { delete run.results[at]; runGo(at); } } });
  }
  clearTimeout(fl?.timer);
  if (at + 1 < run.items.length) { run.i = at + 1; return runItem(); }
  finishRun();
}

// Leaving with positions still open asks first; the answers given so far are already saved.
function runExit() {
  const open = !!run && (!runOutcome() || run.items.some((_, k) => k !== run.i && (!run.results[k] || run.results[k].skipped)));
  if (!open) { run = null; clearTimeout(fl?.timer); return go("#/today"); }
  const d = document.createElement("dialog");
  d.className = "sheet";
  d.innerHTML = `<h2>${escapeHtml(t("run_leave_title"))}</h2><p>${escapeHtml(t("run_leave_body"))}</p>
    <div class="row"><button class="btn" type="button" value="keep">${escapeHtml(t("run_keep"))}</button>
    <button class="ghost" type="button" value="leave">${escapeHtml(t("run_leave"))}</button></div>`;
  document.body.append(d);
  d.addEventListener("click", (e) => {
    const v = e.target.closest("button")?.value;
    if (!v && e.target !== d) return;
    d.close(); d.remove();
    if (v === "leave") { run = null; clearTimeout(fl?.timer); go("#/today"); }
  });
  d.addEventListener("close", () => d.remove());
  d.showModal();
  d.querySelector(".btn").focus();
}

function runItem() {
  const it = run.items[run.i];
  paintRunBar();
  $("puzzles").hidden = it.kind !== "puzzle";
  $("flash").hidden = it.kind !== "drill";
  if (it.kind === "puzzle") {
    pz = { list: [it], i: 0, right: 0, data: { due: 0, total: 0, learned: 0 }, run: true };
    renderPuzzle();
  } else {
    fl = { drills: [it], i: 0, right: 0, times: [], score: null, running: true, run: true,
      tally: { threat: [0, 0], defend: [0, 0], transfer: [0, 0] }, log: [] };
    renderDrill();
  }
  scrollTo({ top: 0 });
}

function runNext(correct) {
  if (!run) return;
  run.results[run.i] = { kind: run.items[run.i].kind, correct: !!correct };
  // on to the next position further along that is not answered yet (a skipped one counts as open)
  const next = run.items.findIndex((_, k) => k > run.i && (!run.results[k] || run.results[k].skipped));
  if (next > -1) { run.i = next; return runItem(); }
  finishRun();
}

function finishRun() {
  store.set({ runDay: dayKey() });
  const n = run.items.length, right = run.results.filter((r) => r?.correct).length;
  run = null;
  clearTimeout(fl?.timer);
  $("runBar").hidden = true;
  $("puzzles").hidden = $("flash").hidden = true;
  $("today").hidden = false;
  $("today").innerHTML = `<div class="today"><span id="doneFace" class="today-face"></span>
    <h1>${escapeHtml(t("today_complete"))}</h1><p class="today-sub">${escapeHtml(t("today_score", { right, n }))}</p>
    <div class="row today-next"><a class="btn" href="#/games">${escapeHtml(t("today_to_games"))}</a>
      <a class="ghost" href="#/progress">${escapeHtml(t("today_to_progress"))}</a></div></div>`;
  $("doneFace").append(new Av.Blint(96).set(right >= n / 2 ? "cheer" : "happy").el);
  updatePuzzleBadge();
}

$("runBar").addEventListener("click", (e) => {
  if (e.target.closest("[data-run=exit]")) runExit();
  if (e.target.closest("[data-run=back]") && run?.i > 0) runGo(run.i - 1);
  if (e.target.closest("[data-run=skip]")) runSkip();
  const seg = e.target.closest("[data-go]");
  if (seg) runGo(+seg.dataset.go);
});
// ← and → move between positions (mirrored in Hebrew), unless a field or a dialog has the keys.
document.addEventListener("keydown", (e) => {
  if (!run || $("runBar").hidden || !["ArrowLeft", "ArrowRight"].includes(e.key) || e.repeat || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.target.closest?.("input, textarea, select, [contenteditable], dialog")) return;
  const fwd = (e.key === "ArrowRight") !== (document.documentElement.dir === "rtl");
  e.preventDefault();
  if (fwd) runSkip(); else if (run.i > 0) runGo(run.i - 1);
});
$("todayBtn").addEventListener("click", () => setView("today"));

// ---------- dragging a piece: the rules decide where it may go ----------
// Mouse, touch or pen. Pick up a piece of the side to move and its legal squares light up; drop it on one
// and it is played (the same as tapping the piece, then the square); anywhere else and it goes back. A
// press without moving stays a tap, so tapping keeps working. The legal moves come with each position.
let dragQuietUntil = 0;  // the click that follows a drop is not a tap
document.addEventListener("click", (e) => { if (performance.now() < dragQuietUntil) { e.stopPropagation(); e.preventDefault(); } }, true);

function markTargets(board, attr, list) {
  board?.querySelectorAll(".tgt").forEach((el) => el.classList.remove("tgt", "capt"));
  for (const sq of list || []) {
    const el = board?.querySelector(`[data-${attr}="${sq}"]`);
    if (el) el.classList.add("tgt", ...(el.querySelector("img.pcs") ? ["capt"] : []));
  }
}

function makeDraggable(root, { selector, attr, canPick, targets, onMove }) {
  let d = null;
  root.addEventListener("pointerdown", (e) => {
    const cell = e.target.closest(selector);
    if (!cell || e.button > 0) return;
    const from = cell.dataset[attr];
    const img = cell.querySelector("img.pcs");
    if (!img || !canPick(from)) return;
    d = { from, cell, img, x: e.clientX, y: e.clientY, moved: false, ghost: null, tg: targets(from), id: e.pointerId };
    cell.classList.add("held");  // the square turns grey and the piece grows while it is held
  });
  root.addEventListener("pointermove", (e) => {
    if (!d || e.pointerId !== d.id) return;
    if (!d.moved) {
      if (Math.hypot(e.clientX - d.x, e.clientY - d.y) < 6) return;
      d.moved = true;
      const r = d.img.getBoundingClientRect();
      d.w = r.width; d.h = r.height;
      d.ghost = d.img.cloneNode();
      d.ghost.className = `${d.img.className} drag-ghost`;
      d.ghost.style.width = `${r.width * 1.15}px`;
      d.ghost.style.height = `${r.height * 1.15}px`;
      document.body.append(d.ghost);
      d.img.style.opacity = ".25";
      try { root.setPointerCapture(d.id); } catch { /* the move still works without capture */ }
      markTargets(d.cell.parentElement, attr, d.tg || []);
    }
    d.ghost.style.transform = `translate(${e.clientX - d.w * 0.56}px, ${e.clientY - d.h * 0.62}px)`;
  });
  const end = (e, cancel = false) => {
    if (!d || e.pointerId !== d.id) return;
    const g = d;
    d = null;
    g.cell.classList.remove("held");  // back to its own size
    if (!g.moved) return;  // a tap: the click handler has it
    g.ghost.remove();
    g.img.style.opacity = "";
    markTargets(g.cell.parentElement, attr, []);
    dragQuietUntil = performance.now() + 250;
    if (cancel) return;
    const to = document.elementFromPoint(e.clientX, e.clientY)?.closest(selector)?.dataset[attr];
    if (to && to !== g.from && (g.tg == null || g.tg.includes(to))) onMove(g.from, to);
  };
  window.addEventListener("pointerup", (e) => end(e));  // also when the press ends off the board
  window.addEventListener("pointercancel", (e) => end(e, true));
}

// ---------- your own arrows: right-click and drag, as on a real analysis board ----------
// Right-press on a square and release on another: an arrow between them (a knight's jump bends like the
// knight). Release on the same square: a circle on it. The same arrow or circle again removes it, and a
// left click anywhere on the board clears them all. They are the player's notes and never change the
// position; a new position starts clean.
function userArrows(root, selector) {
  let from = null, preview = null;
  const boardOf = (cell) => cell.parentElement;
  const center = (cell) => [(cell.offsetLeft + cell.offsetWidth / 2) / cell.offsetWidth,
    (cell.offsetTop + cell.offsetHeight / 2) / cell.offsetHeight];  // in cells, so resizing needs no redraw
  const layer = (board) => {
    let svg = board.querySelector(":scope > svg.ua");
    if (!svg) {
      board.insertAdjacentHTML("beforeend", `<svg class="ua" viewBox="0 0 8 8" aria-hidden="true"><defs><marker id="ua-head" viewBox="0 0 10 10" refX="4" refY="5" markerWidth="2.6" markerHeight="2.6" orient="auto"><path d="M0 0L10 5L0 10z" fill="rgba(255,172,66,.85)"/></marker></defs></svg>`);
      svg = board.querySelector(":scope > svg.ua");
    }
    return svg;
  };
  const shape = (a, b, cls = "") => {
    if (a === b) {
      const [x, y] = center(a);
      return `<circle class="${cls}" cx="${x}" cy="${y}" r=".44" fill="none" stroke="rgba(255,172,66,.85)" stroke-width=".08"/>`;
    }
    const [x1, y1] = center(a), [x2, y2] = center(b);
    const dx = Math.round(x2 - x1), dy = Math.round(y2 - y1);
    // a knight's jump: along the long side first, then the short one
    const pts = (Math.abs(dx) === 1 && Math.abs(dy) === 2) ? [[x1, y1], [x1, y2], [x2, y2]]
      : (Math.abs(dx) === 2 && Math.abs(dy) === 1) ? [[x1, y1], [x2, y1], [x2, y2]] : [[x1, y1], [x2, y2]];
    const [px, py] = pts[pts.length - 2], len = Math.hypot(x2 - px, y2 - py), k = 0.32 / len;
    pts[pts.length - 1] = [x2 - (x2 - px) * k, y2 - (y2 - py) * k];  // the head ends inside the square
    return `<polyline class="${cls}" points="${pts.map((q) => q.join(",")).join(" ")}" fill="none" stroke="rgba(255,172,66,.85)" stroke-width=".17" stroke-linejoin="round" marker-end="url(#ua-head)"/>`;
  };
  const cellAt = (e) => document.elementFromPoint(e.clientX, e.clientY)?.closest(selector);
  root.addEventListener("contextmenu", (e) => { if (e.target.closest(selector)) e.preventDefault(); });
  root.addEventListener("pointerdown", (e) => {
    const cell = e.target.closest(selector);
    if (!cell) return;
    if (e.button === 0) { boardOf(cell).querySelector(":scope > svg.ua")?.remove(); return; }
    if (e.button !== 2) return;
    e.preventDefault();
    from = cell;
  });
  root.addEventListener("pointermove", (e) => {
    if (!from || !(e.buttons & 2)) return;
    const to = cellAt(e);
    preview?.remove(); preview = null;
    if (!to || to === from || boardOf(to) !== boardOf(from)) return;
    const svg = layer(boardOf(from));
    svg.insertAdjacentHTML("beforeend", shape(from, to, "ua-preview"));
    preview = svg.lastElementChild;
  });
  window.addEventListener("pointerup", (e) => {
    if (!from || e.button !== 2) return;
    const a = from, to = cellAt(e);
    from = null; preview?.remove(); preview = null;
    if (!to || boardOf(to) !== boardOf(a)) return;
    const svg = layer(boardOf(a)), key = `${a.dataset.sq || a.dataset.fsq}-${to.dataset.sq || to.dataset.fsq}`;
    const old = svg.querySelector(`[data-k="${key}"]`);
    if (old) { old.remove(); return; }  // drawn again: gone
    svg.insertAdjacentHTML("beforeend", shape(a, to));
    svg.lastElementChild.dataset.k = key;
  });
}
userArrows($("puzzles"), "#pzBoard [data-sq]");
userArrows($("flash"), "#flBoard [data-fsq]");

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
    $("todayBtn").querySelector(".n")?.remove();
    if (d.due) $("todayBtn").insertAdjacentHTML("beforeend", `<span class="n">${d.due}</span>`);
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

// ---------- the coach panel: one place beside the board (under it on a phone) for what to do now, how the
// answer went and why, with the one main button at its foot. The steps at its top say where in the
// exercise the player is. Feedback is never a verdict: right names what was found, not-yet shows the way.
function fbCard({ tone = "", head = "", body = "", why = false, note = "" } = {}) {
  return `<div class="fb ${tone}">${head ? `<b class="fb-head">${escapeHtml(head)}</b>` : ""}${body ? `<p class="fb-body">${escapeHtml(body)}</p>` : ""}${why
    ? `<div class="fb-why"><span class="fb-why-t">${escapeHtml(t("why_title"))}</span><ol class="fb-why-l" aria-busy="true"><li class="skel"></li><li class="skel short"></li></ol></div>` : ""}${note ? `<p class="fb-note">${escapeHtml(note)}</p>` : ""}</div>`;
}

// The engine's reasons, one line each: what the move does now, then where its line pays off.
function fillWhy(box, w) {
  const ol = box?.querySelector(".fb-why-l");
  if (!ol) return;
  const items = [w?.now, w?.later].filter(Boolean);
  if (!items.length) return ol.closest(".fb-why").remove();
  ol.removeAttribute("aria-busy");
  ol.innerHTML = items.map((x) => `<li>${escapeHtml(x)}</li>`).join("");
}

// `now` is the step being done; names.length when every step is done.
const STEP_ICON = { step_find: "puzzle", step_learn: "insight", step_see: "threat", step_threat: "capture", step_defend: "defense", step_transfer: "insight" };
function stepsHtml(names, now) {
  return `<ol class="steps" aria-label="${escapeHtml(t("steps_label"))}">${names.map((n, i) => `<li class="${i < now ? "done" : i === now ? "now" : ""}"${i === now ? ' aria-current="step"' : ""}>
    <img src="icons/tiles/${STEP_ICON[n] || "puzzle"}.png" alt="" title="${escapeHtml(t(n))}"><span>${escapeHtml(t(n))}</span></li>`).join("")}</ol>`;
}
const PZ_STEPS = ["step_find", "step_learn"];

// Enter presses the panel's main button (Next, Continue, Show me...), unless something else has the focus.
document.addEventListener("keydown", (e) => {
  if (e.key !== "Enter" || e.repeat || e.isComposing || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.target.closest?.("input, textarea, select, button, a, [contenteditable]")) return;
  const btn = [...document.querySelectorAll(".panel .btn")].find((b) => b.offsetParent);
  if (btn) { e.preventDefault(); btn.click(); }
});

function renderPuzzle() {
  const p = pz.list[pz.i];
  Object.assign(pz, { tries: 0, selected: null, solved: false });
  const d = pz.data;
  $("puzzles").innerHTML = `
    ${pz.run ? "" : `<p class="muted">${pz.i ? `<button class="linkish back-step" type="button" data-pz="prev">← ${escapeHtml(t("step_back"))}</button> ` : ""}${escapeHtml(t("pz_intro", { due: d.due, total: d.total, learned: d.learned }))}</p>`}
    ${gameLine(p.game, "", `<span class="tools">${flipBtn()}${sizeBtns()}</span>`) || `<p class="src"><span class="tools">${flipBtn()}</span></p>`}
    <div class="pz-head"><span id="pzFace"></span><div class="bubble ib" id="pzQ" role="status" aria-live="polite">${ibHtml({ head: sideHead(p.fen), task: p.prompt, hint: p.name, icon: Sg.svg(Sg.category(p.category)) })}</div></div>
    <div class="pz-board${flipCls()}" id="pzBoard">${boardHtml(p)}</div>
    <aside class="panel" id="pzPanel">${whyChip(p)}<div id="pzSteps">${stepsHtml(PZ_STEPS, 0)}</div>
      <div id="pzFb"></div>
      <div class="row" id="pzRow"><button class="ghost" type="button" data-pz="hint">${escapeHtml(t("hint"))}</button>
        <button class="ghost" type="button" data-pz="skip">${escapeHtml(t("pz_skip"))}</button>
        ${pz.run ? "" : `<span class="muted">${pz.i + 1}/${pz.list.length}</span>`}</div></aside>`;
  $("pzFace").append(blint.set("thinking").el);
}

// The instruction above a board, each part on its own line: who or what (the header), the task, and a quiet
// hint only when it helps. The same block on every board, so the player always looks in one place.
function ibHtml({ head = "", task = "", hint = "", icon = "" } = {}) {
  return `${head ? `<span class="ib-h">${escapeHtml(head)}</span>` : ""}${task ? `<span class="ib-t">${escapeHtml(task)}</span>` : ""}${hint ? `<span class="ib-x">${icon}${escapeHtml(hint)}</span>` : ""}`;
}
function setIb(id, o) { const el = $(id); if (el) el.innerHTML = ibHtml(o); }
const sideHead = (fen) => t(fen.split(" ")[1] === "w" ? "ib_white" : "ib_black");
// Once a position is answered, the task line names the next step, the same step as the panel's main button.
const flNextKind = () => (!fl.run && fl.i === fl.drills.length - 1 ? "finish" : "next");  // what flNext() shows
const drillNext = () => (fl.drills[fl.i].transfer ? "transfer" : flNextKind());  // what afterDrill() shows
const ctaTask = (kind) => t(`ib_go_${kind}`);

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
    if (mine) { pz.selected = sq; board.querySelector(`[data-sq="${sq}"]`).classList.add("sel"); markTargets(board, "sq", p.legal?.[sq]); }
    else markTargets(board, "sq", []);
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
    $("pzFb").innerHTML = fbCard({ tone: "learn", head: t("pz_try_again"), body: p.hint });
    $("pzRow").querySelector("[data-pz=hint]")?.remove();  // the hint is already showing
    blint.set("gentle");
    return;
  }
  pz.solved = true;
  revealOpen($("puzzles"));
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
  $("pzFb").innerHTML = fbCard({ tone: right ? "good gold" : "learn", head: right ? p.solved : t("pz_learn_head", { san: p.answer.san }),
    body: right ? "" : t("pz_learn_body"), why: true, note: schedule?.text || "" });
  if (schedule?.mastery) $("pzFb").firstElementChild.insertAdjacentHTML("beforeend", masteryHtml(schedule.mastery));
  if (schedule?.theme) $("pzFb").firstElementChild.insertAdjacentHTML("beforeend", themeHtml(schedule.theme));
  $("pzSteps").innerHTML = stepsHtml(PZ_STEPS, 1);
  setIb("pzQ", { head: p.name, task: ctaTask("next"), hint: t("pz_after"), icon: Sg.svg(Sg.category(p.category)) });  // answered: now what to look at
  if (pz.run) paintRunBar();
  if (right) goldBurst($("pzFb").firstElementChild);
  // Why the answer works, a few moves into the engine's line.
  fetch(`${SERVER}/api/explain?fen=${encodeURIComponent(p.fen)}&san=${encodeURIComponent(p.answer.san)}&lang=${lang}`)
    .then((r) => (r.ok ? r.json() : null)).catch(() => null).then((w) => {
      if (pz?.list[pz.i] === p) fillWhy($("pzFb"), w);
    });
  $("pzRow").innerHTML = `<button class="btn" type="button" data-pz="next">${escapeHtml(t(pz.run ? "today_continue" : "next"))}</button>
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
  if (pz.run) return runNext(pz.right > 0);
  pz.i += 1;
  if (pz.i < pz.list.length) return renderPuzzle();
  const more = pz.data.due > pz.list.length;
  $("puzzles").innerHTML = `
    <div class="pz-head"><span id="pzFace"></span><div class="bubble"><b>${escapeHtml(t("pz_done_title"))}</b>
      <p>${escapeHtml(t("pz_done_score", { right: pz.right, n: pz.list.length }))}</p></div></div>
    ${more ? `<div class="row"><button class="ghost" type="button" data-pz="more">${escapeHtml(t("pz_more"))}</button></div>` : ""}`;
  $("pzFace").append(blint.set(pz.right >= pz.list.length / 2 ? "happy" : "idle").el);
}

makeDraggable($("puzzles"), {
  selector: "#pzBoard [data-sq]", attr: "sq",
  canPick: (sq) => !!pz && !pz.solved && pieceSide(pz.list[pz.i], sq) === sideToMove(pz.list[pz.i]),
  targets: (sq) => (pz.list[pz.i].legal ? pz.list[pz.i].legal[sq] || [] : null),
  onMove: (from, to) => { $("pzBoard").querySelectorAll(".sel, .wrong").forEach((el) => el.classList.remove("sel", "wrong")); attempt(from, to); },
});

$("puzzles").addEventListener("click", (e) => {
  const sq = e.target.closest("[data-sq]")?.dataset.sq;
  if (sq) return onSquare(sq);
  const act = e.target.closest("[data-pz]")?.dataset.pz;
  const p = pz?.list[pz.i];
  if (act === "hint" && p) { $("pzFb").innerHTML = fbCard({ tone: "info", head: t("hint"), body: p.hint }); e.target.closest("[data-pz]").remove(); blint.set("idle"); }
  if (act === "skip" && pz?.run && !pz.solved) return runSkip();
  if (act === "skip" || act === "next") nextPuzzle();
  if (act === "more") loadPuzzles();
  if (act === "prev" && pz.i > 0) { pz.i -= 1; renderPuzzle(); }
});



// ---------- flash drills: see the danger, name the threat, find the defence ----------
// A position from the player's own games shows for a few seconds and is gone; the player taps the
// piece in danger (see it). Then they play the opponent's punishing move on the full board (name it),
// and the board shrinks to the kernel with the pattern's name. Last, one move back, they play a move
// that would have held (stop it). Every answer the engine rates as good counts, so none is unfair.
// Accuracy and time to see are the score; the other two stages are kept with each answer.

// How long a position stays before it's gone; 0 keeps it on the board until the answer.
const PACES = [4000, 10000, 15000, 0];
let showMs = 0;  // no limit unless the player chooses one
try { const v = localStorage.getItem("flashPace2"); if (v !== null && PACES.includes(+v)) showMs = +v; } catch { /* default */ }
let fl = null; // {drills, i, right, times, t0, answered, timer, score}
let flashPattern = null; // practice one pattern only (from the atlas)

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

// The drill's steps: see the danger, the opponent's move, hold the position, the same idea somewhere new.
function paintFlSteps() {
  const el = $("flSteps");
  if (!el || !fl?.drills?.[fl.i]) return;
  const dr = fl.drills[fl.i];
  const names = ["step_see"];
  if (!dr.safe) {
    if (dr.punish?.length) names.push("step_threat");
    if (dr.defend && dr.before && dr.played) names.push("step_defend");
    if (dr.transfer) names.push("step_transfer");
  }
  const at = { spot: 0, threat: 1, shape: names.indexOf("step_threat") + 1 || 1, defend: names.indexOf("step_defend"),
    transfer: names.indexOf("step_transfer"), done: names.length }[fl.stage] ?? 0;
  const html = names.length > 1 ? stepsHtml(names, at) : "";
  if (el.dataset.k !== html) { el.dataset.k = html; el.innerHTML = html; }
}
new MutationObserver(paintFlSteps).observe($("flash"), { childList: true, subtree: true });

const flBtn = (act, key, cls = "btn") => `<button class="${cls}" type="button" data-fl="${act}">${escapeHtml(t(key))}</button>`;
const flNext = () => (fl.run ? flBtn("run-next", "today_continue") : fl.i === fl.drills.length - 1 ? flBtn("finish", "flash_finish") : flBtn("next", "flash_next"));
const asMove = (m) => ({ from: m.slice(0, 2), to: m.slice(2, 4) });

function renderDrill() {
  const dr = fl.drills[fl.i];
  const turn = dr.fen.split(" ")[1] === "w" ? "white" : "black";
  fl.running = true;
  const back = fl.run ? "" : `<button class="linkish back-step" type="button" data-fl="prev">← ${escapeHtml(t(fl.i ? "step_back" : "back_progress"))}</button>`;
  const tools = `<span class="tools">${fl.run ? "" : timerBtn()}${flipBtn()}${sizeBtns()}</span>`;
  $("flash").innerHTML = `<div class="fl-top">${back}${fl.run ? "" : `<span class="muted">${fl.i + 1}/${fl.drills.length}</span>`}${showMs ? `<div class="fl-timer" style="--pace:${showMs}ms"></div>` : ""}</div>
    ${gameLine(dr.game, "", tools) || `<p class="src">${tools}</p>`}
    <div class="fl-q ib" id="flQ" role="status" aria-live="polite">${ibHtml({ head: sideHead(dr.fen), task: t("flash_task_danger") })}</div>
    <div class="pz-board fl-board${flipCls()}" id="flBoard">${flashBoard(dr)}</div>
    <aside class="panel" id="flPanel">${whyChip(dr)}<div id="flSteps"></div>
      <div id="flFb"><div class="row">${flBtn("safe", "flash_safe", "ghost")}${flBtn("unsure", "flash_unsure", "ghost")}</div></div></aside>`;
  Object.assign(fl, { answered: false, stage: "spot", sel: null, cur: null, posted: false, t0: performance.now() });
  clearTimeout(fl.timer);
  if (showMs) fl.timer = setTimeout(() => $("flBoard")?.classList.add("gone"), showMs);
}

// Stage 1: see it. Which of your pieces is in danger? (Or none: some positions only look dangerous.)
function answerDrill(sq, saidSafe = false) {
  if (fl.answered) return;
  fl.answered = true;
  revealOpen($("flash"));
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
  setIb("flQ", { head: sideHead(dr.fen), task: t("flash_threat_q") });
  if (fl.run) paintRunBar();
  $("flFb").innerHTML = `<div class="pz-fb ${correct ? "good" : ""}">${res}</div><div class="row">${flBtn("show-threat", "flash_show", "ghost")}</div>`;
}

// A decoy: something is attacked, nothing is in danger. The attacked pieces are shown as covered.
function judgeSafe(sq, correct, ms) {
  const dr = fl.drills[fl.i];
  fl.stage = "done";
  $("flBoard").innerHTML = flashBoard(dr, { covered: dr.lure, tapped: sq });
  setIb("flQ", { head: dr.name, task: ctaTask(flNextKind()) });
  if (fl.run) paintRunBar();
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
    if (fl.sel) markTargets($("flBoard"), "fsq", (fl.stage === "defend" ? dr.legal_before : dr.legal)?.[fl.sel]);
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
  setIb("flQ", { head: dr.name, task: ctaTask(dr.defend && dr.before && dr.played ? "defend" : drillNext()), hint: t("ib_red_arrow") });
  if (fl.run) paintRunBar();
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
  setIb("flQ", { head: t("flash_defend_head"), task: t("flash_defend_task"), hint: t("flash_defend_hint", { move: dr.played.san }) });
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
  setIb("flQ", { head: dr.name, task: ctaTask(drillNext()), hint: t("ib_compare_hint") });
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
  setIb("flQ", { head: t(turn === "white" ? "ib_white" : "ib_black"), task: t("flash_task_danger"), hint: t("flash_transfer_q") });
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
  setIb("flQ", { head: dr.name, task: ctaTask(flNextKind()), hint: t("ib_red_arrow") });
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
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...c, lang }),
    });
    fl.score = await r.json();
    // where the pattern stands now, under the feedback (if this drill is still on screen)
    const box = fl.drills[fl.i] === dr && document.querySelector("#flFb > .pz-fb");
    if (box && fl.score?.mastery) box.insertAdjacentHTML("beforeend", masteryHtml(fl.score.mastery));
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

function setPace(ms) {
  showMs = ms;
  try { localStorage.setItem("flashPace2", String(ms)); } catch { /* this visit only */ }
  // the position on the board now follows the new choice
  if (fl?.running && !fl.answered && (fl.stage === "spot" || fl.stage === "transfer")) {
    clearTimeout(fl.timer);
    $("flBoard")?.classList.remove("gone");
    const bar = document.querySelector("#flash .fl-timer");
    if (bar) bar.remove();
    if (showMs) {
      document.querySelector("#flash .fl-top")?.insertAdjacentHTML("beforeend", `<div class="fl-timer" style="--pace:${showMs}ms"></div>`);
      fl.timer = setTimeout(() => $("flBoard")?.classList.add("gone"), showMs);
    }
  }
  if (run) paintRunBar();
  document.querySelectorAll("[data-timer]").forEach((b) => { b.outerHTML = timerBtn(); });
}
const timerBtn = () => `<button class="tool${showMs ? " on" : ""}" type="button" data-timer title="${escapeHtml(t(showMs ? "timer_on" : "timer_off", { s: showMs / 1000 }))}">${Sg.svg("bolt")}<span>${escapeHtml(showMs ? t("timer_on", { s: showMs / 1000 }) : t("timer_off"))}</span></button>`;
document.addEventListener("click", (e) => { if (e.target.closest("[data-timer]")) setPace(showMs ? 0 : 10000); });

// --- 7. play from the other side: the board turns round (the pieces stay upright as it spins) ---
let sideFlip = false;
const flipBtn = () => `<button class="tool" type="button" data-flip title="${escapeHtml(t("flip_hint"))}">${Sg.svg("repeat")}<span>${escapeHtml(t(sideFlip ? "flip_back" : "flip_side"))}</span></button>`;
const flipCls = () => (sideFlip ? " flipped" : "");
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-flip]");
  if (!b) return;
  sideFlip = !sideFlip;
  document.querySelectorAll("#flBoard, #pzBoard").forEach((el) => el.classList.toggle("flipped", sideFlip));
  document.querySelectorAll("[data-flip] span").forEach((el) => { el.textContent = t(sideFlip ? "flip_back" : "flip_side"); });
});

// --- 8. the board's size: the player makes board and frame bigger or smaller, as one object ---
// The size is a share of the board's size before this (the layout's own, from the screen's height): 150% at
// first, 10% a step. It never goes past the room beside the panel (the panel keeps at least 300px on the
// right), nor past the larger of 150% and what fits the screen's height (the page scrolls a little at 150% on
// a short screen, as asked), nor under 60%. Kept per device. Phones keep the full-width board.
const BOARD = { def: 1.5, min: 0.6, step: 0.1, panel: 300, gap: 24 };
let boardScale = Math.min(3, Math.max(BOARD.min, +store.get("boardScale") || BOARD.def));
let boardLimits = { scale: boardScale, lo: BOARD.min, hi: 3 };
const boardPct = (s) => Math.round(s * 100);
const sizeBtns = () => `<button class="tool" type="button" data-size="-1" title="${escapeHtml(t("board_smaller", { p: boardPct(boardLimits.scale) }))}"${boardLimits.scale <= boardLimits.lo + 1e-6 ? " disabled" : ""}>${Sg.svg("smaller")}<span>${escapeHtml(t("board_smaller", { p: boardPct(boardLimits.scale) }))}</span></button>` +
  `<button class="tool" type="button" data-size="1" title="${escapeHtml(t("board_bigger", { p: boardPct(boardLimits.scale) }))}"${boardLimits.scale >= boardLimits.hi - 1e-6 ? " disabled" : ""}>${Sg.svg("bigger")}<span>${escapeHtml(t("board_bigger", { p: boardPct(boardLimits.scale) }))}</span></button>`;
function sizeBoard() {
  for (const sec of [$("flash"), $("puzzles")]) {
    const el = sec.querySelector(":scope > .pz-board");
    if (!el || sec.hidden || !sec.offsetParent || innerWidth <= 720) { sec.classList.remove("sized"); continue; }
    sec.classList.remove("sized");
    const base = el.offsetWidth;  // the layout's own size, as before
    if (!base) continue;
    const wide = innerWidth >= 1200;
    // on a wide screen the board stays centred between two equal side columns, each at least the panel's width
    const cs = getComputedStyle(sec), pad = parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight);
    const room = wide ? sec.clientWidth - pad - 2 * (BOARD.panel + BOARD.gap) : sec.clientWidth - pad;
    const top = el.getBoundingClientRect().top + scrollY;
    // the whole board in view, never taller than the screen: the frame (drawn outside the box) and a margin below
    const fitH = innerHeight - top - 6 - parseFloat(cs.paddingBottom) - 16;
    const maxW = Math.max(base * BOARD.min, Math.min(room, fitH));
    const lo = BOARD.min, hi = Math.max(lo, maxW / base);
    const scale = Math.min(hi, Math.max(lo, boardScale));
    boardLimits = { scale, lo, hi };
    sec.style.setProperty("--board-w", `${Math.round(base * scale)}px`);
    sec.classList.add("sized");
    sec.querySelectorAll("[data-size]").forEach((b) => {
      const up = b.dataset.size === "1", key = up ? "board_bigger" : "board_smaller";
      b.disabled = up ? scale >= hi - 1e-6 : scale <= lo + 1e-6;
      b.title = t(key, { p: boardPct(scale) });
      b.querySelector("span").textContent = t(key, { p: boardPct(scale) });
    });
  }
}
function stepBoard(dir) {
  const { scale, lo, hi } = boardLimits;
  boardScale = dir === 0 ? BOARD.def : Math.min(hi, Math.max(lo, Math.round((scale + dir * BOARD.step) * 10) / 10));
  store.set({ boardScale: String(boardScale) });
  sizeBoard();
}
document.addEventListener("click", (e) => { const b = e.target.closest("[data-size]"); if (b) stepBoard(+b.dataset.size); });
document.addEventListener("keydown", (e) => {
  if (e.ctrlKey || e.metaKey || e.altKey || e.target.closest("input, textarea, select, [contenteditable]")) return;
  const dir = { "+": 1, "=": 1, "-": -1, "0": 0 }[e.key];
  if (dir === undefined || !document.querySelector("#flash > .pz-board, #puzzles > .pz-board")?.offsetParent) return;
  e.preventDefault();
  stepBoard(dir);
});
{
  let queued = 0;
  const later = () => { cancelAnimationFrame(queued); queued = requestAnimationFrame(sizeBoard); };
  const watch = new MutationObserver(later);
  for (const sec of [$("flash"), $("puzzles")]) watch.observe(sec, { childList: true, attributes: true, attributeFilter: ["hidden"] });
  addEventListener("resize", later);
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
    setPace(+pace);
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
  if (act === "prev") { clearTimeout(fl.timer); if (fl.i > 0) { fl.i -= 1; renderDrill(); } else { fl.running = false; go("#/progress"); } }
  if (act === "run-next") { completeDrill(); runNext(fl.cur?.correct); }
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
  if (p.detail === "excluded") return showProfile(excludedCard());
  const building = p.build?.status === "running";
  const spots = p.blind_spots.map((s) => `
    <li>
      <div class="spot-head"><b>${Sg.svg(Sg.category(s.category))}${escapeHtml(s.name)}</b>${s.trend ? tile(s.trend === "better" ? "improving" : "worse", t(`trend_${s.trend}`), `trend ${s.trend}`) : ""}</div>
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
    ${skillsHtml(p.skills)}
    <section class="card" id="atlasBox"><h2>${Sg.svg("atlas")}${escapeHtml(t("atlas_title"))}</h2><p class="muted">${escapeHtml(t("atlas_building"))}</p></section>
    <section class="card"><h2>${escapeHtml(t("blind_spots_title"))}</h2>
      ${p.games ? `<p class="muted">${escapeHtml(t("profile_summary", { g: p.games, m: p.mistakes }))}</p>` : `<p>${escapeHtml(t("profile_empty"))}</p>`}
      ${spots ? `<ol class="spots">${spots}</ol>` : ""}
      ${p.insights.length ? `<ul class="insights">${p.insights.map((x) => `<li>${escapeHtml(x)}</li>`).join("")}</ul>` : ""}</section>
    <details class="more" id="moreBox"><summary>${escapeHtml(t("progress_more"))}</summary>${week}${clockHtml(p.clock)}</details>
    ${p.build?.status === "error" ? `<p class="error">${escapeHtml(t("failed", { error: p.build.error }))}</p>` : ""}
    <div class="build">${progress}</div>`);
  $("buildProfile")?.addEventListener("click", async () => {
    await fetch(`${SERVER}/api/profile/${encodeURIComponent(username)}/build`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ games: 100 }),
    }).catch(() => null);
    loadProfile();
  });
  if (p.gear) {
    const earned = p.gear.filter((g) => g.earned).map((g) => g.id);
    blint.wear(earned);
    $("moreBox").insertAdjacentHTML("beforeend", `<section class="card"><h2>${escapeHtml(t("gear_title"))}</h2>
      <div class="wardrobe"><span id="wardrobeFace"></span><ul>${p.gear.map((g) => `
        <li class="${g.earned ? "earned" : ""}"><b>${g.earned ? "✓ " : ""}${escapeHtml(g.name)}</b>
          <span class="muted">${escapeHtml(g.why)}${!g.earned && g.progress ? ` (${g.progress})` : ""}</span></li>`).join("")}</ul></div>
      <p class="muted">${escapeHtml(t("gear_note"))}</p></section>`);
    $("wardrobeFace").append(new Av.Blint(64).wear(earned).set("happy").el);
  }
  if (building) profileTimer = setTimeout(loadProfile, 2000);
  loadAtlas();
}

makeDraggable($("flash"), {
  selector: "#flBoard [data-fsq]", attr: "fsq",
  canPick: (sq) => {
    if (!fl || !["threat", "defend"].includes(fl.stage)) return false;
    const dr = fl.drills[fl.i], fen = fl.stage === "defend" ? dr.before : dr.fen;
    const ch = parseFen(fen)[sq];
    return !!ch && (ch === ch.toUpperCase()) === (fen.split(" ")[1] === "w");
  },
  targets: (sq) => {
    const dr = fl.drills[fl.i], m = fl.stage === "defend" ? dr.legal_before : dr.legal;
    return m ? m[sq] || [] : null;
  },
  onMove: (from, to) => { fl.sel = null; pickMove(from); pickMove(to); },
});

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
    // the whole row practises the pattern; the button sits right under its name, next to the board
    return `<li class="pat" data-train="${escapeHtml(p.pattern)}">${kernelThumb(p.example)}
      <div class="pinfo"><b>${escapeHtml(p.name)}${p.mastery ? ` <span class="lvl ${p.mastery.level}">${escapeHtml(p.mastery.name)}</span>` : ""}</b>
        ${p.mastery?.next && p.mastery.level !== "new" ? `<span class="lvl-next">${escapeHtml(p.mastery.next)}</span>` : ""}
        <span class="muted">${escapeHtml(p.count === 1 ? t("atlas_once") : t("atlas_count", { n: p.count }))} · ${escapeHtml(seen)}</span>
        <span class="known">${known}</span>${gamesLine(d.transfer?.patterns?.[p.pattern]) ? `<span class="muted">${escapeHtml(gamesLine(d.transfer.patterns[p.pattern]))}</span>` : ""}
        <button class="btn pat-go" type="button">${escapeHtml(t("atlas_train"))}</button></div></li>`;
  };
  // the most frequent five up front; the rest one tap away
  const top = d.patterns.slice(0, 5).map(row).join(""), rest = d.patterns.slice(5);
  const more = rest.length ? `<details class="pats-more"><summary>${escapeHtml(t("atlas_more", { n: rest.length }))}</summary>
    <ol class="pats">${rest.map(row).join("")}</ol></details>` : "";
  box.innerHTML = `<h2>${Sg.svg("atlas")}${escapeHtml(t("atlas_title"))}</h2><p class="muted">${escapeHtml(t("atlas_sub"))}</p>${transferSummary(d.transfer?.summary)}<ol class="pats">${top}</ol>${more}`;
}

// Practice one pattern: a flash round with only its drills.
$("profile").addEventListener("click", (e) => {
  const pattern = e.target.closest("[data-train]")?.dataset.train;
  if (!pattern) return;
  flashPattern = pattern;
  setView("flash");
});

// Think time on usual moves against the moves that decided games, as two bars.
// What the games say: tactics found and missed by theme, the themes to practise, and the rest
// (converting, saving, phases, openings, the clock).
function skillsHtml(s) {
  if (!s) return "";
  const row = (x, good) => `<li class="${good ? "good" : "weak"}"><b>${escapeHtml(x.name)}</b><span class="muted">${escapeHtml([
    x.chances ? (good ? t("sk_found", { f: x.found, n: x.chances }) : t("sk_missed", { m: x.chances - x.found, n: x.chances })) : "",
    !good && x.allowed ? t("sk_allowed", { k: x.allowed }) : ""].filter(Boolean).join(" · "))}</span></li>`;
  const lines = [
    s.attack.chances ? t("sk_attack", { f: s.attack.found, n: s.attack.chances }) : "",
    s.defense.chances ? t("sk_defense", { f: s.defense.found, n: s.defense.chances }) : "",
    s.clock.low.chances >= 3 ? t("sk_clock", { f: s.clock.low.found, n: s.clock.low.chances }) : "",
    s.conversion.games >= 2 ? t("sk_conv", { w: s.conversion.won, n: s.conversion.games }) : "",
    s.saves.games >= 2 ? t("sk_saves", { s: s.saves.saved, n: s.saves.games }) : "",
  ].filter(Boolean);
  const ph = Object.entries(s.phase_loss).filter(([, v]) => v.per_move != null && v.moves >= 20).sort((a, b) => b[1].per_move - a[1].per_move)[0];
  if (ph) lines.push(t("sk_phase", { phase: t(`phase_${ph[0]}`) }));
  const ops = s.openings.length ? `<h3>${escapeHtml(t("sk_openings"))}</h3><ul class="sk-ops">${s.openings.map((o) => `<li><b>${escapeHtml(o.name.replace(/-/g, " "))}</b>
    <span class="muted">${escapeHtml(t(o.color === "white" ? "sk_white" : "sk_black"))} · ${escapeHtml(t("sk_score", { p: Math.round(o.score * 100), n: o.games }))}</span></li>`).join("")}</ul>` : "";
  const all = [...s.themes].sort((a, b) => (b.chances + b.allowed) - (a.chances + a.allowed));
  return `<section class="card skills"><h2>${escapeHtml(t("sk_title"))}</h2><p class="muted">${escapeHtml(t("sk_games", { g: s.games }))}</p>
    ${lines.length ? `<ul class="sk-lines">${lines.map((l) => `<li>${escapeHtml(l)}</li>`).join("")}</ul>` : ""}
    ${s.strengths.length || s.weaknesses.length ? `<div class="sk-cols">
      ${s.strengths.length ? `<div><h3>${escapeHtml(t("sk_strong"))}</h3><ul class="sk-list">${s.strengths.map((x) => row(x, true)).join("")}</ul></div>` : ""}
      ${s.weaknesses.length ? `<div><h3>${escapeHtml(t("sk_weak"))}</h3><ul class="sk-list">${s.weaknesses.map((x) => row(x, false)).join("")}</ul></div>` : ""}
    </div>` : `<p class="muted">${escapeHtml(t("sk_none"))}</p>`}
    ${s.practice.length ? `<p class="sk-practice"><span class="eyebrow">${escapeHtml(t("sk_practice"))}</span>${s.practice.map((x) => `<span class="chip">${escapeHtml(x.name)}</span>`).join("")}</p>` : ""}
    ${ops}
    <details class="sk-all"><summary>${escapeHtml(t("sk_all"))}</summary><ul>${all.map((x) => `<li class="${x.chances || x.allowed ? "" : "unseen"}">
      <b>${escapeHtml(x.name)}</b><span class="muted">${escapeHtml(x.chances || x.allowed ? [x.chances ? t("sk_found", { f: x.found, n: x.chances }) : "",
        x.allowed ? t("sk_allowed", { k: x.allowed }) : ""].filter(Boolean).join(" · ") : t("sk_unseen"))}</span></li>`).join("")}</ul></details></section>`;
}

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
  if (!$("settings").hidden) renderAccount();
});

// ---------- the account: progress saved from the first answer; Lichess or an email to keep it on every device ----------
async function renderAccount(note = "") {
  const box = $("account");
  let me;
  try { me = await (await fetch(`${SERVER}/api/me`)).json(); } catch { box.innerHTML = ""; return; }
  const lichessBtn = (key) => `<a class="ghost lichess-btn" href="${SERVER}/auth/lichess">${escapeHtml(t(key))}</a>`;
  const name = (n) => `<b dir="ltr">${escapeHtml(n)}</b>`;
  const who = me.signed_in
    ? `<p class="acc-who">${me.email ? escapeHtml(t("acc_signed_in", { email: me.email })) : t("acc_signed_in_lichess", { name: name(me.lichess) })}</p>
       ${me.email && me.lichess ? `<p class="acc-who acc-also">${t("acc_lichess_linked", { name: name(me.lichess) })}</p>` : ""}
       ${me.lichess ? "" : `<div class="acc-row">${lichessBtn("acc_lichess_connect")}</div>`}`
    : `<p class="acc-who">${escapeHtml(t("acc_anon"))}</p>
       <div class="acc-row">${lichessBtn("acc_lichess")}</div>
       ${me.email_ok ? `<p class="acc-or muted">${escapeHtml(t("acc_or_email"))}</p>
       <div class="acc-mail"><input id="accEmail" type="email" autocomplete="email" dir="ltr" placeholder="${escapeHtml(t("acc_email_ph"))}">
       <button class="btn" type="button" data-acc="send">${escapeHtml(t("acc_send"))}</button></div>` : ""}`;
  box.innerHTML = `<section id="accPlayer" class="acc-player"></section>
    <h3>${escapeHtml(t("acc_title"))}</h3>${who}${note}
    <div class="acc-row"><a class="ghost" href="${SERVER}/api/me/export" download>${escapeHtml(t("acc_export"))}</a>
      ${me.signed_in ? `<button class="ghost" type="button" data-acc="out">${escapeHtml(t("acc_out"))}</button>` : ""}
      <button class="linkish acc-del" type="button" data-acc="delete">${escapeHtml(t("acc_delete"))}</button></div>
    ${(me.coaches || []).length ? `<h3>${escapeHtml(t("acc_coaches"))}</h3><ul class="acc-coaches">${me.coaches.map((c) => `<li><span>${t("acc_coach_row", { coach: `<b>${escapeHtml(c.name)}</b>`, name: nameHtml(c.username) })}</span>
      <button class="linkish acc-del" type="button" data-leave="${escapeHtml(c.id)}">${escapeHtml(t("acc_coach_leave"))}</button></li>`).join("")}</ul>` : ""}
    <p class="acc-coach-mode"><a class="linkish" href="#/coach" data-close>${escapeHtml(t("acc_coach_mode"))} →</a></p>
    <p class="muted acc-fine">${escapeHtml(t("acc_fine"))} <a href="privacy.html" target="_blank" rel="noopener">${escapeHtml(t("acc_privacy"))}</a></p>`;
  renderPlayer();
}

$("account").addEventListener("click", async (e) => {
  const leave = e.target.closest("[data-leave]")?.dataset.leave;
  if (e.target.closest("[data-close]")) { $("settings").hidden = true; $("settingsBtn").setAttribute("aria-pressed", "false"); return; }
  if (!leave || !confirm(t("acc_coach_leave_sure"))) return;
  await fetch(`${SERVER}/api/me/coaches/${encodeURIComponent(leave)}`, { method: "DELETE" });
  renderAccount();
});

// ---------- coach mode: a coach follows students' training and sets each one a pattern (coaching.py) ----------
// #/coach is the coach's page (name, invite link, students); #/coach/<id> is one student; #/join/<code> is
// what a student sees when they open the coach's link: who is asking and what would be shared.

let coachLink = null;  // the student open in #/coach/<id>
let joinCode = null;   // the invite open in #/join/<code>

const coachBox = (html) => { $("coach").innerHTML = `<div class="coach">${html}</div>`; };
const dayDots = (days) => `<span class="c-days" title="${escapeHtml(t("coach_days"))}">${days.map((on) => `<i class="${on ? "on" : ""}"></i>`).join("")}</span>`;
const pct = (right, n) => (n ? `${Math.round((right / n) * 100)}%` : "–");

function studentRow(s) {
  if (s.excluded) return `<li class="card c-stu off">${nameHtml(s.username)}<span class="muted">${escapeHtml(t("coach_stu_excluded"))}</span></li>`;
  const a = s.activity || { days: [], week: 0, last: null, week_right: 0, week_drills: 0 };
  const top = s.top?.[0];
  const focus = s.focus ? `<span class="c-chip">${Sg.svg("eye")}${escapeHtml(s.focus.name)} · ${escapeHtml(t("coach_focus_prog", { right: s.focus.progress.right, n: s.focus.progress.n }))}</span>` : "";
  return `<li><a class="card c-stu" href="#/coach/${s.id}">
    <div class="c-stu-head"><span class="c-name">${nameHtml(s.username)}</span>${dayDots(a.days)}</div>
    <div class="c-stats">
      <span><b class="num">${a.week}</b> ${escapeHtml(t("coach_week_positions"))}</span>
      <span><b class="num">${pct(a.week_right, a.week_drills)}</b> ${escapeHtml(t("coach_seen"))}</span>
      <span class="muted">${escapeHtml(a.last ? t("coach_last", { when: relTime(a.last) }) : t("coach_never"))}</span></div>
    ${top ? `<p class="muted c-top">${escapeHtml(t("coach_top", { name: top.name, n: top.count }))}</p>` : `<p class="muted c-top">${escapeHtml(t("coach_no_patterns", { n: s.games || 0 }))}</p>`}
    ${focus}</a></li>`;
}

async function loadCoach() {
  if (view !== "coach") return;
  if (coachLink) return loadCoachStudent(coachLink);
  let d;
  try { d = await (await fetch(`${SERVER}/api/coach?lang=${lang}`)).json(); } catch { return coachBox(`<p class="error">${escapeHtml(t("server_down_title"))}</p>`); }
  if (view !== "coach" || coachLink) return;
  const intro = `<h1>${escapeHtml(t("coach_title"))}</h1><p class="today-sub">${escapeHtml(t("coach_sub"))}</p>`;
  if (!d.signed_in) {
    return coachBox(`${intro}<div class="card"><p>${escapeHtml(t(d.email_ok ? "coach_sign_in" : "coach_sign_in_li"))}</p>
      <div class="acc-row"><a class="ghost lichess-btn" href="${SERVER}/auth/lichess">${escapeHtml(t("acc_lichess"))}</a>
      ${d.email_ok ? `<button class="ghost" type="button" data-co="settings">${escapeHtml(t("coach_sign_in_email"))}</button>` : ""}</div></div>`);
  }
  const link = d.invite ? `${location.origin}${location.pathname}#/join/${d.invite.code}` : "";
  const invite = !d.name ? "" : d.invite
    ? `<div class="c-link"><input id="coLink" readonly dir="ltr" value="${escapeHtml(link)}"><button class="btn" type="button" data-co="copy">${escapeHtml(t("coach_copy"))}</button></div>
       <p class="muted">${escapeHtml(t("coach_link_until", { when: new Date(d.invite.expires_at * 1000).toLocaleDateString(lang) }))}
       <button class="linkish" type="button" data-co="invite">${escapeHtml(t("coach_new_link"))}</button>
       <button class="linkish" type="button" data-co="revoke">${escapeHtml(t("coach_revoke"))}</button></p>`
    : `<button class="btn" type="button" data-co="invite">${escapeHtml(t("coach_make_link"))}</button>`;
  const studs = d.students.length ? `<ol class="c-list">${d.students.map(studentRow).join("")}</ol>`
    : `<p class="muted">${escapeHtml(t("coach_no_students"))}</p>`;
  coachBox(`${intro}
    <section class="card c-invite"><span class="eyebrow">${escapeHtml(t("coach_invite"))}</span>
      <label for="coName">${escapeHtml(t("coach_name_label"))}</label>
      <div class="c-link"><input id="coName" maxlength="40" value="${escapeHtml(d.name || "")}" placeholder="${escapeHtml(t("coach_name_ph"))}">
        <button class="ghost" type="button" data-co="name">${escapeHtml(t("save"))}</button></div>
      ${d.name ? `<p class="muted">${escapeHtml(t("coach_invite_sub"))}</p>${invite}` : `<p class="muted">${escapeHtml(t("coach_name_first"))}</p>`}</section>
    <h2 class="c-h">${escapeHtml(t("coach_students", { n: d.students.length }))}</h2>${studs}`);
}

async function loadCoachStudent(link) {
  let s;
  const r = await fetch(`${SERVER}/api/coach/students/${encodeURIComponent(link)}?lang=${lang}`).catch(() => null);
  if (!r || !r.ok) return coachBox(`<a class="back" href="#/coach">← ${escapeHtml(t("coach_back"))}</a><p class="error">${escapeHtml(t("coach_stu_gone"))}</p>`);
  s = await r.json();
  if (view !== "coach" || coachLink !== link) return;
  renderCoachStudent(s);
}

function renderCoachStudent(s) {
  const back = `<a class="back" href="#/coach">← ${escapeHtml(t("coach_back"))}</a>`;
  if (s.excluded) return coachBox(`${back}<h1 class="c-title">${nameHtml(s.username)}</h1><p class="muted">${escapeHtml(t("coach_stu_excluded"))}</p>`);
  const a = s.activity;
  const pats = s.patterns || [];
  const opts = pats.map((p) => `<option value="${escapeHtml(p.pattern)}"${s.focus?.pattern === p.pattern ? " selected" : ""}>${escapeHtml(p.name)} (${p.count})</option>`).join("");
  const focus = pats.length ? `<section class="card focus c-focus"><span class="eyebrow">${escapeHtml(t("coach_focus_title"))}</span>
      <p class="muted">${escapeHtml(t("coach_focus_sub"))}</p>
      <select id="coPattern"><option value="">${escapeHtml(t("coach_focus_none"))}</option>${opts}</select>
      <textarea id="coNote" maxlength="280" rows="2" placeholder="${escapeHtml(t("coach_note_ph"))}">${escapeHtml(s.focus?.note || "")}</textarea>
      <div class="acc-row"><button class="btn" type="button" data-co="focus">${escapeHtml(t("coach_focus_save"))}</button>
      ${s.focus ? `<span class="muted">${escapeHtml(t("coach_focus_since", { when: relTime(s.focus.since), right: s.focus.progress.right, n: s.focus.progress.n }))}</span>` : ""}</div></section>`
    : `<section class="card"><p class="muted">${escapeHtml(t("coach_no_patterns", { n: s.games || 0 }))}</p></section>`;
  const row = (p) => {
    const rec = p.recognition;
    const known = rec.n ? `<span class="rec"><i style="width:${Math.round((rec.right / rec.n) * 100)}%"></i></span>${escapeHtml(t("atlas_rec", { right: rec.right, n: rec.n }))}`
      : escapeHtml(t("atlas_not_trained"));
    return `<li class="pat${s.focus?.pattern === p.pattern ? " c-on" : ""}">${kernelThumb(p.example)}<div class="pinfo"><b>${escapeHtml(p.name)}</b>
      <span class="muted">${escapeHtml(p.count === 1 ? t("atlas_once") : t("atlas_count", { n: p.count }))} · ${escapeHtml(t("coach_games_n", { n: p.games }))}</span>
      <span class="known">${known}</span></div></li>`;
  };
  const spots = (s.blind_spots || []).map((b) => `<li>${escapeHtml(b.name)} <span class="muted">${escapeHtml(t("in_games", { n: b.games, g: s.window || s.games }))}</span></li>`).join("");
  coachBox(`${back}<h1 class="c-title">${nameHtml(s.username)}${s.mine ? ` <span class="site-tag">${escapeHtml(t("coach_verified"))}</span>` : ""}</h1>
    <div class="c-stats big">
      <span><b class="num">${s.games}</b> ${escapeHtml(t("coach_games"))}</span>
      <span><b class="num">${a.week}</b> ${escapeHtml(t("coach_week_positions"))}</span>
      <span><b class="num">${pct(a.week_right, a.week_drills)}</b> ${escapeHtml(t("coach_seen"))}</span>
      <span>${dayDots(a.days)}</span></div>
    <p class="muted">${escapeHtml(a.last ? t("coach_last", { when: relTime(a.last) }) : t("coach_never"))} · ${escapeHtml(t("coach_total", { n: a.total }))}</p>
    ${focus}
    ${spots ? `<section class="card"><span class="eyebrow">${escapeHtml(t("coach_spots"))}</span><ul class="insights">${spots}</ul></section>` : ""}
    ${pats.length ? `<section class="card atlas"><h2>${Sg.svg("atlas")}${escapeHtml(t("coach_patterns"))}</h2><ol class="pats">${pats.map(row).join("")}</ol></section>` : ""}
    <button class="linkish acc-del" type="button" data-co="remove">${escapeHtml(t("coach_remove"))}</button>`);
}

$("coach").addEventListener("click", async (e) => {
  const act = e.target.closest("[data-co]")?.dataset.co;
  if (!act) return;
  const post = (url, body, method = "POST") => fetch(`${SERVER}${url}`, { method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  if (act === "settings") { $("settings").hidden = false; $("settingsBtn").setAttribute("aria-pressed", "true"); renderAccount(); return; }
  if (act === "copy") {
    const el = $("coLink");
    try { await navigator.clipboard.writeText(el.value); } catch { el.select(); document.execCommand?.("copy"); }
    return toast(t("coach_copied"));
  }
  if (act === "name") {
    const r = await post("/api/coach/name", { name: $("coName").value });
    if (!r.ok) return toast(t("coach_name_bad"));
    return loadCoach();
  }
  if (act === "invite") { await post("/api/coach/invite"); return loadCoach(); }
  if (act === "revoke") { await post("/api/coach/invite", null, "DELETE"); return loadCoach(); }
  if (act === "focus") {
    const r = await post(`/api/coach/students/${coachLink}/focus?lang=${lang}`, { pattern: $("coPattern").value || null, note: $("coNote").value });
    if (!r.ok) return toast(t("coach_focus_bad"));
    renderCoachStudent(await r.json());
    return toast(t("coach_focus_saved"));
  }
  if (act === "remove" && confirm(t("coach_remove_sure"))) {
    await post(`/api/coach/students/${coachLink}`, null, "DELETE");
    go("#/coach");
  }
});

// What a student sees when they open their coach's link: who is asking, what would be shared, and the
// player to share (the name in use; a new visitor picks one first and comes back here).
async function loadJoin() {
  if (view !== "join") return;
  const r = await fetch(`${SERVER}/api/join/${encodeURIComponent(joinCode)}`).catch(() => null);
  if (!r || !r.ok) { store.set({ joinCode: "" }); return coachBox(`<h1>${escapeHtml(t("join_gone_title"))}</h1><p class="today-sub">${escapeHtml(t("join_gone"))}</p>`); }
  const { coach } = await r.json();
  if (!username) {  // a new visitor: the welcome first, then back here
    store.set({ joinCode });
    return coachBox(`<h1>${escapeHtml(t("join_title", { coach }))}</h1><p class="today-sub">${escapeHtml(t("join_need_name"))}</p>
      <a class="btn today-go" href="#/games">${escapeHtml(t("join_pick"))}</a>`);
  }
  coachBox(`<h1>${escapeHtml(t("join_title", { coach }))}</h1>
    <section class="card"><p>${t("join_what", { name: nameHtml(username) })}</p>
      <ul class="insights"><li>${escapeHtml(t("join_sees_1"))}</li><li>${escapeHtml(t("join_sees_2"))}</li><li>${escapeHtml(t("join_sees_3"))}</li></ul>
      <p class="muted">${escapeHtml(t("join_not"))}</p>
      <div class="acc-row"><button class="btn" type="button" data-join="yes">${escapeHtml(t("join_yes"))}</button>
        <a class="ghost" href="#/today">${escapeHtml(t("join_no"))}</a></div></section>`);
  $("coach").querySelector("[data-join=yes]").addEventListener("click", async () => {
    const res = await fetch(`${SERVER}/api/join/${encodeURIComponent(joinCode)}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username }) });
    store.set({ joinCode: "" });
    if (!res.ok) return toast(t("join_failed"));
    go("#/today");
    setTimeout(() => toast(t("join_done", { coach })), 300);
  });
}

// ---------- is this chess.com player you? A code in the profile's Location proves it (identity.py) ----------
let whoState = null;       // {username, mine, excluded} for the name in use
let verifyCode = null;     // {code, minutes, at} while a proof is under way

async function playerState(force = false) {
  if (!username) return null;
  if (!force && whoState?.username === username.toLowerCase()) return whoState;
  try { whoState = await (await fetch(`${SERVER}/api/players/${encodeURIComponent(username)}`)).json(); } catch { return null; }
  return whoState;
}

function excludedCard() {
  return `<div class="card"><h3>${t("who_excluded", { name: nameHtml(username) })}</h3>
    <p class="muted">${escapeHtml(t("excluded_body"))}</p></div>`;
}

async function renderWho(force = false) {
  const bar = $("whoBar");
  if (!["today", "profile"].includes(view) || !username) { bar.hidden = true; return; }
  const s = await playerState(force);
  if (!s || !["today", "profile"].includes(view)) { bar.hidden = true; return; }
  const name = nameHtml(username);
  bar.className = `who-bar ${s.excluded ? "off" : s.mine ? "mine" : "open"}`;
  bar.innerHTML = s.excluded ? `<span>${t("who_excluded", { name })}</span>`
    : s.mine ? `<span class="who-ok" aria-hidden="true">✓</span><span>${t("who_mine", { name })}</span>`
    : isLichess(username) ? `<span>${t("who_public", { name })}</span><a class="linkish" href="${SERVER}/auth/lichess">${escapeHtml(t("who_is_me_li"))}</a>`
    : `<span>${t("who_public", { name })}</span><button class="linkish" type="button" data-who="verify">${escapeHtml(t("who_is_me"))}</button>`;
  bar.hidden = false;
}

$("whoBar").addEventListener("click", (e) => {
  if (!e.target.closest("[data-who]")) return;
  $("settings").hidden = false;
  $("settingsBtn").setAttribute("aria-pressed", "true");
  $("username").value = username;
  renderAccount().then(() => $("accPlayer")?.scrollIntoView({ behavior: "smooth", block: "center" }));
});

async function renderPlayer(note = "") {
  const box = $("accPlayer");
  if (!box) return;
  if (!username) { box.innerHTML = ""; return; }
  const s = await playerState(true);
  if (!s) { box.innerHTML = ""; return; }
  const name = nameHtml(username);
  let body;
  if (isLichess(username) && !s.mine) {
    body = `<p class="acc-who">${t("v_why_li", { name })}</p>
      <div class="acc-row"><a class="ghost lichess-btn" href="${SERVER}/auth/lichess">${escapeHtml(t("acc_lichess"))}</a></div>`;
  } else if (s.mine) {
    body = `<p class="acc-who"><span class="who-ok" aria-hidden="true">✓</span> ${t("v_mine", { name })}</p>
      <div class="acc-row">${s.excluded
        ? `<button class="btn" type="button" data-pl="include">${escapeHtml(t("v_include"))}</button><span class="muted">${escapeHtml(t("v_excluded_now"))}</span>`
        : `<button class="ghost danger" type="button" data-pl="exclude">${escapeHtml(t("v_exclude"))}</button>`}
        ${isLichess(username) ? "" : `<button class="linkish acc-del" type="button" data-pl="release">${escapeHtml(t("v_release"))}</button>`}</div>`;
  } else if (verifyCode) {
    body = `<ol class="v-steps">
        <li>${escapeHtml(t("v_step_copy"))}<div class="v-code"><code dir="ltr">${escapeHtml(verifyCode.code)}</code>
          <button class="ghost" type="button" data-pl="copy">${escapeHtml(t("v_copy"))}</button></div></li>
        <li>${t("v_step_paste", { link: `<a href="https://www.chess.com/settings" target="_blank" rel="noopener">${escapeHtml(t("v_profile_link"))}</a>` })}</li>
        <li>${escapeHtml(t("v_step_check"))}</li></ol>
      <div class="acc-row"><button class="btn" type="button" data-pl="check">${escapeHtml(t("v_check"))}</button>
        <button class="linkish" type="button" data-pl="cancel">${escapeHtml(t("v_cancel"))}</button></div>
      <p class="muted acc-fine">${escapeHtml(t("v_valid", { n: verifyCode.minutes }))}</p>`;
  } else {
    body = `<p class="acc-who">${t("v_why", { name })}</p>
      <div class="acc-row"><button class="btn" type="button" data-pl="start">${escapeHtml(t("v_start"))}</button></div>`;
  }
  box.innerHTML = `<h3>${escapeHtml(t("v_title"))}</h3>${body}${note}`;
}

$("account").addEventListener("click", async (e) => {
  const act = e.target.closest("[data-pl]")?.dataset.pl;
  if (!act) return;
  e.preventDefault();
  const url = `${SERVER}/api/players/${encodeURIComponent(username)}`;
  const say = (cls, key, vars) => `<p class="${cls}">${escapeHtml(t(key, vars))}</p>`;
  const after = async (note) => { await renderPlayer(note); renderWho(true); };
  if (act === "start") {
    const r = await fetch(`${url}/verify`, { method: "POST" }).catch(() => null);
    if (!r || !r.ok) return renderPlayer(say("error", r?.status === 404 ? "v_no_player" : "v_offline"));
    const d = await r.json();
    verifyCode = { code: d.code, minutes: d.minutes };
    return renderPlayer();
  }
  if (act === "copy") {
    try { await navigator.clipboard.writeText(verifyCode.code); toast(t("v_copied")); } catch { /* the code is on screen */ }
    return;
  }
  if (act === "cancel") { verifyCode = null; return renderPlayer(); }
  if (act === "check") {
    const r = await fetch(`${url}/check`, { method: "POST" }).catch(() => null);
    if (!r || !r.ok) return renderPlayer(say("error", "v_offline"));
    const d = await r.json();
    if (d.status === "verified") { verifyCode = null; return after(say("good", "v_done", { name: username })); }
    if (["expired", "too_many", "no_code"].includes(d.status)) verifyCode = null;
    return renderPlayer(say("error", `v_${d.status}`));
  }
  if (act === "exclude") {
    if (!confirm(t("v_exclude_confirm"))) return;
    await fetch(`${url}/exclude`, { method: "POST" });
    return after(say("good", "v_excluded_done"));
  }
  if (act === "include") { await fetch(`${url}/exclude`, { method: "DELETE" }); return after(say("good", "v_included_done")); }
  if (act === "release") { await fetch(url, { method: "DELETE" }); return after(""); }
});

$("account").addEventListener("click", async (e) => {
  const act = e.target.closest("[data-acc]")?.dataset.acc;
  if (!act) return;
  e.preventDefault();
  if (act === "send") {
    const email = $("accEmail").value.trim();
    const r = await fetch(`${SERVER}/api/auth/email`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email }) });
    if (!r.ok) {
      const key = { 429: "acc_too_many", 502: "acc_mail_failed", 503: "acc_mail_off" }[r.status] || "acc_bad_email";
      return renderAccount(`<p class="error">${escapeHtml(t(key))}</p>`);
    }
    const d = await r.json();
    const dev = d.dev_link ? `<p class="acc-dev">${escapeHtml(t("acc_dev"))} <a href="${escapeHtml(d.dev_link)}">${escapeHtml(t("acc_dev_open"))}</a></p>` : "";
    return renderAccount(`<p class="good">${escapeHtml(t(d.sent ? "acc_sent" : "acc_not_sent", { email }))}</p>${dev}`);
  }
  if (act === "out") { await fetch(`${SERVER}/api/auth/logout`, { method: "POST" }); return renderAccount(); }
  if (act === "delete") {
    if (!confirm(t("acc_delete_confirm"))) return;
    await fetch(`${SERVER}/api/me`, { method: "DELETE" });
    renderAccount(`<p class="good">${escapeHtml(t("acc_deleted"))}</p>`);
    updatePuzzleBadge();
  }
});

// After a sign-in or claim link: say what happened, then a clean address.
(() => {
  const m = location.hash.match(/[?&](signin|claimed|lichess)=(\w+)/);
  if (!m) return;
  const key = { "signin:ok": "acc_welcome", "signin:expired": "acc_link_old", "claimed:1": "acc_claimed", "claimed:0": "acc_link_old",
    "lichess:ok": "acc_lichess_ok", "lichess:denied": "acc_lichess_denied", "lichess:expired": "acc_lichess_expired",
    "lichess:offline": "acc_lichess_offline" }[`${m[1]}:${m[2]}`];
  history.replaceState(null, "", "#/today");
  if (key) setTimeout(() => toast(t(key)), 300);
})();

function toast(text, action = null) {
  document.querySelectorAll(".toast.act").forEach((o) => o.remove());
  const el = document.createElement("div");
  el.className = `toast${action ? " act" : ""}`;
  el.setAttribute("role", "status");
  el.textContent = text;
  if (action) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = action.label;
    b.addEventListener("click", () => { el.remove(); action.act(); });
    el.append(" · ", b);
  }
  document.body.append(el);
  setTimeout(() => el.classList.add("out"), action ? 5600 : 4200);
  setTimeout(() => el.remove(), action ? 6200 : 4800);
}

$("settings").addEventListener("submit", async (e) => {
  e.preventDefault();
  username = $("username").value.trim();
  lang = $("lang").value;
  store.set({ username, lang });
  verifyCode = null;
  applyLang();
  loadProfile();
  updatePuzzleBadge();
  if (view === "puzzles") loadPuzzles();
  $("settings").hidden = true;
  $("settingsBtn").setAttribute("aria-pressed", "false");
  currentGameId = undefined;
  homeN = 25;
  go("#/today");
});

// A new game in the tab resets the panel, so an old review never sits
// next to a game that is being played.
addEventListener("hashchange", route);

username = store.get("username");
lang = store.get("lang") || lang;
applyLang();
route();
updatePuzzleBadge();
