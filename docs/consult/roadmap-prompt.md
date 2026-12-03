You are a product designer for learning apps (Duolingo, Chessable, chess.com lessons) and a chess coach. Do not change any files: answer in text only. Read README.md, docs/HANDOFF.md and skim web/app.js, web/i18n.js and src/coach/server.py in the current folder to understand the app.

The app: BlintChess, a web app that trains a club chess player on positions from their OWN finished games (chess.com / Lichess). It finds their recurring mistakes ("patterns"), turns them into puzzles and drills, has a daily "Today" session, spaced repetition, a coach mode, Hebrew and English. Stockfish + python-chess compute every claim.

The founder wants a plan for these systems. For each, give a concrete design we can build (what the user sees, when, the rules/data behind it), not generic advice:
a. Feedback: for right and wrong answers. Never negative; when wrong, always point to how to improve. Give example copy (short), how it varies so it doesn't repeat, how it uses the player's own history ("third time this week you spotted the knight fork").
b. Effects and rewards: completing a pattern, finishing an exercise/session, streaks, mastery. Which effects (sound, animation, confetti, piece glow), how often so they don't become noise, and what NOT to do.
c. Learning plan: the app should decide which pattern the user learns today, tomorrow, etc. Propose the algorithm (spaced repetition per position and per pattern, mastery levels, interleaving, new vs review mix, session length) and how to explain the plan to the user simply ("this week: knight forks").
d. Memory of progress: what to store per user so the plan can adapt (data model: attempts, time, hints used, mastery per pattern, last seen, ease), and how to keep it organized and small.
e. Keeping users in the app: we will remove links out to the original Lichess/chess.com game. What should replace them (our own game replay of the moment, context of the game) so nothing is lost?
f. UX flow: at any moment the user must know what to do, what the main button is, and where the explanation is. Propose the screen flow for a training session (puzzle -> answer -> feedback -> explanation -> next), layout rules, one primary button per screen, empty/loading/error states, mobile.
g. Anything else important we are missing for a training app like this (onboarding, motivation, retention, trust in the analysis, coach mode, accessibility, performance), prioritized.
End with a prioritized roadmap: the first 5 things to build, each with why and a rough size (S/M/L). Max ~1800 words.
