# BlintChess roadmap (December 2026)

A product, engineering and growth review of BlintChess, from a consultation with GPT. It is shortened here, with notes on what already exists and what to check. Nothing in this file is decided yet.

**The promise.** BlintChess should answer one question: *what do I keep getting wrong, what should I practise today, and is it working in my real games?* The plan is to go deep on personalisation rather than broad on features (chess.com and Lichess win on breadth). The success metric is fewer repeats of the same mistakes in real games, not puzzles solved or minutes spent.

## 1. UX: what brings players back every day
- **Today as a coach's daily assignment:**
  - the session's progress (done);
  - time left;
  - a streak with one forgiven day a week;
  - the week's #1 weakness;
  - "what today fixes".
- **A real ending to the session.** Show what improved and what comes tomorrow, instead of a plain "well done".
- **A weekly coach report.** Recurring mistakes, what improved, anything new, and one focus for next week.
- **Mastery levels per pattern.** Discovered → Learning → Improving → Mastered, earned through repeated success rather than a single solve.
- **"Why are you training this today?"** Show the numbers behind each choice (games, attempts, misses, the next review date). This builds trust.
- **"I don't understand".** Offers a simpler explanation or another example of the same pattern.
- **A "practise this mistake" button on every mistake in the review.**
- **Onboarding.** Username → three recurring weaknesses → the first session, with no configuration on the way.
- **Reminders.** By email or the browser, opt-in only, and later.

## 2. Safety, privacy, fair play
- **The Claude key lives on the server only.** It is never sent to the browser and never committed; `.env` is already in `.gitignore`.
- **Limits:**
  - a rate limit per IP and per user;
  - a cap on games per request;
  - a cap on PGN size;
  - timeouts;
  - a queue with a maximum size.
- **Stockfish runs as a restricted process.** Limit its CPU, memory, time and concurrency, and validate every FEN and PGN.
- **Fair play as written policy:**
  - nothing during a live game (we already enforce this);
  - no extension that helps during play;
  - no automatic moves.
- **chess.com terms.** The PubAPI allows commercial use with restrictions: no copying of their IP, and a clear statement that we are not affiliated. Their User Agreement also limits commercial and AI use of their content. **Get written clarification from chess.com before charging money.**
- **GDPR.** A public username with its games is personal data. We need:
  - a privacy policy;
  - data export;
  - delete-my-data;
  - retention periods;
  - no training of outside models on this data.
- **A username is not authentication.** Anyone can type someone else's name, so the app must say it analyses public games.

## 3. LLM cost
- **The engine decides; the LLM only words the explanation.** Templates cover most cases (the current approach), and most sessions should need no LLM call.
- **When the LLM is worth it:**
  - complex positional mistakes;
  - a follow-up question from the player;
  - the weekly report.
- **What the LLM gets.** Structured facts only (FEN, the move played, the best move, the evaluations, the line, the motif), and it must not invent chess facts. The current pipeline already verifies its output.
- **Caching.** Cache each explanation by position + move + engine version + prompt version.
- **Budgets:**
  - per user per day and per month;
  - a global monthly cap with alerts;
  - tracking of tokens and cost per feature.
- **Models.** A Haiku-class model for routine explanations, a Sonnet-class model for complex ones and the weekly report. Benchmark both on a fixed set of mistakes before choosing.

## 4. Engine cost and scale
- **Depth by task:**

  | Task | Depth |
  |---|---|
  | First scan | 12–14 |
  | Candidate mistakes | 16–18 |
  | Important positions | 20–22 |
  | Deep, on demand | 24+ |

  Use a time limit as well as a depth limit.
- **Deep analysis only where it matters.** Skip forced recaptures and repeated positions.
- **A position cache** keyed by FEN + engine version + network + settings.
- **A job queue.** Fetch → parse → scan → deep → classify → build training. The page shows progress, and failed jobs can be retried.
- **A hybrid engine:**
  - the server analyses the game history;
  - Stockfish WASM in the browser handles optional deep exploration.

  WASM Stockfish is GPLv3, so check our obligations if we ship it.
- **Measure before scaling.** Track CPU seconds per game, cache hit rate and cost per active user.

## 5. Saving progress: a DB now
- **Move from JSON to SQLite now**, with a path to Postgres (or Supabase) at public launch.
- **Tables:**
  - `users`
  - `connected_accounts`
  - `games`
  - `game_analyses`
  - `analysed_positions`
  - `patterns`
  - `user_patterns` (mastery, confidence)
  - `training_sessions`
  - `training_items`
  - `review_history`
  - `jobs`
  - `usage_records`
- **Engine output is stored apart from generated explanations**, so explanations can be regenerated without paying for analysis again.
- **Store the classifier's version.** Real improvement can then be told apart from a change in how mistakes are classified.
- **Authentication:**
  - email magic links;
  - optional Lichess OAuth, which proves ownership of a Lichess account;
  - the chess.com username stays a connected data source;
  - never ask for a chess.com password.

## 6. What to train next
- **A transparent, deterministic score**, not ML:

  `Priority = 0.30·recurrence + 0.25·training failures + 0.20·severity + 0.15·forgetting urgency + 0.10·mastery uncertainty`

  Each part is scaled to 0–100. The weights are a starting hypothesis.
- **A fresh position from time to time,** to check the player understood the pattern and didn't just memorise the position. Our transfer stage already does this.

## 7. Market
- **Competitors:**

  | Product | Notes |
  |---|---|
  | **Aimchess** | The closest: reports, weaknesses, daily training. $7.99 a month or $57.99 a year. |
  | **Noctie** | Puzzles from your mistakes and a human-like opponent. €14 a month or €96 a year. |
  | **DecodeChess** | Explains engine moves, from $8.25 a month. |
  | **Chessable** | Courses with spaced repetition. |
  | **chess.com** | Game Review, and Stats in place of Insights, which is being retired. |
  | **Lichess** | Free tools. |

- **Where we stand out.** A mistake from a real game → a drill built for it → proof that it is disappearing from your games. Personalised puzzles alone are not enough to stand out.
- **The pitch:** "Stop repeating the same mistakes."
- **Pricing (to test):**
  - free: up to 5 exercises a day, your top 3 patterns, limited history;
  - Pro: $7.99 a month or $59.99 a year.

  Finding your weaknesses stays free.

## 8. The next three milestones
1. **Foundation (2–3 weeks).** DB, authentication, background analysis jobs, the Stockfish cache, rate limits, privacy (export and deletion), the chess.com permission question, cost monitoring.
   *Done means: two users import games and train at the same time with fully separate histories, and a server restart loses nothing.*
2. **Differentiation (3–4 weeks).** Pattern classification, the recommendation score, a better Today, adaptive spaced repetition, the weekly report, transfer to real games, "why this exercise".
   *Done means: a player trains for several days and sees a measurable change in their recurring mistakes.*
3. **Public launch (3–4 weeks).** Deployment, billing, free and Pro limits, onboarding, analytics, reminders, error monitoring, backups, 30–50 beta users.
   *Done means: real users sign up, train, come back and pay, and we can measure acquisition, activation, retention and cost.*

**Not now:** social features and leaderboards, a general chess chatbot, ML recommendations.

**Numbers to test (not benchmarks):**
- 60%+ of new users complete their first session;
- 30% come back on day 1 and 20% on day 7;
- 3–5% move from free to paid.

## My notes
- **Already done here:**
  - fair play;
  - template text grounded in engine facts, with LLM verification;
  - spaced repetition for puzzles;
  - a fresh position for each pattern (the transfer stage);
  - "also cost you in N other games";
  - the transfer measurement.

  So milestone 2 is partly built. **Milestone 1 is the real gap:** today the server serves one user from JSON files.
- **chess.com:** check their terms before any payment or public launch. Keep the line "not affiliated with chess.com", and avoid their brand and assets.
