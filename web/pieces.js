// BlintChess's own chess pieces ("Metal"): brushed-silver white pieces and navy black ones with silver
// edges, the same material as the logo and the icons. Drawn for BlintChess (GPT image, cut into one PNG
// per piece on a shared scale and baseline: docs/design/gpt/blintchess-pieces-metal.png).
// ChessCoachPieces.svg("K") -> the markup for a white king; lowercase for black. (The name stays from
// the earlier drawn-SVG set, so every board keeps calling it the same way.)

// More sets, each in its own folder: "Ribbon Silver" (the Metal set wrapped in the logo's golden
// ribbon, pieces/ribbon/), "Porcelain & Ink" (white and navy porcelain with gold rims,
// pieces/porcelain/) and "Crepe & Cocoa" (golden crepe dough against dark chocolate, pieces/crepe/).
// The player picks the set in Settings and use() switches every board at once.

(() => {
  const SETS = { metal: "pieces/", ribbon: "pieces/ribbon/", porcelain: "pieces/porcelain/", crepe: "pieces/crepe/" };
  let dir = SETS.metal;
  const src = (ch) => `${dir}${ch === ch.toLowerCase() ? "b" : "w"}${ch.toUpperCase()}.png`;
  function svg(ch, cls = "pcs") {
    const black = ch === ch.toLowerCase();
    return `<img class="${cls} ${black ? "pb" : "pw"}" src="${src(ch)}" alt="" draggable="false">`;
  }
  // use("porcelain") -> the set's name as applied; pieces already on the page change too
  function use(name) {
    const set = name in SETS ? name : "metal";
    dir = SETS[set];
    document.querySelectorAll('img[src*="pieces/"]').forEach((img) => {
      const m = img.getAttribute("src").match(/([wb][KQRBNP])\.png$/);
      if (m && !img.closest("[data-piece-set]")) img.src = `${dir}${m[1]}.png`;
    });
    return set;
  }

  globalThis.ChessCoachPieces = { svg, use };
})();
