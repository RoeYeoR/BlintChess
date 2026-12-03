You are a senior chess-software engineer and a strong chess player (2200+). Review a chess coaching web app's analysis text for ACCURACY. Do not change any files: answer in text only.

The app (BlintChess, repo in the current folder) trains club players on positions from their own finished games. Accuracy of every sentence about the board is our main feature.

How explanations are made today:
- `src/coach/motifs.py` `describe_move()` names what a move does with python-chess + Stockfish (no language model): checks, captures, "attacks X and Y at once" (fork), attacks, pins, skewers, discovered attacks, defends, threatens (null-move probe), prevents (prophylaxis), zugzwang.
- `src/coach/why.py` `explain()` follows Stockfish's best line up to 7 plies and reports the first "decisive" move of ours ("Then, after <line>, <san> <what it does>").
- `src/coach/hints.py` builds hints; `src/coach/patterns.py`, `src/coach/tags.py`, `src/coach/lessons.py` classify patterns (fork/hanging/...).
- `src/coach/explain.py` is an optional Claude path whose claims are checked by `src/coach/verify.py` against python-chess.

The bug a user found. Position (White to move): 2r2rk1/p4p2/Pp2b1pp/2p4R/3pB3/1q4QP/5PP1/R5K1 w - - 0 30. Best move Qf4. Our text said:
"Qf4: pins the pawn on f7 to the rook and threatens Qxh6. Then, after Qf4 gxh5, Qxh6 takes the pawn on h6, attacks the bishop on e6 and the rook on f8 at once, threatens Qh7# and stops the opponent's f5."
"attacks the bishop on e6 and the rook on f8 at once" is misleading: the rook on f8 is defended by the king and the other rook, the bishop is defended by the f7 pawn, so a queen "attacking" them is no threat. The real point is Qh7# (the e4 bishop covers h7 once the g6 pawn left).

Please answer, concretely and with file/function names:
1. Every place in this code where a true-but-misleading or false statement can be produced (attacks of defended pieces, "pins" of pieces that are not really pinned or where the pin does not matter, "threatens" that is not really a threat, "defends", "prevents", "wins material" counts, line-following errors, perspective/side errors, en passant, promotions, checks...). Rank by how often a club player would see it.
2. The precise rule you would use for "X attacks Y" to be worth saying (e.g. static exchange evaluation, attacker value < target value, undefended, king), for forks, and for pins (absolute vs relative, does the pinned piece matter). Give pseudo-code.
3. When a move has several ideas, how to choose the ONE main idea to say first (e.g. a mate threat beats a material attack), and when to say nothing rather than something weak.
4. Should we use a stronger LLM to write these explanations? Our view: the text should stay computed (python-chess + Stockfish) and an LLM may only phrase verified facts. Agree or disagree, and how would you guarantee zero false claims if an LLM is used (claim schema, verification, fallback)?
5. A test strategy to catch these errors at scale (e.g. run over thousands of Lichess puzzle positions with known themes, property tests, a list of golden positions).
Be direct and specific. Max ~1200 words.
