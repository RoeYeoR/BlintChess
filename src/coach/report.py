"""Render a review (the --json output) as a self-contained HTML page.

python -m coach.report reviews/latest.json reviews/latest.html
"""

from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path

import chess
import chess.svg

from . import i18n

# The coach's own neutral board, so the page reads the same whatever board theme the player uses on chess.com.
BOARD_COLORS = {
    "square light": "#D8D2C7",
    "square dark": "#34425C",
    "margin": "#00000000",
    "coord": "#899298",
}
PLAYED, BEST = "#f2705ecc", "#4fc39dcc"  # a mistake in coral, the better move in green-teal

# Our typefaces, served by the coach server from web/fonts (no third-party requests).
_HE = "U+0307-0308, U+0590-05FF, U+200C-2010, U+20AA, U+25CC, U+FB1D-FB4F"
_LA = "U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+0304, U+0308, U+0329, U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD"
FONTS = "".join(
    f'@font-face{{font-family:"{family}";src:url("/fonts/{file}") format("woff2");font-weight:{weight};font-display:swap;unicode-range:{rng}}}'
    for family, file, weight, rng in [
        ("Blint Display", "secular-one-hebrew.woff2", "400", _HE), ("Blint Display", "secular-one-latin.woff2", "400", _LA),
        ("Blint Body", "assistant-hebrew.woff2", "200 800", _HE), ("Blint Body", "assistant-latin.woff2", "200 800", _LA),
        ("Blint Mono", "jetbrains-mono-latin.woff2", "100 800", _LA),
    ]
)

# The app's design system (Navy Night): navy surfaces with silver hairlines, the logo's gold as the one
# accent; green, red and amber only when they mean something (good, a mistake, an idea).
CSS = FONTS + """
:root{color-scheme:dark;--bg:#0D1424;--surface:#1B2942;--raised:#253550;--panel:rgba(191,197,206,.05);--line:#35445D;
--ink:#F0F2F6;--text-2:#AAB5C8;--muted:#8492A8;--accent:#FFAC42;--good:#58A67D;--bad:#D66565;--warn:#E9B04F;
--s-card:linear-gradient(145deg,#24334C 0%,#1B2942 48%,#17243A 100%);--s-raised:linear-gradient(145deg,#344660 0%,#253550 50%,#1F2E46 100%);
--e-card:inset 0 1px 0 rgba(255,255,255,.09),inset 0 -1px 0 rgba(0,0,0,.22),0 2px 4px rgba(0,0,0,.18),0 12px 28px rgba(0,0,0,.26);
--e-raised:inset 0 1px 0 rgba(255,255,255,.15),inset 0 -2px 0 rgba(0,0,0,.2),0 3px 6px rgba(0,0,0,.24),0 12px 24px rgba(0,0,0,.3);
--r-md:10px;--r-lg:14px;--f-head:Manrope,"Blint Display","Segoe UI",sans-serif;--f-body:Inter,"Blint Body","Segoe UI",sans-serif}
*{box-sizing:border-box}
body{margin:0;color:var(--ink);font:15.5px/1.65 var(--f-body);background:radial-gradient(ellipse at 50% 0%,rgba(43,65,101,.30) 0%,transparent 55%),radial-gradient(ellipse at 50% 100%,rgba(4,9,18,.55) 0%,transparent 65%),#0A101D fixed}
.page{max-width:960px;margin:0 auto;padding:28px 16px 56px;display:flex;flex-direction:column;gap:16px}
.page > *,.moment > *{min-width:0}
h1,.headline,.body p{overflow-wrap:anywhere}
header{display:flex;flex-direction:column;gap:6px}
.eyebrow{font:600 13px/1.2 var(--f-body);color:var(--muted)}
.stats{display:flex;gap:12px;margin-top:10px;flex-wrap:wrap}
.stats div{display:flex;flex-direction:column;gap:2px;padding:10px 16px;border-radius:12px;background:var(--s-card);border:1px solid var(--line);box-shadow:var(--e-card);min-width:96px}
.stats b{font:700 22px/1.1 var(--f-head);color:var(--ink)}.stats b.bad{color:var(--bad)}.stats b.good{color:var(--good)}
.stats span{font-size:12.5px;color:var(--muted)}
h1{font:800 clamp(24px,4.4vw,32px)/1.2 var(--f-head);letter-spacing:-.4px;margin:0;color:var(--ink);text-wrap:balance}
.meta{color:var(--muted);margin:0;font-size:14px}.meta a{color:var(--accent);text-decoration:none}.meta a:hover{text-decoration:underline}
.card{background:var(--s-card);border:1px solid var(--line);border-radius:16px;box-shadow:var(--e-card)}
.chart{padding:14px 16px 10px}
.chart svg{display:block;width:100%;height:auto}
.chart .lg{display:flex;justify-content:space-between;gap:12px;font-size:12px;color:var(--muted);margin-top:4px}
.moment{display:grid;grid-template-columns:minmax(0,320px) minmax(0,1fr);gap:24px;padding:20px}
.rboard{border:8px solid transparent;border-radius:14px;background:linear-gradient(145deg,#465875 0%,#263851 35%,#142139 100%) border-box;
box-shadow:inset 0 2px 3px rgba(255,255,255,.2),inset 0 -3px 5px rgba(0,0,0,.45),0 4px 8px rgba(0,0,0,.35),0 18px 36px rgba(0,0,0,.35);outline:1px solid #61718A;outline-offset:-1px;
position:relative;display:grid;grid-template-columns:repeat(8,minmax(0,1fr));grid-template-rows:repeat(8,minmax(0,1fr));aspect-ratio:1;border-radius:8px;overflow:hidden;direction:ltr}
.rboard .sq{position:relative;min-width:0;min-height:0}.rboard .sq.l{background:#D8D2C7}.rboard .sq.d{background:#34425C}
.rboard .sq img{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;filter:drop-shadow(0 1px 1px rgba(0,0,0,.35))}
.rboard .rk,.rboard .fl{position:absolute;font:600 10px/1 var(--f-body);opacity:.75;pointer-events:none}
.rboard .rk{top:3px;left:3px}.rboard .fl{bottom:2px;right:3px}
.rboard .sq.l .rk,.rboard .sq.l .fl{color:#34425C}.rboard .sq.d .rk,.rboard .sq.d .fl{color:#D8D2C7}
.rboard .arrows{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.legend{display:flex;gap:16px;font-size:12.5px;color:var(--muted);margin-top:8px}
.legend i{display:inline-block;width:14px;height:4px;border-radius:2px;vertical-align:middle;margin-inline-end:6px}
.rboard.try{touch-action:none;user-select:none;-webkit-user-select:none}.rboard.try .sq{cursor:pointer}.rboard.try .sq img{pointer-events:none}
.rboard.moved .arrows{display:none}.board:has(.rboard.moved) .legend{visibility:hidden}.rboard .sq.sel{box-shadow:inset 0 0 0 3px var(--accent)}.rboard .sq.last{box-shadow:inset 0 0 0 999px rgba(255,172,66,.28)}
.rboard .sq.tgt::after{content:"";position:absolute;inset:37%;border-radius:50%;background:rgba(255,172,66,.6);pointer-events:none;z-index:2}
.rboard .sq.tgt.capt::after{inset:5%;background:none;border:3px solid rgba(255,172,66,.7)}
.drag-ghost{position:fixed;left:0;top:0;z-index:60;pointer-events:none;object-fit:contain;filter:drop-shadow(0 6px 10px rgba(0,0,0,.45))}
.tryline{display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px;font-size:13.5px;color:var(--text-2);margin-top:10px;min-height:32px}
.tryline .hint{color:var(--muted);font-size:12.5px}.tryline .v{font-weight:650;color:var(--ink)}.tryline .v.good{color:var(--good)}
.tryline .ln{font-weight:600;color:var(--ink)}.tryline button{font:600 12.5px/1 var(--f-body);color:var(--ink);background:var(--raised);border:1px solid var(--line);border-radius:8px;padding:7px 10px;cursor:pointer}
.tryline button:hover{border-color:var(--accent)}
h2{font:700 22px/1.3 var(--f-head);margin:0 0 4px;color:var(--ink)}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0 14px}
.chip{font-size:12px;font-weight:650;padding:5px 10px;border-radius:8px;background:linear-gradient(180deg,#293952,#1D2A40);border:1px solid #40516B;color:var(--text-2);box-shadow:inset 0 1px 0 rgba(255,255,255,.07),0 2px 4px rgba(0,0,0,.18)}
.chip.blunder{background:color-mix(in srgb,var(--bad) 14%,transparent);border-color:transparent;color:var(--bad)}
.chip.mistake,.chip.inaccuracy{background:color-mix(in srgb,var(--warn) 14%,transparent);border-color:transparent;color:var(--warn)}
.chip.ic{display:inline-flex;align-items:center;gap:6px;padding:3px 8px 3px 3px}
.chip .cic{width:20px;height:20px;border-radius:5px;box-shadow:0 1px 2px rgba(0,0,0,.3)}
.also{margin-top:16px;padding:12px 14px;border-radius:12px;background:linear-gradient(180deg,#22314A,#1A273D);border:1px solid #3A4A64;box-shadow:inset 0 1px 0 rgba(255,255,255,.06);font-size:13.5px;line-height:1.7}
.also b{display:block;color:#FFAC42;font-weight:700}
.also a{color:inherit;text-decoration:underline;text-underline-offset:3px}
.moment:target{scroll-margin-top:16px}
html{background:#0A101D}
.chip.ok{background:color-mix(in srgb,var(--good) 14%,transparent);border-color:transparent;color:var(--good)}
.headline{font-weight:700;margin:0 0 8px;color:var(--ink);font-size:16.5px}
.body p{margin:0 0 10px;color:var(--text-2)}
.san{font:600 .9em "Blint Mono",Consolas,monospace;direction:ltr;unicode-bidi:isolate;white-space:nowrap;color:var(--ink);
background:rgba(241,240,236,.07);border-radius:6px;padding:1px 5px}
h2 .san{font-size:.85em;background:none;padding:0}
.principle{border-inline-start:3px solid var(--accent);background:linear-gradient(90deg,rgba(255,172,66,.10),rgba(255,172,66,0));color:var(--ink);
padding:10px 14px;border-start-end-radius:var(--r-md);border-end-end-radius:var(--r-md);margin:14px 0}
.principle b{color:var(--accent)}
details{margin-top:14px;padding:12px 0 0;border-top:1px solid rgba(115,137,169,.18)}
summary{cursor:pointer;font-weight:700;color:var(--ink)}
summary::marker{color:var(--accent)}
.lines{font-size:14px;color:var(--muted);margin-top:8px;line-height:1.9}
.warn{color:var(--bad);font-size:14px}
.stat{font-size:13.5px;color:var(--muted);margin:0}
.empty{padding:20px;color:var(--text-2)}
/* one mistake at a time */
.stepper{display:flex;align-items:center;gap:12px;padding:10px 14px;background:var(--s-raised);border-color:#50617A;box-shadow:var(--e-raised)}
.stepper .count{font:700 15px/1 var(--f-head);color:var(--ink)}
.stepper .dots{display:flex;gap:8px;flex:1;justify-content:center}
.stepper .dots button{width:12px;height:12px;border-radius:50%;border:0;padding:0;cursor:pointer;background:var(--warn);opacity:.45;transition:opacity .15s,transform .15s;box-shadow:inset 0 1px 0 rgba(255,255,255,.4)}
.stepper .dots button.blunder{background:var(--bad)}
.stepper .dots button.on{opacity:1;transform:scale(1.35);box-shadow:0 0 0 3px rgba(255,172,66,.25)}
.nav{font:600 16px/1 var(--f-body);border:1px solid #52647E;background:linear-gradient(180deg,#344660,#23334C);color:var(--ink);border-radius:10px;padding:8px 14px;cursor:pointer;box-shadow:inset 0 1px 0 rgba(255,255,255,.12),0 2px 5px rgba(0,0,0,.25)}
.nav:hover{border-color:#BFC5CE}.nav:disabled{opacity:.35;cursor:default}
.next{display:flex;gap:10px;flex-wrap:wrap;margin-top:18px}
.go{font:650 15px/1 var(--f-body);border:1px solid #FFD58C;border-radius:11px;padding:13px 22px;background:linear-gradient(180deg,#FFD078 0%,#FFAC42 55%,#D98625 100%);color:#24180D;cursor:pointer;text-decoration:none;
box-shadow:inset 0 1px 0 rgba(255,255,255,.45),inset 0 -2px 0 rgba(130,75,15,.28),0 3px 0 #995D21,0 6px 14px rgba(0,0,0,.3);transition:transform .16s,filter .16s}
.go:hover{filter:brightness(1.08);transform:translateY(-1px)}.go:active{transform:translateY(2px);box-shadow:0 1px 0 #995D21,0 2px 5px rgba(0,0,0,.25)}
.go.ghost{background:linear-gradient(180deg,#344660,#23334C);color:#E1E6EE;border:1px solid #52647E;box-shadow:inset 0 1px 0 rgba(255,255,255,.12),inset 0 -1px 0 rgba(0,0,0,.25),0 3px 7px rgba(0,0,0,.25)}
.chart circle[data-i]{cursor:pointer}
.chart circle.on{r:9;stroke:#fff;stroke-width:2.5;filter:drop-shadow(0 0 6px rgba(255,172,66,.6))}
.js .moment:not(.on){display:none}
.stepper,.next{display:none}.js .stepper{display:flex}.js .next{display:flex}
.js .moment.on{animation:step-in .25s ease-out}
@keyframes step-in{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
@media (prefers-reduced-motion:reduce){.js .moment.on{animation:none}}
@media (max-width:760px){.moment{grid-template-columns:minmax(0,1fr);padding:16px;gap:16px}.board{max-width:360px;width:100%;margin:0 auto}}
/* ---- production pass (GPT): remove, don't add. The board is the hero; moves are type, not code; played
   against best instead of paragraphs; the lesson as plain type; quiet stats and a lower chart ---- */
.page{max-width:1120px;gap:14px}
.stats{gap:0;margin-top:6px}
.stats div{flex-direction:row;align-items:baseline;gap:6px;padding:0 16px;border:0;border-radius:0;background:none;box-shadow:none;min-width:0;border-inline-start:1px solid rgba(190,205,225,.14)}
.stats div:first-child{padding-inline-start:0;border:0}
.stats b{font-size:17px}.stats span{font-size:14px;color:var(--text-2)}
.chart{padding:10px 16px 8px;box-shadow:0 4px 16px rgba(0,0,0,.16)}
.chart .lg{font-size:11.5px}
.moment{grid-template-columns:minmax(0,480px) minmax(0,1fr);gap:32px;padding:24px;align-items:start;box-shadow:0 4px 16px rgba(0,0,0,.16)}
.moment .board{position:sticky;top:16px}
.rboard{box-shadow:0 8px 24px rgba(0,0,0,.32);outline:0;border-width:6px}
.san{font:650 1em var(--f-body);background:none;padding:0;border-radius:0;color:var(--ink)}
.kicker{display:flex;align-items:center;gap:8px;font:600 12px/1.4 var(--f-body);letter-spacing:.04em;text-transform:uppercase;color:var(--muted)}
.kicker .sev{display:inline-flex;align-items:center;gap:6px;color:var(--warn)}.kicker .sev.blunder{color:var(--bad)}
.kicker .cic{width:18px;height:18px;border-radius:4px}
.ctx{margin:4px 0 0;font-size:13px;color:var(--muted)}
.headline{font:700 24px/1.3 var(--f-head);letter-spacing:-.2px;margin:14px 0 18px;color:var(--ink);text-wrap:balance}
.compare{display:flex;flex-direction:column;border-radius:12px;background:#17243A;border:1px solid rgba(190,205,225,.10);overflow:hidden}
.cmp{padding:14px 16px;border-inline-start:3px solid transparent}
.cmp + .cmp{border-top:1px solid rgba(190,205,225,.10)}
.cmp.bad{border-inline-start-color:var(--bad)}.cmp.good{border-inline-start-color:var(--good)}
.cmp .lbl,.lesson .lbl{display:block;font:600 11px/16px var(--f-body);letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}
.cmp .mv{display:flex;align-items:baseline;gap:12px;margin-top:2px;font-size:19px}
.cmp.bad .mv .san{color:#F09A9A}.cmp.good .mv .san{color:#8FD0AC}
.cmp .cost{font:600 14px/1 var(--f-body);color:var(--bad)}
.cmp p{margin:6px 0 0;font-size:14.5px;line-height:1.6;color:var(--text-2)}
.lesson{margin:20px 0 4px}
.lesson .lbl{color:var(--accent)}
.lesson p{margin:4px 0 0;font:600 17px/1.5 var(--f-head);color:var(--ink)}
details{margin-top:18px;border-top-color:rgba(190,205,225,.12)}
summary{font-weight:600;font-size:14.5px;color:var(--text-2)}
.lines .san{font-weight:600;color:var(--text-2)}
.also{margin-top:16px;padding:14px 0 0;border:0;border-top:1px solid rgba(190,205,225,.12);border-radius:0;background:none;box-shadow:none;font-size:14px;color:var(--text-2)}
.also b{font:700 15px/1.4 var(--f-head);color:var(--ink);margin-bottom:4px}
.also a{color:var(--text-2);text-decoration-color:rgba(190,205,225,.35)}.also a:hover{color:var(--ink)}
.next{margin-top:22px}
.body .headline{color:var(--ink)}
html.embedded,html.embedded body{background:transparent!important;overflow:hidden}html.embedded .page{padding-top:8px}.also a{white-space:nowrap}
@media (max-width:860px){.moment{grid-template-columns:minmax(0,1fr);padding:16px;gap:18px}.moment .board{position:static;max-width:480px;width:100%;margin:0 auto}}
"""


# Moves (with optional move number) and squares inside prose. Wrapping them in an
# LTR-isolated span keeps "5.Bd3" from rendering as "Bd3.5" in right-to-left text.
_MOVE_TOKEN = (
    r"(?:\d+\.(?:\.\.)?)?(?:O-O-O|O-O|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?)[+#]?[!?]*"
)
# A run of moves ("6.g3 Bxg3+ 7.hxg3") becomes one span, so the run keeps its order.
_PROSE_MOVE_RE = re.compile(
    rf"(?<![A-Za-z0-9.])({_MOVE_TOKEN}(?:\s+{_MOVE_TOKEN})*)(?![A-Za-z0-9])"
)


def _prose(text: str) -> str:
    return _PROSE_MOVE_RE.sub(lambda m: f'<span class="san">{m.group(1)}</span>', html.escape(text))


def _san(text: str) -> str:
    return f'<span class="san">{html.escape(text)}</span>'


def _line_text(moves: list[str], first_ply: int) -> str:
    """'5...Bxd1 6.Bxf7+ Ke7' style numbering for a SAN list."""
    parts = []
    ply = first_ply
    for i, san in enumerate(moves):
        number = (ply + 1) // 2
        white = ply % 2 == 1
        if white:
            parts.append(f"{number}.{san}")
        elif i == 0:
            parts.append(f"{number}...{san}")
        else:
            parts.append(san)
        ply += 1
    return " ".join(parts)


def eval_chart(win_probs: list[float], moments: list[dict], L: i18n.Lang = i18n.DEFAULT) -> str:
    w, h, pad = 900, 96, 8
    n = max(len(win_probs) - 1, 1)
    x = lambda i: pad + i * (w - 2 * pad) / n
    y = lambda p: pad + (1 - p) * (h - 2 * pad)
    pts = " ".join(f"{x(i):.1f},{y(p):.1f}" for i, p in enumerate(win_probs))
    area = f"{x(0):.1f},{y(0.5):.1f} {pts} {x(len(win_probs) - 1):.1f},{y(0.5):.1f}"
    marks = "".join(
        f'<circle data-i="{i}" cx="{x(m["ply"]):.1f}" cy="{y(m["win_prob_after"]):.1f}" r="7" '
        f'fill="#FFAC42" stroke="#FFE0A8" stroke-width="1.5"/>'
        for i, m in enumerate(moments)
        if m["ply"] < len(win_probs)
    )
    mid = y(0.5)
    return (
        f'<div class="card chart"><svg viewBox="0 0 900 96" role="img" aria-label="{L.t("r.chart")}">'
        f'<defs><clipPath id="up"><rect x="0" y="0" width="{w}" height="{mid}"/></clipPath>'
        f'<clipPath id="down"><rect x="0" y="{mid}" width="{w}" height="{h - mid}"/></clipPath>'
        f'<linearGradient id="gUp" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#58A67D" stop-opacity=".38"/><stop offset="1" stop-color="#58A67D" stop-opacity=".04"/></linearGradient>'
        f'<linearGradient id="gDown" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#D66565" stop-opacity=".04"/><stop offset="1" stop-color="#D66565" stop-opacity=".38"/></linearGradient></defs>'
        f'<polygon points="{area}" fill="url(#gUp)" clip-path="url(#up)"/><polygon points="{area}" fill="url(#gDown)" clip-path="url(#down)"/>'
        f'<line x1="{pad}" x2="{w - pad}" y1="{mid}" y2="{mid}" stroke="#3A4A64" stroke-dasharray="3 5"/>'
        f'<line class="cursor" x1="-10" x2="-10" y1="{pad}" y2="{h - pad}" stroke="#FFAC42" stroke-opacity=".55" stroke-width="1.5"/>'
        f'<polyline points="{pts}" fill="none" stroke="#BFC5CE" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round" style="filter:drop-shadow(0 0 4px rgba(191,197,206,.32))"/>{marks}</svg>'
        f'<div class="lg"><span>{L.t("r.chart_legend")}</span>'
        f'<span>{L.t("r.critical")}</span></div></div>'
    )


def _lines_html(m: dict, L: i18n.Lang) -> str:
    best_line = _line_text(m["best_line"], m["ply"])
    refutation = _line_text(m["refutation"], m["ply"] + 1)
    return (
        f'<div class="lines">{L.t("r.best")} {_san(m["best"] or "-")}<br>'
        f'{L.t("r.line")} {_san(best_line)}<br>'
        f'{L.t("r.refutation")} {_san(refutation)}</div>'
    )


def _compare_html(m: dict, L: i18n.Lang, played_text: str = "", best_text: str = "") -> str:
    """What was played against what was better, in words: each move, what it did, and the cost."""
    arrow = "←" if L.rtl else "→"
    cost = f'<span class="cost num">{m["win_prob_before"]:.0%} {arrow} {m["win_prob_after"]:.0%}</span>'
    rows = [f'<div class="cmp bad"><span class="lbl">{L.t("r.cmp_played")}</span>'
            f'<div class="mv">{_san(m["move_label"] + m["played"])}{cost}</div>'
            + (f'<p>{_prose(played_text)}</p>' if played_text else "") + "</div>"]
    if m.get("best"):
        rows.append(f'<div class="cmp good"><span class="lbl">{L.t("r.cmp_best")}</span>'
                    f'<div class="mv">{_san(m["move_label"] + m["best"])}</div>'
                    + (f'<p>{_prose(best_text)}</p>' if best_text else "") + "</div>")
    return f'<div class="compare">{"".join(rows)}</div>'


def _lesson_html(text: str, L: i18n.Lang) -> str:
    return f'<div class="lesson"><span class="lbl">{L.t("r.lesson")}</span><p>{_prose(text)}</p></div>'


def _coach_body(m: dict, coach: dict | None, L: i18n.Lang) -> str:
    """What the coach says about a moment without an LLM: a headline, the played move against the better
    one (each with its own sentence), the lesson, then the engine's line behind a fold."""
    coach = coach or {}
    texts = list(coach.get("texts") or []) + ["", ""]
    parts = [f'<p class="headline">{_prose(coach["headline"])}</p>'] if coach.get("headline") else []
    parts.append(_compare_html(m, L, texts[0] or "", texts[1] or ""))
    if coach.get("principle"):
        parts.append(_lesson_html(coach["principle"], L))
    parts.append(f'<details><summary>{L.t("r.see_line")}</summary>{_lines_html(m, L)}</details>')
    return "".join(parts)


def _also_html(also: dict | None, L: i18n.Lang, most: int = 4) -> str:
    """The same mistake in the player's other games: a count, and links that open each moment in the app."""
    if not also or not also.get("games"):
        return ""
    games = also["games"]
    links = []
    for g in games[:most]:
        move = str(g.get("move") or "").rstrip(".")
        text = L.t("r.also_vs", name=html.escape(g["opponent"]), move=move) if g.get("opponent") else L.t("r.also_game", move=move)
        links.append(f'<a href="/#/game/{g["game_id"]}/{g["ply"]}" target="_top">{text}</a>')
    if len(games) > most:
        links.append(f'<span>{L.t("r.also_more", count=len(games) - most)}</span>')
    return f'<div class="also"><b>{L.n("r.also", len(games))}</b> {" · ".join(links)}</div>'


def board_html(board: chess.Board, orientation: chess.Color, arrows: list[tuple[int, int, str]], tryable: dict | None = None) -> str:
    """The position on the app's own board: its square colours and its metal pieces (served at /pieces),
    the coordinates in the corner squares, and the moves as arrows drawn over it."""
    white = orientation == chess.WHITE
    ranks = range(7, -1, -1) if white else range(8)
    files = range(8) if white else range(7, -1, -1)
    cells = []
    for row, r in enumerate(ranks):
        for col, f in enumerate(files):
            sq = chess.square(f, r)
            piece = board.piece_at(sq)
            light = (f + r) % 2 == 1
            img = (f'<img src="/pieces/{"w" if piece.color else "b"}{piece.symbol().upper()}.png" alt="">'
                   if piece else "")
            label = (f'<span class="rk">{r + 1}</span>' if col == 0 else "") +                     (f'<span class="fl">{chess.FILE_NAMES[f]}</span>' if row == 7 else "")
            cells.append(f'<div class="sq {"l" if light else "d"}" data-sq="{chess.SQUARE_NAMES[sq]}">{img}{label}</div>')

    def at(sq: int) -> tuple[float, float]:
        f, r = chess.square_file(sq), chess.square_rank(sq)
        return (f + .5, 7 - r + .5) if white else (7 - f + .5, r + .5)

    lines, defs = [], []
    for k, (a, b, color) in enumerate(arrows):
        (x1, y1), (x2, y2) = at(a), at(b)
        d = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** .5 or 1
        x2s, y2s = x2 - (x2 - x1) / d * .32, y2 - (y2 - y1) / d * .32  # stop short: the head ends on the square
        defs.append(f'<marker id="ah{k}" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="3" markerHeight="3" orient="auto">'
                    f'<path d="M0 0L10 5L0 10z" fill="{color}"/></marker>')
        lines.append(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2s:.2f}" y2="{y2s:.2f}" stroke="{color}" stroke-width=".17" '
                     f'stroke-linecap="round" marker-end="url(#ah{k})"/>')
    svg = f'<svg class="arrows" viewBox="0 0 8 8" aria-hidden="true"><defs>{"".join(defs)}</defs>{"".join(lines)}</svg>'
    attrs = "".join(f' data-{k}="{html.escape(str(v))}"' for k, v in (tryable or {}).items() if v)
    return f'<div class="rboard{" try" if tryable else ""}"{attrs}>{"".join(cells)}{svg}</div>'


def _stats_html(review: dict, L: i18n.Lang) -> str:
    """The game in three numbers: the result for the player, the mistakes, and how many were blunders."""
    res = review.get("result", "*")
    you_white = review.get("player_color") == "white"
    outcome = "draw" if res == "1/2-1/2" else ("win" if (res == "1-0") == you_white else "loss") if res in ("1-0", "0-1") else None
    ms = review.get("moments", [])
    blunders = sum(1 for m in ms if m.get("severity") == "blunder")
    cls = {"win": "good", "loss": "bad"}.get(outcome or "", "")
    first = f'<div><b class="{cls}">{L.t("r.out." + outcome)}</b></div>' if outcome else ""
    return (f'<div class="stats">{first}<div><b>{len(ms)}</b><span>{L.t("r.stat_mistakes")}</span></div>'
            f'<div><b class="{"bad" if blunders else ""}">{blunders}</b><span>{L.t("r.stat_blunders")}</span></div></div>')


def _next_html(i: int, n: int, L: i18n.Lang) -> str:
    """The one thing to do after understanding this mistake: the next one, or, after the last, train."""
    if i < n - 1:
        return f'<div class="next"><button class="go" type="button" data-go="next">{L.t("r.next")} →</button></div>'
    return (f'<div class="next"><a class="go" href="/#/today" target="_top">{L.t("r.done_train")}</a>'
            f'<a class="go ghost" href="/#/games" target="_top">{L.t("r.done_games")}</a></div>')


def moment_html(m: dict, e: dict | None, orientation: chess.Color, L: i18n.Lang = i18n.DEFAULT,
                coach: dict | None = None, also: dict | None = None, i: int = 0, n: int = 1) -> str:
    board = chess.Board(m["fen_before"])
    played = board.parse_san(m["played"])
    arrows = [(played.from_square, played.to_square, PLAYED)]
    best = board.parse_san(m["best"]) if m["best"] else None
    if best:
        arrows.append((best.from_square, best.to_square, BEST))
    tryable = {"fen": m["fen_before"], "played": played.uci()[:4], "best": best.uci()[:4] if best else ""}
    svg = board_html(board, orientation, arrows, tryable)

    tag = lambda t: L.strings.get(f"r.tag.{t}", t)  # noqa: E731
    sev, phase = L.t("r.severity." + m["severity"]), L.t("r.phase." + m["phase"])
    num = m["move_label"].rstrip(".")
    ctx = [phase] + [tag(t) for t in m["tags"]]
    if m["clock_left_s"] is not None:
        ctx.append(L.t("r.clock", s=round(m["clock_left_s"])))
    chips = []  # only a verified LLM explanation adds a badge
    kicker = (f'<div class="kicker"><span class="sev {m["severity"]}">{_icon(m["severity"], sev)}{sev}</span>'
              f'<span>·</span><span>{L.t("r.move_n", n=num)}</span></div>'
              f'<p class="ctx">{" · ".join(html.escape(c) for c in ctx)}</p>')

    body = ""
    if e and e["verified"]:
        x = e["explanation"]
        badge = L.t("r.verified") + (L.t("r.verified_retry") if e["attempts"] > 1 else "")
        chips.append(f'<span class="chip ok">✓ {badge}</span>')
        body = (
            f'<p class="headline">{_prose(x["headline"])}</p>'
            f'{_compare_html(m, L, x["explanation"])}{_lesson_html(x["principle"], L)}'
            f'<details><summary>{L.t("r.try_first")}</summary>'
            f'<p>{_prose(x["question"])}</p>{_lines_html(m, L)}</details>'
        )
        if e["first_try_errors"]:
            errs = "; ".join(e["first_try_errors"])
            body += f'<p class="stat">{L.t("r.caught")} {html.escape(errs)}</p>'
    elif e:
        body = f'<p class="warn">{L.t("r.unverified")} {html.escape("; ".join(e["errors"]))}</p>'
    else:
        body = _coach_body(m, coach, L)

    return (
        f'<section class="card moment" id="m{m["ply"]}" data-i="{i}"><div class="board">'
        f'{svg}<div class="legend"><span><i style="background:{PLAYED[:7]}"></i>{L.t("r.played")}</span>'
        f'<span><i style="background:{BEST[:7]}"></i>{L.t("r.best_move")}</span></div>'
        f'<div class="tryline" data-best="{html.escape(L.t("r.try_best"))}" data-played="{html.escape(L.t("r.try_played"))}"'
        f' data-other="{html.escape(L.t("r.try_other", move=m["best"] or ""))}" data-undo="{html.escape(L.t("r.try_undo"))}"'
        f' data-back="{html.escape(L.t("r.try_back"))}"><span class="hint">{L.t("r.try_hint")}</span></div></div>'
        f'<div class="body">{kicker}'
        + (f'<div class="chips">{"".join(chips)}</div>' if chips else "")
        + (body if 'class="headline"' in body else f'<p class="headline">{_san(m["move_label"] + m["played"])}</p>{body}')
        + f'{_also_html(also, L)}{_next_html(i, n, L)}</div></section>'
    )


def _coach_words(review: dict, L: i18n.Lang) -> dict[int, dict]:
    """Per ply: the words the coach already has for that moment (no LLM needed)."""
    from .profile import TAKEAWAY  # here, not at the top: profile imports the review modules

    words: dict[int, dict] = {}
    for lesson in review.get("lessons", []):
        c = lesson.get("category")
        if c in TAKEAWAY:
            words[lesson["ply"]] = {"headline": L.t(f"cat.{c}"), "principle": L.t(TAKEAWAY[c])}
    d = (review.get("replay") or {}).get("decisive")
    if d and d.get("ply") is not None:
        t = d.get("texts", {})
        w = words.setdefault(d["ply"], {})
        w["headline"] = t.get("headline") or w.get("headline")
        w["texts"] = [t.get("played") or t.get("xray"), t.get("better")]
        w["principle"] = t.get("takeaway") or w.get("principle")
    return words


# Status icons from the app's family (served by the coach server at /icons/tiles); the word is the alt text.
_ICON = {"blunder": "blunder", "mistake": "mistake", "inaccuracy": "inaccuracy",
         "opening": "opening", "middlegame": "middlegame", "endgame": "endgame", "clock": "clock"}


def _icon(key: str, label: str) -> str:
    name = _ICON.get(key)
    return f'<img class="cic" src="/icons/tiles/{name}.png" alt="{label}" width="20" height="20">' if name else ""


def render(review: dict, L: i18n.Lang = i18n.DEFAULT, also: dict[int, dict] | None = None) -> str:
    orientation = chess.WHITE if review["player_color"] == "white" else chess.BLACK
    explained = {e["ply"]: e for e in review.get("explanations", [])}
    you = L.t("r.white" if review["player_color"] == "white" else "r.black")
    coach = _coach_words(review, L)
    also = also or {}
    ms = review["moments"]
    moments = "".join(moment_html(m, explained.get(m["ply"]), orientation, L, coach.get(m["ply"]), also.get(m["ply"]), i, len(ms))
                      for i, m in enumerate(ms))
    stepper = ""
    if len(ms) > 1:
        dots = "".join(f'<button type="button" class="{m["severity"]}" data-i="{i}" aria-label="{html.escape(m["move_label"] + m["played"])}"></button>'
                       for i, m in enumerate(ms))
        stepper = (f'<nav class="card stepper" aria-label="{L.t("r.steps")}"><span class="count" data-count="{L.strings["r.step"]}"></span>'
                   f'<span class="dots">{dots}</span><button class="nav" type="button" data-go="prev" aria-label="{L.t("r.prev")}">‹</button>'
                   f'<button class="nav" type="button" data-go="next" aria-label="{L.t("r.next")}">›</button></nav>')
    if not moments:
        moments = f'<p class="card empty">{L.t("r.no_moments")}</p>'
    link = f'<a href="{html.escape(review["game_url"])}" target="_blank" rel="noopener">{L.t("r.game_link_li" if "lichess.org" in review["game_url"] else "r.game_link")}</a>' if review.get("game_url") else ""
    players = {"white": html.escape(review["white"]), "black": html.escape(review["black"])}
    return (
        f'<!doctype html><html lang="{L.code}" dir="{"rtl" if L.rtl else "ltr"}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{L.t("r.title", **players)}</title>'
        '<link rel="preconnect" href="https://fonts.googleapis.com">'
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Manrope:wght@600;700;800&family=Inter:wght@400;500;600;700&display=swap">'
        f"<style>{CSS}</style></head><body><div class=\"page\">"
        f'<header><div class="eyebrow">{L.t("r.crumb")}</div>'
        f'<h1>{L.t("r.h1", result=html.escape(review["result"]), **players)}</h1>'
        f'<p class="meta">{L.t("r.you_played", color=you)} · {html.escape(review.get("time_class") or "")} '
        f'{html.escape(review.get("time_control") or "")} · {link}</p>{_stats_html(review, L)}</header>'
        f'{eval_chart(review["win_probs"], review["moments"], L)}{stepper}{moments}</div>{_STEPS_JS}{_TRY_JS}</body></html>'
    )


# One mistake at a time: the moment in the URL (#m<ply>) or the first; prev/next, the dots, the chart's
# dots and the arrow keys move between them. Without JavaScript every moment simply shows.
_STEPS_JS = """<script>(() => {
  const ms = [...document.querySelectorAll(".moment[data-i]")];
  if (ms.length < 2) return;
  document.documentElement.classList.add("js");
  const count = document.querySelector(".stepper .count"), tmpl = count ? count.dataset.count : "";
  const dots = [...document.querySelectorAll(".stepper .dots button")], marks = [...document.querySelectorAll(".chart circle[data-i]")];
  const prev = document.querySelector(".stepper [data-go=prev]"), next = document.querySelector(".stepper [data-go=next]");
  let cur = 0;
  function show(i, scroll) {
    cur = Math.max(0, Math.min(ms.length - 1, i));
    ms.forEach((m, k) => m.classList.toggle("on", k === cur));
    dots.forEach((d, k) => d.classList.toggle("on", k === cur));
    marks.forEach((c) => c.classList.toggle("on", +c.dataset.i === cur));
    const cur_mark = marks.find((c) => +c.dataset.i === cur), line = document.querySelector(".chart .cursor");
    if (cur_mark && line) { line.setAttribute("x1", cur_mark.getAttribute("cx")); line.setAttribute("x2", cur_mark.getAttribute("cx")); }
    if (count) count.textContent = tmpl.replace("{i}", cur + 1).replace("{n}", ms.length);
    if (prev) prev.disabled = cur === 0;
    if (next) next.disabled = cur === ms.length - 1;
    history.replaceState(null, "", "#" + ms[cur].id);
    if (scroll) document.querySelector(".stepper").scrollIntoView({ behavior: "smooth", block: "start" });
  }
  document.addEventListener("click", (e) => {
    const go = e.target.closest("[data-go]");
    if (go) return show(cur + (go.dataset.go === "next" ? 1 : -1), true);
    const pick = e.target.closest(".stepper .dots button, .chart circle[data-i]");
    if (pick) show(+pick.dataset.i, true);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    const fwd = (e.key === "ArrowRight") !== (document.dir === "rtl");
    show(cur + (fwd ? 1 : -1), false);
  });
  const at = ms.findIndex((m) => "#" + m.id === location.hash);
  show(at >= 0 ? at : 0, at >= 0);
})();</script>"""


# Every moment's board takes moves: drag a piece (or tap it, then a square) to try your own move. The rules
# come from the server (/api/position), the verdict compares the first try with the engine's move and the
# game's; then both sides can be played on, undone, or set back to the game's position.
_TRY_JS = r"""<script>(() => {
  const esc = (s) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  function pieces(fen) {
    const out = {}, rows = fen.split(" ")[0].split("/");
    rows.forEach((row, i) => { let f = 0; for (const ch of row) { if (/\d/.test(ch)) f += +ch; else { out["abcdefgh"[f] + (8 - i)] = ch; f += 1; } } });
    return out;
  }
  function setup(board) {
    const line = board.parentElement.querySelector(".tryline");
    if (!line) return;
    const hint = line.innerHTML;
    const st = { start: board.dataset.fen, fen: board.dataset.fen, legal: null, startLegal: null, stack: [], sans: [], first: null, sel: null, busy: false };
    const sq = (name) => board.querySelector(`[data-sq="${name}"]`);
    const own = (name) => { const ch = pieces(st.fen)[name]; return !!ch && (ch === ch.toUpperCase()) === (st.fen.split(" ")[1] === "w"); };
    async function load() {
      if (st.legal) return st.legal;
      const fen = st.fen;
      try {
        const legal = (await (await fetch("/api/position?fen=" + encodeURIComponent(fen))).json()).legal || {};
        if (st.fen === fen) st.legal = legal;
        if (fen === st.start) st.startLegal = legal;
        return legal;
      } catch { return null; }
    }
    function mark(list) {
      board.querySelectorAll(".tgt").forEach((el) => el.classList.remove("tgt", "capt"));
      const p = pieces(st.fen);
      (list || []).forEach((n) => { const el = sq(n); if (el) { el.classList.add("tgt"); if (p[n]) el.classList.add("capt"); } });
    }
    function select(name) {
      board.querySelectorAll(".sel").forEach((el) => el.classList.remove("sel"));
      st.sel = name;
      if (name) { sq(name).classList.add("sel"); load().then((l) => { if (st.sel === name) mark(l && l[name]); }); } else mark([]);
    }
    function paint(last) {
      const p = pieces(st.fen);
      board.querySelectorAll("[data-sq]").forEach((el) => {
        const ch = p[el.dataset.sq], img = el.querySelector("img");
        el.classList.toggle("last", !!last && last.includes(el.dataset.sq));
        if (!ch) { if (img) img.remove(); return; }
        const src = "/pieces/" + (ch === ch.toUpperCase() ? "w" : "b") + ch.toUpperCase() + ".png";
        if (img) { if (img.getAttribute("src") !== src) img.setAttribute("src", src); }
        else { const n = document.createElement("img"); n.src = src; n.alt = ""; el.prepend(n); }
      });
      board.classList.toggle("moved", st.stack.length > 0);
      const d = line.dataset;
      if (!st.stack.length) { line.innerHTML = hint; return; }
      const verdict = st.first === board.dataset.best ? `<span class="v good">${esc(d.best)}</span>`
        : `<span class="v">${esc(st.first === board.dataset.played ? d.played : d.other)}</span>`;
      line.innerHTML = `${verdict}<span class="ln">${esc(st.sans.join(" "))}</span>`
        + `<button type="button" data-try="undo">${esc(d.undo)}</button><button type="button" data-try="back">${esc(d.back)}</button>`;
    }
    async function move(from, to) {
      if (st.busy) return;
      st.busy = true;
      select(null);
      try {
        const r = await fetch("/api/position?fen=" + encodeURIComponent(st.fen) + "&move=" + from + to);
        if (!r.ok) return;
        const j = await r.json();
        st.stack.push({ fen: st.fen, legal: st.legal });
        if (st.stack.length === 1) st.first = from + to;
        st.fen = j.fen; st.legal = j.legal; st.sans.push(j.san);
        paint([from, to]);
      } catch { /* the board stays as it was */ } finally { st.busy = false; }
    }
    line.addEventListener("click", (e) => {
      const b = e.target.closest("[data-try]");
      if (!b) return;
      if (b.dataset.try === "undo" && st.stack.length) { const prev = st.stack.pop(); st.fen = prev.fen; st.legal = prev.legal; st.sans.pop(); }
      if (b.dataset.try === "back") { st.fen = st.start; st.legal = st.startLegal; st.stack = []; st.sans = []; }
      if (!st.stack.length) st.first = null;
      select(null);
      paint(null);
    });
    board.addEventListener("pointerenter", () => { load(); });
    let d = null, quiet = 0;
    board.addEventListener("pointerdown", (e) => {
      const cell = e.target.closest("[data-sq]");
      if (!cell || e.button > 0) return;
      load();
      const img = cell.querySelector("img");
      if (!img || !own(cell.dataset.sq)) return;
      d = { from: cell.dataset.sq, img, x: e.clientX, y: e.clientY, moved: false, id: e.pointerId };
    });
    board.addEventListener("pointermove", (e) => {
      if (!d || e.pointerId !== d.id) return;
      if (!d.moved) {
        if (Math.hypot(e.clientX - d.x, e.clientY - d.y) < 6) return;
        d.moved = true;
        const r = d.img.getBoundingClientRect();
        d.w = r.width; d.h = r.height;
        d.ghost = d.img.cloneNode();
        d.ghost.className = "drag-ghost";
        d.ghost.style.width = r.width * 1.12 + "px"; d.ghost.style.height = r.height * 1.12 + "px";
        document.body.append(d.ghost);
        d.img.style.opacity = ".25";
        try { board.setPointerCapture(d.id); } catch { /* fine without */ }
        select(null);
        const from = d.from;
        load().then((l) => { if (d && d.from === from) mark(l && l[from]); });
      }
      d.ghost.style.transform = `translate(${e.clientX - d.w * 0.56}px, ${e.clientY - d.h * 0.62}px)`;
    });
    const end = (e, cancel) => {
      if (!d || e.pointerId !== d.id) return;
      const g = d; d = null;
      if (!g.moved) return;
      g.ghost.remove(); g.img.style.opacity = ""; mark([]);
      quiet = performance.now() + 250;
      if (cancel) return;
      const to = document.elementFromPoint(e.clientX, e.clientY);
      const cell = to && to.closest("[data-sq]");
      if (cell && board.contains(cell) && cell.dataset.sq !== g.from) move(g.from, cell.dataset.sq);
    };
    board.addEventListener("pointerup", (e) => end(e, false));
    board.addEventListener("pointercancel", (e) => end(e, true));
    board.addEventListener("click", (e) => {
      if (performance.now() < quiet) return;
      const cell = e.target.closest("[data-sq]");
      if (!cell) return;
      const name = cell.dataset.sq;
      if (own(name)) return select(st.sel === name ? null : name);
      if (st.sel) move(st.sel, name);
    });
  }
  document.querySelectorAll(".rboard.try").forEach(setup);
})();</script>"""


def main(argv: list[str] | None = None) -> None:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 2:
        sys.exit("usage: python -m coach.report REVIEW.json OUT.html")
    review = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    Path(args[1]).write_text(render(review), encoding="utf-8")
    print(f"wrote {args[1]}")


if __name__ == "__main__":
    main()
