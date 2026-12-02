// The coach's face: the BlintChess rook (the logo), in place of the old knight mascot. Same interface the
// app already uses (new Blint(size), .set(mood), .wear(gear), .el), so every view keeps working; the
// moods are small motions of the rook and a touch of its gold, not a drawn face. It wears the rewards the
// player earned (the two most important at once), drawn to sit on the logo's own shapes.
//   idle      a slow float
//   thinking  a slight tilt, back and forth
//   cheer     a hop with a gold glow (a right answer)
//   happy     a gentle bounce
//   gentle    a small settle (a miss: no drama)

(() => {
  const RM = typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
  const MOODS = ["idle", "thinking", "cheer", "happy", "gentle"];

  // The rewards the rook wears (ids from the server's gear list -> the accessory), most important first;
  // at most two at once, so the rook stays a rook. Positions in % of the logo's square box, made to sit on
  // its anatomy: the banner planted behind the right battlement, the laurel round the collar, the gem in
  // the battlements' front wall, the medal pinned on the sash (positions checked on a composite of the logo).
  const GEAR = [
    { id: "crown", img: "banner", left: 61, top: -8, width: 21, back: true },
    { id: "headband", img: "laurel", left: 24, top: 18, width: 20 },
    { id: "glasses", img: "gem", left: 45, top: 9, width: 10 },
    { id: "star", img: "medal", left: 41.5, top: 33, width: 17 },
  ];
  const MOST = 2;

  const CSS = `
    .coach{display:inline-block;flex:none;position:relative}
    .coach .rig{position:absolute;inset:0;transform-origin:50% 90%}
    .coach .rook{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;z-index:1;filter:drop-shadow(0 6px 10px rgba(0,0,0,.45))}
    .coach .gear{position:absolute;height:auto;z-index:2;filter:drop-shadow(0 1px 2px rgba(0,0,0,.45))}
    .coach .gear.back{z-index:0}
    .coach.idle .rig{animation:coach-float 4s ease-in-out infinite}
    .coach.thinking .rig{animation:coach-think 2.4s ease-in-out infinite}
    .coach.cheer .rig{animation:coach-hop .7s cubic-bezier(.2,.8,.2,1) 2}
    .coach.cheer .rook{filter:drop-shadow(0 0 14px rgba(255,172,66,.55)) drop-shadow(0 6px 10px rgba(0,0,0,.45))}
    .coach.happy .rig{animation:coach-bounce 1.8s ease-in-out infinite}
    .coach.gentle .rig{animation:coach-settle .9s ease-out 1}
    @keyframes coach-float{0%,100%{transform:translateY(0)}50%{transform:translateY(-3px)}}
    @keyframes coach-think{0%,100%{transform:rotate(0)}30%{transform:rotate(-6deg)}70%{transform:rotate(4deg)}}
    @keyframes coach-hop{0%,100%{transform:translateY(0) scale(1)}40%{transform:translateY(-10px) scale(1.05)}70%{transform:translateY(0) scale(.97,1.03)}}
    @keyframes coach-bounce{0%,100%{transform:translateY(0)}50%{transform:translateY(-5px)}}
    @keyframes coach-settle{0%{transform:translateY(0)}40%{transform:translateY(3px) scale(1.02,.97)}100%{transform:translateY(0)}}
    @media (prefers-reduced-motion:reduce){.coach .rig{animation:none!important}}`;

  class Blint {
    constructor(size = 48) {
      this.el = document.createElement("span");
      this.el.className = "coach";
      this.el.setAttribute("aria-hidden", "true");
      this.el.style.width = this.el.style.height = `${size}px`;
      this.el.innerHTML = `<span class="rig"><img class="rook" src="icons/logo.png" alt=""></span>`;
      this.rig = this.el.firstChild;
      this.gear = [];
      this.expr = null;
      this.set("idle");
    }

    /** Change the mood; the same one again keeps its running motion. */
    set(name) {
      const mood = MOODS.includes(name) ? name : "idle";
      if (mood === this.expr && mood !== "cheer" && mood !== "gentle") return this;
      this.expr = mood;
      this.el.classList.remove(...MOODS);
      if (!RM) void this.el.offsetWidth; // restart a one-shot motion
      this.el.classList.add(mood);
      return this;
    }

    /** What the rook wears: the earned reward ids; the two most important show. */
    wear(earned = []) {
      const next = GEAR.filter((g) => earned.includes(g.id)).slice(0, MOST).map((g) => g.id);
      if (next.join() === this.gear.join()) return this;
      this.gear = next;
      this.rig.querySelectorAll(".gear").forEach((e) => e.remove());
      for (const g of GEAR.filter((x) => next.includes(x.id))) {
        const img = document.createElement("img");
        img.className = `gear${g.back ? " back" : ""}`;
        img.src = `icons/gear/${g.img}.png`;
        img.alt = "";
        img.style.cssText = `left:${g.left}%;top:${g.top}%;width:${g.width}%`;
        this.rig.append(img);
      }
      return this;
    }

    talk() { return this; }

    look() { return this; }

    lookAt() { return this; }
  }

  globalThis.ChessCoachAvatar = { Blint, CSS, EXPRESSIONS: MOODS };
})();
