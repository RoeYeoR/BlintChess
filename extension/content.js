// The coach on the chess.com page: a small button once the game is over, and
// a card next to the board that replays the moment that decided the game on
// chess.com's own board: rewind, freeze, an "X-ray" of what the opponent
// could do, a chance to find that move yourself, the better move, and one
// thing that went well. Everything that touches the page's DOM goes through
// ChessCoachAdapter (adapter.js); this file only knows about our own UI.
// The coach has a face, Blint (avatar.js), and speaks the player's language
// (i18n.js here; the review itself comes written from the server).
//
// The words come from templates filled with engine facts (replay.py), so a
// review costs nothing and is ready as soon as Stockfish finishes.
//
// When the player finishes a game on this page, the coach opens by itself a
// moment later, in a tone that fits the result: a short, gentle review after
// a loss (shorter still after a run of losses), a celebration after a win.
//
// Before a game, in the lobby, Blint gives one mission from the player's
// blind-spot profile (and a warm-up from their own games); after it, the
// review says whether the mission held.
//
// Fair play: nothing is shown during a game. The briefing leaves the moment
// a game starts on the page (a move, a piece moving, or a new URL). The coach opens only once the
// page shows the result, or the server confirms the game is in the player's
// public archive, which only holds finished games.

(() => {
  const A = globalThis.ChessCoachAdapter;
  const I = globalThis.ChessCoachI18n;
  const Av = globalThis.ChessCoachAvatar;
  const V = globalThis.ChessCoachVoice;
  const S = globalThis.ChessCoachSigils;
  // The other content scripts load first (manifest.json). If one is missing, the extension was
  // updated without a reload: say so once instead of failing on every call.
  if (!A || !I || !Av || !V || !S) {
    console.warn("BlintChess: reload the extension in chrome://extensions, then refresh this page.");
    return;
  }
  let layout = "stage"; // side panel setting: "stage" (around the board) or "card"
  let talkMode = true; // the review told on the board itself (side panel setting; on unless turned off)
  let voiceOn = false; // off until the player turns it on (and browsers want a click before speaking anyway)
  let lang = I.detect(); // replaced by the side panel setting once storage answers
  const t = (key, vars) => I.t(lang, key, vars);
  const GAME_URL_RE = /\/game\/(?:live\/|daily\/)?(\d{5,})/;
  const LOBBY_RE = /^\/play\/online(?:\/new)?\/?$/; // where a live game is chosen and started
  const MISSION_TTL_MS = 3 * 3600 * 1000; // a briefing counts for games started within this time
  const BRIEF_SNOOZE_MS = 10 * 60 * 1000; // after "let's go", no new briefing for a while
  const RECENT_GAME_S = 15 * 60; // a game that ended this recently gets analysed straight away
  const RM = matchMedia("(prefers-reduced-motion: reduce)").matches;

  // After the extension is reloaded or updated, this copy of the script keeps running in tabs that
  // were already open, but every chrome.* call throws "Extension context invalidated". It checks
  // first, and once disconnected it removes itself (the new copy takes over after a refresh).
  const connected = () => {
    try {
      return Boolean(chrome.runtime?.id);
    } catch {
      return false;
    }
  };
  const local = {
    get: (keys) => (connected() ? chrome.storage.local.get(keys).catch(() => ({})) : Promise.resolve({})),
    set: (items) => (connected() ? chrome.storage.local.set(items).catch(() => {}) : Promise.resolve()),
    remove: (keys) => (connected() ? chrome.storage.local.remove(keys).catch(() => {}) : Promise.resolve()),
  };

  // Our typefaces ship with the extension; @font-face must live in the page (shadow roots ignore it).
  function injectFonts() {
    if (document.getElementById("blint-fonts") || !connected()) return;
    const url = (file) => chrome.runtime.getURL(`fonts/${file}`);
    const HE = "U+0307-0308, U+0590-05FF, U+200C-2010, U+20AA, U+25CC, U+FB1D-FB4F";
    const LA = "U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+0304, U+0308, U+0329, U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD";
    const face = (family, file, range, weight = "400") =>
      `@font-face{font-family:"${family}";src:url("${url(file)}") format("woff2");font-weight:${weight};font-display:swap;unicode-range:${range}}`;
    const style = document.createElement("style");
    style.id = "blint-fonts";
    style.textContent = [
      face("Blint Display", "secular-one-hebrew.woff2", HE), face("Blint Display", "secular-one-latin.woff2", LA),
      face("Blint Body", "assistant-hebrew.woff2", HE, "200 800"), face("Blint Body", "assistant-latin.woff2", LA, "200 800"),
      face("Blint Mono", "jetbrains-mono-latin.woff2", LA, "100 800"),
    ].join("");
    document.head.append(style);
    // The card's light is three colors that glide from one moment to the next.
    for (const [name, value] of [["--blint-a1", "#2fb5a8"], ["--blint-a2", "#4c5fd8"], ["--blint-a3", "#0f2a3e"]]) {
      try { CSS.registerProperty({ name, syntax: "<color>", inherits: true, initialValue: value }); } catch { /* already registered */ }
    }
  }
  injectFonts();

  const api = (path, method = "GET", body) =>
    new Promise((resolve) => {
      if (!connected()) return resolve({ ok: false, status: 0 });
      try {
        chrome.runtime.sendMessage({ type: "api", path, method, body }, (r) => {
          void chrome.runtime.lastError; // no answer (worker stopped, extension reloaded): treated as a failed request
          resolve(r || { ok: false, status: 0 });
        });
      } catch {
        resolve({ ok: false, status: 0 });
      }
    });

  // A tag is a symbol and a word: <span class="tag">{symbol}{label}</span>.
  const tag = (key, label, cls = "") => `<span class="tag ${cls}">${S.svg(key)}${esc(label)}</span>`;
  const chip = (motif, name) => `<span>${S.svg(S.motif(motif))}${esc(name)}</span>`;
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  // Moves inside Hebrew text keep their order when wrapped left-to-right.
  const MOVE_RE = /(?<![A-Za-z0-9.])((?:\d+\.(?:\.\.)?)?(?:O-O-O|O-O|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?)[+#]?(?:\s+(?:\d+\.(?:\.\.)?)?(?:O-O-O|O-O|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?)[+#]?)*)(?![A-Za-z0-9])/g;
  const GLYPH_OF = { K: "♔", Q: "♕", R: "♖", B: "♗", N: "♘" };
  const token = (san) => {
    const piece = GLYPH_OF[san.replace(/^\d+\.(\.\.)?/, "")[0]];
    return `<bdi class="san"${piece ? ` data-p="${piece}"` : ""}>${san}</bdi>`;
  };
  // A run of moves ("cxd5 Bb3 Nf6") keeps its left-to-right order inside Hebrew text.
  const runHtml = (run) => {
    const moves = run.split(/\s+/);
    return moves.length > 1 ? `<bdi dir="ltr" class="run">${moves.map(token).join(" ")}</bdi>` : token(run);
  };
  const prose = (s) => esc(s).replace(MOVE_RE, runHtml);
  const sleep = (ms) => new Promise((r) => setTimeout(r, RM ? Math.min(ms, 60) : ms));

  // ---------- state ----------

  let gameId = null;
  let username = "";
  let review = null; // server response: moves, positions, win chances and the replay
  let steps = []; // the replay's scenes, built from what this game has
  let step = 0;
  let run = 0; // bumps on every scene change, so an older scene's animation stops
  let watcher = null;
  let statusTimer = null;
  let autoOpen = true; // side panel setting
  // The game played on this page: how many moves it had while it was on, and its result once over.
  let live = null; // {id, moves, grew, over, mood, color, sans, text}
  let streak = 0; // losses in a row, across tabs
  let memory = null; // what the profile says about this game's mistake ({text}), once the review is in
  let missionResult = null; // whether this game kept the mission from the briefing before it
  let newGear = []; // accessories earned since the player last saw Blint: celebrated once
  let briefOn = true; // side panel setting
  let brief = null; // null: none yet; {board, data}: on screen; false: nothing to say on this visit
  let briefSnoozed = 0;

  // ---------- shadow DOM shell ----------

  const host = document.createElement("chesscoach-card");
  const root = host.attachShadow({ mode: "closed" });
  // Our own identity, deliberately unlike chess.com (no green, no 3D buttons),
  // so the player can always tell the coach is an add-on and not part of the site.
  root.innerHTML = `<style>
    :host{all:initial}
    *{box-sizing:border-box}
    [hidden]{display:none!important}
    /* Tokens. Neutral by design, so the coach sits well beside any board theme the player chose:
       graphite and slate surfaces, ivory text, opaque everywhere. Lavender (Blint's tuft) is the one color
       for action and state; green-teal, coral and amber only carry meaning (good, mistake, idea). */
    .wrap{--bg:#171a1d;--surface:#22272b;--surface-2:#2a3035;--line:#363c42;--text:#f1f0ec;--muted:#899298;
      --text-2:#c9cac6;--text-3:#899298;--line-soft:rgba(241,240,236,.08);--panel:rgba(241,240,236,.04);
      --accent:#a49ad4;--accent-hi:#b6addf;--on-accent:#1c1830;--good:#5fbf9f;
      --r-sm:8px;--r-md:12px;--r-lg:16px;--ease:cubic-bezier(.2,.8,.2,1);
      --brand:var(--accent);--brand-2:var(--accent);
      --amber:#e9b04f;--coral:#ef7c6c;
      transition:--blint-a1 1.4s ease,--blint-a2 1.4s ease,--blint-a3 1.4s ease;
      --display:"Blint Display","Segoe UI",system-ui,sans-serif;--mono:"Blint Mono",Consolas,monospace;
      --body:"Blint Body","Segoe UI",system-ui,-apple-system,sans-serif;
      font:14px/1.6 var(--body);color:var(--text)}
    .launcher{position:fixed;z-index:2147483001;bottom:24px;right:24px;display:flex;align-items:center;gap:10px;
      background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:999px;
      padding:7px 16px 7px 8px;font:700 14px/1 var(--body);cursor:pointer;
      box-shadow:0 10px 28px rgba(0,0,0,.45)}
    .launcher:hover{border-color:var(--brand)}
    .launcher small{font-weight:600;color:var(--brand)}

    @keyframes pulse{50%{transform:scale(1.08)}}
    .card{position:fixed;z-index:2147483001;width:360px;max-width:calc(100vw - 32px);display:flex;flex-direction:column;
      background:var(--surface);border:1px solid var(--line-soft);isolation:isolate;
      border-radius:var(--r-lg);overflow:hidden;box-shadow:0 24px 56px rgba(0,0,0,.55);
      animation:rise .45s cubic-bezier(.2,.8,.2,1)}
    /* The light behind the card: three soft colors that follow the moment, under a dark veil for reading. */
    .aurora,.veil{display:none!important}
    .aurora{position:absolute;inset:-30%;z-index:-2;pointer-events:none;opacity:.38;filter:blur(36px);
      background:radial-gradient(40% 32% at 25% 12%,var(--blint-a1,#2fb5a8),transparent 70%),
                 radial-gradient(45% 36% at 80% 22%,var(--blint-a2,#4c5fd8),transparent 70%),
                 radial-gradient(60% 45% at 50% 95%,var(--blint-a3,#0f2a3e),transparent 75%);
      animation:drift 18s ease-in-out infinite alternate}
    .veil{position:absolute;inset:0;z-index:-1;pointer-events:none;
      background:linear-gradient(180deg,rgba(11,20,29,.2),rgba(11,20,29,.7) 38%,rgba(11,20,29,.82))}
    @keyframes drift{50%{transform:translate(4%,-3%) rotate(6deg)}100%{transform:translate(-3%,4%) rotate(-4deg)}}
    .caret{display:inline-block;width:2px;height:.95em;margin-inline-start:2px;vertical-align:-.1em;
      background:var(--accent);animation:blink 1s steps(1) infinite}
    @keyframes blink{50%{opacity:0}}
    @keyframes rise{from{transform:translateY(12px);opacity:0}}
    .card::before{content:"";display:block;height:2px;background:var(--accent);opacity:.7}
    .head{display:flex;align-items:center;gap:10px;padding:8px 14px 6px}
    .content{display:flex;flex-direction:column;min-height:0;overflow:auto}

    .brand{display:flex;flex-direction:column;line-height:1.15}
    .brand b{font:400 15px/1.1 var(--display);letter-spacing:.01em}
    .brand span{font-size:11px;color:var(--text-3)}
    .dots{display:flex;gap:4px;align-items:center;direction:ltr;margin-inline-start:auto}
    .dots i{width:8px;height:3px;border-radius:2px;background:var(--line);transition:background .3s,width .3s}
    .dots i.on{background:color-mix(in srgb,var(--accent) 55%,transparent)}
    /* The chapter you're on shows its symbol. */
    .dots i.now{width:22px;height:18px;border-radius:6px;display:grid;place-items:center;color:var(--on-accent);background:var(--accent)}
    .dots i.now .sigil{width:14px;height:14px}
    .sigil{flex:none;overflow:visible}
    .tag{display:inline-flex;align-items:center;gap:6px}
    .tag .sigil{width:15px;height:15px}
    .x{background:none;border:0;color:var(--text-3);font-size:16px;cursor:pointer;padding:6px;border-radius:var(--r-sm);line-height:1;transition:color .15s,background .15s}
    .x:hover{background:var(--panel)}
    .x:hover{color:var(--text)}
    .card.docked{max-width:none}
    .card.docked .content{flex:1}
    .card.docked .body{padding:20px 22px;gap:14px}
    .card.docked h3{font-size:28px}
    .card.docked .body p{font-size:15px}
    .card.docked .mini{max-width:min(100%,340px)}
    .card.docked .mini.rm{max-width:min(100%,400px)}
    .card.docked .head{padding:12px 18px 8px}
    .x.voice{font-size:15px}
    .pulse{order:2;padding:10px 16px 8px;opacity:.85;transition:opacity .2s}
    .pulse:hover{opacity:1}
    .pulse .graph{position:relative}
    .pdot{position:absolute;width:7px;height:7px;border-radius:50%;transform:translate(-50%,-50%);box-shadow:0 0 0 3px var(--surface);transition:left .3s var(--ease),top .3s var(--ease)}
    .pulse svg{display:block;width:100%;height:52px;direction:ltr}
    .pulse .lbl{display:flex;justify-content:space-between;font-size:11px;color:var(--text-3);padding:2px 2px 0}
    .body{padding:18px 18px 20px;display:flex;flex-direction:column;gap:12px;overflow:auto}
    .body > *{animation:in .32s var(--ease) both}
    .body > *:nth-child(2){animation-delay:.05s}.body > *:nth-child(3){animation-delay:.1s}.body > *:nth-child(4){animation-delay:.15s}
    .late{animation-delay:var(--late,1.2s)!important}
    @keyframes in{from{opacity:0;transform:translateY(4px)}}
    /* The eyebrow says what kind of moment this is; the headline is the insight; the paragraph explains. */
    .tag{align-self:flex-start;font:600 11px/1 var(--mono);letter-spacing:.12em;text-transform:uppercase;color:var(--accent)}
    .tag.bad{color:var(--coral)}.tag.idea{color:var(--amber)}.tag.soft{color:var(--text-3)}
    /* Hebrew has no capitals and doesn't take letter-spacing: the eyebrow is set in the body face instead. */
    .wrap[dir=rtl] .tag{font:700 12px/1 var(--body);letter-spacing:0}
    h3{margin:0;font:400 23px/1.28 var(--display);color:#fff;text-wrap:balance;cursor:default}
    .body p{color:var(--text-2);line-height:1.65;text-wrap:pretty}
    .body > .row:last-child{margin-top:6px}
    .big{font-size:40px;font-weight:800;line-height:1;color:var(--coral);letter-spacing:-.02em}
    p{margin:0}
    .muted,.body p.muted{color:var(--text-3)}
    .hint{border-inline-start:2px solid var(--amber);padding:4px 12px;color:var(--text-2)}
    .facts{margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:8px}
    .facts li{position:relative;padding-inline-start:16px}
    .facts li{color:var(--text-2)}
    .facts li::before{content:"";position:absolute;inset-inline-start:0;top:.62em;width:6px;height:6px;border-radius:50%}
    .facts li.good::before{background:var(--good)}.facts li.bad::before{background:var(--coral)}
    .mission{display:flex;flex-direction:column;gap:4px;border-radius:var(--r-md);padding:10px 14px;background:color-mix(in srgb,var(--good) 10%,transparent)}
    .mission.miss{background:var(--panel)}
    .mission b{font-size:15px}
    .why{font-size:12px}
    .mini{position:relative;flex:none;width:100%;max-width:240px;aspect-ratio:1;align-self:center;direction:ltr;container-type:inline-size;
      border-radius:8px;overflow:hidden;display:grid;grid-template-columns:repeat(8,1fr);grid-template-rows:repeat(8,1fr)}
    .mini i{display:grid;place-items:center;font:normal 10.5cqw/1 "Segoe UI Symbol","Noto Sans Symbols 2",serif}
    .mini i.l{background:#D8D2C7}.mini i.d{background:#34425C}.mini .pcs{width:88%;height:88%;display:block}
    .mini i.w{color:#fbfbf8;text-shadow:0 0 1px #111,0 0 1px #111,0 1px 1px #111}.mini i.b{color:#10151a}
    .mini.rm{max-width:300px}
    #rmBoard{display:flex;justify-content:center}#rmFoot{display:flex;flex-direction:column;gap:8px}
    .mini button{border:0;padding:0;margin:0;cursor:pointer;display:grid;place-items:center;font:normal 10.5cqw/1 "Segoe UI Symbol","Noto Sans Symbols 2",serif;position:relative}
    .mini button.l{background:#c9d4db}.mini button.d{background:#5b7183}
    .mini button.w{color:#fbfbf8;text-shadow:0 0 1px #111,0 0 1px #111,0 1px 1px #111}.mini button.b{color:#10151a}
    .mini button.last{box-shadow:inset 0 0 0 100px rgba(245,181,71,.35)}
    .mini button.sel{box-shadow:inset 0 0 0 3px #f5b547}
    .mini button.tgt::after{content:"";position:absolute;width:28%;height:28%;border-radius:50%;background:color-mix(in srgb,var(--accent) 85%,transparent)}
    .mini svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
    .clock{font-size:13px;color:var(--text-2);border-inline-start:2px solid var(--line);padding:2px 12px}
    .memory{display:flex;flex-direction:column;gap:6px;border-inline-start:2px solid var(--line);background:var(--panel);padding:10px 14px;border-start-end-radius:var(--r-md);border-end-end-radius:var(--r-md)}
    .plan{border-inline-start:2px solid var(--amber);background:rgba(245,181,71,.06);padding:10px 14px;border-start-end-radius:var(--r-md);border-end-end-radius:var(--r-md)}
    .chips{display:flex;flex-wrap:wrap;gap:6px}
    .chips span{display:inline-flex;align-items:center;gap:5px;font-size:12px;font-weight:600;padding:4px 10px 4px 8px;border-radius:999px;
      color:var(--text-2);background:var(--panel);border:1px solid var(--line-soft)}
    .chips span .sigil{color:var(--accent)}
    .chips .sigil{width:15px;height:15px}
    .mission .tag,.memory .tag{margin-bottom:2px}
    .fb{border-radius:var(--r-md);padding:10px 14px;background:color-mix(in srgb,var(--good) 12%,transparent);color:var(--text)}
    .fb.other{background:var(--panel);color:var(--text-2)}
    .rewind{font:700 12px/1 var(--mono);letter-spacing:.12em;color:var(--accent)}
    .row{display:flex;gap:8px;flex-wrap:wrap}
    /* The primary action: "now you". Solid accent, one per scene, a small lift under the pointer. */
    button.btn{font:800 15px/1.15 var(--body);letter-spacing:.01em;border:0;border-radius:var(--r-md);min-height:46px;padding:12px 22px;cursor:pointer;
      color:var(--on-accent);background:var(--accent);position:relative;overflow:hidden;
      box-shadow:inset 0 1px 0 rgba(255,255,255,.25),0 1px 2px rgba(0,0,0,.3);
      transition:background .18s,transform .18s var(--ease),box-shadow .18s}
    button.btn:hover{background:var(--accent-hi);transform:translateY(-1px);
      box-shadow:inset 0 1px 0 rgba(255,255,255,.3),0 6px 16px -6px rgba(0,0,0,.6)}
    button.btn:active{transform:translateY(0) scale(.985);transition-duration:.06s}
    @keyframes sheen{60%,100%{transform:translateX(120%)}}
    button.ghost{font:700 14px/1.15 var(--body);border:1px solid rgba(255,255,255,.12);border-radius:var(--r-md);min-height:42px;padding:10px 16px;cursor:pointer;
      color:var(--text-2);background:transparent;transition:border-color .15s,color .15s,background .15s}
    button.ghost:hover{border-color:color-mix(in srgb,var(--accent) 60%,transparent);color:var(--text);background:var(--panel)}
    button:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
    .foot{padding:8px 16px;border-top:1px solid var(--line-soft);font-size:11px;color:var(--text-3)}
    .san{display:inline-flex;align-items:baseline;gap:3px;font:700 .86em/1.25 var(--mono);unicode-bidi:isolate;direction:ltr;color:#fff;
      padding:1px 6px 2px;border-radius:6px;background:rgba(255,255,255,.08);border:1px solid rgba(255,255,255,.08);
      animation:tokpop .35s cubic-bezier(.2,1.4,.4,1) both}
    .run{unicode-bidi:isolate;direction:ltr}
    .san[data-p]::before{content:attr(data-p);font:400 1.18em/1 "Segoe UI Symbol","Noto Sans Symbols 2",serif;color:var(--accent)}
    @keyframes tokpop{from{transform:scale(.6);opacity:0}}
    /* ---------- the stage: the whole page right of chess.com's sidebar, except the board ---------- */
    .stage-night,.stage-frame,.stage-rail,.stage-eval,.stage-ribbon{display:none;position:fixed;z-index:2147483000}
    .wrap.stage .stage-night,.wrap.stage .stage-frame,.wrap.stage .stage-eval{display:block}
    .wrap.stage .stage-rail,.wrap.stage .stage-ribbon{display:flex}
    .stage-night{background:var(--bg);overflow:hidden;animation:dusk .4s ease-out both}
    .stage-night .aurora{opacity:.16}
    @keyframes dusk{from{opacity:0}}
    /* The board sits in the light: a hairline and a soft shadow, no neon. */
    .stage-frame{pointer-events:none;border-radius:4px;
      box-shadow:0 0 0 1px rgba(255,255,255,.14),0 24px 60px rgba(0,0,0,.5)}
    .stage-rail{align-items:flex-start;justify-content:space-between;direction:ltr;z-index:2147483001}
    .stage-rail::before{content:"";position:absolute;inset-inline:14px;top:13px;height:1px;background:rgba(255,255,255,.08)}
    .stage-rail button{position:relative;background:none;border:0;padding:0;display:grid;justify-items:center;gap:5px;cursor:pointer;
      color:var(--text-3);font:600 10.5px/1 var(--body);transition:color .2s}
    .stage-rail i{width:26px;height:26px;border-radius:var(--r-sm);display:grid;place-items:center;background:var(--surface);border:1px solid var(--line-soft);
      color:var(--text-3);transition:background .25s,color .25s,border-color .25s}
    .stage-rail i .sigil{width:15px;height:15px}
    .stage-rail .done i{color:color-mix(in srgb,var(--accent) 75%,transparent)}
    .stage-rail .now{color:var(--text)}
    .stage-rail .now i{background:var(--accent);color:var(--on-accent);border-color:transparent}
    .stage-rail button:hover{color:var(--text-2)}
    .stage-rail button:hover i{border-color:color-mix(in srgb,var(--accent) 50%,transparent)}
    .stage-rail.compact span{display:none}
    .stage-eval{border-radius:var(--r-sm);overflow:hidden;background:var(--surface);z-index:2147483001}
    .stage-eval i{position:absolute;inset:auto 0 0 0;background:color-mix(in srgb,var(--text) 70%,var(--bg));transition:height .6s cubic-bezier(.3,.7,.2,1)}
    .stage-eval b{position:absolute;inset-inline:0;bottom:7px;text-align:center;font:600 10px/1 var(--mono);color:var(--on-accent)}
    .stage-ribbon{align-items:center;gap:10px;direction:ltr;z-index:2147483001}
    .stage-ribbon .moves{flex:1;min-width:0;display:flex;gap:6px;overflow-x:auto;scrollbar-width:none;scroll-behavior:smooth;padding:4px 2px;
      mask-image:linear-gradient(90deg,transparent,#000 8%,#000 92%,transparent)}
    .stage-ribbon .moves::-webkit-scrollbar{display:none}
    /* The moves: quiet text; the one on the board is lit, the decisive one marked in coral. */
    .mv{flex:none;font:600 13px/1 var(--mono);padding:8px 9px;border-radius:var(--r-sm);background:transparent;
      border:1px solid transparent;color:var(--text-3);cursor:pointer;display:inline-flex;gap:3px;align-items:baseline;transition:color .15s,background .15s}
    .mv .n{color:#6b7378;font-weight:500}
    .mv[data-p]::before{content:attr(data-p);font:400 1.15em/1 "Segoe UI Symbol","Noto Sans Symbols 2",serif;color:inherit;opacity:.8}
    .mv.key{color:var(--coral);background:rgba(255,122,107,.1)}
    .mv.cur{color:#fff;background:rgba(255,255,255,.08);border-color:color-mix(in srgb,var(--accent) 70%,transparent)}
    .mv:hover{color:var(--text);background:var(--panel)}
    .stage-ribbon .nav{flex:none;width:42px;height:42px;border-radius:var(--r-md);background:transparent;border:1px solid rgba(255,255,255,.12);color:var(--text-2);cursor:pointer;font-size:14px;
      transition:background .15s,border-color .15s,transform .15s var(--ease)}
    .stage-ribbon .nav:hover{background:var(--panel);border-color:rgba(255,255,255,.2)}
    .stage-ribbon .nav.go{background:var(--accent);color:var(--on-accent);border:0}
    .stage-ribbon .nav.go:hover{background:var(--accent-hi)}
    .stage-ribbon .nav:active{transform:scale(.96)}
    .stage-ribbon .nav:focus-visible,.stage-rail button:focus-visible,.mv:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
    /* On the stage, the card is the right-hand column: no box of its own, Blint larger, the rail replaces the dots. */
    .wrap.stage .card{background:transparent;border:0;box-shadow:none;border-radius:0;animation:none}
    .wrap.stage .card::before,.wrap.stage .card > .aurora,.wrap.stage .card > .veil,.wrap.stage .dots,.wrap.stage .foot{display:none}
    /* One coaching column: identity, then the insight in a single panel, then the graph as context. */
    .wrap.stage .face .blint{width:54px!important;height:54px!important}
    .wrap.stage .head{padding:4px 4px 14px;gap:12px}
    .wrap.stage .brand b{font-size:17px}
    .wrap.stage .content{background:var(--surface);border:1px solid var(--line-soft);border-radius:var(--r-lg)}
    .wrap.stage .pulse{padding:4px 24px 16px;border-top:1px solid var(--line-soft)}
    .wrap.stage .pulse svg{height:44px}
    .wrap.stage .body{padding:24px 24px 24px;gap:14px}
    .wrap.stage .body h3{font-size:28px}
    .wrap.stage .body p{font-size:16px}
    .wrap.stage button.btn{font-size:16px;min-height:50px;padding:14px 26px}
    /* Play it again on the big board: our board lies exactly over chess.com's, where the eyes already are. */
    .rm-stage{position:fixed;z-index:2147483000;display:none}
    .rm-stage.on{display:block}
    .rm-stage .mini.rm{max-width:none;width:100%;height:100%;border-radius:0;background:transparent}
    /* Over chess.com's board the squares are theirs (the player's theme); we add only the pieces, in the
       player's own set, and marks in chess.com's own language: yellow for the last move and the choice,
       grey dots for where a piece can go, a grey ring around a piece it can take. */
    .mini.rm.over button{background:transparent!important;text-shadow:none}
    .mini.rm.over button.last,.mini.rm.over button.sel{box-shadow:none;background:rgba(255,255,51,.42)!important}
    .mini.rm.over button.tgt::after{width:33%;height:33%;background:rgba(0,0,0,.16)}
    .mini.rm.over button.tgt.cap::after{width:88%;height:88%;background:none;box-shadow:inset 0 0 0 1.4cqw rgba(0,0,0,.16)}
    .mini.rm .pc{position:absolute;inset:0;background:center/100% 100% no-repeat;pointer-events:none}
    .mini.rm.over button.w:not(:has(.pc)){color:#fbfbf8;text-shadow:0 0 1px #111,0 0 1px #111,0 1px 1px #111}
    .mini.rm button.lift .pc{opacity:0}
    .rm-ghost.img{width:var(--s);height:var(--s);background:center/100% 100% no-repeat;transform:translate(-50%,-50%) scale(1.08)}
    .mini.rm button.mine{cursor:grab}
    .mini.rm:not(.over) button.mine:hover{filter:brightness(1.12)}
    .mini.rm button.lift{color:transparent!important;text-shadow:none!important}
    .mini.rm.busy{cursor:progress}
    .mini.rm.busy button{pointer-events:none}
    .rm-ghost{position:fixed;z-index:2147483003;pointer-events:none;transform:translate(-50%,-55%) scale(1.15);
      font-family:"Segoe UI Symbol","Noto Sans Symbols 2",serif;line-height:1;filter:drop-shadow(0 8px 10px rgba(0,0,0,.45))}
    .rm-ghost.w{color:#fbfbf8;text-shadow:0 0 1px #111,0 0 1px #111,0 1px 1px #111}.rm-ghost.b{color:#10151a}
    /* ---------- the sheet (phones, narrow windows): under the board, its top edge a rolled-up blintz ---------- */
    .sheet-roll{display:none}
    .wrap.sheet .stage-rail{display:flex}
    .wrap.sheet.has-rail .dots{display:none}
    .wrap.sheet .card{top:auto!important;bottom:0;max-width:none;border-radius:var(--r-lg) var(--r-lg) 0 0;border:0;overflow:visible;isolation:auto;
      background:var(--surface);box-shadow:0 -12px 32px rgba(0,0,0,.5);
      padding-bottom:env(safe-area-inset-bottom,0px);animation:sheetUp .45s cubic-bezier(.2,.8,.2,1);
      transition:height .45s cubic-bezier(.2,.8,.2,1)}
    .wrap.sheet .card.dragging{transition:none}
    @keyframes sheetUp{from{transform:translateY(100%)}}
    .wrap.sheet .card::before,.wrap.sheet .card > .aurora,.wrap.sheet .card > .veil{display:none}
    /* The roll: a chessboard crêpe across the top edge; drag it or tap it. */
    .wrap.sheet .sheet-roll{display:block;position:absolute;inset-inline:-4px;top:-9px;height:18px;border-radius:9px;z-index:3;
      background:repeating-linear-gradient(90deg,#e9c47a 0 9px,#b77834 9px 18px);border:1.5px solid #6e4114;cursor:grab;touch-action:none;
      box-shadow:inset 0 4px 5px rgba(255,243,208,.35),inset 0 -5px 5px rgba(58,29,5,.45),0 4px 10px rgba(0,0,0,.35)}
    /* A bigger invisible grip than the roll itself, for thumbs. */
    .wrap.sheet .sheet-roll::after{content:"";position:absolute;inset:-12px 0}
    .wrap.sheet .sheet-roll:active{cursor:grabbing}
    .wrap.sheet .sheet-roll:focus-visible{outline:2px solid var(--amber);outline-offset:3px}
    /* Blint peeks out from behind the roll, his chin under it. */
    .wrap.sheet .face{position:absolute;top:-36px;inset-inline-start:16px;z-index:2}
    .wrap.sheet .face .blint{width:44px!important;height:44px!important}
    .wrap.sheet .head{padding:14px 12px 0;padding-inline-start:70px;min-height:44px}
    .wrap.sheet .brand b{font-size:14px}
    .wrap.sheet .brand span{display:none}
    .wrap.sheet .content{flex:1;min-height:0;overflow:auto;overscroll-behavior:contain}
    .wrap.sheet .body{padding:8px 20px 16px;gap:10px}
    .wrap.sheet .body h3{font-size:clamp(19px,5.2vw,24px)}
    .wrap.sheet .body p{font-size:clamp(14px,3.8vw,15.5px);line-height:1.55}
    .wrap.sheet .body .tag{font-size:10.5px}
    .wrap.sheet.peek .pulse,.wrap.sheet.peek .foot{display:none}
    .wrap.sheet .pulse{padding:6px 20px 8px;border-top:1px solid var(--line-soft)}
    .wrap.sheet .pulse svg{height:34px}
    .wrap.sheet .foot{padding:6px 20px calc(6px + env(safe-area-inset-bottom,0px));border:0;text-align:center}
    .wrap.sheet .row{gap:8px}
    /* On a phone the action takes the width: an easy target under the thumb. */
    .wrap.sheet button.btn{flex:1 1 100%;min-height:48px}
    /* The scene's action stays in reach while its words scroll. */
    .wrap.sheet .body > .row:last-child{position:sticky;bottom:0;z-index:1;margin:6px -20px -16px;padding:10px 20px 14px;
      background:linear-gradient(180deg,transparent,var(--surface) 12px)}
    .wrap.sheet .body{overflow:visible}
    .wrap.sheet button.ghost{flex:1 1 0;min-height:44px}
    .wrap.sheet .stage-rail i{width:24px;height:24px}
    .wrap.sheet .stage-rail i .sigil{width:14px;height:14px}
    /* ---------- the briefing before a game: Blint, one mission, what it's based on, then go ---------- */
    .wrap.briefing .face .blint{width:60px!important;height:60px!important}
    .wrap.briefing .brand b{font-size:17px}
    .wrap.briefing .brand span{color:var(--accent)}
    .body.brief{gap:14px;padding:6px 18px 20px}
    .brief .greet{font-size:14px}
    .brief .mcard{display:flex;flex-direction:column;gap:8px;padding:16px 18px;border-radius:var(--r-lg);
      background:linear-gradient(180deg,color-mix(in srgb,var(--accent) 9%,transparent),color-mix(in srgb,var(--accent) 3%,transparent));
      border:1px solid color-mix(in srgb,var(--accent) 24%,transparent)}
    .brief .mcard h3{font-size:24px}
    .brief .mcard p{font-size:14.5px}
    .brief .mcard .why{font-size:12.5px;color:var(--text-3)}
    .brief .spots{display:flex;flex-direction:column;gap:12px;padding:14px 16px;border-radius:var(--r-lg);background:var(--panel);border:1px solid var(--line-soft)}
    .brief h4{margin:0;font:600 12px/1.3 var(--body);color:var(--text-3)}
    .brief .spots ul{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:12px}
    .brief .spots li{display:grid;grid-template-columns:20px 1fr auto;align-items:center;gap:6px 10px}
    .brief .spots .ic{display:grid;color:var(--text-3)}
    .brief .spots .ic .sigil{width:16px;height:16px}
    .brief .spots li.focus .ic{color:var(--accent)}
    .brief .spots .nm{color:var(--text-2);font-size:13.5px;line-height:1.3}
    .brief .spots li.focus .nm{color:var(--text)}
    .brief .spots .ct{font:600 12px/1 var(--mono);color:var(--text-3);direction:ltr}
    .brief .spots .tr{font:600 11px/1 var(--body);margin-inline-start:8px;color:var(--text-3)}
    .brief .spots .tr.better{color:var(--accent)}.brief .spots .tr.worse{color:var(--coral)}
    .brief .spots .bar{grid-column:2/4;height:3px;border-radius:2px;background:rgba(255,255,255,.06);position:relative;overflow:hidden}
    .brief .spots .bar::after{content:"";position:absolute;inset-block:0;inset-inline-start:0;width:calc(var(--w) * 100%);border-radius:2px;
      background:color-mix(in srgb,var(--coral) 65%,transparent);transform-origin:0 50%;animation:grow .6s var(--ease) .25s both}
    @keyframes grow{from{transform:scaleX(0)}}
    .wrap[dir=rtl] .brief .spots .bar::after{transform-origin:100% 50%}
    .brief #warm.open{padding:14px 16px;border-radius:var(--r-lg);background:var(--panel);border:1px solid var(--line-soft)}
    .brief #warm.open .mini{max-width:260px}
    .brief.warming .spots{display:none}
    .brief #warm > .ghost{width:100%;display:flex;align-items:center;justify-content:center;gap:8px}
    .brief #warm > .ghost .sigil{width:15px;height:15px;color:var(--amber)}
    .brief > .row .btn{flex:1}
    /* ---------- the board talks: speech bubbles on the pieces themselves ---------- */
    /* Ivory paper with dark ink reads on every board theme; a stripe says who is talking:
       coral for the opponent's pieces, ivory-grey for yours, green-teal for the better idea, lavender for Blint. */
    .talk{position:fixed;z-index:2147483002;pointer-events:none;left:0;top:0}
    .bubble{pointer-events:auto;position:absolute;width:var(--bw,260px);background:#f7f5ef;color:#1d2125;border-radius:14px;
      padding:10px 14px 12px;box-shadow:0 12px 30px rgba(0,0,0,.38),0 0 0 1px rgba(0,0,0,.06);
      font:500 15px/1.45 var(--body);cursor:pointer;animation:bub .26s var(--ease) both;text-align:start}
    @keyframes bub{from{opacity:0;transform:translateY(6px) scale(.97)}}
    .bubble::before{content:"";position:absolute;inset-block:10px;inset-inline-start:0;width:4px;border-radius:0 4px 4px 0;background:#c9c6bd}
    [dir=rtl] .bubble::before{border-radius:4px 0 0 4px}
    .bubble.who-theirs::before{background:var(--coral)}.bubble.who-good::before{background:var(--good)}.bubble.who-blint::before{background:var(--accent)}
    .bubble .tail{position:absolute;width:14px;height:14px;background:#f7f5ef;transform:rotate(45deg);box-shadow:3px 3px 6px rgba(0,0,0,.12)}
    .bubble.up .tail{bottom:-7px;left:calc(var(--tx) - 7px)}
    .bubble.down .tail{top:-7px;left:calc(var(--tx) - 7px);box-shadow:-2px -2px 5px rgba(0,0,0,.08)}
    .bubble.toleft .tail{right:-7px;top:calc(var(--ty) - 7px)}
    .bubble.toright .tail{left:-7px;top:calc(var(--ty) - 7px);box-shadow:-2px 2px 5px rgba(0,0,0,.1)}
    .bubble.center .tail{display:none}
    .bubble .spk{display:flex;align-items:center;gap:6px;font:700 12px/1.2 var(--body);color:#5f666c;margin-bottom:4px}
    .bubble .spk .g{font:400 19px/1 "Segoe UI Symbol","Noto Sans Symbols 2",serif;color:#1d2125}
    .bubble .spk .n{margin-inline-start:auto;font-weight:600;color:#9aa0a6;direction:ltr}
    .bubble .spk .blint{width:30px!important;height:30px!important}
    .bubble p{margin:0;color:#1d2125;font-size:15.5px}
    .bubble.who-blint p{font:400 17px/1.4 var(--display)}
    .bubble .san{background:rgba(0,0,0,.07);border-color:rgba(0,0,0,.1);color:#111}
    .bubble .san[data-p]::before{color:#6b5fb0}
    .bubble .tt{margin:0 0 4px;font:400 17px/1.35 var(--display);color:#111}
    .bubble .row{margin-top:10px}
    .bubble .ghost{color:#1d2125;border-color:rgba(0,0,0,.18);background:transparent;min-height:36px;padding:8px 12px;font-size:13px}
    .bubble .ghost:hover{border-color:rgba(0,0,0,.4);background:rgba(0,0,0,.04);color:#000}
    .bubble .btn{min-height:38px;padding:9px 16px;font-size:14px}
    .bubble .fb,.bubble .hint{color:#1d2125;margin-top:8px}
    .bubble .fb.other{background:rgba(0,0,0,.05)}
    .bubble .chips span{color:#1d2125;background:rgba(0,0,0,.05);border-color:rgba(0,0,0,.1)}
    .bubble .gold{color:#fff}
    /* ---------- while the board talks: the board, bubbles on it, and one story strip under it ---------- */
    /* No column and no night over chess.com: the page stays the player's, the coach is the board and a strip. */
    .wrap.talking .card,.wrap.talking .stage-night,.wrap.talking .stage-rail,.wrap.talking .stage-eval{display:none!important}
    .wrap.talking:not(.moves-open) .stage-ribbon{display:none!important}
    .wrap.talking.moves-open .story{display:none}
    .wrap.talking .stage-ribbon .nav.back{display:block}
    .story{position:fixed;z-index:2147483001;display:none;flex-direction:column;background:var(--surface);color:var(--text);
      border:1px solid var(--line-soft);border-radius:var(--r-lg);box-shadow:0 14px 34px rgba(0,0,0,.45);overflow:hidden}
    .wrap.talking .story{display:flex}
    .wrap.sheet.talking .story{border-radius:var(--r-lg) var(--r-lg) 0 0;padding-bottom:env(safe-area-inset-bottom,0px)}
    /* Chapters as one segmented line along the top: done, now, to come. */
    .story .prog{display:flex;gap:3px;padding:0 10px;height:4px;margin-top:8px}
    .story .prog button{flex:1;height:4px;border:0;padding:0;border-radius:2px;background:rgba(241,240,236,.12);cursor:pointer}
    .story .prog button.done{background:color-mix(in srgb,var(--accent) 55%,transparent)}
    .story .prog button.now{background:var(--accent)}
    .story .srow{display:flex;align-items:center;gap:12px;padding:8px 10px 10px 12px;min-height:56px}
    .story .sface{flex:none;display:grid}
    .story .sface .blint{width:40px!important;height:40px!important}
    .story .say{flex:1;min-width:0;display:flex;flex-direction:column;gap:2px}
    .story .lbl{font:700 11.5px/1.2 var(--body);color:var(--accent)}
    [dir=ltr] .story .lbl{font:600 10.5px/1.2 var(--mono);letter-spacing:.1em;text-transform:uppercase}
    .story .line{margin:0;font:500 15px/1.4 var(--body);color:var(--text);text-wrap:pretty}
    .story .line.faint{color:var(--text-3);font-size:13.5px}
    .story .line b{font:400 16px/1.35 var(--display);color:#fff}
    .story .ctl{flex:none;display:flex;align-items:center;gap:4px;direction:ltr}
    .story .pct{font:600 12px/1 var(--mono);color:var(--text-3);margin-inline-end:6px;white-space:nowrap}
    .story .ic{width:32px;height:32px;border:0;border-radius:var(--r-sm);background:none;color:var(--text-3);cursor:pointer;font-size:14px;line-height:1}
    .story .ic:hover{background:var(--panel);color:var(--text)}
    .story .nav{width:40px;height:40px;border-radius:var(--r-md);border:1px solid rgba(255,255,255,.12);background:transparent;color:var(--text-2);cursor:pointer;font-size:14px}
    .story .nav.go{background:var(--accent);color:var(--on-accent);border:0}
    .story .nav.go:hover{background:var(--accent-hi)}
    .story .nav:active{transform:scale(.96)}
    @media (max-width:520px){.story .ic[data-stage="moves"],.story .pct{display:none}}
    .story .sacts{flex:none;display:flex;gap:6px;align-items:center}
    .story .sacts:empty{display:none}
    /* At the end there is nothing left to step through: the arrows and the chance step aside for what to do next. */
    .story.ending .nav,.story.ending .pct,.story.ending .ic.auto{display:none}
    .story .sacts .btn{min-height:40px;padding:9px 14px;font-size:13.5px;white-space:nowrap}
    .story .sacts .ghost{min-height:40px;padding:8px 12px;font-size:13px;white-space:nowrap}
    @media (max-width:700px){.story.ending .srow{flex-wrap:wrap}.story.ending .sacts{order:3;width:100%}.story.ending .sacts .btn{flex:1}}
    /* A moment that counts (a mission kept, an accessory earned): the strip turns gold for that line. */
    .story.gold{border-color:color-mix(in srgb,var(--amber) 55%,transparent);
      background:linear-gradient(135deg,color-mix(in srgb,var(--amber) 14%,var(--surface)),var(--surface) 60%)}
    /* Auto-play: a thin bar along the bottom edge fills while the line is read; holding the pointer
       over the bubble or the strip pauses it (and the bar with it). */
    .autobar{position:absolute;inset-inline-start:12px;inset-inline-end:12px;bottom:4px;height:2px;border-radius:2px;
      background:rgba(0,0,0,.08);overflow:hidden;pointer-events:none}
    .autobar::after{content:"";position:absolute;inset:0;background:var(--accent);transform-origin:left;
      animation:autofill var(--dur,4s) linear forwards}
    [dir=rtl] .autobar::after{transform-origin:right}
    .story .autobar{background:rgba(241,240,236,.08);bottom:3px}
    .wrap.held .autobar::after{animation-play-state:paused}
    @keyframes autofill{from{transform:scaleX(0)}}
    .story .ic.auto.off{color:var(--accent)}
    /* A bubble goes on with a tap anywhere on it; a small chevron says so. */
    .bubble .more{margin-inline-start:6px;color:#9aa0a6;font-weight:700}
    .bubble .tnext{margin-top:10px;border:0;background:#1d2125;color:#f7f5ef;font:800 13px/1 var(--body);padding:8px 14px;border-radius:9px;cursor:pointer}
    .bubble .tnext:hover{background:#000}
    /* Gold is kept for three moments: a move found, a mission kept, an accessory earned. */
    .gold{position:relative;overflow:hidden;background:linear-gradient(135deg,#2b2210,#1a1508)!important;
      border:1px solid rgba(245,181,71,.5);border-radius:12px}
    .gold::after{content:"";position:absolute;inset:0;pointer-events:none;
      background:linear-gradient(110deg,transparent 30%,rgba(255,230,160,.22) 50%,transparent 70%);
      transform:translateX(-120%);animation:sheen 2.8s ease-in-out 2 .3s}
    .gtext{background:linear-gradient(100deg,#f5b547 0%,#fff3cf 40%,#f5b547 60%,#c98a1a 100%);background-size:220% 100%;
      -webkit-background-clip:text;background-clip:text;color:transparent;animation:shim 2.6s linear 2 both}
    .gold .tag{color:#f5b547}
    .confetti{position:absolute;z-index:5;width:6px;height:7px;border-radius:2px;pointer-events:none;
      animation:fly .95s cubic-bezier(.2,.8,.3,1) forwards}
    @keyframes fly{0%{opacity:1;transform:translate(-50%,-50%)}100%{opacity:0;transform:translate(calc(-50% + var(--dx)),calc(-50% + var(--dy))) rotate(220deg)}}
    /* A new scene slides in from where the story is going (leftward in Hebrew), with a little blur. */
    .content.enter .body{animation:scene .3s var(--ease) both}
    @keyframes scene{from{opacity:0;transform:translateX(calc(var(--from,24px) / 2));filter:blur(2px)}}
    .live{display:grid;gap:6px}
    .live svg{display:block;width:100%;height:auto;direction:ltr}
    .shimmer{font-weight:700;background:linear-gradient(90deg,var(--muted) 0%,#fff 45%,var(--muted) 60%);background-size:200% 100%;
      -webkit-background-clip:text;background-clip:text;color:transparent;animation:shim 2.2s linear infinite}
    @keyframes shim{from{background-position:120% 0}to{background-position:-80% 0}}
    /* The button: Blint inside a ring that fills while the engine works, and spins in our colors when ready. */
    .orb{position:relative;display:grid;place-items:center;width:46px;height:46px;border-radius:50%;margin:-4px 0;
      background:conic-gradient(var(--brand) calc(var(--p,0) * 1%),rgba(255,255,255,.1) 0)}
    .orb::before{content:"";position:absolute;inset:3px;border-radius:50%;background:var(--bg)}
    .orb > *{position:relative}
    .launcher.ready .orb{background:var(--accent)}
    .spinner{width:22px;height:22px;border-radius:50%;border:3px solid var(--line);border-top-color:var(--brand);animation:spin .8s linear infinite}
    @keyframes spin{to{transform:rotate(360deg)}}
    @media (prefers-reduced-motion:reduce){.card,.body > *,.spinner,.launcher.ready .orb,.launcher.ready .orb > *,.shimmer,.aurora,.gold::after,.gtext,.confetti,.content.enter .body,.caret,.san,button.btn,.bubble,.brief .spots .bar::after,.stage-night,.stage-eval i,.wrap.sheet .card{animation:none!important;transition:none!important}}
    /* Blint is the coach's signature, not a light show: his halo stays faint. */
    .blint .fxback{opacity:.45}
    ${Av.CSS}
  </style><div class="wrap"><div class="stage-night"><div class="aurora"></div></div><div class="stage-frame"></div>
      <nav class="stage-rail"></nav><div class="stage-eval" aria-hidden="true"><i></i><b></b></div>
      <div class="stage-ribbon"><button class="nav" data-stage="prev" type="button">◀</button><div class="moves"></div><button class="nav go" data-stage="next" type="button">▶</button><button class="nav back" data-stage="story" type="button" hidden>✕</button></div>
      <div class="story"><div class="prog"></div><div class="srow"><span class="sface"></span>
        <div class="say"><b class="lbl"></b><p class="line"></p></div><div class="sacts"></div>
        <div class="ctl"><span class="pct"></span><button class="ic auto" type="button" data-stage="auto"></button><button class="ic" type="button" data-stage="moves">☰</button>
          <button class="ic voice" type="button" data-act="voice"></button><button class="ic" type="button" data-act="close">✕</button>
          <button class="nav" type="button" data-stage="prev">◀</button><button class="nav go" type="button" data-stage="next">▶</button></div></div></div>
      <div class="rm-stage"></div><div class="talk" hidden></div><button class="launcher" hidden></button><section class="card" hidden aria-live="polite"></section></div>`;
  const wrap = root.querySelector(".wrap");
  const launcher = root.querySelector(".launcher");
  const card = root.querySelector(".card");
  const coach = new Av.Blint(52); // in the card
  const mini = new Av.Blint(34); // on the button
  document.documentElement.append(host);

  // ---------- placement: next to the board when there is room ----------

  const DOCK_PAD = 8;

  // The stage is for reviews on a wide screen; the lobby's briefing and narrow screens keep the card.
  const stageWanted = () => layout === "stage" && !!gameId && !brief && (!!review || !!loading);
  const STAGE_GAP = 24;

  function place() {
    if (card.hidden) { wrap.classList.remove("stage"); rmStageOff(); talkOff(); return; }
    requestAnimationFrame(() => { placeStory(); placeTalk(); });
    placeRmStage();
    const geo = A.geometry();
    const width = 360;
    // Over chess.com's own side panel when there is one: just the board and the coach.
    const panel = A.sidePanel(geo);
    if (geo && stageWanted()) {
      if (panel && placeStage(geo)) return;
      if (placeSheet(geo)) return;
    }
    wrap.classList.remove("stage", "sheet", "peek", "has-rail");
    card.classList.toggle("docked", !!panel);
    if (panel) {
      card.style.left = `${panel.left + DOCK_PAD}px`;
      card.style.top = `${Math.max(DOCK_PAD, panel.top + DOCK_PAD)}px`;
      card.style.width = `${panel.width - 2 * DOCK_PAD}px`;
      card.style.maxHeight = `${panel.height - 2 * DOCK_PAD}px`;
      card.style.height = brief ? "" : card.style.maxHeight;
      card.style.right = card.style.bottom = "";
      return;
    }
    card.style.width = card.style.height = "";
    if (geo && geo.left + geo.size + 16 + width <= innerWidth - 8) {
      card.style.left = `${geo.left + geo.size + 16}px`;
      card.style.top = `${Math.max(8, geo.top)}px`;
      card.style.right = card.style.bottom = "";
      card.style.maxHeight = `${Math.max(360, geo.size)}px`;
    } else {
      card.style.left = card.style.top = "";
      card.style.right = "16px";
      card.style.bottom = "16px";
      card.style.maxHeight = "75vh";
    }
  }
  // The stage: night over everything right of chess.com's sidebar, with a hole exactly where the board is
  // (so the board stays chess.com's, clickable), and our parts around it. False when there is no room.
  function placeStage(geo) {
    const navRight = A.siteNavRight();
    const W = innerWidth, H = innerHeight;
    const colLeft = geo.left + geo.size + STAGE_GAP;
    // Not wider than a comfortable reading column, so the eyes travel little between board and text.
    const colWidth = Math.min(W - colLeft - 20, 480);
    if (colWidth < 300) return false;
    wrap.classList.remove("sheet", "peek", "has-rail");
    wrap.classList.add("stage");
    card.classList.remove("docked");

    const night = root.querySelector(".stage-night");
    const nx = navRight, nw = W - navRight;
    const bx = geo.left - nx, by = geo.top, bs = geo.size;
    Object.assign(night.style, { left: `${nx}px`, top: "0px", width: `${nw}px`, height: `${H}px`,
      clipPath: `polygon(evenodd, 0 0, ${nw}px 0, ${nw}px ${H}px, 0 ${H}px, 0 0, ${bx}px ${by}px, ${bx}px ${by + bs}px, ${bx + bs}px ${by + bs}px, ${bx + bs}px ${by}px, ${bx}px ${by}px)` });
    Object.assign(root.querySelector(".stage-frame").style, { left: `${geo.left}px`, top: `${geo.top}px`, width: `${bs}px`, height: `${bs}px` });

    // The chapters, above the board.
    const rail = root.querySelector(".stage-rail");
    const above = geo.top;
    rail.hidden = above < 40;
    rail.classList.toggle("compact", above < 62);
    Object.assign(rail.style, { left: `${geo.left}px`, width: `${bs}px`, top: `${Math.max(4, (above - (above < 62 ? 30 : 46)) / 2)}px` });

    // The win-chance column, between the sidebar and the board.
    const evalBar = root.querySelector(".stage-eval");
    const gutter = geo.left - navRight;
    evalBar.hidden = gutter < 44 || !review;
    Object.assign(evalBar.style, { left: `${navRight + gutter / 2 - 9}px`, top: `${geo.top}px`, width: "18px", height: `${bs}px` });

    // The moves, below the board.
    const ribbon = root.querySelector(".stage-ribbon");
    const below = H - (geo.top + bs);
    ribbon.hidden = below < 50 || !review;
    Object.assign(ribbon.style, { left: `${geo.left}px`, width: `${bs}px`, top: `${geo.top + bs + Math.max(4, (below - 44) / 2)}px` });

    // Blint and the scene, in the column to the right (over chess.com's panel).
    Object.assign(card.style, { left: `${colLeft}px`, top: "16px", width: `${colWidth}px`, height: `${H - 32}px`,
      maxHeight: `${H - 32}px`, right: "", bottom: "" });
    return true;
  }

  // ---------- the sheet ----------
  // Scenes where the board is the point keep the sheet low (just Blint, a line and the buttons);
  // reading scenes open it. The player can drag the roll or tap it to switch.
  const BOARD_SCENES = new Set(["rewind", "freeze", "xray", "again", "try", "played", "better", "praise"]);
  let sheetKind = "read"; // "peek" | "read" | "tall", set with each scene
  let sheetUser = null; // a height the player dragged to, until the next scene
  let sheetStep = -1;

  function sheetHeights(geo) {
    const H = innerHeight;
    const below = Math.max(0, H - (geo.top + geo.size));
    return {
      // Low enough for the board; on a short phone it may cover the last rank rather than hide the action.
      peek: Math.min(Math.max(below, 150, Math.round(H * 0.36)), Math.round(H * 0.5)),
      read: Math.max(below, Math.round(H * 0.56)),
      tall: Math.round(H * 0.86),
      min: 120,
      max: Math.round(H * 0.92),
    };
  }

  function placeSheet(geo) {
    const W = innerWidth;
    wrap.classList.remove("stage");
    wrap.classList.add("sheet");
    card.classList.remove("docked");
    // Phones: the full width. Narrow windows on a computer: the board's width (at least 360px).
    const width = W <= 700 ? W : Math.min(W, Math.max(360, geo.size));
    const left = W <= 700 ? 0 : Math.max(0, Math.min(W - width, geo.left + (geo.size - width) / 2));
    const h = sheetHeights(geo);
    // A board scene takes only the height its words need, so the board and the player's bar stay in view.
    // Each scene takes the height its words need, up to its kind's limit, so the board keeps the rest.
    let height = sheetUser;
    if (height == null) {
      wrap.classList.toggle("peek", sheetKind === "peek"); // first, so the graph is counted only when it shows
      const parts = [card.querySelector(".head"), ...(card.querySelector(".content")?.children || []), card.querySelector(".foot")];
      const need = parts.reduce((sum, el) => sum + (el?.offsetHeight || 0), 0) + 16;
      height = Math.min(h[sheetKind], Math.max(h.min, need));
    } else {
      wrap.classList.toggle("peek", height <= h.peek + 4);
    }
    Object.assign(card.style, { left: `${left}px`, width: `${width}px`, height: `${height}px`, maxHeight: "", right: "", bottom: "0px", top: "" });

    // The chapters go in the strip above the board, if there is one.
    const rail = root.querySelector(".stage-rail");
    rail.hidden = geo.top < 34;
    wrap.classList.toggle("has-rail", !rail.hidden);
    rail.classList.add("compact");
    Object.assign(rail.style, { left: `${Math.max(8, geo.left)}px`, width: `${Math.min(geo.size, W - 16)}px`, top: `${Math.max(2, (geo.top - 28) / 2)}px` });
    return true;
  }

  // Drag the roll to resize the sheet; a tap switches between low and open.
  (() => {
    let start = null;
    card.addEventListener("pointerdown", (e) => {
      if (!e.target.closest(".sheet-roll") || !wrap.classList.contains("sheet")) return;
      start = { y: e.clientY, h: card.getBoundingClientRect().height, moved: false };
      card.classList.add("dragging");
      e.target.setPointerCapture(e.pointerId);
    });
    card.addEventListener("pointermove", (e) => {
      if (!start) return;
      const geo = A.geometry();
      if (!geo) return;
      const h = sheetHeights(geo);
      const next = Math.max(h.min, Math.min(h.max, start.h + (start.y - e.clientY)));
      if (Math.abs(start.y - e.clientY) > 5) start.moved = true;
      card.style.height = `${next}px`;
      wrap.classList.toggle("peek", next <= h.peek + 4);
    });
    const end = () => {
      if (!start) return;
      card.classList.remove("dragging");
      const geo = A.geometry();
      if (geo) {
        const h = sheetHeights(geo);
        const current = card.getBoundingClientRect().height;
        sheetUser = start.moved ? current : (current > h.peek + 4 ? h.peek : Math.max(h.read, h.peek + 120));
        place();
      }
      start = null;
    };
    card.addEventListener("pointerup", end);
    card.addEventListener("pointercancel", end);
    card.addEventListener("keydown", (e) => {
      if (!e.target.closest(".sheet-roll") || (e.key !== "Enter" && e.key !== " ")) return;
      e.preventDefault();
      start = { y: 0, h: 0, moved: false };
      end();
    });
  })();

  // The rail (one button per chapter), the moves and the win-chance column follow the replay.
  function paintStage() {
    if (!wrap.classList.contains("stage") && !wrap.classList.contains("sheet")) return;
    const rail = root.querySelector(".stage-rail");
    rail.innerHTML = steps.map((s, i) => {
      const scene = String(s).split(":")[0];
      return `<button type="button" data-chapter="${i}" class="${i < step ? "done" : i === step ? "now" : ""}" title="${esc(t(`ch_${scene}`))}">
        <i>${S.svg(sceneSymbol(s))}</i><span>${esc(t(`ch_${scene}`))}</span></button>`;
    }).join("");
  }

  function buildRibbon() {
    const moves = root.querySelector(".stage-ribbon .moves");
    if (!review) { moves.innerHTML = ""; return; }
    const key = D()?.ply;
    moves.innerHTML = review.sans.map((san, i) => {
      const ply = i + 1, white = ply % 2 === 1;
      const piece = GLYPH_OF[san[0]];
      return `<button type="button" class="mv${ply === key ? " key" : ""}" data-ply="${ply}"${piece ? ` data-p="${piece}"` : ""}>${white ? `<span class="n">${(ply + 1) / 2}.</span>` : ""}${san}</button>`;
    }).join("");
  }

  let shownPly = null;
  function setPly(ply) {
    shownPly = ply;
    if (!review) return;
    const moves = root.querySelector(".stage-ribbon .moves");
    moves.querySelectorAll(".mv.cur").forEach((el) => el.classList.remove("cur"));
    const cur = moves.querySelector(`[data-ply="${ply}"]`);
    if (cur) {
      cur.classList.add("cur");
      // Center the move in the ribbon, from where both actually are on screen.
      const a = cur.getBoundingClientRect(), b = moves.getBoundingClientRect();
      moves.scrollLeft += a.left + a.width / 2 - (b.left + b.width / 2);
    }
    const wp = review.win_probs[Math.max(0, Math.min(ply, review.win_probs.length - 1))];
    root.querySelector(".stage-eval i").style.height = `${Math.round(wp * 100)}%`;
    root.querySelector(".stage-eval b").textContent = Math.round(wp * 100);
    const pct = root.querySelector(".story .pct");
    if (pct) { pct.textContent = `${Math.round(wp * 100)}%`; pct.title = t("story_win"); }
  }

  addEventListener("resize", place);
  addEventListener("scroll", place, { passive: true });
  // Esc leaves the stage (and the review) and gives chess.com back as it was.
  addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !card.hidden && (wrap.classList.contains("stage") || wrap.classList.contains("sheet"))) closeCard();
  });

  // The stage's own controls: chapters, moves, back and next.
  wrap.addEventListener("click", async (e) => {
    const chapter = e.target.closest("[data-chapter]")?.dataset.chapter;
    if (chapter != null) return go(+chapter);
    const ply = e.target.closest("[data-ply]")?.dataset.ply;
    if (ply != null && review) {
      stopWatching();
      await A.goToPly(+ply, game());
      setPly(+ply);
      drawPulse(+ply);
      return;
    }
    if (e.target.closest(".bubble") && !e.target.closest("[data-act]")) return talkNext();
    const act = e.target.closest("[data-stage]")?.dataset.stage;
    if (act === "next" && talk && talk.i < talk.lines.length - 1) return talkNext();
    if (act === "next") return go(step + 1);
    if (act === "prev" && talk && talk.i > 0) return talkGo(talk.i - 1);
    if (act === "prev") return go(step - 1);
    if (act === "auto") return autoToggle();
    if (act === "moves") { wrap.classList.add("moves-open"); place(); return; }
    if (act === "story") { wrap.classList.remove("moves-open"); place(); }
  });

  // ---------- which game, and is it over? ----------

  async function onUrl() {
    const match = location.pathname.match(GAME_URL_RE);
    const id = match ? match[1] : null;
    if (id === gameId) return;
    gameId = id;
    review = null;
    live = null; // a new game: whatever the coach showed belongs to the last one
    memory = null;
    missionResult = null;
    rm = null;
    loading = null;
    closeCard();
    launcher.hidden = true;
    clearTimeout(statusTimer);
    if (id) checkStatus(id);
  }

  async function checkStatus(id) {
    if (id !== gameId) return;
    if (!username) return; // set in the side panel; nothing on the page until then
    const r = await api(`/api/games/${id}/status?username=${encodeURIComponent(username)}&lang=${lang}`);
    if (id !== gameId) return;
    if (!r.ok) return; // server off: stay invisible on the page; the side panel explains
    if (!r.data.finished) {
      statusTimer = setTimeout(() => checkStatus(id), 20000); // a live game, or not archived yet
      return;
    }
    const recent = r.data.ended_at && Date.now() / 1000 - r.data.ended_at < RECENT_GAME_S;
    if (r.data.reviewed || recent) loadReview(id, { silent: true }); // start early; the button shows progress
    if (card.hidden) showLauncher(r.data.reviewed);
  }

  // ---------- before the game: one mission ----------
  // In the lobby only, and only while no game has started on the page.

  const GLYPH = { K: "♔", Q: "♕", R: "♖", B: "♗", N: "♘", P: "♙", k: "♚", q: "♛", r: "♜", b: "♝", n: "♞", p: "♟" };

  function miniBoard(fen, orientation, arrow = null) {
    const rows = fen.split(" ")[0].split("/").map((row) => row.replace(/\d/g, (n) => ".".repeat(+n)).split(""));
    const flip = orientation === "black";
    const cells = [];
    for (let r = 0; r < 8; r++) {
      for (let f = 0; f < 8; f++) {
        const rank = flip ? 7 - r : r, file = flip ? 7 - f : f;
        const ch = rows[rank][file];
        const side = ch === "." ? "" : ch === ch.toUpperCase() ? " w" : " b";
        cells.push(`<i class="${(r + f) % 2 ? "d" : "l"}${side}">${ch === "." ? "" : globalThis.ChessCoachPieces.svg(ch)}</i>`);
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
      svg = `<svg viewBox="0 0 8 8"><defs><marker id="mh" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="3" markerHeight="3" orient="auto"><path d="M0 0L10 5L0 10z" fill="#f5b547"/></marker></defs>
        <line x1="${x1}" y1="${y1}" x2="${x2 - (x2 - x1) * k}" y2="${y2 - (y2 - y1) * k}" stroke="#f5b547" stroke-width=".16" stroke-linecap="round" marker-end="url(#mh)"/></svg>`;
    }
    return `<div class="mini">${cells.join("")}${svg}</div>`;
  }

  function watchLobby() {
    const inLobby = LOBBY_RE.test(location.pathname);
    if (!inLobby || !username || !briefOn) {
      if (brief) hideBriefing();
      brief = null; // the next visit to the lobby may brief again
      return;
    }
    const board = [...A.readTokens()].sort().join();
    if (brief) {
      // A game started: the briefing goes at once, before the first move is even played.
      if (A.moveCount() > 0 || (brief.board && board && board !== brief.board) || A.gameOver().over) {
        hideBriefing();
        brief = false; // and not again until the player is back in the lobby
      }
      return;
    }
    if (brief === null && Date.now() - briefSnoozed > BRIEF_SNOOZE_MS && A.moveCount() === 0) showBriefing(board);
  }

  async function showBriefing(board) {
    brief = { board, data: null }; // claimed now, so the next tick doesn't ask again
    const r = await api(`/api/briefing/${encodeURIComponent(username)}?lang=${lang}`);
    const b = r.ok ? r.data?.briefing : null;
    if (!brief || !LOBBY_RE.test(location.pathname)) return;
    if (!b) { brief = false; return; } // no profile yet: nothing to say, and don't ask again this visit
    brief.data = b;
    if (b.mission) local.set({ mission: { category: b.mission.category, at: Date.now() } });
    steps = [];
    const m = b.mission;
    // The mission first, then what it's built on (the player's own last games), then the way out.
    const games = b.games || 0;
    const spots = (b.spots || []).map((s) => `<li class="${m && s.category === m.category ? "focus" : ""}">
        <span class="ic">${S.svg(S.category(s.category))}</span>
        <span class="nm">${esc(s.name)}${s.trend ? `<span class="tr ${s.trend}">${esc(t(`trend_${s.trend}`))}</span>` : ""}</span>
        <span class="ct">${s.games}/${games}</span>
        <i class="bar" style="--w:${games ? Math.min(1, s.games / games) : 0}"></i></li>`).join("");
    show(`<div class="body brief">
      ${streak >= 3 ? `<p class="muted">${esc(t("brief_streak"))}</p>` : ""}
      <p class="muted greet">${esc(b.greeting)}</p>
      <section class="mcard">${tag(m ? S.category(m.category) : "star", m ? t("brief_mission") : t("brief_clean"))}
        ${m ? `<h3>${esc(m.title)}</h3><p>${prose(m.how)}</p><p class="why">${esc(m.why)}</p>` : `<p>${esc(b.clean)}</p>`}</section>
      ${spots ? `<section class="spots"><h4>${esc(t("brief_spots", { g: games }))}</h4><ul>${spots}</ul></section>` : ""}
      ${b.warmup ? `<div id="warm"><button class="ghost" data-act="warmup">${S.svg("bolt")}${esc(t("warmup_btn"))}</button></div>` : ""}
      <div class="row"><button class="btn" data-act="go">${esc(t("lets_go"))}</button></div></div>`, { pulse: false });
    face(streak >= 3 ? "calm" : "happy");
  }

  function showWarmup() {
    const w = brief?.data?.warmup;
    const el = card.querySelector("#warm");
    if (!w || !el) return;
    el.innerHTML = `<p class="muted why">${esc(w.source)}</p><p>${esc(w.question)}</p>${miniBoard(w.fen, w.orientation)}
      <div class="row"><button class="ghost" data-act="warm-answer">${esc(t("show_answer"))}</button></div>`;
    el.style.cssText = "display:flex;flex-direction:column;gap:8px";
    // The warm-up takes the blind spots' place, so the way out stays in view.
    el.classList.add("open");
    el.closest(".brief")?.classList.add("warming");
    face("thinking");
  }

  function showWarmupAnswer() {
    const w = brief?.data?.warmup;
    const el = card.querySelector("#warm");
    if (!w || !el) return;
    el.querySelector(".mini").outerHTML = miniBoard(w.fen, w.orientation, w.answer);
    el.querySelector(".row").innerHTML = `<p class="fb" id="warmWhy">${prose(w.answer.san)} <span class="muted">…</span></p>`;
    face("thinking");
    // Not just the move: why it works, a few moves into the engine's line.
    api(`/api/explain?fen=${encodeURIComponent(w.fen)}&san=${encodeURIComponent(w.answer.san)}&lang=${lang}`).then((r) => {
      const why = card.querySelector("#warmWhy");
      if (!why) return;
      why.innerHTML = r.ok ? [r.data.now, r.data.later].filter(Boolean).map(prose).join(" ") : prose(w.answer.san);
      face("cheer");
      if (r.ok) speak([r.data.now, r.data.later].filter(Boolean).join(" "));
    });
  }

  function hideBriefing() {
    brief = null;
    if (!gameId) {
      card.hidden = true;
      coach.set("idle");
    }
  }

  // ---------- the end of a game played here ----------
  // A game is "played here" when it moves on while we watch. An old game opened
  // later never does by itself, so it gets the quiet button instead of a pop-up.

  const mood_text = (name) => ({
    tag: t(`mood_${name}_tag`), title: t(`mood_${name}_title`), text: t(`mood_${name}_text`),
  });
  const MOOD_FACE = { win: "happy", draw: "idle", loss: "gentle", streak: "calm" };
  const STREAK = 3;

  function watchGame() {
    if (!gameId || !username) return;
    // Two signs of play, in case the move list is hidden in a narrow window:
    // more moves in the list, or pieces moving on the board.
    const count = A.moveCount();
    const board = [...A.readTokens()].sort().join();
    if (!live || live.id !== gameId) {
      live = { id: gameId, moves: count, board, grew: false, over: false };
      return;
    }
    if (live.over) return;
    if (count > live.moves || (board && live.board && board !== live.board)) live.grew = true;
    live.moves = count;
    live.board = board;
    if (!live.grew) return;
    const end = A.gameOver();
    if (!end.over) return;

    // The game just ended on this page. Only now are its moves read.
    live.over = true;
    live.color = A.bottomColor();
    live.text = end.text;
    live.sans = A.readMoves();
    live.mood = end.winner === null ? "draw" : end.winner === live.color ? "win" : "loss";
    streak = live.mood === "loss" ? streak + 1 : 0;
    local.set({ streak, streakAt: Date.now() });
    clearTimeout(statusTimer);
    if (!autoOpen) return showLauncher(false);
    const id = gameId;
    // A breath first: the player sees the result on chess.com before we appear.
    setTimeout(() => { if (id === gameId && card.hidden) openAfterGame(id); }, live.mood === "loss" ? 3000 : 1500);
  }

  function mood() {
    if (!live?.over || live.id !== gameId) return null;
    return live.mood === "loss" && streak >= STREAK ? "streak" : live.mood;
  }

  function openAfterGame(id) {
    A.dismissGameOver(); // the board itself is where the replay happens
    launcher.hidden = true;
    card.hidden = false;
    if (review) return startReplay();
    loadReview(id, { silent: false });
  }

  function showLauncher(ready) {
    const orb = document.createElement("span");
    orb.className = "orb";
    orb.append(mini.set(ready ? "happy" : loading ? "thinking" : "idle").el);
    launcher.replaceChildren(orb);
    launcher.insertAdjacentHTML("beforeend", `<span>${esc(t("coach"))}</span><small id="lpct">${ready ? esc(t("ready")) : ""}</small>`);
    launcher.classList.toggle("ready", !!ready);
    launcher.hidden = false;
    paintProgress();
  }

  // A small burst of gold and our colors from the middle of an element.
  function goldBurst(el) {
    if (RM || !el || card.hidden) return;
    const box = card.getBoundingClientRect(), r = el.getBoundingClientRect();
    const x = r.left - box.left + r.width / 2, y = r.top - box.top + r.height / 2;
    const colors = ["#e9b04f", "#f1f0ec", "#a49ad4", "#5fbf9f", "#e9b04f", "#ef7c6c"];
    for (let i = 0; i < 22; i++) {
      const a = (i / 22) * Math.PI * 2, d = 50 + (i % 4) * 18;
      const bit = document.createElement("i");
      bit.className = "confetti";
      bit.style.cssText = `left:${x}px;top:${y}px;background:${colors[i % colors.length]};--dx:${Math.cos(a) * d}px;--dy:${Math.sin(a) * d * 0.7}px;animation-delay:${(i % 3) * 25}ms`;
      card.append(bit);
      setTimeout(() => bit.remove(), 1200);
    }
  }

  // How far the engine is: the button's ring, the live heartbeat and the line under it.
  function paintProgress() {
    const pr = loading?.progress;
    const pct = pr?.total ? Math.round((pr.done / pr.total) * 100) : 0;
    const orb = launcher.querySelector(".orb");
    if (orb && !launcher.classList.contains("ready")) {
      orb.style.setProperty("--p", pct);
      const label = launcher.querySelector("#lpct");
      if (label) label.textContent = loading ? `${pct}%` : "";
    }
    const svg = card.querySelector("#livePulse");
    if (svg && pr?.curve?.length) {
      const n = pr.curve.length - 1, X = (i) => 6 + i * (308 / Math.max(pr.total, 1)), Y = (v) => 6 + (1 - v) * 58;
      const now = pr.curve[n], color = now < 0.25 ? CORAL : LAVENDER;
      svg.innerHTML = `<defs><filter id="lg" x="-10%" y="-50%" width="120%" height="200%"><feGaussianBlur stdDeviation="2" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs>
        <line x1="6" x2="314" y1="${Y(0.5)}" y2="${Y(0.5)}" stroke="#223646" stroke-dasharray="3 3"/>
        <polyline points="${pr.curve.map((v, i) => `${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(" ")}" fill="none" stroke="${color}" stroke-width="2.2" stroke-linejoin="round" filter="url(#lg)"/>
        <circle cx="${X(n)}" cy="${Y(now)}" r="4" fill="${color}" filter="url(#lg)"/>`;
    }
    const line = card.querySelector("#liveLine");
    if (line && loading) {
      line.textContent = loading.stage === "writing" || (pr?.total && pr.done >= pr.total) ? t("writing_review")
        : pr?.total ? t("checking_move", { n: Math.max(1, Math.ceil(pr.done / 2)), m: Math.ceil(pr.total / 2) })
        : t("stockfish_working");
    }
  }

  launcher.addEventListener("click", () => {
    A.dismissGameOver();
    launcher.hidden = true;
    card.hidden = false;
    if (review) return startReplay();
    loadReview(gameId, { silent: false });
  });

  // ---------- loading the review ----------
  // The server analyses in the background. We start it once, then ask for its
  // progress every two seconds with short requests.

  const POLL_MS = 2000;
  const MAX_WAIT_MS = 5 * 60 * 1000;
  let loading = null; // {id, started, stage}

  function loadReview(id, { silent }) {
    if (!loading || loading.id !== id) {
      loading = { id, started: Date.now(), stage: "engine" };
      poll(id, "POST");
    }
    if (!silent) renderLoading();
  }

  async function poll(id, method) {
    const r = method === "POST"
      ? await api("/api/reviews", "POST", pageGame(id))
      : await api(`/api/reviews/${id}?lang=${lang}`);
    if (id !== gameId || loading?.id !== id) return;

    if (r.ok && r.data?.status === "running") {
      loading.stage = r.data.stage;
      if (r.data.total) loading.progress = { done: r.data.done, total: r.data.total, curve: r.data.curve };
      paintProgress();
      if (Date.now() - loading.started > MAX_WAIT_MS) return fail(t("too_long"));
      setTimeout(() => poll(id, "GET"), r.data.total ? 1000 : POLL_MS);
      return;
    }
    if (r.ok && r.data?.status === "ready") {
      loading = null;
      review = r.data.review;
      loadMemory(id);
      if (!launcher.hidden) showLauncher(true);
      if (!card.hidden) startReplay();
      return;
    }
    if (method === "GET" && r.status === 404) return poll(id, "POST"); // the server restarted mid-way
    if (r.status === 400 && method === "POST" && live?.sans) {
      // The moves read off the page were refused: drop them and wait for the archive instead.
      console.warn("BlintChess:", r.data?.detail);
      live.sans = null;
      setTimeout(() => poll(id, "POST"), 2000);
      return;
    }
    if (r.status === 404 && live?.over && Date.now() - loading.started < MAX_WAIT_MS) {
      setTimeout(() => poll(id, "POST"), 10000); // it just ended: the archive catches up within minutes
      return;
    }
    fail(
      r.status === 404 ? t("not_archived")
        : r.status === 0 ? t("server_down")
        : r.data?.status === "error" ? t("failed", { error: r.data.error })
        : r.data?.detail ? t("failed", { error: r.data.detail })
        : t("failed_status", { status: r.status }));
  }

  // The moves read off the page after the game ended, for when the archive has not caught up yet.
  function pageGame(id) {
    const body = { username, game_id: id, lang };
    if (live?.over && live.id === id && live.sans?.length && live.color) {
      Object.assign(body, { moves: live.sans, color: live.color, result: live.text });
    }
    return body;
  }

  // The profile is written when the review is saved, so it already counts this game.
  async function loadMemory(id) {
    // A mission from a briefing shortly before counts for this game, once.
    const { mission } = await local.get("mission");
    const fresh = mission && Date.now() - mission.at < MISSION_TTL_MS && live?.over && live.id === id;
    const query = fresh ? `&mission=${encodeURIComponent(mission.category)}` : "";
    const r = await api(`/api/profile/${encodeURIComponent(username)}?lang=${lang}&game_id=${id}${query}`);
    if (id !== gameId || !r.ok) return;
    memory = r.data?.memory || null;
    missionResult = r.data?.mission || null;
    applyGear(r.data?.gear || []);
    if (missionResult) local.remove("mission");
  }

  // Blint wears what was earned; anything new since last time gets its moment at the end of the review.
  async function applyGear(gear) {
    const earned = gear.filter((g) => g.earned);
    coach.wear(earned.map((g) => g.id));
    mini.wear(earned.map((g) => g.id));
    const { seenGear = [] } = await local.get("seenGear");
    newGear = earned.filter((g) => !seenGear.includes(g.id));
  }

  async function loadGear() {
    if (!username) return;
    const r = await api(`/api/gear/${encodeURIComponent(username)}?lang=${lang}`);
    if (r.ok) applyGear(r.data.gear);
  }

  function fail(message) {
    loading = null;
    A.clear(); // stop the scanning beam
    if (!launcher.hidden) showLauncher(false);
    if (!card.hidden) show(`<div class="body"><p>${esc(message)}</p>
      <div class="row"><button class="btn" data-act="retry">${esc(t("retry"))}</button></div></div>`, { pulse: false });
    face("gentle");
  }

  // ---------- shell ----------

  // Built once per language: the head (with the coach's face) stays put between
  // scenes, so Blint keeps blinking and only his expression changes.
  function buildShell() {
    wrap.dir = I.rtl(lang) ? "rtl" : "ltr";
    card.innerHTML = `<div class="aurora"></div><div class="veil"></div>
      <div class="sheet-roll" role="button" tabindex="0" aria-label="${esc(t("sheet_handle"))}" title="${esc(t("sheet_handle"))}"></div><div class="head"><span class="face"></span><div class="brand"><b>BlintChess</b><span>${esc(t("brand_sub"))}</span></div>
      <div class="dots"></div><button class="x voice" data-act="voice"></button><button class="x" data-act="close" aria-label="${esc(t("close"))}">✕</button></div>
      <div class="content"></div><div class="foot">${esc(t("foot"))}</div>`;
    card.querySelector(".face").append(coach.el);
    paintVoice();
  }

  function paintVoice() {
    for (const b of root.querySelectorAll(".voice")) {
      b.textContent = voiceOn ? "🔊" : "🔈";
      b.title = t(voiceOn ? "voice_on" : "voice_off");
      b.setAttribute("aria-label", b.title);
      b.setAttribute("aria-pressed", String(voiceOn));
    }
  }

  // Read the scene's main line (its title and first sentence) aloud, mouth moving.
  function speak(text, onSaid = null) {
    if (!voiceOn || card.hidden) return;
    V.say(text, lang, (on) => { coach.talk(on); storyBlint.talk(on); if (!on) onSaid?.(); });
  }

  function speakScene() {
    const body = card.querySelector(".content .body");
    if (!body) return;
    const title = body.querySelector("h3")?.textContent || "";
    const line = [...body.querySelectorAll("p")].find((p) => !p.classList.contains("muted") && p.textContent.trim())?.textContent || "";
    speak([title, line].filter(Boolean).join(". "));
  }

  let shownStep = 0;
  function show(bodyHtml, { pulse = true, ply = null, sheet = null, talk = false } = {}) {
    if (!talk) talkOff();
    wrap.classList.toggle("talking", !!talk);
    if (!bodyHtml.includes('id="rm"')) rmStageOff();
    wrap.classList.toggle("briefing", !!brief);
    const sub = card.querySelector(".brand span");
    if (sub) sub.textContent = t(brief ? "brief_status" : "brand_sub");
    const scene = steps.length && review && !brief ? String(steps[step]).split(":")[0] : null;
    sheetKind = sheet || (scene && BOARD_SCENES.has(scene) ? "peek" : "read");
    if (sheetStep !== step || !scene) sheetUser = null; // a dragged height lasts until the next scene
    sheetStep = scene ? step : -1;
    card.querySelector(".dots").innerHTML = steps.map((s, i) =>
      i === step ? `<i class="now" title="${esc(s)}">${S.svg(sceneSymbol(s))}</i>` : `<i class="${i < step ? "on" : ""}"></i>`).join("");
    const label = esc(t("win_chance"));
    const content = card.querySelector(".content");
    // Forward through the story slides one way, back the other; mirrored for right-to-left.
    const forward = step >= shownStep;
    shownStep = step;
    const rtl = wrap.dir === "rtl";
    content.style.setProperty("--from", `${(forward ? 1 : -1) * (rtl ? -24 : 24)}px`);
    content.classList.remove("enter");
    void content.offsetWidth; // restart the animation
    content.classList.add("enter");
    content.innerHTML = (pulse && review ? `<div class="pulse"><div class="graph"><svg id="pulse" viewBox="0 0 320 70" role="img" aria-label="${label}"></svg></div><div class="lbl"><span>${label}</span><span id="pval"></span></div></div>` : "") + bodyHtml;
    card.hidden = false;
    if (pulse && review) drawPulse(ply ?? review.sans.length);
    place();
    paintStage();
    paintStory();
    speakScene();
    typeHeadline();
  }

  // The scene's headline is Blint talking: typed out, with a short pause after a comma or a full stop,
  // and moves dropping in whole as tokens. A click finishes it; less motion means no typing at all.
  let typing = 0;
  function typeHeadline() {
    const h = card.querySelector(".content .body h3");
    const text = h?.textContent || "";
    const run = ++typing;
    if (!h || RM || !text) return;
    h.style.minHeight = `${h.offsetHeight}px`; // the layout doesn't jump while the line grows
    const parts = text.split(MOVE_RE); // even: words, odd: moves
    let done = "", i = 0, c = 0;
    const finish = () => { typing++; h.innerHTML = prose(text); };
    h.addEventListener("click", finish, { once: true });
    const step = () => {
      if (run !== typing || !h.isConnected) return;
      if (i >= parts.length) { h.innerHTML = prose(text); return; }
      if (i % 2) { // a move: in one piece
        done += runHtml(parts[i]);
        i++;
        h.innerHTML = `${done}<i class="caret"></i>`;
        return setTimeout(step, 150);
      }
      const word = parts[i];
      if (c >= word.length) { i++; c = 0; return step(); }
      const ch = word[c++];
      done += esc(ch);
      h.innerHTML = `${done}<i class="caret"></i>`;
      setTimeout(step, /[.:!?]/.test(ch) ? 260 : /[,،]/.test(ch) ? 140 : 22);
    };
    h.innerHTML = '<i class="caret"></i>';
    setTimeout(step, 120);
  }

  // ---------- the board talks ----------
  // The decisive moment told by the pieces that took part, one speech bubble at a time, each one
  // on its piece, so the eyes never leave the board. The words are templates over the engine's facts.

  let talk = null; // {lines, i}
  const talkLayer = () => root.querySelector(".talk");
  const talkBlint = new Av.Blint(30);
  const storyEl = () => root.querySelector(".story");
  const storyBlint = new Av.Blint(40);

  // Blint's own lines (no piece, no place on the board) are said in the strip, never over the board.
  const narrated = (L) => L.who === "blint" && !L.sq && !L.anchor;

  function paintStory() {
    const el = storyEl();
    if (!el || !talk) return;
    if (!el.querySelector(".sface .blint")) el.querySelector(".sface").append(storyBlint.el);
    el.querySelector(".prog").innerHTML = steps.map((s, i) =>
      `<button type="button" data-chapter="${i}" class="${i < step ? "done" : i === step ? "now" : ""}" title="${esc(t(`ch_${String(s).split(":")[0]}`))}"></button>`).join("");
    const scene = String(steps[step] || "").split(":")[0];
    el.querySelector(".lbl").textContent = t(`ch_${scene}`);
    const L = talk.lines[talk.i];
    const line = el.querySelector(".line");
    el.classList.toggle("gold", !!L?.gold);
    el.querySelector(".sacts").innerHTML = L?.actions || "";
    el.classList.toggle("ending", !!L?.actions);
    if (L && narrated(L)) {
      line.className = "line";
      line.innerHTML = [L.title ? `<b class="${L.gold ? "gtext" : ""}">${prose(L.title)}</b>` : "", L.text ? prose(L.text) : ""].filter(Boolean).join(" ");
    } else {
      line.className = "line faint";
      line.textContent = t("story_pieces") + (talk.lines.length > 1 ? ` · ${talk.i + 1}/${talk.lines.length}` : "");
    }
    paintVoice();
    paintAuto();
    requestAnimationFrame(placeStory);
  }

  // Under the board on a computer (over its last rank only if the page has no room); the bottom of the screen on a phone.
  function placeStory() {
    const el = storyEl();
    const geo = A.geometry();
    if (!el || !geo || !wrap.classList.contains("talking")) return;
    const W = innerWidth, H = innerHeight;
    if (wrap.classList.contains("sheet") || W <= 700) {
      Object.assign(el.style, { left: "0px", width: `${W}px`, top: "", bottom: "0px" });
      return;
    }
    const h = el.offsetHeight || 76;
    Object.assign(el.style, { left: `${geo.left}px`, width: `${geo.size}px`, bottom: "",
      top: `${Math.min(geo.top + geo.size + 8, H - h - 8)}px` });
    // The moves, when opened, take the strip's place.
    const ribbon = root.querySelector(".stage-ribbon");
    if (wrap.classList.contains("moves-open")) Object.assign(ribbon.style, { left: `${geo.left}px`, width: `${geo.size}px`, top: el.style.top });
  }

  function talkOff() {
    talk = null;
    autoClear();
    wrap.classList.remove("talking", "moves-open");
    const layer = talkLayer();
    if (layer) { layer.hidden = true; layer.innerHTML = ""; }
  }

  // The piece on a square in the position after `ply` (index 0 is the start), as a FEN letter.
  function pieceAt(ply, square) {
    const rows = review.positions[ply].split(" ")[0].split("/").map((r) => r.replace(/\d/g, (n) => ".".repeat(+n)));
    const ch = rows[8 - +square[1]]?.["abcdefgh".indexOf(square[0])];
    return ch && ch !== "." ? ch : null;
  }

  function talkScript(d) {
    const before = d.show_ply, after = d.show_ply + 1, pct = (p) => Math.round(p * 100);
    const parts = d.killer_idea?.parts || [];
    const target = d.targets[0];
    const lines = [{
      ply: before, sq: d.played.from, who: "mine", face: "surprised",
      text: d.played_idea?.threat ? t("talk_played_threat", { to: d.played.to, threat: d.played_idea.threat }) : t("talk_played", { to: d.played.to }),
      draw: { arrows: [{ from: d.played.from, to: d.played.to, kind: "idea" }] }, marks: [d.played.from, d.played.to],
    }, {
      ply: after, sq: d.killer.from, who: "theirs", face: "surprised",
      text: parts.length ? t("talk_killer", { san: d.killer.san, what: parts.join(", ") }) : t("talk_killer_plain", { san: d.killer.san }),
      draw: { dim: true, spot: [d.killer.from, d.killer.to, ...d.targets], arrows: [{ from: d.killer.from, to: d.killer.to, kind: "bad" }] },
      marks: [d.killer.from, d.killer.to, ...d.targets],
    }];
    if (target) lines.push({
      ply: after, sq: target, who: "mine", face: "gentle", text: t("talk_target", { pct: pct(d.wp_after) }),
      draw: { dim: true, spot: [d.killer.from, d.killer.to, target], arrows: [{ from: d.killer.from, to: d.killer.to, kind: "bad" }], rings: [{ square: target }] },
      marks: [d.killer.from, d.killer.to, target],
    });
    if (d.best) lines.push({
      ply: before, sq: d.best.from, who: "good", face: "happy", text: t("talk_best", { san: d.best.san, pct: pct(d.wp_before) }),
      draw: { arrows: [{ from: d.best.from, to: d.best.to, kind: "good" }] }, marks: [d.best.from, d.best.to],
    });
    lines.push({ ply: before, sq: null, who: "blint", face: "happy", text: d.texts.takeaway, draw: { dim: true }, marks: [] });
    return lines;
  }

  async function talkGo(i) {
    if (!talk) return;
    talk.i = i;
    const L = talk.lines[i];
    const token = ++run;
    const layer = talkLayer();
    layer.innerHTML = "";
    if (!L.keep) A.clear();
    if (L.ply != null) await moveTo(L.ply, token);
    if (L.draw) A.draw(L.draw);
    // A line without its own position is about the one on the board now.
    const ch = L.sq ? pieceAt(L.ply ?? shownPly ?? 0, L.sq) : null;
    const speaker = L.who === "blint" ? `<span class="face-slot"></span><b>${esc(t("talk_blint"))}</b>`
      : `<span class="g">${ch ? GLYPH[ch] : ""}</span><b>${esc(t("talk_who", { piece: ch ? t(`piece_${ch.toLowerCase()}`) : "", sq: L.sq }))}</b>`;
    const last = i === talk.lines.length - 1;
    const count = talk.lines.length > 1 ? `<span class="n">${i + 1}/${talk.lines.length}</span>` : "";
    paintStory();
    if (narrated(L)) {
      layer.hidden = true;
      face(L.face || "idle", null);
      const said = [L.title, L.text].filter(Boolean).join(". ");
      speak(said, () => { if (talk && talk.i === i && auto.on && !L.noNext) autoStart(L, 700); });
      autoAfter(L, said);
      return;
    }
    const next = L.noNext || !L.extra ? "" : `<button type="button" class="tnext">${esc(L.nextLabel || t(last ? "talk_done" : "talk_next"))} ›</button>`;
    layer.innerHTML = `<div class="bubble who-${L.who}" role="status"><i class="tail"></i>
      <div class="spk">${speaker}${count}${L.noNext ? "" : '<span class="more">›</span>'}</div>
      ${L.title ? `<p class="tt">${prose(L.title)}</p>` : ""}${L.text ? `<p>${prose(L.text)}</p>` : ""}${L.extra || ""}${next}</div>`;
    if (L.who === "blint") layer.querySelector(".face-slot").append(talkBlint.set("happy").el);
    layer.hidden = false;
    placeTalk();
    face(L.face || "idle", L.sq);
    const said = [L.title, L.text].filter(Boolean).join(". ");
    speak(said, () => { if (talk && talk.i === i && auto.on && !L.noNext) autoStart(L, 700); });
    autoAfter(L, said);
  }

  // ---------- auto-play: each line goes on by itself after the time it takes to read it ----------
  // With the voice on, after Blint has said it. Holding the pointer over the words pauses; the
  // button in the strip turns it off (remembered). A line that waits for the player never moves on.
  const auto = { on: true, timer: null, left: 0, started: 0, held: false, line: -1 };
  local.get("autoTalk").then(({ autoTalk }) => { auto.on = autoTalk !== false; paintAuto(); });

  const readMs = (text) => Math.max(3000, Math.min(10000, 1800 + text.length * 55));

  function autoClear() {
    clearTimeout(auto.timer);
    auto.timer = null;
  }

  function autoStart(L, ms) {
    autoClear();
    const host = narrated(L) ? storyEl() : talkLayer().querySelector(".bubble");
    root.querySelectorAll(".autobar").forEach((b) => b.remove());
    if (!auto.on || L.noNext || !host) return;
    const bar = document.createElement("i");
    bar.className = "autobar";
    bar.style.setProperty("--dur", `${ms}ms`);
    host.append(bar);
    auto.left = ms;
    auto.line = talk.i;
    if (!auto.held) autoRun();
  }

  function autoRun() {
    auto.started = Date.now();
    const line = auto.line;
    auto.timer = setTimeout(() => { auto.timer = null; if (talk && talk.i === line) talkNext(); }, auto.left);
  }

  function autoHold(on) {
    auto.held = on;
    wrap.classList.toggle("held", on);
    if (on && auto.timer) { autoClear(); auto.left = Math.max(400, auto.left - (Date.now() - auto.started)); }
    else if (!on && !auto.timer && auto.on && talk && talk.i === auto.line && root.querySelector(".autobar")) autoRun();
  }

  // After a line is shown: by its reading time, or when Blint has finished saying it.
  function autoAfter(L, text) {
    autoClear();
    root.querySelectorAll(".autobar").forEach((b) => b.remove());
    if (!auto.on || L.noNext) return;
    if (voiceOn) return; // speak() calls back when the line has been said
    autoStart(L, readMs(text));
  }

  function autoToggle() {
    auto.on = !auto.on;
    local.set({ autoTalk: auto.on });
    paintAuto();
    if (!talk) return;
    const L = talk.lines[talk.i];
    if (auto.on) autoStart(L, readMs([L.title, L.text].filter(Boolean).join(" ")));
    else { autoClear(); root.querySelectorAll(".autobar").forEach((b) => b.remove()); }
  }

  function paintAuto() {
    const b = root.querySelector(".story .ic.auto");
    if (!b) return;
    b.textContent = auto.on ? "❚❚" : "▷";
    b.classList.toggle("off", !auto.on);
    b.title = t(auto.on ? "auto_pause" : "auto_play");
    b.setAttribute("aria-label", b.title);
    b.setAttribute("aria-pressed", String(auto.on));
  }

  // A chapter told on the board: the card keeps only a label, the bubbles carry the words.
  function talkScene(symbol, label, lines, { ply = null } = {}) {
    talk = { lines, i: 0 };
    show(`<div class="body">${tag(symbol, label, "idea")}<p class="muted">${esc(t("talk_hint"))}</p></div>`,
      { ply, sheet: "peek", talk: true });
    talkGo(0);
  }

  function talkNext() {
    if (!talk || talk.lines[talk.i]?.noNext) return;
    if (talk.i < talk.lines.length - 1) return talkGo(talk.i + 1);
    talkOff();
    go(step + 1);
  }

  // Put the bubble beside its piece, on the side that hides the fewest squares that matter now.
  function placeTalk() {
    const layer = talkLayer();
    const bubble = layer?.querySelector(".bubble");
    const geo = A.geometry();
    if (!talk || !bubble || !geo) return;
    const L = talk.lines[talk.i];
    const W = innerWidth, H = innerHeight, gap = 12;
    bubble.style.setProperty("--bw", `${Math.round(Math.min(300, Math.max(220, geo.size * 0.42)))}px`);
    const w = bubble.offsetWidth, h = bubble.offsetHeight;
    bubble.classList.remove("up", "down", "toleft", "toright", "center");
    if (!L.sq && L.anchor === "beside") {
      // The player moves on the board now: the bubble stands next to it (or under it, on a phone).
      const right = geo.left + geo.size + 16;
      if (right + w <= W - 8) {
        Object.assign(bubble.style, { left: `${right}px`, top: `${geo.top + 8}px` });
        bubble.classList.add("toright");
        bubble.style.setProperty("--ty", "28px");
      } else {
        Object.assign(bubble.style, { left: `${Math.max(8, Math.min(W - w - 8, geo.left + (geo.size - w) / 2))}px`,
          top: `${Math.min(H - h - 8, geo.top + geo.size + 12)}px` });
        bubble.classList.add("center");
      }
      return;
    }
    if (!L.sq) {
      Object.assign(bubble.style, { left: `${geo.left + (geo.size - w) / 2}px`, top: `${geo.top + (geo.size - h) / 2}px` });
      bubble.classList.add("center");
      return;
    }
    const c = A.squareCenter(L.sq, geo), half = geo.square / 2;
    const clampX = (x) => Math.max(8, Math.min(W - w - 8, x)), clampY = (y) => Math.max(8, Math.min(H - h - 8, y));
    const options = [
      { cls: "up", x: clampX(c.x - w / 2), y: c.y - half - gap - h },
      { cls: "down", x: clampX(c.x - w / 2), y: c.y + half + gap },
      { cls: "toright", x: c.x + half + gap, y: clampY(c.y - h / 2) },
      { cls: "toleft", x: c.x - half - gap - w, y: clampY(c.y - h / 2) },
    ];
    // What not to hide, in order: the squares this line is about, then any other piece.
    const marks = L.marks.map((sq) => A.squareCenter(sq, geo));
    const pieces = [...A.readTokens()].map((tok) => A.squareCenter("abcdefgh"[+tok[2] - 1] + tok[3], geo)).filter(Boolean);
    const covers = (o, p) => p.x > o.x - half * 0.6 && p.x < o.x + w + half * 0.6 && p.y > o.y - half * 0.6 && p.y < o.y + h + half * 0.6;
    const score = (o, k) => (o.y < 4 || o.y + h > H - 4 || o.x < 4 || o.x + w > W - 4 ? 1000 : 0)
      + marks.filter((p) => covers(o, p)).length * 10 + pieces.filter((p) => covers(o, p)).length * 2 + k;
    const best = options.map((o, k) => ({ ...o, s: score(o, k) })).sort((a, b) => a.s - b.s)[0];
    bubble.classList.add(best.cls);
    Object.assign(bubble.style, { left: `${best.x}px`, top: `${best.y}px` });
    bubble.style.setProperty("--tx", `${Math.max(16, Math.min(w - 16, c.x - best.x))}px`);
    bubble.style.setProperty("--ty", `${Math.max(16, Math.min(h - 16, c.y - best.y))}px`);
  }

  // Each chapter of the review has its symbol; the X-ray takes the decisive move's own.
  function sceneSymbol(name) {
    const scene = String(name).split(":")[0];
    if (scene === "xray") return S.pattern(D()?.pattern);
    if (scene === "talk") return S.pattern(D()?.pattern);
    return { intro: "flag", rewind: "rewind", macro: "eye", freeze: "threat", again: "repeat", try: "bolt",
      played: "threat", better: "star", praise: "star", end: "flag" }[scene] || "eye";
  }

  // Blint's expression, and where he looks: a square of the board, or the board itself.
  // Three colors per moment: calm teal, thinking violet, decisive amber, gentle lilac, gold when it's earned.
  const LIGHT = {
    idle: ["#2fb5a8", "#4c5fd8", "#0f2a3e"],
    thinking: ["#6b5cf0", "#2a3da8", "#1a1440"],
    surprised: ["#f5b547", "#ff7a6b", "#3a1d14"],
    gentle: ["#8a7cf5", "#3f6fb0", "#1b1736"],
    calm: ["#3f8fd0", "#2fb5a8", "#0f2236"],
    happy: ["#36c2b4", "#7c6cf0", "#123a40"],
    cheer: ["#36c2b4", "#f5b547", "#2b2210"],
  };

  function face(expr, square = null) {
    coach.set(expr);
    storyBlint.set(expr);
    const [a1, a2, a3] = LIGHT[expr] || LIGHT.idle;
    wrap.style.setProperty("--blint-a1", a1);
    wrap.style.setProperty("--blint-a2", a2);
    wrap.style.setProperty("--blint-a3", a3);
    requestAnimationFrame(() => {
      const geo = A.geometry();
      const p = square ? A.squareCenter(square) : geo ? { x: geo.left + geo.size / 2, y: geo.top + geo.size / 2 } : null;
      if (p) coach.lookAt(p.x, p.y); else coach.look(0, 0);
    });
  }

  function renderLoading() {
    const name = mood();
    const m = name ? mood_text(name) : null;
    const greeting = m ? `<span class="tag ${name === "win" ? "" : "soft"}">${esc(m.tag)}</span>
      <h3>${esc(m.title)}</h3><p>${esc(m.text)}</p>` : "";
    show(`<div class="body">${greeting}
      <div class="live" role="status" aria-label="${esc(t("analysing"))}">
        <svg id="livePulse" viewBox="0 0 320 70" aria-hidden="true"></svg>
        <p class="shimmer" id="liveLine">${esc(t("stockfish_working"))}</p>
      </div>
      <p class="muted"><span id="sec"></span></p>
      ${m ? `<div class="row"><button class="ghost" data-act="close">${esc(t("not_now"))}</button></div>`
        : `<p class="muted">${esc(t("about_20s"))}</p>`}</div>`, { pulse: false });
    A.draw({ scan: true }); // the engine "reads" the board while it works
    paintProgress();
    // First a face for the result, then the thinking face while Stockfish works.
    face(name ? MOOD_FACE[name] : "thinking");
    if (name) setTimeout(() => { if (loading && !card.hidden) face("thinking"); }, 2600);
    const tick = () => {
      const sec = card.querySelector("#sec");
      if (!sec || !loading) return;
      sec.textContent = t("seconds", { n: Math.round((Date.now() - loading.started) / 1000) });
      setTimeout(tick, 1000);
    };
    tick();
  }

  // The graph's two inks: the brand's lavender, coral when the game is slipping.
  const LAVENDER = "#a49ad4", CORAL = "#ef7c6c";

  // The heartbeat: your win chance, drawn up to the position on the board.
  function drawPulse(ply) {
    const svg = card.querySelector("#pulse");
    if (!svg) return;
    const wp = review.win_probs, n = Math.min(ply, wp.length - 1);
    const X = (i) => 6 + i * (308 / (wp.length - 1)), Y = (v) => 6 + (1 - v) * 58;
    const now = wp[n], low = now < 0.25, color = low ? CORAL : LAVENDER;
    svg.setAttribute("preserveAspectRatio", "none");
    svg.innerHTML = `<line x1="6" x2="314" y1="${Y(0.5)}" y2="${Y(0.5)}" stroke="#363c42" stroke-dasharray="2 4" vector-effect="non-scaling-stroke"/>
      <polyline points="${wp.map((v, i) => `${X(i)},${Y(v)}`).join(" ")}" fill="none" stroke="#3d444a" stroke-width="1.25" vector-effect="non-scaling-stroke"/>
      <polyline points="${wp.slice(0, n + 1).map((v, i) => `${X(i)},${Y(v)}`).join(" ")}" fill="none" stroke="${color}" stroke-width="1.75" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>`;
    // The dot stays round whatever the graph's proportions, so it is drawn over the svg, not in it.
    let dot = svg.parentElement.querySelector(".pdot");
    if (!dot) { dot = document.createElement("i"); dot.className = "pdot"; svg.after(dot); }
    dot.style.cssText = `left:${(X(n) / 320) * 100}%;top:${(Y(now) / 70) * 100}%;background:${color}`;
    const val = card.querySelector("#pval");
    if (val) val.innerHTML = `${esc(t("move_n", { n: Math.ceil(n / 2) }))} · <b style="color:${color};font-weight:700">${Math.round(now * 100)}%</b>`;
  }

  // ---------- the replay ----------

  const game = () => ({ sans: review.sans, positions: review.positions });
  const R = () => review.replay;
  const D = () => review.replay.decisive;

  function buildSteps() {
    const s = ["intro"];
    if (mood() === "streak" && D()) {
      // Tired and frustrated: one moment and one move, no X-ray, no second chances.
      s.push("rewind", "freeze", D().kind === "missed" ? "played" : D().best ? "better" : "try", "end");
      return s;
    }
    if (D()?.kind === "missed") {
      // The position was lost whatever the opponent did: the lesson is the move you had.
      s.push("rewind", "macro", "freeze", "try", "played");
    } else if (D()) {
      s.push("rewind", "macro", ...(talkMode ? ["talk"] : ["freeze", "xray"]));
      if (D().open_again.length) s.push("again");
      s.push("try");
      if (D().best && !talkMode) s.push("better"); // in talk mode its piece already said it
    }
    for (let i = 0; i < R().praise.length; i++) s.push(`praise:${i}`);
    s.push("end");
    return s;
  }

  function startReplay() {
    if (!review?.replay) return fail(t("old_review"));
    steps = buildSteps();
    shownStep = 0; // a new story starts moving forward
    buildRibbon();
    go(0);
  }

  async function go(i) {
    if (!steps.length) return; // nothing to move through yet (the review is still being made)
    stopWatching();
    step = Math.max(0, Math.min(i, steps.length - 1));
    const token = ++run;
    const [name, arg] = steps[step].split(":");
    try {
      await (talkMode && TALK[name] ? TALK[name] : SCENES[name])(token, arg);
    } catch (e) {
      if (e !== "stale") throw e;
    }
  }
  const alive = (token) => { if (token !== run) throw "stale"; };
  const moveTo = async (ply, token) => { const r = await A.goToPly(ply, game()); alive(token); setPly(ply); return r.ok; };
  const nextBtn = (label = t("next")) => `<div class="row"><button class="btn" data-act="next">${esc(label)}</button></div>`;
  const outcomeFace = () => (mood() === "streak" ? "calm" : MOOD_FACE[R().outcome] || "idle");

  // ---------- the chapters as the board tells them (talk mode) ----------
  const TALK = {
    async intro(token) {
      A.clear();
      await moveTo(R().final_ply, token);
      const d = D();
      talkScene("flag", R().end_text, [{ sq: null, who: "blint", face: outcomeFace(),
        title: d ? d.texts.headline : t("clean_game"), text: R().intro, nextLabel: d ? t("show_moment") : t("next") }],
      { ply: R().final_ply });
    },

    // Back to the moment, move by move, with Blint saying so in the strip.
    async rewind() {
      const d = D();
      talkScene("rewind", t("rewinding"), [{ sq: null, who: "blint", face: "thinking", title: t("back_to_moment") }],
        { ply: R().final_ply });
      const token = run;
      A.clear();
      for (let p = R().final_ply; p >= d.show_ply; p--) {
        await moveTo(p, token);
        await sleep(90);
        alive(token);
      }
      await sleep(350);
      alive(token);
      go(step + 1);
    },

    // Each fact is said by the piece it is about; the plan by the squares it works on.
    async macro(token) {
      const d = D(), bp = d.big_picture;
      A.clear();
      await moveTo(d.show_ply, token);
      const lines = bp.facts.map((f) => ({
        sq: f.squares.find((sq) => pieceAt(d.show_ply, sq)) || null, who: f.squares.length ? (f.tone === "good" ? "good" : "theirs") : "blint",
        text: f.text, face: "idle", marks: f.squares,
        draw: { highlights: f.squares.map((sq) => ({ square: sq, kind: f.tone === "good" ? "good" : "bad" })) },
      }));
      if (bp.plan) lines.push({
        sq: bp.plan_squares.find((sq) => pieceAt(d.show_ply, sq)) || null, who: bp.plan_squares.length ? "good" : "blint",
        text: bp.plan, face: "happy", marks: bp.plan_squares,
        draw: { highlights: bp.plan_squares.map((sq) => ({ square: sq, kind: "idea" })) },
      });
      if (!lines.length) lines.push({ sq: null, who: "blint", text: t("balanced") });
      lines[lines.length - 1].nextLabel = t("to_the_moment");
      talkScene("eye", t("big_picture", { n: d.move_number }), lines, { ply: d.show_ply });
    },

    async freeze(token) {
      const d = D();
      A.clear();
      await moveTo(d.show_ply, token);
      talkScene("threat", t("decisive_moment"), [{ sq: d.played.from, who: "mine", face: "surprised",
        title: d.texts.freeze, text: [d.texts.about_to, d.texts.clock].filter(Boolean).join(" "),
        draw: { dim: true, spot: [d.played.from] }, marks: [d.played.from],
        nextLabel: d.kind === "missed" ? t("what_was_here") : t("play_the_move") }], { ply: d.show_ply });
    },

    async again(token) {
      const d = D(), ply = d.open_again[0] ?? d.show_ply + 1;
      A.clear();
      await moveTo(ply, token);
      talkScene("repeat", t("it_came_back"), [{ sq: d.killer.from, who: "theirs", face: "gentle",
        title: t("it_waited"), text: d.texts.again, marks: [d.killer.from, d.killer.to],
        draw: { dim: true, spot: [d.killer.from, d.killer.to], arrows: [{ from: d.killer.from, to: d.killer.to, kind: "bad" }] } }],
      { ply });
    },

    // Your turn: the whole board stays free, the bubble stands beside it with the hint and the answer.
    async try(token) {
      const d = D(), ex = d.exercise;
      A.clear();
      await moveTo(ex.ply, token);
      talkScene("bolt", t("your_turn"), [{ sq: null, anchor: "beside", who: "blint", face: "idle", keep: true, noNext: true,
        // The prompt often opens with the same words as the title; then the title is left out.
        title: ex.prompt.startsWith(t(d.kind === "missed" ? "find_your_move" : "you_are_opponent").replace(/[.!]$/, ""))
          ? null : t(d.kind === "missed" ? "find_your_move" : "you_are_opponent"), text: ex.prompt,
        extra: `<div id="fb"></div><div class="row"><button class="ghost" data-act="hint">${esc(t("hint"))}</button>
          <button class="ghost" data-act="show">${esc(t("show_me"))}</button></div>` }], { ply: ex.ply });
      watch(d, run);
    },

    async played(token) {
      const d = D();
      A.clear();
      await moveTo(d.show_ply, token);
      talkScene("threat", t("what_you_played"), [{ sq: d.played.from, who: "mine", face: "gentle",
        title: d.move_label + d.played.san, text: d.texts.played, marks: [d.played.from, d.played.to, d.exercise.answer.from],
        draw: { arrows: [{ from: d.played.from, to: d.played.to, kind: "bad" }, { from: d.exercise.answer.from, to: d.exercise.answer.to, kind: "good" }] } }],
      { ply: d.show_ply });
    },

    async better(token) {
      const d = D();
      A.clear();
      await moveTo(d.show_ply, token);
      talkScene("star", t("the_saving_move"), [{ sq: d.best.from, who: "good", face: "happy",
        title: d.best.san, text: d.texts.better, marks: [d.best.from, d.best.to, d.played.from],
        draw: { arrows: [{ from: d.played.from, to: d.played.to, kind: "bad" }, { from: d.best.from, to: d.best.to, kind: "good" }] } }],
      { ply: d.show_ply });
    },

    async praise(token, i) {
      const p = R().praise[+i];
      A.clear();
      await moveTo(p.show_ply, token);
      talkScene("star", t("something_good"), [{ sq: p.played.from, who: "good", face: "happy",
        title: p.title, text: p.text, marks: [p.played.from, p.played.to],
        draw: { arrows: [{ from: p.played.from, to: p.played.to, kind: "good" }] } }], { ply: p.show_ply });
    },

    // The end, in the strip: what Blint remembers, whether the mission held, what was earned,
    // and last the lesson, with what to do next right under it.
    async end() {
      A.clear();
      const lines = [];
      if (memory) lines.push({ sq: null, who: "blint", face: "idle", title: t("remembers"), text: memory.text });
      if (missionResult) lines.push({ sq: null, who: "blint", face: missionResult.done ? "cheer" : "gentle",
        title: missionResult.title, text: missionResult.text, gold: missionResult.done });
      for (const g of newGear) lines.push({ sq: null, who: "blint", face: "cheer", title: t("gear_new", { name: g.name }), text: g.why, gold: true });
      if (newGear.length) {
        local.get("seenGear").then(({ seenGear = [] }) =>
          local.set({ seenGear: [...new Set([...seenGear, ...newGear.map((g) => g.id)])] }));
      }
      newGear = [];
      const after = mood() === "streak" ? t("streak_end") : mood() === "loss" ? t("loss_end") : "";
      const rematch = D()?.fen_before;
      lines.push({ sq: null, who: "blint", noNext: true,
        face: mood() === "streak" ? "calm" : R().outcome === "win" ? "happy" : "idle",
        title: D() ? D().texts.takeaway : t("keep_playing"), text: after,
        actions: `${rematch ? `<button class="btn" data-act="rematch">${esc(t("rm_button"))}</button>` : ""}
          <button class="${rematch ? "ghost" : "btn"}" data-act="close">${esc(t("done"))}</button>
          <button class="ghost" data-act="restart">${esc(t("restart"))}</button>` });
      talkScene("flag", t("remember"), lines, { ply: shownPly });
    },
  };

  const SCENES = {
    async intro(token) {
      A.clear();
      await moveTo(R().final_ply, token);
      const d = D();
      show(`<div class="body">
        ${tag("flag", R().end_text, d ? (mood() ? "soft" : "bad") : "")}
        <h3>${prose(d ? d.texts.headline : t("clean_game"))}</h3>
        <p>${prose(R().intro)}</p>
        ${nextBtn(d ? t("show_moment") : t("next"))}</div>`, { ply: R().final_ply });
      face(outcomeFace());
    },

    async rewind(token) {
      const d = D();
      show(`<div class="body">${tag("rewind", t("rewinding"))}
        <h3>${esc(t("back_to_moment"))}</h3><p class="muted">${esc(t("watch_pulse"))}</p></div>`, { ply: R().final_ply });
      face("thinking");
      A.clear();
      for (let p = R().final_ply; p >= d.show_ply; p--) {
        await moveTo(p, token);
        drawPulse(p);
        await sleep(90);
        alive(token);
      }
      await sleep(350);
      alive(token);
      go(step + 1);
    },

    // The big picture first: what the position is about, and the plan the engine's line carries out.
    async macro(token) {
      const d = D(), bp = d.big_picture;
      await moveTo(d.show_ply, token);
      const kind = (tone) => (tone === "good" ? "good" : "bad");
      A.draw({
        highlights: [
          ...bp.facts.flatMap((f) => f.squares.map((sq) => ({ square: sq, kind: kind(f.tone) }))),
          ...bp.plan_squares.map((sq) => ({ square: sq, kind: "idea" })),
        ],
      });
      const facts = bp.facts.map((f) =>
        `<li class="${f.tone}">${prose(f.text)}</li>`).join("");
      show(`<div class="body">${tag("eye", t("big_picture", { n: d.move_number }))}
        <h3>${esc(t("whats_going_on"))}</h3>
        ${facts ? `<ul class="facts">${facts}</ul>` : `<p class="muted">${esc(t("balanced"))}</p>`}
        ${bp.plan ? `<p class="plan">${prose(bp.plan)}</p>` : ""}
        ${nextBtn(t("to_the_moment"))}</div>`, { ply: d.show_ply });
      face("idle", bp.plan_squares[0] || bp.facts.flatMap((f) => f.squares)[0]);
    },

    async freeze(token) {
      const d = D();
      await moveTo(d.show_ply, token);
      A.draw({ dim: true, spot: [d.played.from] });
      show(`<div class="body">${tag("threat", t("decisive_moment"))}
        <h3>${prose(d.texts.freeze)}</h3>
        <p class="muted">${prose(d.texts.about_to)}</p>
        ${d.texts.clock ? `<p class="clock">⏱ ${prose(d.texts.clock)}</p>` : ""}
        ${nextBtn(d.kind === "missed" ? t("what_was_here") : t("play_the_move"))}</div>`, { ply: d.show_ply });
      face("surprised", d.played.from);
    },

    // The moment and the X-ray, told by the pieces on the board; the card only says how to follow.
    async talk(token) {
      const d = D();
      alive(token);
      talkScene(S.pattern(d.pattern), t("talk_tag"), talkScript(d), { ply: d.show_ply });
    },

    async xray(token) {
      const d = D();
      A.clear();
      await moveTo(d.show_ply + 1, token);
      const gap = 280, killerAt = d.forcing.length * gap + 250;
      A.draw({
        dim: true,
        spot: [d.killer.from, d.killer.to, ...d.targets],
        beams: [
          ...d.forcing.map((f, i) => ({ from: f.from, to: f.to, delay: i * gap })),
          { from: d.killer.from, to: d.killer.to, strong: true, delay: killerAt },
        ],
        rings: d.targets.map((sq, i) => ({ square: sq, delay: killerAt + 700 + i * 160 })),
      });
      const late = `style="--late:${(killerAt + 600) / 1000}s"`;
      show(`<div class="body">${tag(S.pattern(d.pattern), t("xray"), "idea")}
        <p class="muted">${prose(d.texts.xray_intro)}</p>
        <h3 class="late" ${late}>${prose(d.texts.xray_title)}</h3>
        <p class="late" ${late}>${prose(d.texts.xray)}</p>
        <div class="row late" ${late}><button class="btn" data-act="next">${esc(t("next"))}</button></div></div>`, { ply: d.show_ply + 1 });
      face("thinking");
      setTimeout(() => { if (token === run) face("surprised", d.killer.to); }, killerAt);
    },

    async again(token) {
      const d = D();
      show(`<div class="body">${tag("repeat", t("it_came_back"), "bad")}
        <h3>${esc(t("it_waited"))}</h3><p>${prose(d.texts.again)}</p>
        ${nextBtn()}</div>`, { ply: d.show_ply + 1 });
      face("gentle", d.killer.to);
      for (const p of d.open_again) {
        A.clear();
        await moveTo(p, token);
        drawPulse(p);
        A.draw({ dim: true, spot: [d.killer.from, d.killer.to], beams: [{ from: d.killer.from, to: d.killer.to, strong: true }] });
        await sleep(1500);
        alive(token);
      }
    },

    async try(token) {
      const d = D(), ex = d.exercise;
      A.clear();
      await moveTo(ex.ply, token);
      show(`<div class="body">${tag("bolt", t("your_turn"))}
        <h3>${esc(d.kind === "missed" ? t("find_your_move") : t("you_are_opponent"))}</h3><p>${prose(ex.prompt)}</p>
        <div id="fb"></div>
        <div class="row"><button class="ghost" data-act="hint">${esc(t("hint"))}</button><button class="ghost" data-act="show">${esc(t("show_me"))}</button></div></div>`,
        { ply: ex.ply });
      face("idle");
      watch(d, token);
    },

    async played(token) {
      const d = D();
      A.clear();
      await moveTo(d.show_ply, token);
      A.draw({ arrows: [
        { from: d.played.from, to: d.played.to, kind: "bad" },
        { from: d.exercise.answer.from, to: d.exercise.answer.to, kind: "good" },
      ] });
      show(`<div class="body">${tag("threat", t("what_you_played"), "bad")}
        <h3>${prose(d.move_label + d.played.san)}</h3><p>${prose(d.texts.played)}</p>${nextBtn()}</div>`, { ply: d.show_ply + 1 });
      face("gentle", d.played.to);
    },

    async better(token) {
      const d = D();
      A.clear();
      await moveTo(d.show_ply, token);
      A.draw({ arrows: [
        { from: d.played.from, to: d.played.to, kind: "bad" },
        { from: d.best.from, to: d.best.to, kind: "good" },
      ] });
      const names = d.best_idea?.names || [];
      const motifs = d.best_idea?.motifs || [];
      show(`<div class="body">${tag("star", t("the_saving_move"))}
        <h3>${prose(d.best.san)}</h3>${names.length ? `<div class="chips">${names.slice(0, 4).map((n, i) => chip(motifs[i], n)).join("")}</div>` : ""}
        <p>${prose(d.texts.better)}</p>${nextBtn()}</div>`, { ply: d.show_ply });
      face("happy", d.best.to);
    },

    async praise(token, i) {
      const p = R().praise[+i];
      A.clear();
      await moveTo(p.show_ply, token);
      A.draw({ arrows: [{ from: p.played.from, to: p.played.to, kind: "good" }], rings: [] });
      show(`<div class="body">${tag("star", t("something_good"))}
        <h3>${prose(p.title)}</h3><p>${prose(p.text)}</p>${nextBtn()}</div>`, { ply: p.show_ply });
      face("happy", p.played.to);
    },

    async end() {
      A.clear();
      const takeaway = D() ? D().texts.takeaway : t("keep_playing");
      const after = mood() === "streak" ? `<p class="muted">${esc(t("streak_end"))}</p>`
        : mood() === "loss" ? `<p class="muted">${esc(t("loss_end"))}</p>` : "";
      const verdict = missionResult ? `<div class="mission ${missionResult.done ? "done gold" : "miss"}">${tag(S.category(missionResult.category), t("mission"), missionResult.done ? "" : "soft")}
        <b class="${missionResult.done ? "gtext" : ""}">${esc(missionResult.title)}</b><p>${esc(missionResult.text)}</p></div>` : "";
      const gotGear = newGear.map((g) => `<div class="mission done gold">${tag("star", t("gear_new", { name: g.name }))}<p class="gtext">${esc(g.why)}</p></div>`).join("");
      if (newGear.length) {
        local.get("seenGear").then(({ seenGear = [] }) =>
          local.set({ seenGear: [...new Set([...seenGear, ...newGear.map((g) => g.id)])] }));
      }
      const remembers = memory ? `<div class="memory">${tag(S.category(memory.category), t("remembers"), "soft")}<p>${esc(memory.text)}</p></div>` : "";
      show(`<div class="body">${tag("flag", t("remember"))}
        ${gotGear}${verdict}<h3>${prose(takeaway)}</h3>${remembers}${after}
        ${D()?.fen_before ? `<div class="row"><button class="btn" data-act="rematch">${esc(t("rm_button"))}</button></div>` : ""}
        <div class="row"><button class="${D()?.fen_before ? "ghost" : "btn"}" data-act="close">${esc(t("done"))}</button><button class="ghost" data-act="restart">${esc(t("restart"))}</button></div></div>`);
      face(newGear.length || missionResult?.done ? "cheer" : mood() === "streak" ? "calm" : R().outcome === "win" ? "happy" : "idle");
      newGear = [];
      setTimeout(() => goldBurst(card.querySelector(".content .gold")), 350);
    },
  };

  // ---------- play the decisive moment again ----------
  // Against Stockfish at the player's level. The server checks every move and
  // sends the legal moves for the next turn, so no chess library is needed here.

  const RM_MOVES = 10;
  let rm = null; // {start, me, moves, data, selected, busy, message, face}

  async function rematchCall() {
    const r = await api("/api/rematch", "POST", { fen: rm.start, moves: rm.moves, rating: review.player_rating });
    return r.ok ? r.data : null;
  }

  async function startRematch() {
    const d = D();
    stopWatching();
    run++;
    A.clear();
    card.querySelector("#rm")?.remove(); // a fresh start builds the scene again
    if (!rmStage().classList.contains("on")) rmPieceImages = undefined;
    rm = { start: d.fen_before, me: d.fen_before.split(" ")[1], moves: [], selected: null, busy: true,
      message: t("rm_intro", { n: RM_MOVES }), face: "happy", startPly: d.show_ply };
    renderRematch();
    rm.data = await rematchCall();
    rm.busy = false;
    if (!rm.data) return fail(t("server_down"));
    renderRematch();
  }

  // On the stage and the sheet the rematch board lies over chess.com's board; in the card it stays small.
  const rmStage = () => root.querySelector(".rm-stage");
  const rmOnStage = () => !!rm && (wrap.classList.contains("stage") || wrap.classList.contains("sheet")) && !!A.geometry();
  function rmStageOff() { rmStage().classList.remove("on"); rmStage().innerHTML = ""; A.hidePieces(false); }
  // The player's own piece set, read once per rematch (null: chess.com's pieces aren't images here).
  let rmPieceImages;
  const rmImages = () => (rmPieceImages === undefined ? (rmPieceImages = A.pieceImages()) : rmPieceImages);
  function placeRmStage() {
    const geo = A.geometry();
    if (!geo || !rmStage().classList.contains("on")) return;
    Object.assign(rmStage().style, { left: `${geo.left}px`, top: `${geo.top}px`, width: `${geo.size}px`, height: `${geo.size}px` });
  }

  function rmBoard({ over = false } = {}) {
    const data = rm.data;
    const fen = data ? data.fen : rm.start;
    const rows = fen.split(" ")[0].split("/").map((row) => row.replace(/\d/g, (n) => ".".repeat(+n)).split(""));
    // Over the real board: its orientation and its pieces. In the card: the player's side at the bottom.
    const geo = over ? A.geometry() : null;
    const flip = geo ? geo.flipped : rm.me === "b";
    const images = over ? rmImages() : null;
    const last = data?.reply || data?.judged?.move;
    const targets = rm.selected && data ? data.legal[rm.selected] || [] : [];
    let cells = "";
    for (let r = 0; r < 8; r++) {
      for (let f = 0; f < 8; f++) {
        const rank = flip ? 7 - r : r, file = flip ? 7 - f : f;
        const ch = rows[rank][file];
        const sq = "abcdefgh"[file] + (8 - rank);
        const cls = [(r + f) % 2 ? "d" : "l", ch === "." ? "" : ch === ch.toUpperCase() ? "w" : "b",
          sq === rm.selected ? "sel" : "", targets.includes(sq) ? "tgt" : "", targets.includes(sq) && ch !== "." ? "cap" : "",
          last && (sq === last.from || sq === last.to) ? "last" : "",
          data?.legal[sq] && !rm.busy && !data.over ? "mine" : ""];
        const code = ch === "." ? null : (ch === ch.toUpperCase() ? "w" : "b") + ch.toLowerCase();
        const piece = !code ? "" : images ? `<i class="pc" style="background-image:url('${images[code]}')"></i>` : GLYPH[ch];
        cells += `<button type="button" class="${cls.join(" ")}" data-rm="${sq}" data-code="${code || ""}" aria-label="${sq}">${piece}</button>`;
      }
    }
    return `<div class="mini rm${over ? " over" : ""}${rm.busy ? " busy" : ""}">${cells}</div>`;
  }

  function renderRematch() {
    const data = rm.data;
    const pct = data ? `${Math.round(data.win * 100)}%` : "";
    let footer;
    if (data?.over) {
      const real = review.win_probs[Math.min(rm.startPly + rm.moves.length, review.win_probs.length - 1)];
      const better = data.win > real + 0.1;
      const result = data.result === "1/2-1/2" ? t("rm_draw")
        : data.result ? (((data.result === "1-0") === (rm.me === "w")) ? t("rm_won") : t("rm_lost")) : "";
      rm.message = [result, t("rm_summary", { n: data.player_moves, mine: pct, real: `${Math.round(real * 100)}%` }),
        better ? t("rm_better") : t("rm_same")].filter(Boolean).join(" ");
      rm.face = better ? "cheer" : "idle";
      footer = `<div class="row"><button class="btn" data-act="rm-restart">${esc(t("rm_restart"))}</button>
        <button class="ghost" data-act="rm-exit">${esc(t("done"))}</button></div>`;
    } else {
      footer = `<p class="muted">${data ? esc(t("rm_progress", { n: data.player_moves + 1, max: RM_MOVES })) + " · " + esc(t("rm_win", { pct })) : ""}</p>
        <div class="row">${rm.moves.length ? `<button class="ghost" data-act="rm-undo">${esc(t("rm_undo"))}</button>` : ""}
        <button class="ghost" data-act="rm-exit">${esc(t("rm_exit"))}</button></div>`;
    }
    // Built once; after that only the message, the board and the buttons change,
    // so the card doesn't replay its entrance or jump back to the top on every click.
    if (!card.querySelector("#rm")) {
      show(`<div class="body" id="rm">${tag("repeat", t("rm_tag"), "idea")}
        <h3>${esc(t("rm_title"))}</h3><p class="fb" id="rmMsg"></p><div id="rmBoard"></div><div id="rmFoot"></div></div>`, { pulse: false, sheet: "peek" });
    }
    const msg = card.querySelector("#rmMsg");
    if (msg.textContent !== rm.message && !rm.busy) speak(rm.message);
    msg.innerHTML = prose(rm.message);
    msg.classList.toggle("other", rm.busy);
    if (rmOnStage()) {
      card.querySelector("#rmBoard").innerHTML = `<p class="muted">${esc(t("rm_how"))}</p>`;
      if (!rmStage().classList.contains("on")) rmImages(); // read the pieces before they are hidden
      rmStage().classList.add("on");
      A.hidePieces(true);
      rmStage().innerHTML = rmBoard({ over: true });
      placeRmStage();
    } else {
      rmStageOff();
      card.querySelector("#rmBoard").innerHTML = rmBoard() + `<p class="muted">${esc(t("rm_how"))}</p>`;
    }
    card.querySelector("#rmFoot").innerHTML = footer;
    face(rm.busy ? "thinking" : rm.face);
  }

  async function rmSquare(sq) {
    if (!rm?.data || rm.busy || rm.data.over) return;
    const legal = rm.data.legal;
    if (legal[sq]) { rm.selected = rm.selected === sq ? null : sq; return renderRematch(); }
    if (!rm.selected || !(legal[rm.selected] || []).includes(sq)) { rm.selected = null; return renderRematch(); }
    // A pawn reaching the last rank becomes a queen.
    const rows = rm.data.fen.split(" ")[0].split("/").map((row) => row.replace(/\d/g, (n) => ".".repeat(+n)));
    const piece = rows[8 - +rm.selected[1]]["abcdefgh".indexOf(rm.selected[0])];
    const promote = piece.toLowerCase() === "p" && (sq[1] === "8" || sq[1] === "1") ? "q" : "";
    rm.moves = [...rm.data.moves, rm.selected + sq + promote];
    rm.selected = null;
    rm.busy = true;
    renderRematch();
    const data = await rematchCall();
    rm.busy = false;
    if (!data) return fail(t("server_down"));
    rm.data = data;
    rm.moves = data.moves;
    const j = data.judged, d = D();
    const first = data.player_moves === 1;
    if (first && j.move.san === d.played.san) [rm.message, rm.face] = [t("rm_repeat"), "gentle"];
    else if (first && d.best && j.move.san === d.best.san) [rm.message, rm.face] = [t("rm_saved"), "cheer"];
    else if (j.kind === "mistake") [rm.message, rm.face] = [t("rm_mistake", { best: j.best.san }), "gentle"];
    else if (j.kind === "inaccuracy") [rm.message, rm.face] = [t("rm_inaccuracy", { best: j.best.san }), "idle"];
    else [rm.message, rm.face] = [t("rm_good"), "happy"];
    if (data.reply) rm.message += " " + t("rm_reply", { san: data.reply.san });
    renderRematch();
  }

  async function rmUndo() {
    if (!rm?.data || rm.busy) return;
    // Back to before the player's last move (and the engine's reply to it).
    const keep = rm.data.moves.length - (rm.data.moves.length % 2 === 0 ? 2 : 1);
    rm.moves = rm.data.moves.slice(0, Math.max(0, keep));
    rm.busy = true;
    renderRematch();
    rm.data = await rematchCall();
    rm.busy = false;
    if (!rm.data) return fail(t("server_down"));
    rm.message = t("rm_intro", { n: RM_MOVES });
    rm.face = "idle";
    renderRematch();
  }

  // The user plays the opponent's move on chess.com's board; we recognise it by the position it leads to.
  function watch(d, token) {
    const ex = d.exercise;
    const start = A.placementTokens(review.positions[ex.ply]);
    const right = A.placementTokens(ex.answer_placement);
    const same = (a, b) => a.size === b.size && [...a].every((x) => b.has(x));
    watcher = setInterval(() => {
      if (token !== run) return stopWatching();
      const now = A.readTokens();
      if (now.size === 0 || same(now, start)) return;
      stopWatching();
      if (same(now, right)) return solved(d, token);
      const fb = root.querySelector("#fb");
      if (fb) fb.innerHTML = `<p class="fb other">${esc(t("not_this_one"))} ${prose(ex.hint)}</p>`;
      placeTalk();
      face("gentle");
      setTimeout(async () => { if (token === run) { await A.goToPly(ex.ply, game()); watch(d, token); } }, 900);
    }, 300);
  }

  function solved(d, token) {
    if (token !== run) return;
    const ex = d.exercise;
    A.draw({ burst: ex.answer.to, rings: ex.targets.map((sq, i) => ({ square: sq, delay: i * 150 })),
      beams: [{ from: ex.answer.from, to: ex.answer.to, strong: d.kind !== "missed" }],
      arrows: d.kind === "missed" ? [{ from: ex.answer.from, to: ex.answer.to, kind: "good" }] : [] });
    const fb = root.querySelector("#fb");
    const idea = d.kind === "missed" ? d.best_idea : d.killer_idea;
    const chips = ex.motifs.slice(0, 4).map((n, i) => chip(idea?.motifs?.[i], n)).join("");
    if (fb) fb.innerHTML = `<div class="chips">${chips}</div><p class="fb gold"><span class="gtext">${prose(ex.solved)}</span></p>`;
    if (fb && card.contains(fb)) goldBurst(fb.querySelector(".gold"));
    speak(ex.solved);
    const row = root.querySelector('[data-act="hint"]')?.parentElement;
    if (row) row.innerHTML = `<button class="btn" data-act="next">${esc(t("next"))}</button>`;
    face("cheer", ex.answer.to);
    if (talk) talk.lines[talk.i].noNext = false;
    placeTalk();
  }

  function stopWatching() {
    clearInterval(watcher);
    watcher = null;
  }

  function closeCard() {
    talkOff();
    wrap.classList.remove("stage", "sheet", "peek", "has-rail");
    rmStageOff();
    V.stop();
    coach.talk(false);
    stopWatching();
    run++;
    card.hidden = true;
    A.clear();
    if (gameId && (review || loading || live?.over)) showLauncher(!!review);
  }

  // ---------- the rematch board: drag a piece, or tap it and then the square ----------
  rmStage().addEventListener("click", (e) => {
    const sq = e.target.closest("[data-rm]")?.dataset.rm;
    if (sq && e.detail === 0) rmSquare(sq);
  });
  wrap.addEventListener("pointerdown", (e) => {
    const cell = e.target.closest("[data-rm]");
    if (!cell || !rm?.data || rm.busy || rm.data.over || e.button > 0) return;
    e.preventDefault();
    const sq = cell.dataset.rm, legal = rm.data.legal;
    // A target of the selected piece: move there.
    if (rm.selected && (legal[rm.selected] || []).includes(sq)) return rmSquare(sq);
    if (!legal[sq]) { if (rm.selected) { rm.selected = null; renderRematch(); } return; }
    const box = cell.getBoundingClientRect(); // before the board is drawn again
    rm.selected = sq;
    renderRematch();
    const ghost = document.createElement("span");
    const img = cell.querySelector(".pc")?.style.backgroundImage;
    ghost.className = `rm-ghost ${img ? "img" : cell.classList.contains("w") ? "w" : "b"}`;
    if (img) {
      ghost.style.backgroundImage = img;
      ghost.style.setProperty("--s", `${box.width}px`);
    } else {
      ghost.textContent = cell.textContent;
      ghost.style.fontSize = `${box.width * 0.84}px`;
    }
    let moved = false;
    const at = (x, y) => { ghost.style.left = `${x}px`; ghost.style.top = `${y}px`; };
    const lift = () => wrap.querySelector(`[data-rm="${sq}"]`)?.classList.add("lift");
    const onMove = (m) => {
      if (!moved && Math.hypot(m.clientX - e.clientX, m.clientY - e.clientY) < 6) return;
      if (!moved) { moved = true; wrap.append(ghost); lift(); }
      at(m.clientX, m.clientY);
    };
    const onUp = (u) => {
      removeEventListener("pointermove", onMove);
      removeEventListener("pointerup", onUp);
      removeEventListener("pointercancel", onUp);
      ghost.remove();
      wrap.querySelector(`[data-rm="${sq}"]`)?.classList.remove("lift");
      if (!moved) return; // a tap: the piece stays selected, the next tap moves it
      // The square under the finger, from the board's own box (the cells are in reading order).
      const board = wrap.querySelector(`[data-rm="${sq}"]`)?.parentElement;
      const r = board?.getBoundingClientRect();
      const col = r ? Math.floor(((u.clientX - r.left) / r.width) * 8) : -1, row = r ? Math.floor(((u.clientY - r.top) / r.height) * 8) : -1;
      const target = col >= 0 && col < 8 && row >= 0 && row < 8 ? board.children[row * 8 + col]?.dataset.rm : null;
      if (target && target !== sq && (legal[sq] || []).includes(target)) rmSquare(target);
      else { rm.selected = null; renderRematch(); }
    };
    addEventListener("pointermove", onMove);
    addEventListener("pointerup", onUp);
    addEventListener("pointercancel", onUp);
  });

  // ---------- actions ----------

  talkLayer().addEventListener("click", (e) => onAct(e));
  for (const el of [talkLayer(), storyEl()]) {
    el.addEventListener("pointerenter", (e) => { if (e.pointerType === "mouse") autoHold(true); });
    el.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse") autoHold(false); });
  }
  storyEl().addEventListener("click", (e) => { if (e.target.closest("[data-act]")) onAct(e); });
  card.addEventListener("click", (e) => onAct(e));
  async function onAct(e) {
    const sq = e.target.closest("[data-rm]")?.dataset.rm;
    if (sq) { if (e.detail === 0) rmSquare(sq); return; } // a key press; the mouse and touch go through rmPointer
    const act = e.target.closest("[data-act]")?.dataset.act;
    if (!act) return;
    if (act === "voice") {
      voiceOn = !voiceOn;
      if (connected()) chrome.storage.sync.set({ voice: voiceOn }).catch(() => {});
      paintVoice();
      if (voiceOn) speakScene(); else { V.stop(); coach.talk(false); }
      return;
    }
    if (brief && (act === "close" || act === "go")) { V.stop(); briefSnoozed = Date.now(); return hideBriefing(); }
    if (act === "close") { rm = null; return closeCard(); }
    if (act === "rematch" || act === "rm-restart") return startRematch();
    if (act === "rm-undo") return rmUndo();
    if (act === "rm-exit") { rm = null; return go(steps.length - 1); }
    if (act === "warmup") return showWarmup();
    if (act === "warm-answer") return showWarmupAnswer();
    if (act === "retry") return loadReview(gameId, { silent: false });
    if (act === "restart") return go(0);
    if (act === "next") return go(step + 1);
    const d = D();
    if (act === "hint") {
      const fb = root.querySelector("#fb");
      if (fb) fb.innerHTML = `<p class="hint">${prose(d.exercise.hint)}</p>`;
      placeTalk();
      face("thinking");
    }
    if (act === "show") {
      // Drawn on the position as it stands: in the game itself the opponent may
      // well have played something else.
      stopWatching();
      solved(d, run);
    }
  }

  // Who is signed in to chess.com, read from the site's own sidebar link to their profile, so the side
  // panel can ask "Is this you?" instead of making them type. Only the name is read; nothing is sent.
  let seenUser = null;
  function detectUser() {
    const a = document.querySelector('a[data-user-activity-key="profile"][href*="/member/"]');
    const name = a?.getAttribute("href")?.match(/\/member\/([A-Za-z0-9_-]{2,50})\/?$/)?.[1];
    if (!name || name === seenUser || !connected()) return;
    seenUser = name;
    chrome.storage.local.set({ detectedUser: name }).catch(() => {});
  }

  // chess.com is a single-page app: the URL changes without a reload.
  Promise.all([chrome.storage.sync.get(["username", "autoOpen", "lang", "briefing", "voice", "layout", "talk"]), chrome.storage.local.get(["streak", "streakAt"])])
    .then(([s, l]) => {
      username = s.username || "";
      lang = s.lang || lang;
      buildShell();
      loadGear();
      autoOpen = s.autoOpen !== false;
      briefOn = s.briefing !== false;
      layout = s.layout === "card" ? "card" : "stage";
      talkMode = s.talk !== false;
      voiceOn = s.voice === true;
      paintVoice();
      // A loss streak belongs to one sitting: after two hours away it starts over.
      streak = Date.now() - (l.streakAt || 0) < 2 * 3600 * 1000 ? l.streak || 0 : 0;
      onUrl();
      const tick = setInterval(() => {
        if (!connected()) {
          // Disconnected: leave the page as it was, quietly.
          clearInterval(tick);
          stopWatching();
          V.stop();
          A.clear();
          A.hidePieces(false); // chess.com's pieces come back if a rematch was on
          host.remove();
          return;
        }
        onUrl(); watchGame(); watchLobby(); place(); // the layout can shift (ads, panels)
        detectUser();
      }, 1000);
    });
  chrome.storage.onChanged.addListener((changes) => {
    if (changes.username) { username = changes.username.newValue || ""; gameId = null; onUrl(); }
    if (changes.autoOpen) autoOpen = changes.autoOpen.newValue !== false;
    if (changes.briefing) briefOn = changes.briefing.newValue !== false;
    if (changes.talk) talkMode = changes.talk.newValue !== false;
    if (changes.layout) { layout = changes.layout.newValue === "card" ? "card" : "stage"; place(); paintStage(); }
    if (changes.lang) {
      // The review is written in one language: a new language means a new review.
      lang = changes.lang.newValue || I.detect();
      buildShell();
      gameId = null;
      onUrl();
    }
    if (changes.streak) streak = changes.streak.newValue || 0;
  });
})();
