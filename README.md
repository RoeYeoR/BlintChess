<img src="docs/design/logo-1024.png" alt="BlintChess logo: a rook with a gold sash that rolls up like a blintz" width="140">

# BlintChess

*Train the eye on your own games.*

A chess-training web app built from your own mistakes. Enter a chess.com or Lichess username: BlintChess
reads the player's **finished** public games, finds with Stockfish the moments that cost them, reduces each one to the
pattern behind it, and turns those patterns into a short daily session. It then measures whether the trained
patterns really come back less often in later games.

![Today: one session of positions from your own games, your focus, and the latest moment](docs/screenshots/today.png)

Stockfish decides what went wrong, and code turns the engine's facts into words. By default there is no LLM,
so nothing to pay per game and nothing to hallucinate. English and Hebrew.

> BlintChess is independent and not affiliated with chess.com or Lichess. It reads only finished games
> (chess.com's Published-Data API, Lichess's public games API), so nothing here can run during a live game.

## What it does

| | |
|---|---|
| **Today.** One button: about ten positions from your own games, mixing due puzzles with recognition drills. Your current focus, and the latest moment from your games. | ![Today on a phone](docs/screenshots/phone.png) |
| **A drill.** The position from your game where a mistake cost you. Spot the piece in danger, play the opponent's punishing move, find the defence, then the same pattern in a fresh position you have never seen. No time limit unless you turn one on, and you can play the rival's side (the board turns round). | ![A drill](docs/screenshots/drill.png) |
| **Games.** Your recent games, analysed in the background newest first, with how many mistakes each one had. | ![Games](docs/screenshots/games.png) |
| **A review.** One mistake at a time: what you played against the best move and what it cost, the lesson, and how often the same habit cost you in other games. Drag a piece on the board to try your own move. | ![Review](docs/screenshots/review.png) |
| **Progress.** Your patterns, each with its shape on a small board, how often it came up, how well you recognise it now, and whether you still fall for it in real games when the chance comes. | ![Progress](docs/screenshots/progress.png) |

<sub>Player names in the screenshots are blurred.</sub>

## How it is built (the AI-engineering part)

- **The engine decides, language only explains.** Every claim starts as an engine fact: a drop in win
  probability, a piece left open, a line Stockfish found. The words are templates filled with those facts
  (`replay.py`, `i18n.py`).
- **When an LLM writes, its words are checked.** With `COACH_LLM=1`, Claude writes explanations as
  structured output, given only the engine's lines. `verify.py` then:
  - replays every cited line with python-chess and checks it against Stockfish;
  - checks that every move named in the prose appears in those lines;
  - checks that the Socratic question doesn't give the answer away.

  A failed answer goes back to the model once. Failures on the first try are logged as the hallucination
  metric. LLM spending is metered per account and capped by a daily and a monthly token budget (`usage.py`).
  Over budget, the app falls back to the templates.
- **Mistakes become patterns.** `patterns.py` shrinks each mistake to its *kernel*, the few pieces that still
  make the punishing move work, using delta debugging over the pieces. It then names it by motif and by what
  the move wins. The drills, the puzzles and the Progress page all build on those patterns.
- **Transfer is measured, not assumed.** `recurrence.py` scans every move for chances to fall into a known
  pattern. It compares misses per chance before and after drilling with untrained patterns as a control, and
  gives no verdict without enough chances.
- **Fair play by construction.** Only the public archive of finished games is read. There is no live board,
  no move suggestion during play, and nothing runs on chess.com's pages.

### Measuring the explainer

`coach.evals` runs the explainer over a frozen set of 171 critical moments from real games
(`evals/moments.jsonl`: positions and engine lines only, no names). Every answer is graded by the same
verifier, so no LLM judges another. It reports:
- the pass rate on the first try (one minus the hallucination rate) and after one retry;
- what kind of error each failure was;
- the same broken down by severity and game phase;
- tokens, cost and latency.

```bash
.venv/Scripts/python -m coach.evals run --limit 20          # shows what it would run; no API call
.venv/Scripts/python -m coach.evals run --limit 20 --yes    # runs it (ANTHROPIC_API_KEY in .env)
```

```mermaid
flowchart LR
  A[chess.com public archive<br/>finished games] --> B[Stockfish<br/>cached per position]
  B --> C[moments · lessons · patterns<br/>what went wrong, and its kernel]
  C --> D[templates<br/>the coach's words, no LLM]
  C -. COACH_LLM=1 .-> E[Claude, structured output] --> F[verify.py<br/>replay every line]
  C --> G[drills · puzzles · recurrence]
  D --> H[FastAPI + SQLite]
  F --> H
  G --> H
  H --> I[web app<br/>Today · Games · Progress]
```

## Accounts, privacy and running it for others

- **No sign-up wall.** The first visit gets an anonymous account, and training is saved from the first
  answer. Signing in keeps it on every device, with no password: either with Lichess (OAuth with PKCE,
  identity only; the token is revoked right after, `lichess.py`) or with an emailed one-time link
  (`accounts.py`).
- **A username is a data source, not a login.** Anyone may look at the analysis of anyone's public games: an
  opponent's, or a student's. To call a chess.com player your own, you prove it with a one-time code put in
  the Location field of that profile and read back through the public API (`identity.py`). The code is bound
  to chess.com's permanent `player_id`, so a new username keeps everything. We never ask for a chess.com
  password.
- **The player decides.** A verified player can ask not to be analysed at all. Their analysis is deleted,
  and the app refuses to analyse them again, for anyone. Every account can download or delete its data.
  See `web/privacy.html`.
- **Coach mode** (`#/coach`, `coaching.py`). A signed-in coach shares one invite link. A student who opens it
  sees who is asking and exactly what would be shared, and joins in one tap. The coach then sees each
  student's week (days trained, positions, how many seen), blind spots and patterns, and sets one pattern
  to work on, with a note. Its drills open the student's next daily session. The coach never sees the
  student's email or other players, and either side can end it at any time.
- **Built to be shared.** The server has:
  - SQLite (WAL) in place of files;
  - a log of background jobs that survives restarts;
  - a database cache of engine evaluations;
  - per-address rate limits, a request-size limit and a cap on parallel analyses;
  - a usage report served only to the server's own computer.

## Quick start

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
.venv/Scripts/python -m coach.server          # http://127.0.0.1:8000
```

Stockfish is required: download it from https://stockfishchess.org/download/ and unzip it into `bin/` (found
automatically), or set `STOCKFISH_PATH`. Open http://127.0.0.1:8000 and type a chess.com username. Every view
has its own address (`#/today`, `#/games`, `#/game/<id>`, `#/progress`), so links and the back button work.

Optional settings in `.env`:

| Setting | What it does |
|---|---|
| `BLINT_SMTP_HOST`, `BLINT_SMTP_PORT`, `BLINT_SMTP_USER`, `BLINT_SMTP_PASSWORD`, `BLINT_MAIL_FROM` | Send the sign-in links by email. Without them, the link is printed in the server's window. |
| `BLINT_PUBLIC=1` | For a server on a public address. |
| `COACH_LLM=1` | Turn on the LLM explanations. |
| `BLINT_LLM_DAILY_TOKENS`, `BLINT_LLM_MONTHLY_TOKENS` | The LLM token budgets. |

Tests: `.venv/Scripts/python -m pytest` (245 tests).

## Deep dive

### Pipeline

1. `chesscom.py` and `sources.py`: finished games from the chess.com Published-Data API or the Lichess API.
   A Lichess game is turned into the shape of a chess.com archive game, so the rest of the pipeline is the
   same; a Lichess player is `lichess.<name>` inside the app, so the same name on both sites never mixes.
2. `analysis.py`: Stockfish evaluates every position, with two lines (multipv=2) to tell a single good move
   from one of several. The results are cached in the database per position, search setting and engine build
   (`enginecache.py`).
3. `moments.py`: critical moments are the biggest drops in win probability, not in centipawns.
4. `tags.py` and `lessons.py`: deterministic labels and the habit behind each mistake.
5. `patterns.py`: the kernel and the pattern. `flash.py` builds the drills: spot it, punish it, defend it,
   then a new position. The new positions come from a CC0 puzzle database (see Credits).
6. `puzzles.py`: one-answer puzzles from your own mistakes, with spaced repetition (Leitner boxes).
7. `recurrence.py`: how often you still fall for a pattern when the chance comes.
8. `explain.py` and `verify.py` (optional): LLM explanations, verified line by line.

### Checking the pattern engine against people

`/label/<username>` shows every analysed mistake with its kernel. A person can:
- tap pieces in or out until only the shape that matters is left;
- correct the pattern;
- mark the position as unfit for a drill.

The labels form an evaluation set, measured by exact kernel match, Jaccard overlap, agreement on the motif and
on what is won, and the share of mistakes fit to drill (`labels.py`).

### Command line

```bash
coach --user <chesscom_username> --time-class blitz        # latest blitz game
coach --user <chesscom_username> --game-id 184387370778    # a specific game
coach --user <chesscom_username> --pgn game.pgn --json     # a local PGN, JSON output
```

## Credits

The "same pattern, new position" stage of the drills uses puzzles from the
[Lichess puzzle database](https://database.lichess.org/#puzzles) (CC0). `python -m coach.transfer
<lichess_db_puzzle.csv.zst>` rebuilds `src/coach/data/transfer.json` from it.
