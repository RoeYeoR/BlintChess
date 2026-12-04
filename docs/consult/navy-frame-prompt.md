You are a visual designer for BlintChess, a chess training web app. Light "Warm Paper" UI: page #F6F3EC, white cards, navy ink #17253B / #1C2B45, gold accents #F5B642 / #E89A20. Default board "Cobalt": light #ECE7D8, dark #5F72A0 (other boards: green #6B8A4A, slate #5D7A90, cocoa #9C6A3E, garnet #94576E, teal #4F7F79). The logo is a dark navy-steel chess rook wrapped in a gold ribbon sash that ends in a small curl (a "blintz" crepe roll motif).

We are replacing a heavy, glossy all-gold frame (thick gold rails, big gold discs at each corner holding a rook) with a "NAVY ENAMEL" frame: matte navy enamel rails with a thin gold pinstripe, quieter, with gold only as a hint. For now the board has no frame, just slightly rounded corners.

Please give:
1. A design spec for the navy enamel frame: rail thickness relative to the board width (percent), corner treatment (do we keep a rook at the corners? one rook only? small enamel medallions? plain mitred corners?), the pinstripe (width, inset, colour), the enamel colour(s) and a subtle highlight/shadow so it reads as enamel but stays flat/modern on a light page, corner radius, and whether the frame should be a single image or drawn in CSS (we can do both; CSS scales crisply and follows themes). Say how it works with each of the board palettes above (does navy clash with green/garnet/cocoa? should the enamel shift per board, e.g. a deeper shade of the dark square?).
2. Two or three alternatives within the same direction (e.g. "pure CSS enamel with pinstripe", "enamel with one gold rook medallion at the top", "enamel with four small rook studs").
3. Your recommendation.
4. A ready-to-paste image-generation prompt (for ChatGPT image generation) for the recommended option: a square frame only, transparent/flat-colour background for cutting out, centre empty, top-down orthographic, no perspective, consistent lighting from the top left, high resolution, matching our rook logo style.
5. If CSS is the recommendation: give the exact CSS (box-shadow / border / gradient / outline layers) for a frame around a square element `.board` with rounded corners, using a CSS variable --enamel for the base colour.
Be concrete, compact.
