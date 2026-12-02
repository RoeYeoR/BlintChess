// BlintChess's own chess pieces ("Classic"): illustrated Staunton shapes, a thick ink outline, soft
// shading lit from the upper left, carved parts. Drawn for BlintChess; generated from the design sketch.
// ChessCoachPieces.svg("K") -> inline SVG for a white king; lowercase for black.

(() => {
  const PARTS = {"p": ["M16 89 Q16 85 20 85 H80 Q84 85 84 89 V91 Q84 95 80 95 H20 Q16 95 16 91 Z", "M23 85 Q23 79 28 79 H72 Q77 79 77 85 Z", "M37 79 Q42 71 43 60 H57 Q58 71 63 79 Z", "M33 60 Q33 55 38 55 H62 Q67 55 67 60 Q67 63 63 63 H37 Q33 63 33 60 Z", "M50 27.5 A13.5 13.5 0 1 1 49.99 27.5 Z"], "r": ["M16 89 Q16 85 20 85 H80 Q84 85 84 89 V91 Q84 95 80 95 H20 Q16 95 16 91 Z", "M23 85 Q23 79 28 79 H72 Q77 79 77 85 Z", "M31 79 L34 48 H66 L69 79 Z", "M27 50 Q27 44 31 44 H69 Q73 44 73 50 Z", "M29 44 V17 Q29 15 31 15 H38.5 V23 H45 V15 H55 V23 H61.5 V15 H69 Q71 15 71 17 V44 Z"], "n": ["M16 89 Q16 85 20 85 H80 Q84 85 84 89 V91 Q84 95 80 95 H20 Q16 95 16 91 Z", "M23 85 Q23 79 28 79 H72 Q77 79 77 85 Z", "M28 79 C28 67 35 60 45 55 C38 57 31 60 25 58 C18 56 17 48 22 44 L37 30 C39 22 44 16 49 10 L53 19 C67 21 77 34 77 51 C77 63 73 71 73 79 Z"], "b": ["M16 89 Q16 85 20 85 H80 Q84 85 84 89 V91 Q84 95 80 95 H20 Q16 95 16 91 Z", "M23 85 Q23 79 28 79 H72 Q77 79 77 85 Z", "M38 79 Q43 71 44 59 H56 Q57 71 62 79 Z", "M50 14 C64 25 67 42 58 55 H42 C33 42 36 25 50 14 Z", "M50 3.5 A4.8 4.8 0 1 1 49.99 3.5 Z", "M34 59 Q34 54 39 54 H61 Q66 54 66 59 Q66 62 62 62 H38 Q34 62 34 59 Z"], "q": ["M16 89 Q16 85 20 85 H80 Q84 85 84 89 V91 Q84 95 80 95 H20 Q16 95 16 91 Z", "M23 85 Q23 79 28 79 H72 Q77 79 77 85 Z", "M36 79 Q42 67 42 51 H58 Q58 67 64 79 Z", "M31 48 L24 21 L38 33 L50 15 L62 33 L76 21 L69 48 Z", "M24 11.8 A4.8 4.8 0 1 1 23.99 11.8 Z", "M50 5.4 A4.8 4.8 0 1 1 49.99 5.4 Z", "M76 11.8 A4.8 4.8 0 1 1 75.99 11.8 Z", "M33 52 Q33 47 38 47 H62 Q67 47 67 52 Q67 56 63 56 H37 Q33 56 33 52 Z"], "k": ["M16 89 Q16 85 20 85 H80 Q84 85 84 89 V91 Q84 95 80 95 H20 Q16 95 16 91 Z", "M23 85 Q23 79 28 79 H72 Q77 79 77 85 Z", "M36 79 Q42 69 42 53 H58 Q58 69 64 79 Z", "M46.5 30 V20 H40 V14 H46.5 V5 H53.5 V14 H60 V20 H53.5 V30 Z", "M33 50 C26 38 33 26 45 29 C47 27 53 27 55 29 C67 26 74 38 67 50 Z", "M32 55 Q32 49 37 49 H63 Q68 49 68 55 Q68 58 64 58 H36 Q32 58 32 55 Z"]};
  const DETAIL = {"p": "", "r": "M34 64 H66 M30 36 H70", "n": "M55 21 C63 28 68 38 68 51 M59 22 L65 27 M62 31 L69 35 M65 40 L72 43 M66 49 L74 51 M25 50 L29 51", "b": "M44 38 L57 28", "q": "M37 41 H63", "k": "M38 42 C45 38 55 38 62 42"};
  const EYE = {"n": [40, 33, 2.4]};
  const COLORS = {"w": {"lit": "#FFFCF5", "main": "#F1E7D5", "shade": "#C9B697", "ink": "#2A2520", "line": "#7E6E57"}, "b": {"lit": "#7A8292", "main": "#4D5463", "shade": "#2B3039", "ink": "#14171C", "line": "#191C22"}};
  let n = 0;

  function svg(ch, cls = "pcs") {
    const kind = ch.toLowerCase(), c = COLORS[ch === kind ? "b" : "w"], uid = `bcp${++n}`;
    const grad = `<linearGradient id="${uid}" x1="0" y1="0" x2="1" y2=".3"><stop offset="0" stop-color="${c.lit}"/>` +
      `<stop offset=".42" stop-color="${c.main}"/><stop offset="1" stop-color="${c.shade}"/></linearGradient>`;
    const parts = PARTS[kind].map((d) => `<path d="${d}" fill="url(#${uid})" stroke="${c.ink}" stroke-width="3.3" stroke-linejoin="round"/>`).join("");
    let detail = "";
    if (DETAIL[kind]) {
      const slit = kind === "b";
      detail = `<path d="${DETAIL[kind]}" fill="none" stroke="${slit ? c.ink : c.line}" stroke-width="${slit ? 3.6 : 2.3}" stroke-linecap="round"/>`;
    }
    const eye = EYE[kind] ? `<circle cx="${EYE[kind][0]}" cy="${EYE[kind][1]}" r="${EYE[kind][2]}" fill="${c.ink}"/>` : "";
    return `<svg class="${cls}" viewBox="0 0 100 100" aria-hidden="true"><defs>${grad}</defs>` +
      `<g transform="translate(50 0) scale(1.1 1) translate(-50 0)">${parts}${detail}${eye}</g></svg>`;
  }

  globalThis.ChessCoachPieces = { svg };
})();
