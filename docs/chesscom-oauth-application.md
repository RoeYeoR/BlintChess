# Applying for chess.com OAuth (draft)

Where to apply: the form linked from the Chess.com Developer Community club, the OAuth / Login /
Connected Board application (https://www.chess.com/club/chess-com-developer-community). After approval, the
setup guide is "Getting started with Chess.com OAuth 2.0 Server" (OpenID Connect; identity arrives in the ID
token).

The form's exact questions are not known in advance. The answers below cover what such forms usually ask:
paste the parts that fit. Fill in the `[...]` parts yourself, for example the contact email; it is left out
here on purpose.

---

**App name:** BlintChess

**Website / repository:** https://blintchess.com (hosting to follow) · https://github.com/RoeYeoR/BlintChess

**Contact:** [your name], [your email]

**What the app does (short):**
BlintChess is an independent chess-training web app. It reads a player's finished public games through the
Published-Data API, analyses them with Stockfish, and turns the player's own recurring mistakes into short
daily training: puzzles from their own games with spaced repetition, and pattern-recognition drills. It then
measures whether the trained mistakes become rarer in the player's later real games.

**Why we want "Log in with Chess.com":**
To know that a person really is the chess.com player whose games they train on, without ever handling their
chess.com password. Today anyone can look at the analysis of any player's public games, as on any analysis
site. Some features belong only to the player: counting improvement as their own, and the right to ask that
their games not be analysed at all. For now we prove identity with a one-time code the player puts in the
Location field of their chess.com profile. OAuth would replace that step with one click and no edit to the
profile.

**Scopes / data requested:**
Identity only: OpenID Connect sign-in, to get the stable player id and username. We do not need to play
games, send messages, post or change anything on the account. Game data keeps coming from the public
Published-Data API.

**Fair play:**
Nothing runs during a live game. Only finished games are analysed, and the app has no live board, no move
suggestions during play and no automation of moves. The app is a website separate from chess.com and does
not inject anything into chess.com's pages.

**Data handling:**
- We store the stable player id linked to the BlintChess account, and the analysis of finished public games.
- No chess.com passwords or tokens beyond what sign-in needs.
- Users can download or delete their data at any time.
- A verified player can stop all analysis of their games.
- Nothing is sold, and nothing is used to train outside AI models.
- Requests to the Published-Data API identify the app in the User-Agent and are rate-limited and cached on
  our side.

**Branding:**
BlintChess has its own name and logo, says on its pages that it is not affiliated with chess.com, and uses
no chess.com trademarks or design.

**Commercial use:**
The app is free today. A paid tier may come later (deeper history and training). We would like to confirm
in writing that this use of the Published-Data API, and of OAuth if granted, is acceptable, and to follow
any conditions you set.

**Expected users:** [beta: tens of players; later, a few thousand]

**Redirect URI(s):**

```
https://blintchess.com/auth/chesscom/callback
http://localhost:8000/auth/chesscom/callback
http://127.0.0.1:8000/auth/chesscom/callback
```
