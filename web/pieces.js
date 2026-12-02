// BlintChess's own chess pieces ("Metal"): brushed-silver white pieces and navy black ones with silver
// edges, the same material as the logo and the icons. Drawn for BlintChess (GPT image, cut into one PNG
// per piece on a shared scale and baseline: docs/design/gpt/blintchess-pieces-metal.png).
// ChessCoachPieces.svg("K") -> the markup for a white king; lowercase for black. (The name stays from
// the earlier drawn-SVG set, so every board keeps calling it the same way.)

(() => {
  function svg(ch, cls = "pcs") {
    const black = ch === ch.toLowerCase();
    return `<img class="${cls} ${black ? "pb" : "pw"}" src="pieces/${black ? "b" : "w"}${ch.toUpperCase()}.png" alt="" draggable="false">`;
  }

  globalThis.ChessCoachPieces = { svg };
})();
