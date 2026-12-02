"""Human labels for kernels and pattern names, and how well the algorithm agrees with them.

The kernel (patterns.kernel) and the pattern name (patterns.classify) are the core of the product,
and until now nothing checked them against a chess player's judgement. This page shows each analysed
mistake with its kernel; a person taps pieces in or out until the kernel is the shape that matters,
corrects the pattern if it is wrong, or marks the position as no good for a drill. The labels become
an evaluation set:

- kernel: exact match rate and mean Jaccard overlap (pieces, by square) with the human kernel;
- pattern: agreement on the motif, on what is won, and on both;
- usable: the share of mistakes a person thinks make a fair drill.

    http://127.0.0.1:8000/label/<chess.com username>
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import chess

from . import i18n
from .flash import TYPES, FlashBook, pattern_name
from .motifs import MOTIFS

MOTIF_CHOICES = [m for m in MOTIFS if m not in ("defense", "unpin", "prophylaxis", "queen_trade", "rooks_on_second", "zugzwang")]
WON_CHOICES = [*TYPES, "mate", "promotion", "position"]


def squares(fen: str) -> list[str]:
    return sorted(chess.square_name(sq) for sq in chess.Board(fen).piece_map())


class LabelBook:
    def __init__(self, root: Path, username: str):
        self.flash = FlashBook(root, username)
        self.path = self.flash.dir / "labels.json"

    def labels(self) -> dict:
        return self.flash.db.get(self.flash.shared, "labels", self.path, {})

    def items(self, L: i18n.Lang) -> list[dict]:
        """Every analysed mistake with what the algorithm says and the label so far, unlabelled first."""
        labels = self.labels()
        out = []
        for lid, a in self.flash.analyses().items():
            if a.get("status") != "ok" or not a.get("kernel"):
                continue
            board = chess.Board(a["fen"])
            out.append({
                "id": lid, "fen": a["fen"], "killer": a["killer"], "danger": a.get("danger", []),
                "orientation": "white" if board.turn == chess.BLACK else "black",
                "kernel": squares(a["kernel"]), "motif": a["motif"], "won": a["won"],
                "name": pattern_name(a["motif"], a["won"], L), "label": labels.get(lid),
            })
        return sorted(out, key=lambda x: (x["label"] is not None, x["id"]))

    def save(self, lesson_id: str, label: dict, now: float | None = None) -> dict:
        """One label: {"usable": bool, "kernel": [squares], "motif": str, "won": str}."""
        if lesson_id not in self.flash.analyses():
            raise KeyError(lesson_id)
        clean = {"usable": bool(label.get("usable", True)), "at": now if now is not None else time.time()}
        if clean["usable"]:
            ks = sorted({s for s in label.get("kernel", []) if s in chess.SQUARE_NAMES})
            if label.get("motif") not in MOTIF_CHOICES or label.get("won") not in WON_CHOICES or not ks:
                raise ValueError("a usable label needs a kernel, a motif and what is won")
            clean.update(kernel=ks, motif=label["motif"], won=label["won"])
        data = self.labels()
        data[lesson_id] = clean
        self.flash.db.put(self.flash.shared, "labels", data)
        return self.stats()

    def stats(self) -> dict:
        return agreement(self.flash.analyses(), self.labels())


def agreement(analyses: dict, labels: dict) -> dict:
    """How the algorithm compares with the labels (the usable ones, for kernel and pattern)."""
    n = len(labels)
    usable = [(lid, lab) for lid, lab in labels.items() if lab.get("usable") and lid in analyses]
    exact, jac, motif, won, both = 0, [], 0, 0, 0
    for lid, lab in usable:
        a = analyses[lid]
        mine, theirs = set(squares(a["kernel"])), set(lab["kernel"])
        exact += mine == theirs
        jac.append(len(mine & theirs) / len(mine | theirs) if mine | theirs else 1.0)
        motif += a["motif"] == lab["motif"]
        won += a["won"] == lab["won"]
        both += a["motif"] == lab["motif"] and a["won"] == lab["won"]
    k = len(usable)
    share = lambda x: round(x / k, 2) if k else None  # noqa: E731
    return {"labelled": n, "usable": round(k / n, 2) if n else None, "n": k,
            "kernel_exact": share(exact), "kernel_jaccard": round(sum(jac) / k, 2) if k else None,
            "motif": share(motif), "won": share(won), "pattern": share(both)}


# ---------- the page ----------

TEXT = {
    "he": {
        "title": "תיוג ליבות", "dir": "rtl",
        "intro": "לכל טעות: הקש על כלים כדי להכניס או להוציא אותם מהליבה, עד שנשארת רק הצורה שחשובה. תקן את שם התבנית אם צריך, ושמור.",
        "kernel": "בליבה", "out": "מחוץ לליבה", "motif": "סוג המסע", "won": "מה זוכים", "save": "שמור",
        "bad": "לא מתאים לתרגיל", "reset": "חזרה להצעה", "punish": "המסע המעניש", "done": "תויג",
        "stats": "{n} תויגו · ליבה זהה {exact} · חפיפה ממוצעת {jac} · שם התבנית {pat} (סוג {motif}, זכייה {won}) · מתאימות לתרגיל {usable}",
        "none": "עוד אין טעויות מנותחות. פתח את לשונית ההבזקים בתוסף כדי שהניתוח ירוץ.",
    },
    "en": {
        "title": "Kernel labelling", "dir": "ltr",
        "intro": "For each mistake: tap pieces to put them in or out of the kernel until only the shape that matters is left. Fix the pattern if needed, and save.",
        "kernel": "In the kernel", "out": "Outside", "motif": "Kind of move", "won": "What it wins", "save": "Save",
        "bad": "Not fit for a drill", "reset": "Back to the suggestion", "punish": "Punishing move", "done": "Labelled",
        "stats": "{n} labelled · kernel exact {exact} · mean overlap {jac} · pattern {pat} (kind {motif}, wins {won}) · fit for a drill {usable}",
        "none": "No analysed mistakes yet. Open the flash tab in the extension so the analysis runs.",
    },
}

_PAGE = """<!doctype html><html lang="{lang}" dir="{dir}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>BlintChess · {title}</title>
<style>
@font-face{{font-family:"Blint Body";src:url(/fonts/assistant-hebrew.woff2) format("woff2"),url(/fonts/assistant-latin.woff2) format("woff2");font-weight:200 800}}
:root{{color-scheme:dark;--bg:#171a1d;--surface:#22272b;--line:rgba(241,240,236,.09);--ink:#f1f0ec;--text-2:#c9cac6;
--muted:#899298;--accent:#a49ad4;--good:#5fbf9f;--bad:#ef7c6c;--warn:#e9b04f;--l:#cdd6dd;--d:#5d7287}}
body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.6 "Blint Body","Segoe UI",Arial,sans-serif}}
main{{max-width:980px;margin:0 auto;padding:24px 16px 64px}}
h1{{font-size:22px;margin:0 0 6px}} .muted{{color:var(--muted)}}
.stats{{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:12px 16px;margin:16px 0 24px;color:var(--text-2)}}
.item{{display:grid;grid-template-columns:minmax(0,360px) 1fr;gap:20px;background:var(--surface);border:1px solid var(--line);
border-radius:14px;padding:16px;margin-bottom:16px}}
.item.done{{opacity:.6}} @media(max-width:700px){{.item{{grid-template-columns:minmax(0,1fr)}}}}
.board{{display:grid;grid-template-columns:repeat(8,1fr);grid-template-rows:repeat(8,1fr);aspect-ratio:1;border-radius:8px;overflow:hidden;position:relative;direction:ltr}}
.board button{{border:0;padding:0;min-width:0;aspect-ratio:1;font-size:min(5.6vw,34px);line-height:1;cursor:pointer;color:#111;display:grid;place-items:center}}
.board .l{{background:var(--l)}} .board .d{{background:var(--d)}}
.board .out span{{opacity:.22}} .board .in{{box-shadow:inset 0 0 0 3px var(--accent)}}
.board .kill{{box-shadow:inset 0 0 0 3px var(--bad)}}
.board .w span{{color:#fff;-webkit-text-stroke:1px #222}} .board .b span{{color:#111}}
.side{{display:flex;flex-direction:column;gap:10px}} .side b{{color:var(--ink)}}
.legend{{font-size:13px}} .legend i{{display:inline-block;width:12px;height:12px;border-radius:3px;vertical-align:-2px;margin-inline-end:6px}}
select{{max-width:100%}} select,button.act{{font:inherit;background:var(--bg);color:var(--ink);border:1px solid var(--line);border-radius:8px;padding:6px 10px}}
button.act{{cursor:pointer}} button.save{{background:var(--accent);color:#171a1d;border-color:var(--accent);font-weight:700}}
.row{{display:flex;gap:8px;flex-wrap:wrap;align-items:center}} .tag{{color:var(--good);font-weight:700}}
.san{{font-family:Consolas,monospace;direction:ltr;unicode-bidi:isolate}}
</style></head><body><main>
<h1>{title}</h1><p class="muted">{intro}</p><div class="stats" id="stats"></div><div id="items"></div>
</main><script>
const USER = {user}, T = {text}, MOTIFS = {motifs}, WONS = {wons}, NAMES = {names};
const GLYPH = {{K:"♚",Q:"♛",R:"♜",B:"♝",N:"♞",P:"♟",k:"♚",q:"♛",r:"♜",b:"♝",n:"♞",p:"♟"}};
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}})[c]);
const pct = (x) => (x == null ? "–" : Math.round(x * 100) + "%");
function parse(fen) {{
  const out = {{}}, rows = fen.split(" ")[0].split("/");
  rows.forEach((r, i) => {{ let f = 0; for (const ch of r) {{ if (/\\d/.test(ch)) f += +ch; else out["abcdefgh"[f++] + (8 - i)] = ch; }} }});
  return out;
}}
function stats(s) {{
  document.getElementById("stats").textContent = T.stats.replace("{{n}}", s.labelled).replace("{{exact}}", pct(s.kernel_exact))
    .replace("{{jac}}", pct(s.kernel_jaccard)).replace("{{pat}}", pct(s.pattern)).replace("{{motif}}", pct(s.motif))
    .replace("{{won}}", pct(s.won)).replace("{{usable}}", pct(s.usable));
}}
const state = {{}};
function board(it) {{
  const p = parse(it.fen), flip = it.orientation === "black", k = state[it.id].kernel;
  let h = "";
  for (let r = 0; r < 8; r++) for (let f = 0; f < 8; f++) {{
    const sq = "abcdefgh"[flip ? 7 - f : f] + (flip ? r + 1 : 8 - r), ch = p[sq];
    const cls = [(r + f) % 2 ? "d" : "l", ch ? (ch === ch.toUpperCase() ? "w" : "b") : "", ch ? (k.has(sq) ? "in" : "out") : "",
      sq === it.killer.from || sq === it.killer.to ? "kill" : ""].join(" ");
    h += `<button class="${{cls}}" data-id="${{it.id}}" data-sq="${{sq}}" aria-label="${{sq}}">${{ch ? `<span>${{GLYPH[ch]}}</span>` : ""}}</button>`;
  }}
  return h;
}}
function opts(list, cur, label) {{ return list.map((v) => `<option value="${{v}}" ${{v === cur ? "selected" : ""}}>${{esc(label(v))}}</option>`).join(""); }}
function render(it) {{
  const s = state[it.id];
  const name = NAMES[`${{s.motif}}:${{s.won}}`] || "";
  return `<section class="item ${{it.label ? "done" : ""}}" id="i-${{it.id}}">
    <div class="board" id="b-${{it.id}}">${{board(it)}}</div>
    <div class="side">
      <div class="row"><b>${{esc(name)}}</b>${{it.label ? `<span class="tag">✓ ${{T.done}}</span>` : ""}}</div>
      <div class="muted">${{T.punish}}: <span class="san">${{esc(it.killer.san)}}</span> · ${{esc(it.id)}}</div>
      <div class="legend muted"><i style="box-shadow:inset 0 0 0 3px var(--accent)"></i>${{T.kernel}} &nbsp; <i style="background:#888;opacity:.3"></i>${{T.out}} &nbsp; <i style="box-shadow:inset 0 0 0 3px var(--bad)"></i>${{T.punish}}</div>
      <label>${{T.motif}} <select data-id="${{it.id}}" data-f="motif">${{opts(MOTIFS, s.motif, (m) => m)}}</select></label>
      <label>${{T.won}} <select data-id="${{it.id}}" data-f="won">${{opts(WONS, s.won, (w) => w)}}</select></label>
      <div class="row"><button class="act save" data-id="${{it.id}}" data-a="save">${{T.save}}</button>
        <button class="act" data-id="${{it.id}}" data-a="bad">${{T.bad}}</button>
        <button class="act" data-id="${{it.id}}" data-a="reset">${{T.reset}}</button></div>
    </div></section>`;
}}
let ITEMS = [];
async function load() {{
  const d = await (await fetch(`/api/labels/${{USER}}?lang={lang}`)).json();
  ITEMS = d.items; stats(d.stats);
  for (const it of ITEMS) {{
    const l = it.label && it.label.usable ? it.label : null;
    state[it.id] = {{ kernel: new Set(l ? l.kernel : it.kernel), motif: l ? l.motif : it.motif, won: l ? l.won : it.won }};
  }}
  document.getElementById("items").innerHTML = ITEMS.length ? ITEMS.map(render).join("") : `<p class="muted">${{T.none}}</p>`;
}}
const byId = (id) => ITEMS.find((x) => x.id === id);
const redraw = (it) => {{ document.getElementById("i-" + it.id).outerHTML = render(it); }};
async function send(it, body) {{
  const r = await fetch(`/api/labels/${{USER}}/${{it.id}}`, {{ method: "POST", headers: {{"Content-Type": "application/json"}}, body: JSON.stringify(body) }});
  if (!r.ok) return alert(await r.text());
  stats(await r.json()); it.label = body; redraw(it);
}}
document.addEventListener("click", (e) => {{
  const b = e.target.closest("[data-id]"); if (!b || b.tagName === "SELECT") return;
  const it = byId(b.dataset.id), s = state[it.id];
  if (b.dataset.sq) {{
    if (!parse(it.fen)[b.dataset.sq]) return;
    s.kernel.has(b.dataset.sq) ? s.kernel.delete(b.dataset.sq) : s.kernel.add(b.dataset.sq);
    document.getElementById("b-" + it.id).innerHTML = board(it); return;
  }}
  if (b.dataset.a === "save") send(it, {{ usable: true, kernel: [...s.kernel], motif: s.motif, won: s.won }});
  if (b.dataset.a === "bad") send(it, {{ usable: false }});
  if (b.dataset.a === "reset") {{ state[it.id] = {{ kernel: new Set(it.kernel), motif: it.motif, won: it.won }}; redraw(it); }}
}});
document.addEventListener("change", (e) => {{
  const el = e.target.closest("select[data-id]"); if (!el) return;
  const it = byId(el.dataset.id); state[it.id][el.dataset.f] = el.value; redraw(it);
}});
load();
</script></body></html>"""


def page(username: str, L: i18n.Lang) -> str:
    lang = "en" if L is i18n.EN else "he"
    tx = TEXT[lang]
    names = {f"{m}:{w}": pattern_name(m, w, L) for m in MOTIF_CHOICES for w in WON_CHOICES}
    return _PAGE.format(lang=lang, dir=tx["dir"], title=tx["title"], intro=tx["intro"], user=json.dumps(username.lower()),
                        text=json.dumps(tx, ensure_ascii=False), motifs=json.dumps(MOTIF_CHOICES), wons=json.dumps(WON_CHOICES),
                        names=json.dumps(names, ensure_ascii=False))
