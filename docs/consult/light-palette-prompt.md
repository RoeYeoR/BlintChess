You are advising on the visual design of BlintChess, a chess-training web app (vanilla JS + CSS). Answer in English, concretely, under 900 words. You cannot read files; everything you need is here.

## Today: a dark theme ("Navy Night")
CSS tokens now:
--bg #0D1424; --surface #141F34; --raised #1B2942; --line #26344F; --line-2 #33425E;
--ink #F3F4F6 (main text); --text-2 #C9CED7; --muted #929CAD; --silver #BFC5CE;
--accent #FFAC42 (the logo's gold; primary buttons are a gold gradient with dark text #111827); --good #58A67D; --bad #D66565.
Type: body 14px/1.6 (Assistant for Hebrew, Inter for Latin); headings Manrope/Secular One; h2 17px; many secondary texts 12-13px. The app is bilingual Hebrew (RTL) and English.

## Brand and fixed elements (they stay)
- Logo: a silver/navy rook wrapped in a golden ribbon with a spiral ("BlintCurl"); the name comes from blintz (a crepe).
- The training board sits in a golden crepe frame (#F5B642 .. #E08A10, glossy) with a small 3D silver-and-navy rook on each corner disc.
- Board square palettes the player picks: Navy & Cream (#D8D2C7 / #34425C), Old Walnut (#BEA987 / #75695D), Honey Crumb (#C9B79B / #6B7180).
- Piece sets: brushed silver vs navy; silver with gold ribbon; white porcelain vs navy porcelain with gold rims; golden crepe vs dark chocolate.
- Icons: glossy 3D tiles (metal/navy/gold) for concepts, thin line SVG icons for tools.

## The ask
The owner wants to move to a LIGHT app background, like chessable.com and lichess's light theme, so it reads less like a generic "dark AI-style" design, with a palette chosen relative to the light background. Requirements: buttons that stand out, text that is easy to read (WCAG AA at least, AAA for body text if possible), titles and headers clearly larger and heavier than descriptions, a clear hierarchy.

Please give:
1. A complete light token set as hex values with the same names as above (bg, surface, raised, line, line-2, ink, text-2, muted, navy, silver, accent, accent-hi, accent-ink, good, bad), plus any you think are missing (e.g. a focus ring, a selected/hover tint, a primary-button text colour, a link colour). Give the contrast ratio of each text colour against bg and surface.
2. How to keep the gold accent working on light: gold text on light fails contrast. Which colour should primary buttons be (gold fill with dark text? navy fill with white text and gold reserved for highlights?), secondary buttons, ghost buttons, chips, selected tabs. Be decisive.
3. How the golden crepe frame and the board palettes sit on the light background (does the page behind the board need a different tint, a soft shadow, etc.).
4. A type scale (px sizes, weights, line heights) for: page title, section title (h2), card title, body, secondary/description, small labels and chips, numbers/stats. Minimum sizes for Hebrew readability.
5. Pitfalls when converting a dark UI to light (glow effects, white-on-gold, shadows that worked on dark, icons drawn for dark).
6. Three alternative light palettes in one line each (name + bg + surface + ink + primary), then your single recommendation.
