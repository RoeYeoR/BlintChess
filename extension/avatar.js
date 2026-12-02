// Blint, the coach's face: a round knight drawn in SVG, with eyes, brows and
// a mouth that change with the moment (thinking while Stockfish works, gentle
// after a loss, surprised at the decisive move, cheering when you find it),
// and eyes that look at the square the coach is talking about.
//
// He wears what the player earned by real improvement (gear.py on the
// server): glasses, a headband, a star on his collar, a crown.
//
// No images and no libraries: a few kilobytes of SVG that live in the card's
// shadow DOM. Concept and the other candidates: docs/coach-avatars.html.

(() => {
  const RM = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let uid = 0;

  const EXPR = {
    idle:      { eye: "open",   brow: "neutral", mouth: "smile", blush: .25, rig: "breathe" },
    thinking:  { eye: "open",   brow: "raise1",  mouth: "hmm",   blush: 0,   rig: "breathe", fx: "dots", look: [-.75, -.8] },
    happy:     { eye: "happy",  brow: "happy",   mouth: "grin",  blush: .8,  rig: "bounce",  fx: "confetti" },
    gentle:    { eye: "soft",   brow: "worried", mouth: "soft",  blush: .45, rig: "breathe", fx: "heart" },
    calm:      { eye: "closed", brow: "calm",    mouth: "calm",  blush: .35, rig: "slow",    fx: "ring" },
    surprised: { eye: "wide",   brow: "up",      mouth: "o",     blush: 0,   rig: "startle", fx: "bang" },
    cheer:     { eye: "happy",  brow: "happy",   mouth: "open",  blush: .9,  rig: "jump",    fx: "sparkles" },
  };

  const INK = "#1d2125";
  const EYES = { l: [46, 56], r: [74, 56], r0: 10 };
  const MOUTH = [60, 96, 14];
  const CHEEKS = [[32, 69], [88, 69]];

  function browOffsets(kind, side) {
    switch (kind) {
      case "happy": return [-2, -2];
      case "worried": return [-5, 1.5];
      case "up": return [-6, -6];
      case "calm": return [-1, -1];
      case "raise1": return side === "l" ? [-6, -6] : [0, 1];
      default: return [0, 0];
    }
  }

  const HEAD = "M60 21 C83 21 97 36 97 55 C97 65 93 71 89 75 C91 84 91 96 85 104 C79 112 41 112 35 104 C29 96 29 84 31 75 C27 71 23 65 23 55 C23 36 37 21 60 21 Z";
  const C = { coat: "#5cc6b8", shade: "#49ae9f", mane: "#a49ad4", maneDeep: "#8478c9", ear: "#cfc9f4", muzzle: "#f4f1ea", base: "#7c71c4", band: "#f1f0ec" };

  function body(id) {
    return `
      <path d="M35 36 L28 7 Q43 13 49 27 Z" fill="${C.coat}" stroke="${INK}" stroke-width="2.4" stroke-linejoin="round"/>
      <path d="M85 36 L92 7 Q77 13 71 27 Z" fill="${C.coat}" stroke="${INK}" stroke-width="2.4" stroke-linejoin="round"/>
      <path d="M37 31 L33 15 Q41 19 45 27 Z" fill="${C.ear}"/>
      <path d="M83 31 L87 15 Q79 19 75 27 Z" fill="${C.ear}"/>
      <path d="M33 108 Q60 117 87 108 L91 116 Q60 125 29 116 Z" fill="${C.base}" stroke="${INK}" stroke-width="2.2" stroke-linejoin="round"/>
      <path d="M31 112 Q60 120 89 112" stroke="${C.band}" stroke-width="1.6" fill="none" opacity=".7"/>
      <path d="${HEAD}" fill="${C.coat}" stroke="${INK}" stroke-width="2.6" stroke-linejoin="round"/>
      <clipPath id="${id}-head"><path d="${HEAD}"/></clipPath>
      <g clip-path="url(#${id}-head)"><path d="M23 40 Q30 90 46 112 L20 112 Z" fill="${C.shade}"/><ellipse cx="50" cy="34" rx="14" ry="7" fill="#fff" opacity=".18"/></g>
      <path d="M60 74 C74 74 84 81 83 93 C82 105 73 110 60 110 C47 110 38 105 37 93 C36 81 46 74 60 74 Z" fill="${C.muzzle}" stroke="${INK}" stroke-width="2.4"/>
      <ellipse cx="52.5" cy="85" rx="2.4" ry="3.2" fill="#2b3a40"/>
      <ellipse cx="67.5" cy="85" rx="2.4" ry="3.2" fill="#2b3a40"/>
      <path d="M41 31 Q44 15 57 18 Q63 7 74 15 Q87 13 89 27 Q98 33 99 46 Q101 59 94 67 Q95 55 88 45 Q84 35 74 33 Q66 31 60 35 Q52 30 46 35 Z" fill="${C.mane}" stroke="${INK}" stroke-width="2.4" stroke-linejoin="round"/>
      <path d="M62 30 Q70 22 80 24 M84 32 Q92 38 94 50" stroke="${C.maneDeep}" stroke-width="2" fill="none" stroke-linecap="round"/>`;
  }

  function eye(e, side, id) {
    const [x, y] = EYES[side];
    const r = EYES.r0 * (e.eye === "wide" ? 1.15 : 1);
    if (e.eye === "happy") return `<path d="M${x - r} ${y + 2} Q${x} ${y - r * 1.25} ${x + r} ${y + 2}" stroke="${INK}" stroke-width="3.2" fill="none" stroke-linecap="round"/>`;
    if (e.eye === "closed") return `<path d="M${x - r} ${y - 1} Q${x} ${y + r * .9} ${x + r} ${y - 1}" stroke="${INK}" stroke-width="3" fill="none" stroke-linecap="round"/>`;
    const lid = e.eye === "soft" ? .62 : 0;
    const top = y - r - 1 + lid * 2 * r;
    const clip = lid ? `<clipPath id="${id}-${side}"><rect x="${x - r - 2}" y="${top}" width="${2 * r + 4}" height="${2 * r + 4}"/></clipPath>` : "";
    const lidLine = lid ? `<path d="M${x - r - .5} ${top + 1} Q${x} ${top - 1} ${x + r + .5} ${top + 1}" stroke="${INK}" stroke-width="2.4" fill="none" stroke-linecap="round"/>` : "";
    const pr = r * (e.eye === "wide" ? .48 : .58);
    return `${clip}<g class="eye"${lid ? ` clip-path="url(#${id}-${side})"` : ""}>
      <circle cx="${x}" cy="${y}" r="${r}" fill="#fff" stroke="${INK}" stroke-width="1.6"/>
      <g class="pupil" data-r="${r - pr - .6}"><circle cx="${x}" cy="${y}" r="${pr}" fill="${INK}"/><circle cx="${x + pr * .38}" cy="${y - pr * .4}" r="${pr * .34}" fill="#fff"/></g>
    </g>${lidLine}`;
  }

  function brow(e, side) {
    const [x, y] = EYES[side];
    const r = EYES.r0;
    const [inner, outer] = browOffsets(e.brow, side);
    const by = y - r - 6 - (e.eye === "wide" ? 2 : 0);
    const xi = side === "l" ? x + r * .8 : x - r * .8;
    const xo = side === "l" ? x - r * .8 : x + r * .8;
    return `<path d="M${xo} ${by + outer} Q${x} ${by + Math.min(inner, outer) - 2.2} ${xi} ${by + inner}" stroke="${INK}" stroke-width="3" fill="none" stroke-linecap="round"/>`;
  }

  function mouth(e, id) {
    const [x, y, w] = MOUTH;
    const line = (d) => `<path d="${d}" stroke="${INK}" stroke-width="2.6" fill="none" stroke-linecap="round"/>`;
    switch (e.mouth) {
      case "smile": return line(`M${x - w / 2} ${y} Q${x} ${y + w * .45} ${x + w / 2} ${y}`);
      case "soft": return line(`M${x - w * .3} ${y + 1} Q${x} ${y + w * .22} ${x + w * .3} ${y + 1}`);
      case "calm": return line(`M${x - w * .22} ${y + 1} Q${x} ${y + w * .16} ${x + w * .22} ${y + 1}`);
      case "hmm": return line(`M${x - w * .32} ${y + 2} Q${x} ${y + 2} ${x + w * .36} ${y - 2}`);
      case "o": return `<ellipse cx="${x}" cy="${y + 2}" rx="${w * .17}" ry="${w * .22}" fill="${INK}"/>`;
      default: {
        const k = e.mouth === "open" ? 1.15 : 1;
        const hw = (w / 2) * k, d = w * .8 * k;
        const shape = `M${x - hw} ${y} Q${x} ${y + d * 1.25} ${x + hw} ${y} Z`;
        return `<clipPath id="${id}-m"><path d="${shape}"/></clipPath>
          <path d="${shape}" fill="#3a1626" stroke="${INK}" stroke-width="1.6" stroke-linejoin="round"/>
          <g clip-path="url(#${id}-m)"><ellipse cx="${x}" cy="${y + d * .62}" rx="${hw * .5}" ry="${d * .22}" fill="#ff7a6b"/></g>`;
      }
    }
  }

  function fx(e) {
    switch (e.fx) {
      case "dots": return `<circle class="pop" cx="92" cy="26" r="2.6" fill="#a49ad4"/><circle class="pop" cx="100" cy="17" r="3.6" fill="#a49ad4"/><circle class="pop" cx="111" cy="7" r="5" fill="#a49ad4"/>`;
      case "heart": return `<path class="floaty" d="M100 26 C94 20 96 13 100 16 C104 13 106 20 100 26Z" fill="#ef7c6c"/>`;
      case "bang": return `<text class="pop" x="104" y="28" font-size="24" font-weight="700" fill="#e9b04f" font-family="Segoe UI,sans-serif">!</text>`;
      case "sparkles": {
        const star = (x, y, s, c) => `<path class="twinkle" d="M${x} ${y - s} L${x + s * .28} ${y - s * .28} L${x + s} ${y} L${x + s * .28} ${y + s * .28} L${x} ${y + s} L${x - s * .28} ${y + s * .28} L${x - s} ${y} L${x - s * .28} ${y - s * .28}Z" fill="${c}"/>`;
        return star(14, 26, 7, "#e9b04f") + star(106, 18, 8, "#5cc6b8") + star(110, 56, 5, "#a49ad4");
      }
      case "confetti": {
        const cols = ["#e9b04f", "#5cc6b8", "#ef7c6c", "#a49ad4"];
        return [[16, 8, 0], [34, 2, .5], [86, 4, .2], [104, 10, .9], [64, 0, 1.2], [10, 30, 1.4]]
          .map(([x, y, d], i) => `<rect class="fall" x="${x}" y="${y}" width="4" height="7" rx="1" fill="${cols[i % 4]}" style="animation-delay:${d}s"/>`).join("");
      }
    }
    return "";
  }

  // Accessories, drawn over the body (headband) or over the face (the rest).
  const GEAR = {
    headband: (id) => `<g clip-path="url(#${id}-head)"><rect x="20" y="34" width="80" height="8" fill="#f5b547"/><rect x="20" y="37" width="80" height="2" fill="#fff6dc"/></g>`,
    glasses: () => `<g fill="none" stroke="#e9b04f" stroke-width="2.4"><circle cx="46" cy="56" r="13"/><circle cx="74" cy="56" r="13"/>
      <path d="M59 54 Q60 51.5 61 54"/><path d="M33 53 L25 50"/><path d="M87 53 L95 50"/></g>`,
    star: () => `<path d="M60 110 L61.4 113.4 L65 113.6 L62.2 115.8 L63.2 119.2 L60 117.2 L56.8 119.2 L57.8 115.8 L55 113.6 L58.6 113.4Z" fill="#e9b04f" stroke="${INK}" stroke-width=".8"/>`,
    crown: () => `<path d="M47 20 L45 5 L53 12 L60 2 L67 12 L75 5 L73 20 Z" fill="#e9b04f" stroke="${INK}" stroke-width="2" stroke-linejoin="round"/>
      <circle cx="60" cy="8" r="1.8" fill="#ef7c6c"/><circle cx="50" cy="13" r="1.4" fill="#a49ad4"/><circle cx="70" cy="13" r="1.4" fill="#a49ad4"/>`,
  };

  function render(name, gear = []) {
    const e = EXPR[name] || EXPR.idle;
    const id = `blint${++uid}`;
    const wear = (g) => (gear.includes(g) ? GEAR[g](id) : "");
    const cheeks = e.blush ? CHEEKS.map(([x, y]) => `<ellipse cx="${x}" cy="${y}" rx="6" ry="3.6" fill="#ff7a6b" opacity="${e.blush * .5}"/>`).join("") : "";
    return `<g class="fxback">${e.fx === "ring" ? `<circle class="ring" cx="60" cy="62" r="54" fill="none" stroke="#a49ad4" stroke-width="2"/>` : ""}</g>
      <g class="rig ${e.rig}">${body(id)}${wear("headband")}${cheeks}${brow(e, "l")}${brow(e, "r")}${eye(e, "l", id)}${eye(e, "r", id)}<g class="mouth">${mouth(e, id)}</g>${wear("glasses")}${wear("star")}${wear("crown")}</g>
      <g class="fx">${fx(e)}</g>`;
  }

  const CSS = `
    svg.blint{overflow:visible;display:block;flex:none}
    svg.blint.talking .mouth{animation:blint-talk .18s ease-in-out infinite alternate}
    @keyframes blint-talk{to{transform:scaleY(.45) translateY(2px)}}
    svg.blint .mouth,svg.blint .eye,svg.blint .pupil,svg.blint .rig,svg.blint .fx *,svg.blint .fxback *{transform-box:fill-box;transform-origin:center}
    svg.blint .eye{transition:transform .09s}
    svg.blint.blink .eye{transform:scaleY(.08)}
    svg.blint .pupil{transition:transform .35s cubic-bezier(.3,.7,.2,1)}
    svg.blint .rig.breathe{animation:blint-breathe 3.2s ease-in-out infinite}
    svg.blint .rig.slow{animation:blint-breathe 5.5s ease-in-out infinite}
    svg.blint .rig.bounce{animation:blint-bounce .9s cubic-bezier(.3,.7,.3,1) 3}
    svg.blint .rig.jump{animation:blint-jump 1s cubic-bezier(.3,.7,.3,1) 3;transform-origin:50% 100%}
    svg.blint .rig.startle{animation:blint-startle .5s cubic-bezier(.2,.9,.3,1.4) 1}
    @keyframes blint-breathe{50%{transform:translateY(-1.6px) scale(1.01)}}
    @keyframes blint-bounce{40%{transform:translateY(-7px)}70%{transform:translateY(0)}}
    @keyframes blint-jump{0%,100%{transform:translateY(0) scale(1,1)}20%{transform:scale(1.06,.92)}50%{transform:translateY(-10px) scale(.96,1.05)}}
    @keyframes blint-startle{0%{transform:scale(.94)}60%{transform:scale(1.05) translateY(-3px)}}
    svg.blint .fx .pop{animation:blint-pop 1.4s ease-in-out infinite}
    svg.blint .fx .pop:nth-child(2){animation-delay:.2s}svg.blint .fx .pop:nth-child(3){animation-delay:.4s}
    @keyframes blint-pop{0%,100%{opacity:.25;transform:scale(.7)}50%{opacity:1;transform:scale(1)}}
    svg.blint .fx .floaty{animation:blint-floaty 2.2s ease-in-out infinite}
    @keyframes blint-floaty{0%{opacity:0;transform:translateY(6px) scale(.8)}30%{opacity:1}100%{opacity:0;transform:translateY(-10px)}}
    svg.blint .fx .twinkle{animation:blint-twinkle 1.2s ease-in-out infinite}
    svg.blint .fx .twinkle:nth-child(2){animation-delay:.4s}svg.blint .fx .twinkle:nth-child(3){animation-delay:.8s}
    @keyframes blint-twinkle{0%,100%{opacity:.2;transform:scale(.5)}50%{opacity:1;transform:scale(1.1) rotate(25deg)}}
    svg.blint .fx .fall{animation:blint-fall 1.8s linear 2 both}
    @keyframes blint-fall{0%{opacity:0;transform:translateY(-10px)}15%{opacity:1}100%{opacity:0;transform:translateY(40px) rotate(220deg)}}
    svg.blint .fxback .ring{animation:blint-ring 5.5s ease-in-out infinite}
    @keyframes blint-ring{0%,100%{opacity:.15;transform:scale(.86)}50%{opacity:.5;transform:scale(1.02)}}
    @media (prefers-reduced-motion:reduce){svg.blint *{animation:none!important;transition:none!important}}`;

  class Blint {
    constructor(size = 48) {
      this.el = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      this.el.setAttribute("viewBox", "0 0 120 120");
      this.el.setAttribute("class", "blint");
      this.el.setAttribute("aria-hidden", "true");
      this.el.style.width = this.el.style.height = `${size}px`;
      this.dir = [0, 0];
      this.expr = null;
      this.gear = [];
      this.set("idle");
      if (!RM) this.blink();
    }

    /** Change the expression; the same one again keeps its running animation. */
    set(name) {
      if (name === this.expr) return this;
      this.expr = name;
      this.el.innerHTML = render(name, this.gear);
      this.aim();
      return this;
    }

    /** His mouth moves while the coach's voice speaks. */
    talk(on) {
      this.el.classList.toggle("talking", !!on);
      return this;
    }

    /** What he wears: ids from the server's gear list. */
    wear(gear) {
      const next = [...gear].sort();
      if (next.join() === this.gear.join()) return this;
      this.gear = next;
      const expr = this.expr;
      this.expr = null;
      return this.set(expr || "idle");
    }

    /** Look in a direction, x and y between -1 and 1. */
    look(x, y) {
      this.dir = [x, y];
      this.aim();
      return this;
    }

    /** Look at a point on the screen (client coordinates), e.g. a square of the board. */
    lookAt(px, py) {
      const box = this.el.getBoundingClientRect();
      if (!box.width) return this;
      const s = box.width / 120;
      const dx = px - (box.left + 60 * s), dy = py - (box.top + EYES.l[1] * s), d = Math.hypot(dx, dy) || 1;
      const m = Math.min(1, d / (box.width * 1.4));
      return this.look((dx / d) * m, (dy / d) * m);
    }

    aim() {
      const [x, y] = EXPR[this.expr]?.look || this.dir;
      this.el.querySelectorAll(".pupil").forEach((p) => {
        const r = Number(p.dataset.r);
        p.style.transform = `translate(${x * r}px, ${y * r}px)`;
      });
    }

    blink() {
      setTimeout(() => {
        this.el.classList.add("blink");
        setTimeout(() => this.el.classList.remove("blink"), 130);
        this.blink();
      }, 2200 + Math.random() * 3800);
    }
  }

  globalThis.ChessCoachAvatar = { Blint, CSS, EXPRESSIONS: Object.keys(EXPR) };
})();
