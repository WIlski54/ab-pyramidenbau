/* ipi.js – animiertes Porträt des Arbeiters Ipi (2.5D aus deckungsgleichen, gemalten Ebenen).
 *
 * Ipi.erzeuge(canvas, basisUrl) lädt basisUrl + 'ebenen.json' und die Bilder und liefert (Promise) eine Figur:
 *   figur.zustand('wartet' | 'hoert' | 'denkt' | 'spricht')
 *   figur.sprichText(text, msProZeichen) -> Promise, erfüllt am Ende (Mund im Silbentakt)
 *   figur.sprichAudio(audioNode)          Mund folgt der Lautstärke (für den Sprach-Demonstrator)
 *   figur.stumm()                          beendet Sprechen sofort
 *   figur.spricht()                        true, solange Text- oder Audio-Sprechen läuft
 * ebenen.json: {breite, hoehe, mund:{x,y,w,h}, augen:{x,y,w,h}, ausschnitte: true,
 *               bilder:{basis, mund1 … mundN, augen_zu, seite}}
 *   Mund als Daumenkino: mund1 … mundN sind immer weiter geöffnete Stufen (mit Kiefer); gezeigt wird genau eine.
 *   ausschnitte: Varianten sind RGBA-Ausschnitte ihres Rechtecks mit weichem Alpha-Rand und werden an (x,y) gezeichnet.
 *   Ohne ausschnitte: Varianten sind ganze Bilder, die sich nur im Rechteck unterscheiden; gezeichnet wird das Rechteck.
 *   Fehlen die Mundstufen, öffnet eine Notlösung den Mund per Verzerrung des Grundbilds.
 */
(function (root) {
  'use strict';

  var OFFEN = { a: 1, 'ä': 0.8, o: 0.85, 'ö': 0.7, u: 0.6, 'ü': 0.5, e: 0.55, i: 0.4, y: 0.4 };
  // Mundform je Vokal: 'a' = offen (aaa), 'o' = gerundet (woo: o, u, ö, ü), 'e' = breit (eee: e, i, ä, y)
  var FORM = { a: 'a', 'ä': 'e', o: 'o', 'ö': 'o', u: 'o', 'ü': 'o', e: 'e', i: 'e', y: 'e' };

  // Text -> [[dauer_ms, mundöffnung 0..1, mundform|null], ...]  (null = Form des vorigen Vokals behalten)
  function mundPlan(text, msProZeichen) {
    var ms = msProZeichen || 55;
    var s = String(text || '').toLowerCase();
    var plan = [];
    for (var k = 0; k < s.length; k++) {
      var c = s.charAt(k);
      if (Object.prototype.hasOwnProperty.call(OFFEN, c)) { plan.push([ms, OFFEN[c], FORM[c]]); }
      else if (/[.!?]/.test(c)) { plan.push([ms * 6, 0, null]); }
      else if (/[,;:–-]/.test(c)) { plan.push([ms * 3, 0, null]); }
      else if (/\s/.test(c)) { plan.push([ms, 0.1, null]); }
      else { plan.push([ms, 0.15, null]); }
    }
    return plan;
  }

  // Klangfarbe -> Mundform. z = Abstand des Klangschwerpunkts vom gelernten Durchschnitt der Stimme (in Streuungen):
  // deutlich dunkler = gerundet ('o'), deutlich heller = breit ('e'), sonst offen ('a'). ±0,65 ≈ unteres/oberes Viertel;
  // Hysterese 0,25, damit die Form nicht an der Grenze flackert. Gemessen an Basti: ~3,7 Formwechsel/s, A/O/E ≈ 50/25/25 %.
  var FORM_GRENZE = 0.65, FORM_HYSTERESE = 0.25;
  function klangForm(z, alt) {
    if (z < -(alt === 'o' ? FORM_GRENZE - FORM_HYSTERESE : FORM_GRENZE)) { return 'o'; }
    if (z > (alt === 'e' ? FORM_GRENZE - FORM_HYSTERESE : FORM_GRENZE)) { return 'e'; }
    return 'a';
  }

  // Gleitender Mittelwert und Streuung des Klangschwerpunkts (~4 s Gedächtnis) – so passt sich die Formwahl an jede
  // Stimme an (Basti, OpenAI, Echtzeit), ohne feste Hertz-Grenzen.
  function klangStat(stat, zentroid, dtMs) {
    var a = 1 - Math.exp(-Math.max(0, dtMs) / 4000);
    var mittel = stat.mittel + (zentroid - stat.mittel) * a;
    var abw = zentroid - mittel;
    return { mittel: mittel, varianz: stat.varianz + (abw * abw - stat.varianz) * a };
  }
  function klangZ(stat, zentroid) {
    return (zentroid - stat.mittel) / Math.sqrt(Math.max(stat.varianz, 2500));
  }

  // Daumenkino: Mundöffnung 0..1 -> genau EINE Stufe 0..n (0 = Grundbild). Kein Überblenden zweier Mundformen –
  // halb durchsichtige Zähne über geschlossenen Lippen wirkten unnatürlich. Toleranz: Die alte Stufe bleibt, solange
  // der Zielwert weniger als 0,55 Stufen entfernt ist (kein Hin- und Herspringen zwischen Nachbarstufen).
  // Abgestimmt an echter Sprache (ElevenLabs): ~7–8 Richtungswechsel/s (≈ Silbentakt), Sprünge im Mittel ~1 Stufe.
  function stufe(m, n, alt) {
    var x = Math.max(0, Math.min(1, m)) * n;
    if (alt != null && Math.abs(x - alt) < 0.55) { return alt; }
    return Math.round(x);
  }

  // Hüllkurve, zeitbasiert (gleich schnell bei 30, 60 oder 120 Bildern/s): Mund öffnet in ~40 ms, schließt in ~70 ms –
  // so folgt er Silben statt jeder kleinen Lautstärkeschwankung.
  var ANSTIEG_MS = 40, ABFALL_MS = 70;

  // Höchste Öffnung als Anteil der Stufen: 0,75 -> bei 9 Stufen höchstens Stufe 7 (aaa 85). Ganz offen (Stufe 8–9)
  // wirkte zu weit (Stephan, 17.11.2026); der Kiefer senkt sich bei Stufe 7 noch sichtbar.
  var MAX_OEFFNUNG = 0.75;
  function huelle(aktuell, ziel, dtMs) {
    var zeit = ziel > aktuell ? ANSTIEG_MS : ABFALL_MS;
    return aktuell + (ziel - aktuell) * (1 - Math.exp(-Math.max(0, dtMs) / zeit));
  }

  // Lautstärke (RMS 0..1) -> Mundöffnung 0..1: leises Rauschen (unter 0,015) bleibt geschlossen, ab ~0,175 ganz offen.
  function pegelZuMund(rms) {
    var v = (rms - 0.015) / 0.16;
    return v <= 0 ? 0 : v >= 1 ? 1 : Math.pow(v, 0.8);
  }

  // Kontrast: Öffnung relativ zur jüngsten Lautstärkespitze (klingt in ~400 ms ab) und weich gespreizt – die Täler
  // zwischen Silben werden tiefer, sonst hängt der Mund bei gleichmäßiger Stimme halb offen. Bezug mindestens 0,25,
  // damit leise Passagen nicht übersteuern. Unterhalb von KONTRAST_BODEN (40 % der Spitze) bleibt der Mund ganz zu –
  // so schließt er im Satz etwa 2× pro Sekunde (Silbengrenzen, M/B/P) statt halb offen zu hängen (gemessen an Basti,
  // 28.11.2026: vorher ~1×/s, Ø Stufe 3,5 -> jetzt ~2,2×/s, Ø Stufe 2,6).
  // Gibt {z, spitze} zurück (spitze für den nächsten Aufruf merken).
  var KONTRAST_BODEN = 0.4;
  function kontrast(z, spitze, dtMs) {
    spitze = Math.max(z, spitze * Math.exp(-Math.max(0, dtMs) / 400));
    var r = Math.min(1, z / Math.max(0.25, spitze));
    r = Math.max(0, (r - KONTRAST_BODEN) / (1 - KONTRAST_BODEN));
    return { z: r * r * (3 - 2 * r), spitze: spitze };
  }

  function ladeBild(url) {
    return new Promise(function (ok, fehler) {
      var b = new Image();
      b.onload = function () { ok(b); };
      b.onerror = function () { fehler(new Error('Bild fehlt: ' + url)); };
      b.src = url;
    });
  }

  function erzeuge(canvas, basisUrl) {
    return fetch(basisUrl + 'ebenen.json').then(function (r) { return r.json(); }).then(function (cfg) {
      var namen = Object.keys(cfg.bilder);
      return Promise.all(namen.map(function (n) {                   // fehlt eine Variante (WLAN-Aussetzer),
        var p = ladeBild(basisUrl + cfg.bilder[n]);                 // läuft Ipi ohne sie weiter – nur das
        return n === 'basis' ? p : p.catch(function () { return null; });   // Grundbild ist Pflicht
      })).then(function (liste) {
        var bilder = {};
        namen.forEach(function (n, i) { if (liste[i]) { bilder[n] = liste[i]; } });
        return new Figur(canvas, cfg, bilder);
      });
    });
  }

  function Figur(canvas, cfg, bilder) {
    var self = this;
    this.c = canvas; this.ctx = canvas.getContext('2d'); this.cfg = cfg; this.b = bilder;
    canvas.width = cfg.breite; canvas.height = cfg.hoehe;
    this.mund = 0; this.mundZiel = 0; this.z = 'wartet'; this.seite = 0; this.lehnen = 0;
    this.blinzelBis = 0; this.naechstesBlinzeln = performance.now() + 2500;
    this.plan = null; this.planStart = 0; this.planEnde = null;
    this.analyser = null; this.puffer = null;
    this.mundBilder = Object.keys(bilder).filter(function (n) { return /^mund\d+$/.test(n); })   // mund1 … mundN
      .sort(function (a, b) { return a.slice(4) - b.slice(4); }).map(function (n) { return bilder[n]; });
    this.stufeAlt = 0; this.letzteZeit = null; this.spitze = 0.05;
    // Mundformen: 'o' = gerundet (o1…o3), 'e' = breit (e1…e3); 'a' = Daumenkino mund1…mundN. Fehlen sie, nur 'a'.
    function reihe(p) { return [1, 2, 3].map(function (i) { return bilder[p + i]; }).filter(Boolean); }
    this.formBilder = { o: reihe('o'), e: reihe('e') };
    this.form = 'a'; this.zielForm = 'a'; this.formSeit = 0; this.formStufe = 0;
    this.klang = 1200; this.stat = { mittel: 1200, varianz: 250 * 250 }; this.freq = null;
    this.sichtbar = true;
    if ('IntersectionObserver' in window) {
      new IntersectionObserver(function (e) { self.sichtbar = e[0].isIntersecting; }).observe(canvas);
    }
    function schleife(t) { self.zeichne(t); requestAnimationFrame(schleife); }
    requestAnimationFrame(schleife);
  }

  Figur.prototype.zeichne = function (t) {
    var schritt = this.letzteZeit == null ? 16 : Math.min(100, t - this.letzteZeit);   // ms seit dem letzten Bild
    this.letzteZeit = t;
    if (this.plan) {
      var dt = t - this.planStart, summe = 0, ziel = 0, fertig = true;
      for (var k = 0; k < this.plan.length; k++) {
        summe += this.plan[k][0];
        if (dt < summe) { ziel = this.plan[k][1]; if (this.plan[k][2]) { this.zielForm = this.plan[k][2]; } fertig = false; break; }
      }
      this.mundZiel = ziel;
      if (fertig) { this.planBeenden(); }
    } else if (this.analyser) {
      this.analyser.getFloatTimeDomainData(this.puffer);
      var q = 0;
      for (var i = 0; i < this.puffer.length; i++) { q += this.puffer[i] * this.puffer[i]; }
      var rms = Math.sqrt(q / this.puffer.length);
      var k2 = kontrast(pegelZuMund(rms), this.spitze, schritt);
      this.spitze = k2.spitze;
      this.mundZiel = k2.z;
      if (rms > 0.02) { this.klangMessen(schritt); }           // Klangfarbe nur, wenn gesprochen wird
    } else {
      this.mundZiel = 0;
    }
    this.mund = huelle(this.mund, this.mundZiel, schritt);
    this.formSeit += schritt;                                    // Form höchstens alle 90 ms wechseln (kein Flackern)
    if (this.zielForm !== this.form && this.formSeit >= 90) { this.form = this.zielForm; this.formSeit = 0; }
    if (t > this.naechstesBlinzeln) {
      this.blinzelBis = t + 130;
      this.naechstesBlinzeln = t + 3000 + Math.random() * 3000;
    }
    this.seite += ((this.z === 'denkt' ? 1 : 0) - this.seite) * 0.08;
    this.lehnen += ((this.z === 'hoert' ? 1 : 0) - this.lehnen) * 0.06;
    if (!this.sichtbar) { return; }            // Zustand läuft weiter (Sprechplan endet), gezeichnet wird nur sichtbar

    var W = this.cfg.breite, H = this.cfg.hoehe, ctx = this.ctx;
    var atmen = 1 + 0.006 * Math.sin(t / 4000 * 2 * Math.PI);
    var s = 1.015 * atmen * (1 + 0.02 * this.lehnen);          // 1,5 % größer: keine leeren Ecken beim Wiegen
    var dreh = 0.006 * Math.sin(t / 7000 * 2 * Math.PI);
    ctx.save();
    ctx.clearRect(0, 0, W, H);
    ctx.translate(W / 2, H); ctx.rotate(dreh); ctx.scale(s, s); ctx.translate(-W / 2, -H);
    ctx.drawImage(this.b.basis, 0, 0, W, H);
    this.zeichneMund();
    this.zeichneAugen(t);
    ctx.restore();
  };

  Figur.prototype.ausschnitt = function (bild, r, alpha) {
    var ctx = this.ctx;
    ctx.globalAlpha = alpha;
    if (this.cfg.ausschnitte) { ctx.drawImage(bild, r.x, r.y, r.w, r.h); }      // RGBA-Ausschnitt mit weichem Rand
    else { ctx.drawImage(bild, r.x, r.y, r.w, r.h, r.x, r.y, r.w, r.h); }       // ganzes Bild, nur Rechteck
    ctx.globalAlpha = 1;
  };

  Figur.prototype.zeichneMund = function () {
    var r = this.cfg.mund, b = this.b, ctx = this.ctx;
    var formReihe = this.form !== 'a' ? this.formBilder[this.form] : null;
    if (formReihe && formReihe.length) {                      // gerundet/breit: eigene, flachere Reihe (max. aaa 55)
      var f = stufe(this.mund, formReihe.length, this.formStufe);
      this.formStufe = f;
      this.stufeAlt = Math.round(this.mund * MAX_OEFFNUNG * this.mundBilder.length);   // nahtloser Rückweg zu 'a'
      if (f > 0) { this.ausschnitt(formReihe[f - 1], r, 1); }
    } else if (this.mundBilder.length >= 2) {                 // Daumenkino: genau eine Stufe, voll deckend
      var s = stufe(this.mund * MAX_OEFFNUNG, this.mundBilder.length, this.stufeAlt);
      this.stufeAlt = s;
      this.formStufe = Math.round(this.mund * 3);
      if (s > 0) { this.ausschnitt(this.mundBilder[s - 1], r, 1); }
    } else if (this.mund > 0.03) {
      // Notlösung: untere Hälfte des Mundbereichs nach unten dehnen, dunkle Mundöffnung dazwischen
      var halb = Math.round(r.h / 2), zug = this.mund * r.h * 0.18;
      ctx.drawImage(b.basis, r.x, r.y + halb, r.w, r.h - halb, r.x, r.y + halb, r.w, r.h - halb + zug);
      ctx.fillStyle = 'rgba(45,18,12,0.85)';
      ctx.beginPath();
      ctx.ellipse(r.x + r.w / 2, r.y + halb + zug / 2, r.w * 0.16, Math.max(1, zug / 2), 0, 0, 2 * Math.PI);
      ctx.fill();
    }
  };

  Figur.prototype.zeichneAugen = function (t) {
    var r = this.cfg.augen, b = this.b;
    if (b.seite && this.seite > 0.01) { this.ausschnitt(b.seite, r, this.seite); }
    if (b.augen_zu && t < this.blinzelBis) { this.ausschnitt(b.augen_zu, r, 1); }
  };

  Figur.prototype.zustand = function (z) { this.z = z; };
  Figur.prototype.spricht = function () { return !!(this.plan || this.analyser); };

  Figur.prototype.sprichText = function (text, msProZeichen) {
    var self = this;
    this.stumm();
    this.plan = mundPlan(text, msProZeichen);
    this.planStart = performance.now();
    this.z = 'spricht';
    return new Promise(function (ok) { self.planEnde = ok; });
  };

  Figur.prototype.planBeenden = function () {
    var ok = this.planEnde;
    this.plan = null; this.planEnde = null;
    if (this.z === 'spricht') { this.z = 'wartet'; }
    if (ok) { ok(); }
  };

  Figur.prototype.sprichAudio = function (node) {
    this.stumm();
    var a = node.context.createAnalyser();
    a.fftSize = 1024;
    node.connect(a);
    this.analyser = a; this.puffer = new Float32Array(a.fftSize);
    this.freq = new Float32Array(a.frequencyBinCount); this.rate = node.context.sampleRate;
    this.z = 'spricht';
  };

  // Klangschwerpunkt 250–4000 Hz (geglättet ~80 ms) -> z-Wert gegenüber der gelernten Stimme -> Zielform
  Figur.prototype.klangMessen = function (schritt) {
    this.analyser.getFloatFrequencyData(this.freq);              // dB je Frequenzband
    var hzJeBand = this.rate / 2 / this.freq.length, summe = 0, gewicht = 0;
    var von = Math.ceil(250 / hzJeBand), bis = Math.min(this.freq.length - 1, Math.floor(4000 / hzJeBand));
    for (var i = von; i <= bis; i++) {
      var betrag = Math.pow(10, this.freq[i] / 20);
      summe += betrag * i * hzJeBand; gewicht += betrag;
    }
    if (gewicht <= 0 || !isFinite(summe / gewicht)) { return; }
    this.klang += (summe / gewicht - this.klang) * (1 - Math.exp(-schritt / 80));
    this.stat = klangStat(this.stat, this.klang, schritt);
    this.zielForm = klangForm(klangZ(this.stat, this.klang), this.zielForm);
  };

  Figur.prototype.stumm = function () {
    if (this.plan) { this.planBeenden(); }
    if (this.analyser) { try { this.analyser.disconnect(); } catch (e) { /* schon getrennt */ } this.analyser = null; }
    if (this.z === 'spricht') { this.z = 'wartet'; }
    this.zielForm = 'a';
  };

  var Ipi = { erzeuge: erzeuge, mundPlan: mundPlan, stufe: stufe, huelle: huelle, pegelZuMund: pegelZuMund,
              kontrast: kontrast, klangForm: klangForm, klangStat: klangStat, klangZ: klangZ,
              ANSTIEG_MS: ANSTIEG_MS, ABFALL_MS: ABFALL_MS, MAX_OEFFNUNG: MAX_OEFFNUNG };
  if (typeof module !== 'undefined' && module.exports) { module.exports = Ipi; } else { root.Ipi = Ipi; }
})(this);
