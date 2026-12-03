// BlintChess's own symbols: one line drawing per chess idea, one stroke weight,
// and the logo's gold ribbon curl at the key point. The same symbol stands for the same idea in
// the card, the profile and the puzzles, until the player recognises a fork
// before reading the word. Shared by the content scripts and the side panel.

(() => {
  const AMB = "#ffac42";
  const line = (d, w = 3) => `<path d="${d}" fill="none" stroke="currentColor" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"/>`;
  const ring = (cx, cy, r) => `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="currentColor" stroke-width="3"/>`;
  const box = (x, y, w, h) => `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="3" fill="none" stroke="currentColor" stroke-width="3"/>`;
  const CROWN = "M10 34l-2-18 9 8 7-12 7 12 9-8-2 18z";

  // The BlintChess signature, from the logo: a gold ribbon that ends in a small rolled spiral. One per
  // icon, at its key point (where the amber target dot used to be). The ribbon arrives from angle `a`
  // (degrees, screen axes), runs `L` units, then rolls inward clockwise; at small sizes it reads as a dot.
  function curl(cx, cy, { r = 5, a = 180, L = 4, turns = 1.3 } = {}) {
    const rad = (a * Math.PI) / 180;
    const pts = [[cx + (r + L) * Math.cos(rad), cy + (r + L) * Math.sin(rad)]];
    const n = 28;
    for (let i = 0; i <= n; i++) {
      const t = i / n, th = rad + t * turns * 2 * Math.PI, rr = r * (1 - 0.82 * t);
      pts.push([cx + rr * Math.cos(th), cy + rr * Math.sin(th)]);
    }
    const d = "M" + pts.map(([x, y]) => `${x.toFixed(2)} ${y.toFixed(2)}`).join(" L");
    return `<path class="acc" d="${d}" fill="none" stroke="${AMB}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>`;
  }

  const DRAW = {
    // tactics: the curl sits on what the move wins, or where the danger is
    fork: line("M24 42V24M24 24L12 10M24 24l12-14") + ring(12, 8, 4) + curl(37, 8, { a: 131, L: 3 }),
    pin: line("M4 24h26") + ring(20, 24, 5) + line("M20 12v24") + curl(37, 24, { r: 5.5, a: 180, L: 1 }),
    skewer: line("M4 24h4m12 0h2m14 0h6m-6-6l6 6-6 6") + ring(14, 24, 6) + curl(29, 24, { a: 180, L: 2 }),
    discovered: box(6, 18, 10, 12) + line("M11 12l6-6") +
      `<path d="M20 24h12" stroke="currentColor" stroke-width="3" stroke-dasharray="3 4" stroke-linecap="round"/>` + curl(40, 24, { a: 180, L: 2 }),
    hanging: line("M24 4v14M14 4h20") + curl(24, 29, { r: 7, a: -90, L: 3 }) +
      `<path d="M18 44h12" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-dasharray="2 4"/>`,
    trapped: `<rect x="8" y="8" width="32" height="32" rx="6" fill="none" stroke="currentColor" stroke-width="3"/>` + line("M18 8v32M30 8v32") +
      curl(24, 24, { r: 4.5, a: -90, L: 3 }),
    threat: ring(24, 24, 15) + line("M24 2v10M24 36v10M2 24h10M36 24h10") + curl(24, 24, { r: 5, a: -45, L: 2 }),
    mate: line(CROWN) + line("M10 40h28") + curl(25, 26, { r: 5, a: 195, L: 10 }),
    check: line(CROWN) + line("M10 40h28") + line("M38 0v2M45 7h-2M43 2l-1.5 1.5", 2.4) + curl(38, 9, { r: 4.5, a: 210, L: 2 }),
    intermezzo: line("M4 34h10M34 34h10M14 34c2-20 18-20 20 0") + curl(24, 14, { r: 4.5, a: 180, L: 3 }),
    quiet: line("M4 28c6-8 10-8 16 0s10 8 16 0") + curl(41, 26, { r: 4.5, a: 160, L: 1 }),
    capture: line("M8 40L26 22M26 22h-9M26 22v9") + curl(33, 15, { r: 6, a: 135, L: 2 }),
    defense: line("M24 6l16 6v12c0 10-8 16-16 19-8-3-16-9-16-19V12z") + curl(24, 23, { r: 5, a: -90, L: 4 }),
    trade: line("M8 16h28l-6-6M40 32H12l6 6") + curl(24, 24, { r: 4, a: 180, L: 3 }),
    promotion: line("M24 42V18M16 26l8-8 8 8") + curl(24, 8, { r: 4.5, a: 90, L: 2 }),
    zugzwang: line("M14 6h20M14 42h20M16 6c0 12 16 12 16 18s-16 6-16 18M32 6c0 12-16 12-16 18s16 6 16 18") + curl(24, 24, { r: 4, a: -90, L: 2 }),
    seventh: `<path d="M8 18h12v-4h-2v-4h3v3h2v-3h3v3h2v-3h3v4h-2v4h12" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linejoin="round"/>` +
      line("M6 32h28") + curl(40, 32, { r: 4.5, a: 180, L: 1 }),
    pawn: ring(24, 14, 6) + line("M15 40c0-10 4-14 9-16 5 2 9 6 9 16zM11 42h26") + curl(33, 30, { r: 4.5, a: 205, L: 6 }),
    // the review's chapters and other moments
    eye: line("M4 24c8-12 32-12 40 0-8 12-32 12-40 0z") + curl(24, 24, { r: 5.5, a: 0, L: 0 }),
    bolt: line("M28 4L12 28h12l-4 16 16-26H24z") + curl(40, 9, { r: 4.5, a: 135, L: 3 }),
    star: line("M24 5l5.6 11.4 12.6 1.8-9.1 8.9 2.2 12.5L24 33.7l-11.3 5.9 2.2-12.5-9.1-8.9 12.6-1.8z") + curl(24, 23, { r: 4, a: -90, L: 0 }),
    rewind: line("M26 12L12 24l14 12zM42 12L28 24l14 12z") + curl(7, 24, { r: 4, a: 0, L: 2 }),
    repeat: line("M36 16a14 14 0 1 0 2 12M36 7v9h-9") + curl(24, 24, { r: 4.5, a: 0, L: 0 }),
    flag: line("M12 44V6M12 8h24l-6 7 6 7H12") + curl(22, 15, { r: 4, a: 180, L: 4 }),
    // the interface: tabs, settings, the profile's sections
    board: `<rect x="6" y="6" width="36" height="36" rx="4" fill="none" stroke="currentColor" stroke-width="3"/>` + line("M24 6v36M6 24h36") +
      curl(33, 33, { r: 4.5, a: 180, L: 3 }),
    puzzle: line("M8 14h11a4.5 4.5 0 1 1 9 0h11v11a4.5 4.5 0 1 0 0 9v10H28a4.5 4.5 0 1 0-9 0H8z") + curl(18, 30, { r: 4.5, a: -90, L: 3 }),
    profile: ring(24, 15, 7) + line("M9 43c0-10 7-15 15-15s15 5 15 15") + curl(33, 35, { r: 4.5, a: 200, L: 8 }),
    gear: ring(24, 24, 9) + line("M24 4v6M24 38v6M4 24h6M38 24h6M10 10l4 4M34 34l4 4M38 10l-4 4M14 34l-4 4") + curl(24, 24, { r: 3.6, a: 0, L: 0 }),
    atlas: box(6, 6, 15, 15) + box(27, 6, 15, 15) + box(6, 27, 15, 15) + box(27, 27, 15, 15) + curl(34.5, 34.5, { r: 4, a: 180, L: 0 }),
    chart: line("M6 6v36h36M12 34l8-9 6 5 10-14") + curl(40, 12, { r: 4.5, a: 135, L: 1 }),
    // the board's size: four corners pulled out (bigger) or pushed in (smaller), the curl in the middle
    bigger: line("M6 17V6h11M31 6h11v11M42 31v11H31M17 42H6V31M6 6l9 9M42 6l-9 9M42 42l-9-9M6 42l9-9") + curl(24, 24, { r: 4, a: 0, L: 0 }),
    smaller: line("M15 6v9H6M33 6v9h9M33 42v-9h9M15 42v-9H6M6 6l9 9M42 6l-9 9M42 42l-9-9M6 42l9-9") + curl(24, 24, { r: 4, a: 0, L: 0 }),
    streak: line("M24 44c-9 0-14-6-14-13 0-8 7-12 8-20 4 3 6 7 6 11 2-2 3-5 3-8 5 4 11 10 11 17 0 7-5 13-14 13z") + curl(24, 34, { r: 4.5, a: -90, L: 2 }),
  };

  // Every motif, lesson category and replay pattern the server names, to a symbol.
  const MOTIF = {
    mate: "mate", double_check: "check", discovered_check: "check", check: "check", fork: "fork", pin: "pin",
    skewer: "skewer", discovered_attack: "discovered", intermezzo: "intermezzo", capture: "capture", threat: "threat",
    prophylaxis: "defense", defense: "defense", unpin: "pin", quiet: "quiet", zugzwang: "zugzwang",
    queen_trade: "trade", rooks_on_second: "seventh", promotion: "promotion",
  };
  const PATTERN = {
    mate: "mate", fork: "fork", hanging: "hanging", check: "check", quiet: "quiet", trapped: "trapped",
    threat: "threat", pawn: "pawn", other: "eye",
  };
  const category = (c) => (c === "missed:forcing" ? "bolt" : c === "missed:quiet" ? "quiet" : PATTERN[String(c).split(":")[1]] || "eye");
  // the interface's own icons, filled in wherever an element asks for one with data-ic
  const fill = (root = document) => root.querySelectorAll("[data-ic]").forEach((el) => { el.innerHTML = svg(el.dataset.ic, { size: el.dataset.size || "1.15em" }); });

  /** Inline SVG markup for a symbol, sized in em by default so it follows the text. */
  function svg(key, { size = "1.15em", label = "" } = {}) {
    const body = DRAW[key] || DRAW.eye;
    const a11y = label ? `role="img" aria-label="${label.replace(/"/g, "&quot;")}"` : 'aria-hidden="true"';
    return `<svg class="sigil" viewBox="0 0 48 48" width="${size}" height="${size}" ${a11y}>${body}</svg>`;
  }

  globalThis.ChessCoachSigils = {
    svg,
    motif: (m) => MOTIF[m] || "eye",
    pattern: (p) => PATTERN[p] || "eye",
    category,
    fill,
    keys: Object.keys(DRAW),
  };
})();
