// BlintChess page adapter: the only code that knows anything about the
// chess.com page.
//
// The page can change its markup at any time, so nothing here trusts a single
// selector. Every capability tries several strategies, from specific to
// generic, and every answer is checked against ground truth we already have:
// the game's moves and the position after every ply (from the server). If no
// strategy verifies, the capability reports "unavailable" and the coach falls
// back to its own board instead of guessing.

(() => {
  const FILES = "abcdefgh";
  const PIECE_TOKEN = /^[wb][pnbrqk]$/;
  const SQUARE_CLASS = /(?:^|\s)square-(\d)(\d)(?:\s|$)/;
  const FIGURINE = { knight: "N", bishop: "B", rook: "R", queen: "Q", king: "K" };
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  // ---------- positions ----------

  /** "rnbqkbnr/pppppppp/8/..." -> Set{"wp12", "bk58", ...} (piece + file + rank). */
  function placementTokens(boardFen) {
    const tokens = new Set();
    boardFen.split("/").forEach((row, i) => {
      const rank = 8 - i;
      let file = 1;
      for (const ch of row) {
        if (/\d/.test(ch)) { file += Number(ch); continue; }
        const color = ch === ch.toUpperCase() ? "w" : "b";
        tokens.add(`${color}${ch.toLowerCase()}${file}${rank}`);
        file += 1;
      }
    });
    return tokens;
  }

  const sameSet = (a, b) => a.size === b.size && [...a].every((x) => b.has(x));

  // ---------- reading pieces ----------
  // Each strategy returns [{code: "wp", file: 1..8, rank: 1..8, rect}] or [].

  const pieceStrategies = [
    // chess.com today: <div class="piece wp square-14">
    function classTokens() {
      return [...document.querySelectorAll("[class*='square-']")].flatMap((el) => {
        const cls = typeof el.className === "string" ? el.className : "";
        const code = cls.split(/\s+/).find((t) => PIECE_TOKEN.test(t));
        const sq = cls.match(SQUARE_CLASS);
        if (!code || !sq) return [];
        return [{ code, file: +sq[1], rank: +sq[2], rect: el.getBoundingClientRect() }];
      });
    },
    // Generic: data attributes such as data-piece="wN" data-square="e4".
    function dataAttributes() {
      return [...document.querySelectorAll("[data-piece][data-square]")].flatMap((el) => {
        const p = el.dataset.piece, s = el.dataset.square;
        if (!/^[wb][pnbrqkPNBRQK]$/.test(p) || !/^[a-h][1-8]$/.test(s)) return [];
        return [{ code: p[0] + p[1].toLowerCase(), file: FILES.indexOf(s[0]) + 1, rank: +s[1], rect: el.getBoundingClientRect() }];
      });
    },
  ];

  function readPieces() {
    for (const strategy of pieceStrategies) {
      const pieces = strategy().filter((p) => p.rect.width > 0);
      if (pieces.length >= 2 && pieces.length <= 32) return { pieces, strategy: strategy.name };
    }
    return { pieces: [], strategy: null };
  }

  function readTokens() {
    return new Set(readPieces().pieces.map((p) => `${p.code}${p.file}${p.rank}`));
  }

  // ---------- board geometry ----------
  // Derived from the pieces themselves, not from any board element: square
  // size from piece size, orientation from which way the files run on screen.

  const median = (xs) => { const s = [...xs].sort((a, b) => a - b); return s[Math.floor(s.length / 2)]; };

  // ---------- the panel beside the board ----------
  // The column chess.com puts next to the board (moves, buttons, analysis).
  // The coach covers it while open, so the page shows only the board and the coach.

  const sidePanelStrategies = [
    // chess.com today: the board layout's sidebar.
    function boardLayoutSidebar() {
      return document.querySelector("#board-layout-sidebar, .board-layout-sidebar");
    },
  ];

  /** The right edge of chess.com's left sidebar (its main menu), or 0 when there is none. */
  function siteNavRight() {
    const ours = (el) => el.tagName.startsWith("CHESSCOACH");
    const tall = innerHeight * 0.6;
    for (const hit of document.elementsFromPoint(4, innerHeight / 2)) {
      if (ours(hit)) continue;
      for (let el = hit; el && el !== document.body && el !== document.documentElement; el = el.parentElement) {
        const r = el.getBoundingClientRect();
        if (r.left <= 1 && r.width >= 40 && r.width <= 320 && r.height >= tall) return r.right;
      }
    }
    return 0;
  }

  /** {left, top, width, height} of the panel to the right of the board, or null (e.g. when it sits below it). */
  function sidePanel(geo = geometry()) {
    if (!geo) return null;
    for (const strategy of sidePanelStrategies) {
      const el = strategy();
      if (!el) continue;
      const r = el.getBoundingClientRect();
      const beside = r.left >= geo.left + geo.size - 4 && r.width >= 280 && r.height >= 300;
      if (beside) return { left: r.left, top: r.top, width: r.width, height: Math.min(r.height, innerHeight - r.top) };
    }
    return null;
  }

  function geometry() {
    const { pieces } = readPieces();
    if (pieces.length < 2) return null;
    const size = median(pieces.map((p) => p.rect.width));
    const a = pieces.find((p) => pieces.some((q) => q.file !== p.file));
    const b = pieces.find((q) => q.file !== a.file);
    const flipped = (b.rect.left - a.rect.left) / (b.file - a.file) < 0;
    const col = (p) => (flipped ? 8 - p.file : p.file - 1);
    const row = (p) => (flipped ? p.rank - 1 : 8 - p.rank);
    const left = median(pieces.map((p) => p.rect.left - col(p) * size));
    const top = median(pieces.map((p) => p.rect.top - row(p) * size));
    // Consistency check: pieces must sit where the geometry says they should.
    // A clear majority is enough, since one piece may be mid-animation.
    const fitting = pieces.filter((p) =>
      Math.abs(p.rect.left - (left + col(p) * size)) < size / 4 &&
      Math.abs(p.rect.top - (top + row(p) * size)) < size / 4).length;
    if (fitting < pieces.length * 0.75) return null;
    return { left, top, size: size * 8, square: size, flipped };
  }

  /** Screen centre of a square like "e4", or null. */
  function squareCenter(square, geo = geometry()) {
    if (!geo) return null;
    const file = FILES.indexOf(square[0]) + 1, rank = +square[1];
    const col = geo.flipped ? 8 - file : file - 1;
    const row = geo.flipped ? rank - 1 : 8 - rank;
    return { x: geo.left + (col + 0.5) * geo.square, y: geo.top + (row + 0.5) * geo.square };
  }

  // ---------- move list ----------
  // Find, in document order, the elements whose text is each move of the game.

  function normalizeMove(el) {
    let text = el.textContent.replace(/\s+/g, "");
    const fig = el.querySelector("[data-figurine]")?.dataset.figurine
      || Object.entries(FIGURINE).find(([name]) => el.querySelector(`[class*='${name}']`))?.[1];
    if (fig && !/^[KQRBN]/.test(text)) text = fig + text;
    return text.replace(/^\d+\.+/, "").replace(/[+#!?]+$/, "");
  }

  const moveListStrategies = [
    // chess.com today: .node elements inside the move list, one per ply.
    function nodeClass() {
      return [...document.querySelectorAll(".node")];
    },
    // Generic: any small element whose text is a move, in document order.
    function textScan() {
      return [...document.querySelectorAll("body *")].filter((el) =>
        el.children.length <= 2 && el.textContent.length <= 12 && /^[KQRBNa-hO]/.test(normalizeMove(el)));
    },
  ];

  function moveNodes(sans) {
    const want = sans.map((s) => s.replace(/[+#!?]+$/, ""));
    for (const strategy of moveListStrategies) {
      const nodes = [];
      for (const el of strategy()) {
        if (nodes.length === want.length) break;
        if (normalizeMove(el) === want[nodes.length]) nodes.push(el);
      }
      if (nodes.length === want.length) return { nodes, strategy: strategy.name };
    }
    return { nodes: null, strategy: null };
  }

  // ---------- end of the game ----------
  // During a game the coach only notices that something moved; the moves
  // themselves are read once the page shows the result, never before.

  const RESULT_RE = /\b(White|Black)\s+Won\b|\bDraw\b|\bStalemate\b|\bYou\s+(Won|Lost)\b/i;
  const visible = (el) => el.getClientRects().length > 0;
  const shortest = (els) => els.map((e) => e.textContent.replace(/\s+/g, " ").trim())
    .sort((a, b) => a.length - b.length)[0] || null;
  const gameOverStrategies = [
    // chess.com today: a visible result dialog whose classes say "game-over".
    function gameOverClass() {
      const els = [...document.querySelectorAll("[class*='game-over']")]
        .filter((e) => visible(e) && RESULT_RE.test(e.textContent));
      // The header has the reason too ("Black Won on time"); the title alone does not.
      return shortest(els.filter((e) => /header/.test(e.className))) || shortest(els);
    },
    // Generic: a visible line that starts with who won. Strict on purpose: a
    // "Draw" button is on the page during every game.
    function resultText() {
      return shortest([...document.querySelectorAll("body *")].filter((e) =>
        e.children.length <= 1 && e.textContent.length < 40 && /^\s*(White|Black)\s+Won\b/i.test(e.textContent) && visible(e)));
    },
  ];

  /** Close chess.com's end-of-game dialog over the board, as its own ✕ does. True if one was closed. */
  function dismissGameOver() {
    const dialog = [...document.querySelectorAll("[class*='game-over-modal']")].find(visible);
    const close = dialog?.querySelector("button[aria-label='Close'], [class*='close-button']");
    if (!close) return false;
    close.click();
    return true;
  }

  /** {over, winner: "white"|"black"|null, text}. winner null means a draw (or unknown when not over). */
  function gameOver() {
    for (const strategy of gameOverStrategies) {
      const text = strategy();
      if (text) {
        // Logged in, chess.com says "You Won" / "You Lost": the player is the side at the bottom.
        const me = bottomColor();
        const other = me === "white" ? "black" : "white";
        const named = !me ? text
          : text.replace(/\bYou\s+Won\b/i, `${me[0].toUpperCase()}${me.slice(1)} Won`)
            .replace(/\bYou\s+Lost\b/i, `${other[0].toUpperCase()}${other.slice(1)} Won`);
        const w = named.match(/\b(White|Black)\s+Won\b/i);
        return { over: true, winner: w ? w[1].toLowerCase() : null, text: named };
      }
    }
    return { over: false, winner: null, text: "" };
  }

  /** The finished game's moves, in order, from the page's move list (SAN without check marks). */
  function readMoves() {
    const nodes = [...document.querySelectorAll(".node")];
    const sans = nodes.map(normalizeMove).filter((t) => /^(O-O(-O)?|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](=[QRBN])?)$/.test(t));
    return sans.length === nodes.length ? sans : null; // something unexpected in the list: don't guess
  }

  /** How many moves the page's move list shows; only counted, never read, while a game is on. */
  function moveCount() {
    return document.querySelectorAll(".node").length;
  }

  /** Which side is at the bottom of the board, i.e. the player's own color in a live game. */
  function bottomColor() {
    const geo = geometry();
    return geo ? (geo.flipped ? "black" : "white") : null;
  }

  // ---------- navigation ----------

  async function waitForPosition(expected, timeout = 1500) {
    const deadline = Date.now() + timeout;
    while (Date.now() < deadline) {
      if (sameSet(readTokens(), expected)) return true;
      await sleep(80);
    }
    return false;
  }

  function currentPly(positions) {
    const now = readTokens();
    return positions.findIndex((fen) => sameSet(placementTokens(fen), now));
  }

  function pressArrow(key, times) {
    for (let i = 0; i < times; i++) {
      for (const type of ["keydown", "keyup"]) {
        document.dispatchEvent(new KeyboardEvent(type, { key, code: key, bubbles: true }));
      }
    }
  }

  /**
   * Show the position after `ply` (0 = start) on the page's own board.
   * Returns {ok, strategy}. ok is true only when the board was read back and
   * matches the known position.
   */
  async function goToPly(ply, game) {
    const expected = placementTokens(game.positions[ply]);
    if (sameSet(readTokens(), expected)) return { ok: true, strategy: "already-there" };

    const { nodes } = moveNodes(game.sans);
    if (nodes && ply > 0) {
      nodes[ply - 1].click();
      if (await waitForPosition(expected)) return { ok: true, strategy: "click-move" };
    }

    const from = currentPly(game.positions);
    if (from >= 0) {
      pressArrow(ply > from ? "ArrowRight" : "ArrowLeft", Math.abs(ply - from));
      if (await waitForPosition(expected)) return { ok: true, strategy: "arrow-keys" };
    }
    return { ok: false, strategy: null };
  }

  // ---------- overlay ----------
  // Our own layer above the page, positioned from the geometry above. It never
  // touches the page's DOM tree beyond one host element and ignores the mouse.
  // Effects animate once when drawn; a redraw for a resize or scroll does not
  // replay them.

  const EMPTY = { arrows: [], highlights: [], beams: [], rings: [], dim: false, spot: [], burst: null, scan: false };
  let host = null, svg = null, drawn = EMPTY, retries = 0;
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;

  function ensureOverlay() {
    if (host?.isConnected) return;
    host = document.createElement("chesscoach-overlay");
    const root = host.attachShadow({ mode: "closed" });
    root.innerHTML = `<style>:host{position:fixed;inset:0;pointer-events:none;z-index:2147483000}
      svg{position:absolute;overflow:visible}
      .fade{animation:cc-fade .6s ease-out both}
      .beam{animation:cc-draw var(--ms,500ms) ease-out var(--delay,0ms) both}
      .ring{animation:cc-ring 1.6s ease-out var(--delay,0ms) infinite both}
      .spark{animation:cc-spark .9s ease-out both;transform-box:fill-box}
      @keyframes cc-fade{from{opacity:0}}
      @keyframes cc-draw{from{stroke-dashoffset:var(--len)}to{stroke-dashoffset:0}}
      @keyframes cc-ring{0%{r:0;opacity:1}100%{r:var(--r);opacity:0}}
      @keyframes cc-spark{to{transform:translate(var(--dx),var(--dy));opacity:0}}
      .scan{animation:cc-scan 2.4s cubic-bezier(.4,0,.2,1) infinite}
      @keyframes cc-scan{from{transform:translateY(0)}to{transform:translateY(var(--travel))}}
      </style>
      <svg xmlns="http://www.w3.org/2000/svg"><defs>
        <filter id="cc-glow" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="4" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
        <linearGradient id="cc-scan-g" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stop-color="#a49ad4" stop-opacity="0"/><stop offset=".6" stop-color="#a49ad4" stop-opacity=".32"/>
          <stop offset="1" stop-color="#a49ad4" stop-opacity="0"/></linearGradient>
        <marker id="head-good" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="3" markerHeight="3" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#36c2b4"/></marker>
        <marker id="head-idea" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="3" markerHeight="3" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#f5b547"/></marker>
        <marker id="head-bad" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="3" markerHeight="3" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#ff7a6b"/></marker>
      </defs><g></g></svg>`;
    svg = root.querySelector("svg");
    document.documentElement.append(host);
    addEventListener("resize", () => redraw(false));
    addEventListener("scroll", () => redraw(false), true);
    new ResizeObserver(() => redraw(false)).observe(document.body);
  }

  const COLORS = { good: "#4fc39d", idea: "#f0b440", bad: "#f2705e" }; // the coach's meanings, readable on any board theme
  const anim = (animate, cls, vars) =>
    animate && !reducedMotion ? ` class="${cls}" style="${Object.entries(vars).map(([k, v]) => `--${k}:${v}`).join(";")}"` : "";

  function hasContent() {
    const d = drawn;
    return d.arrows.length || d.highlights.length || d.beams.length || d.rings.length || d.dim || d.burst || d.scan;
  }

  function redraw(animate = false) {
    if (!svg) return;
    const geo = geometry();
    const g = svg.querySelector("g");
    g.innerHTML = "";
    if (!geo) {
      // Usually a piece animation or a layout change in progress; try again shortly.
      if (hasContent() && retries++ < 20) setTimeout(() => redraw(animate), 250);
      return;
    }
    retries = 0;
    svg.setAttribute("style", `left:0;top:0;width:100vw;height:100vh`);
    const sq = geo.square, half = sq / 2;
    let html = "";

    if (drawn.scan && !reducedMotion) {
      // A band of light sweeping down the board while the engine works through the game.
      const band = geo.size * 0.28;
      html += `<clipPath id="cc-board"><rect x="${geo.left}" y="${geo.top}" width="${geo.size}" height="${geo.size}"/></clipPath>
        <g clip-path="url(#cc-board)"><rect x="${geo.left}" y="${geo.top - band}" width="${geo.size}" height="${band}" fill="url(#cc-scan-g)"
          class="scan" style="--travel:${geo.size + band}px"/></g>`;
    }
    if (drawn.dim) {
      // Darken the board, leaving the squares that matter lit.
      const holes = drawn.spot.map((s) => { const c = squareCenter(s, geo); return `<rect x="${c.x - half}" y="${c.y - half}" width="${sq}" height="${sq}" rx="${sq * 0.12}" fill="black"/>`; }).join("");
      html += `<mask id="cc-spot"><rect x="${geo.left}" y="${geo.top}" width="${geo.size}" height="${geo.size}" fill="white"/>${holes}</mask>
        <rect x="${geo.left}" y="${geo.top}" width="${geo.size}" height="${geo.size}" fill="#03070c" fill-opacity=".62" mask="url(#cc-spot)"${anim(animate, "fade", {})}/>`;
    }
    for (const h of drawn.highlights) {
      const c = squareCenter(h.square, geo);
      html += `<rect x="${c.x - half}" y="${c.y - half}" width="${sq}" height="${sq}" fill="${COLORS[h.kind]}" fill-opacity=".45"/>`;
    }
    const line = (a, width, color, opacity, marker, extra = "") => {
      const p = squareCenter(a.from, geo), q = squareCenter(a.to, geo);
      const len = Math.hypot(q.x - p.x, q.y - p.y), trim = sq * 0.3;
      const ex = q.x - ((q.x - p.x) / len) * trim, ey = q.y - ((q.y - p.y) / len) * trim;
      const drawn_len = Math.hypot(ex - p.x, ey - p.y);
      return `<line x1="${p.x}" y1="${p.y}" x2="${ex}" y2="${ey}" stroke="${color}" stroke-opacity="${opacity}" stroke-width="${width}"
        stroke-linecap="round" marker-end="url(#head-${marker})" stroke-dasharray="${drawn_len}" ${extra}`;
    };
    for (const a of drawn.arrows) html += line(a, sq * 0.18, COLORS[a.kind], 0.85, a.kind) + "/>";
    for (const b of drawn.beams) {
      const strong = b.strong, color = strong ? COLORS.bad : COLORS.idea;
      const p = squareCenter(b.from, geo), q = squareCenter(b.to, geo);
      html += line(b, sq * (strong ? 0.2 : 0.09), color, strong ? 1 : 0.8, strong ? "bad" : "idea", `filter="url(#cc-glow)"`) +
        anim(animate, "beam", { len: Math.hypot(q.x - p.x, q.y - p.y), delay: `${b.delay || 0}ms`, ms: `${strong ? 700 : 420}ms` }) + "/>";
    }
    for (const r of drawn.rings) {
      const c = squareCenter(r.square, geo);
      html += `<circle cx="${c.x}" cy="${c.y}" r="${half * 0.95}" fill="none" stroke="${COLORS.bad}" stroke-width="${sq * 0.07}" filter="url(#cc-glow)"` +
        anim(animate, "ring", { r: `${half * 1.1}px`, delay: `${r.delay || 0}ms` }) + "/>";
    }
    if (drawn.burst && animate && !reducedMotion) {
      const c = squareCenter(drawn.burst, geo);
      for (let i = 0; i < 18; i++) {
        const ang = (i / 18) * Math.PI * 2, d = sq * (1.2 + (i % 3) * 0.35);
        html += `<circle cx="${c.x}" cy="${c.y}" r="${sq * 0.07}" fill="${[COLORS.idea, COLORS.good, "#a49ad4"][i % 3]}" class="spark"
          style="--dx:${Math.cos(ang) * d}px;--dy:${Math.sin(ang) * d}px"/>`;
      }
    }
    g.innerHTML = html;
  }

  /**
   * arrows: [{from, to, kind: "good"|"idea"|"bad"}] · highlights: [{square, kind}]
   * beams: [{from, to, strong, delay}] (draw in, glowing) · rings: [{square, delay}] (pulse)
   * dim: darken the board except `spot` squares · burst: a square to throw sparks from
   * scan: a band of light sweeping down the board (while the engine works)
   */
  function draw(options = {}) {
    ensureOverlay();
    drawn = { ...EMPTY, ...options };
    redraw(true);
  }

  function clear() { draw({}); }

  // ---------- self-test ----------

  /** What works on this page right now. Run once per game; log what failed. */
  function selfTest(game) {
    const pieces = readPieces();
    const geo = geometry();
    const list = moveNodes(game.sans);
    return {
      readPieces: pieces.strategy,
      geometry: geo ? { flipped: geo.flipped, size: Math.round(geo.size) } : null,
      positionKnown: currentPly(game.positions),
      moveList: list.strategy,
    };
  }

  // ---------- the player's own board ----------
  // The images chess.com draws the pieces with (the set the player chose), so a board we lay over
  // theirs looks like theirs. Null when the pieces are not images; the coach then draws glyphs.
  const CODES = ["wp", "wn", "wb", "wr", "wq", "wk", "bp", "bn", "bb", "br", "bq", "bk"];
  function pieceImages() {
    const seen = {};
    for (const el of document.querySelectorAll("[class*='square-']")) {
      const cls = typeof el.className === "string" ? el.className : "";
      const code = cls.split(/\s+/).find((t) => PIECE_TOKEN.test(t));
      if (!code || seen[code]) continue;
      const url = getComputedStyle(el).backgroundImage.match(/url\(["']?(.*?)["']?\)/)?.[1];
      if (url) seen[code] = url;
    }
    const known = Object.entries(seen)[0];
    if (!known) return null;
    // A piece not on the board follows the same address, with its code in place of a known one's.
    const [code, url] = known;
    const pattern = new RegExp(`/${code}(\\.[a-z0-9]+)(\\?.*)?$`, "i");
    const out = {};
    for (const c of CODES) out[c] = seen[c] || (pattern.test(url) ? url.replace(pattern, `/${c}$1$2`) : null);
    return CODES.every((c) => out[c]) ? out : null;
  }

  // While the coach's board lies over chess.com's, theirs shows only its squares (no pieces, no highlights).
  function hidePieces(on) {
    let style = document.getElementById("cc-hide-pieces");
    if (on && !style) {
      style = document.createElement("style");
      style.id = "cc-hide-pieces";
      style.textContent = ".piece[class*='square-'],.highlight[class*='square-'],.hover-square{visibility:hidden!important}";
      document.head.append(style);
    } else if (!on) style?.remove();
  }

  globalThis.ChessCoachAdapter = {
    placementTokens, readTokens, geometry, squareCenter, moveNodes, goToPly, currentPly,
    draw, clear, selfTest, gameOver, readMoves, moveCount, bottomColor, sidePanel, dismissGameOver, siteNavRight,
    pieceImages, hidePieces,
  };
})();
