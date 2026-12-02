// Blint's voice: the browser's own speech synthesis (free, offline, in the
// player's language). Moves are read as words, not letters: "Nd5" is
// "knight d5", "Bxf7+" is "bishop takes f7, check".

(() => {
  const WORDS = {
    he: { K: "מלך", Q: "מלכה", R: "צריח", B: "רץ", N: "פרש", takes: "לוקח", check: "שח", mate: "מט",
      castle: "הצרחה קצרה", castleLong: "הצרחה ארוכה", promote: "מוכתר ל", locale: "he-IL" },
    en: { K: "king", Q: "queen", R: "rook", B: "bishop", N: "knight", takes: "takes", check: "check", mate: "mate",
      castle: "castles short", castleLong: "castles long", promote: "promotes to ", locale: "en-US" },
  };
  const SAN_RE = /(?<![A-Za-z0-9])(?:\d+\.(?:\.\.)?\s?)?(O-O-O|O-O|([KQRBN])?([a-h])?([1-8])?(x)?([a-h][1-8])(?:=([QRBN]))?)([+#])?(?![A-Za-z0-9])/g;

  /** Text as it should be heard: moves spelled out in words. */
  function speakable(text, lang) {
    const w = WORDS[lang] || WORDS.en;
    return text.replace(SAN_RE, (_m, whole, piece, file, rank, takes, to, promo, mark) => {
      const parts = [];
      if (whole === "O-O") parts.push(w.castle);
      else if (whole === "O-O-O") parts.push(w.castleLong);
      else {
        parts.push(piece ? w[piece] : (takes && file ? file : ""));
        if (takes) parts.push(w.takes);
        parts.push(to);
        if (promo) parts.push(w.promote + w[promo]);
      }
      if (mark === "+") parts.push(w.check);
      if (mark === "#") parts.push(w.mate);
      return parts.filter(Boolean).join(" ");
    });
  }

  function voiceFor(lang) {
    const locale = (WORDS[lang] || WORDS.en).locale;
    const voices = speechSynthesis.getVoices();
    return voices.find((v) => v.lang === locale) || voices.find((v) => v.lang.startsWith(locale.slice(0, 2))) || null;
  }

  /** Speak, replacing whatever was being said. `onTalk(true/false)` follows the speech. */
  function say(text, lang, onTalk = () => {}) {
    if (!("speechSynthesis" in globalThis) || !text) return;
    speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(speakable(text, lang));
    u.lang = (WORDS[lang] || WORDS.en).locale;
    const voice = voiceFor(lang);
    if (voice) u.voice = voice;
    u.rate = 1.02;
    u.onstart = () => onTalk(true);
    u.onend = u.onerror = () => onTalk(false);
    speechSynthesis.speak(u);
  }

  function stop() {
    if ("speechSynthesis" in globalThis) speechSynthesis.cancel();
  }

  globalThis.ChessCoachVoice = { say, stop, speakable };
})();
