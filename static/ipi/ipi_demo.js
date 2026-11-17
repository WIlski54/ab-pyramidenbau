/* ipi_demo.js – Seite „Ipi live“ (Lehrkraft).
 *
 * Zwei Verfahren:
 *  Kette:    Aufnahme (MediaRecorder) -> Socket 'ipi_demo_frage' {…, nr} -> Server (erkennen, denken, je Satz sprechen)
 *            -> 'ipi_demo_ton' werden der Reihe nach über Web Audio gespielt; Ipis Mund folgt der Lautstärke.
 *            Jede Frage hat eine Nummer (frageNr). Server-Ereignisse mit anderer Nummer sind Nachzügler einer
 *            abgebrochenen Frage und werden verworfen. 'ipi_demo_stopp' sagt dem Server, dass er aufhören soll.
 *  Echtzeit: kurzlebiger Schlüssel von /lehrer/ipi/echtzeit -> WebRTC direkt mit OpenAI Realtime.
 * Zwei Gesprächsarten:
 *  Freihändig: Mikrofon bleibt an, solange das Gespräch läuft. Kette: Sprechpausen-Erkennung hier im Browser
 *            (Pegel gegen Grundrauschen, Unterbrechen durch Reinreden); Echtzeit: OpenAI erkennt die Pausen
 *            (server_vad) und lässt sich selbst unterbrechen.
 *  Sprechknopf: antippen = Aufnahme an, nochmal antippen = senden.
 * Zustände: bereit | hoert (Mikro an, noch keine Sprache) | nimmt (Sprache erkannt, Aufnahme läuft)
 *           | wartet (Server/Modell arbeitet) | spricht (Ipi spricht)
 */
(function () {
  'use strict';

  /* ================= Grundlagen ================= */
  var $ = function (id) { return document.getElementById(id); };
  var socket = io();
  var knopf = $('sprechen'), statusEl = $('status'), zeitenEl = $('zeiten'), untertitel = $('untertitel');
  var pegelEl = $('pegel'), pegelBalken = $('pegel-balken'), pegelMarke = $('pegel-schwelle');
  var figur = null, ctx = null, ausgang = null, stream = null;
  var zustand = 'bereit';            // bereit | hoert | nimmt | wartet | spricht
  var gespraech = false;             // freihändiges Gespräch läuft
  var laufNr = 0;                    // steigt bei jedem Stopp/Wechsel: späte Rückmeldungen alter Abläufe zählen nicht
  var frageNr = 0;                   // Nummer der aktuellen Kette-Frage
  var t0 = 0;
  var autoStopp = null;              // Sprechknopf: Aufnahme endet spätestens nach 60 s
  var MIN_BYTES = 2000, MAX_BYTES = 1500000, MAX_MS = 60000;   // wie MIN_AUDIO/MAX_AUDIO in ipi_demo.py
  var FEHLER = {
    verboten: 'Nur für die Lehrkraft.', kurz: 'Das war zu kurz – länger auf dem Knopf sprechen.', lang: 'Zu lang (max. 1 Minute).',
    ki_aus: 'Die KI ist im Dashboard ausgeschaltet.', limit: 'Tageslimit erreicht.', aus: 'Dieser Baustein ist nicht eingerichtet.',
    schluessel: 'Der Anbieter hat den Schlüssel abgelehnt.', netz: 'Keine Verbindung zum Dienst.', dienst: 'Der Dienst meldet einen Fehler.',
    leer: 'Ich habe nichts verstanden – bitte noch einmal.', ungueltig: 'Ungültige Einstellung.',
    zeit: 'Zeitüberschreitung beim Verbinden.', mikro: 'Kein Mikrofon-Zugriff (https nötig, Erlaubnis geben).'
  };
  var ENDGUELTIG = { verboten: 1, ki_aus: 1, limit: 1, aus: 1, schluessel: 1 };   // beendet ein freihändiges Gespräch
  var TEXT = {
    bereitFrei: 'Bereit. „Gespräch starten“ antippen und einfach losreden – nach einer kurzen Pause antwortet Ipi.',
    bereitKnopf: 'Bereit. Knopf antippen, Frage stellen, nochmal antippen.',
    hoert: 'Ich höre zu … einfach losreden.',
    nimmt: 'Ich höre zu … (kurze Pause = Ipi antwortet)',
    knopfNimmt: 'Ich höre zu … zum Senden nochmal antippen.',
    spricht: 'Ipi spricht – zum Unterbrechen einfach reden.'
  };
  function nichts() {}

  Ipi.erzeuge($('ipi'), window.IPI_BASIS).then(function (f) {
    figur = f;
    if (fernQuelle) { figur.sprichAudio(fernQuelle); }       // Echtzeit lief schon, bevor die Figur geladen war
    setze(zustand);
  }).catch(nichts);

  function status(text, fehler) { statusEl.textContent = text || ''; statusEl.classList.toggle('fehler', !!fehler); }
  function modus() { return document.querySelector('input[name="modus"]:checked').value; }
  function freihaendig() { return document.querySelector('input[name="art"]:checked').value === 'freihaendig'; }
  function pauseMs() { return Math.round((parseFloat($('pause').value) || 1.2) * 1000); }
  function laut() { return $('umgebung').value === 'laut'; }
  function bereitText() { return freihaendig() ? TEXT.bereitFrei : TEXT.bereitKnopf; }
  function zeileBauen(wer, text) {
    var p = document.createElement('p'), w = document.createElement('span');
    w.className = 'wer'; w.textContent = wer; p.appendChild(w); p.appendChild(document.createTextNode(text));
    return p;
  }
  function zeile(wer, text) {
    var p = zeileBauen(wer, text);
    untertitel.appendChild(p); untertitel.scrollTop = untertitel.scrollHeight; return p;
  }
  function mundAus() { if (figur && !fernQuelle) { figur.stumm(); } }   // Echtzeit: Mund hängt fest am Fernton

  function knopfText() {
    var frei = freihaendig();
    knopf.classList.toggle('nimmt', zustand === 'nimmt');
    knopf.classList.toggle('laeuft', frei && gespraech && zustand !== 'nimmt');
    if (frei) {                                   // freihändig: Knopf startet/beendet nur – nie gesperrt
      knopf.disabled = false;
      knopf.textContent = gespraech ? '⏹ Gespräch beenden' : '▶ Gespräch starten';
    } else {
      knopf.disabled = zustand === 'wartet' || zustand === 'spricht';
      knopf.textContent = zustand === 'nimmt' ? '⏹ Fertig – Ipi antwortet' : zustand === 'bereit' ? '🎤 Antippen und fragen'
        : zustand === 'wartet' ? '… Ipi überlegt' : zustand === 'spricht' ? '🔊 Ipi spricht' : '🎤 Antippen und fragen';
    }
    pegelEl.hidden = !(gespraech || zustand === 'nimmt');
  }
  function setze(z) {
    zustand = z;
    knopfText();
    if (!figur) { return; }
    if (z === 'hoert' || z === 'nimmt') { figur.zustand('hoert'); }
    else if (z === 'wartet') { figur.zustand('denkt'); }
    else if (z === 'bereit') { figur.zustand('wartet'); }
    else if (z === 'spricht') { figur.zustand('spricht'); }            // Mund: über sprichAudio
  }

  /* ================= Audio, Mikrofon, Pegel ================= */
  var analyser = null, pegelQuelle = null, pegelStream = null, pegelPuffer = null, pegelTimer = null, pegel = 0;

  function lebt(s) {
    return !!s && s.getAudioTracks().some(function (t) { return t.readyState === 'live'; });
  }

  function audioStart() {                 // Safari: AudioContext und Mikrofon nur nach einer Berührung
    try {
      if (!ctx) {
        ctx = new (window.AudioContext || window.webkitAudioContext)();
        ausgang = ctx.createGain(); ausgang.connect(ctx.destination);
      }
      if (ctx.state !== 'running' && ctx.resume) {         // auch iOS-Zustand 'interrupted'
        var r = ctx.resume(); if (r && r.catch) { r.catch(nichts); }
      }
    } catch (e) { return Promise.reject(e); }
    if (lebt(stream)) { pegelAnschliessen(stream); return Promise.resolve(stream); }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { return Promise.reject(new Error('mikro')); }
    return navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } })
      .then(function (s) { stream = s; pegelAnschliessen(s); return s; });
  }

  function pegelAnschliessen(s) {         // Analyser nur zum Messen – NICHT an die Lautsprecher angeschlossen
    if (pegelStream === s && analyser) { return; }
    if (pegelQuelle) { try { pegelQuelle.disconnect(); } catch (e) { /* schon getrennt */ } }
    pegelQuelle = ctx.createMediaStreamSource(s);
    analyser = ctx.createAnalyser(); analyser.fftSize = 1024;
    pegelQuelle.connect(analyser);
    pegelStream = s;
    pegelPuffer = analyser.getFloatTimeDomainData ? new Float32Array(analyser.fftSize) : new Uint8Array(analyser.fftSize);
    if (!pegelTimer) { pegelTimer = setInterval(takt, 50); }    // läuft ab dem ersten Mikrofon dauerhaft (20×/s, billig)
  }

  function pegelMessen() {                // Effektivwert (RMS) 0..1
    if (!analyser) { return 0; }
    var q = 0, i, v;
    if (analyser.getFloatTimeDomainData) {
      analyser.getFloatTimeDomainData(pegelPuffer);
      for (i = 0; i < pegelPuffer.length; i++) { q += pegelPuffer[i] * pegelPuffer[i]; }
    } else {
      analyser.getByteTimeDomainData(pegelPuffer);
      for (i = 0; i < pegelPuffer.length; i++) { v = (pegelPuffer[i] - 128) / 128; q += v * v; }
    }
    return Math.sqrt(q / pegelPuffer.length);
  }

  function skala(x) { return Math.min(1, Math.sqrt(Math.max(0, x) / 0.25)); }   // Anzeige: leise Pegel gut sichtbar

  function takt() {                       // alle 50 ms: Pegel anzeigen und (Kette, freihändig) Sprache erkennen
    pegel = pegelMessen();
    if (!pegelEl.hidden) {
      pegelBalken.style.width = (skala(pegel) * 100).toFixed(1) + '%';
      var marke = modus() === 'kette' && gespraech;
      pegelMarke.hidden = !marke;
      if (marke) { pegelMarke.style.left = (skala(schwelle()) * 100).toFixed(1) + '%'; }
    }
    if (modus() === 'kette' && gespraech) { erkennerTakt(performance.now()); }
  }

  /* ================= Kette: Aufnahme ================= */
  var rec = null;                         // {r: MediaRecorder, teile, start, verwerfen}

  function recorderStart(s, beiStopp) {
    var typ = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/webm'].filter(function (t) {
      return window.MediaRecorder && MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(t); })[0];
    var opt = { audioBitsPerSecond: 32000 }, r;
    if (typ) { opt.mimeType = typ; }
    try { r = new MediaRecorder(s, opt); } catch (e) { r = new MediaRecorder(s); }
    var a = { r: r, teile: [], start: performance.now(), verwerfen: false };
    r.ondataavailable = function (e) { if (e.data && e.data.size) { a.teile.push(e.data); } };
    r.onstop = function () {
      if (rec === a) { rec = null; }
      if (!a.verwerfen && beiStopp) { beiStopp(new Blob(a.teile, { type: r.mimeType || typ || 'audio/webm' })); }
    };
    r.onerror = function () {
      if (a.verwerfen) { return; }
      a.verwerfen = true;
      if (rec === a) { rec = null; zurueck('Die Aufnahme ist fehlgeschlagen.', true); }
    };
    r.start();
    rec = a;
    return a;
  }

  function recorderVerwerfen() {
    var a = rec; rec = null;
    if (!a) { return; }
    a.verwerfen = true;
    try { if (a.r.state !== 'inactive') { a.r.stop(); } } catch (e) { /* schon gestoppt */ }
  }

  function recorderStoppen() {            // stoppen und senden (onstop -> senden)
    var a = rec;
    if (!a) { return false; }
    try { a.r.stop(); return true; } catch (e) { rec = null; return false; }
  }

  /* ================= Kette: Senden, Antwort abspielen ================= */
  var naechste = 0, kette = Promise.resolve(), ersterTon = false, endeTimer = null, quellen = [], wachhund = null;

  function senden(blob) {
    if (!blob || blob.size < MIN_BYTES) {                     // wie der Server: darunter wurde nichts gesagt
      zurueck(gespraech ? 'Das war zu kurz oder zu leise – ich höre weiter zu.' : FEHLER.kurz, true); return;
    }
    if (blob.size > MAX_BYTES) { zurueck(FEHLER.lang, true); return; }
    frageNr++;
    var nr = frageNr;
    setze('wartet'); status('Ipi überlegt …'); t0 = performance.now(); ersterTon = false; zeitenEl.textContent = '';
    wachhundStart();
    blob.arrayBuffer().then(function (buf) {
      if (nr !== frageNr) { return; }
      socket.emit('ipi_demo_frage', { audio: buf, mime: blob.type, stt: $('stt').value, tts: $('tts').value,
                                      stimme: $('stimme').value, nr: nr }, function (res) {
        if (nr !== frageNr || (res && res.ok)) { return; }
        var f = res && res.fehler;
        if (ENDGUELTIG[f]) { gespraech = false; }
        zurueck(f === 'kurz' && gespraech ? 'Das war zu kurz oder zu leise – ich höre weiter zu.'
          : FEHLER[f] || 'Das hat nicht geklappt.', true);
      });
    }).catch(function () { if (nr === frageNr) { zurueck('Die Aufnahme konnte nicht gelesen werden.', true); } });
  }

  function wachhundStart(ms) {            // Kette: ohne Antwort vom Server nicht ewig warten
    var nr = frageNr;
    clearTimeout(wachhund);
    wachhund = setTimeout(function () {
      if (nr !== frageNr || (zustand !== 'wartet' && zustand !== 'spricht')) { return; }
      if (socket.connected) { socket.emit('ipi_demo_stopp', { frage: nr }); }
      frageNr++;
      zurueck('Keine Antwort vom Server – bitte noch einmal fragen.', true);
    }, ms || 60000);
  }
  function wachhundStopp() { clearTimeout(wachhund); wachhund = null; }

  function wiedergabeStopp() {
    clearTimeout(endeTimer); endeTimer = null;
    quellen.forEach(function (q) { try { q.onended = null; q.stop(); } catch (e) { /* lief noch nicht */ } });
    quellen = []; naechste = 0; kette = Promise.resolve(); ersterTon = false;
    mundAus();
  }

  function zurueck(text, fehler) {        // Kette: nach Antwort/Fehler zurück zum Zuhören (Gespräch) oder 'bereit'
    clearTimeout(autoStopp);
    wachhundStopp(); wiedergabeStopp();
    if (gespraech && modus() === 'kette') { hoeren(text, fehler); return; }
    recorderVerwerfen();
    setze('bereit'); status(text || 'Bereit für die nächste Frage.', fehler);
  }

  function endePlanen(text, fehler) {     // erst zu Ende spielen, was schon in der Warteschlange ist, dann zurück
    var nr = frageNr;
    wachhundStart(90000);                 // Sicherung, falls die Tonkette hängt
    kette.then(function () {
      if (nr !== frageNr) { return; }
      clearTimeout(endeTimer);
      var rest = ctx ? Math.max(0, (naechste - ctx.currentTime) * 1000) : 0;
      endeTimer = setTimeout(function () {
        if (nr !== frageNr || (zustand !== 'wartet' && zustand !== 'spricht')) { return; }
        zurueck(text || null, fehler);
      }, rest + 250);
    });
  }

  socket.on('ipi_demo_text', function (d) { if (d && d.frage === frageNr) { zeile('Du:', d.text); } });
  socket.on('ipi_demo_ton', function (d) {
    if (!d || d.frage !== frageNr || !ctx) { return; }
    var nr = d.frage, absatz = zeile('Ipi:', d.text);
    wachhundStart();
    if (ctx.state !== 'running' && ctx.resume) { var r = ctx.resume(); if (r && r.catch) { r.catch(nichts); } }
    kette = kette.then(function () {
      if (nr !== frageNr) { return null; }
      return ctx.decodeAudioData(d.audio.slice ? d.audio.slice(0) : d.audio);
    }).then(function (puffer) {
      if (!puffer || nr !== frageNr) { return; }
      var q = ctx.createBufferSource(); q.buffer = puffer; q.connect(ausgang);
      q.onended = function () { var i = quellen.indexOf(q); if (i >= 0) { quellen.splice(i, 1); } };
      naechste = Math.max(naechste, ctx.currentTime + 0.05);
      q.start(naechste); naechste += puffer.duration;
      quellen.push(q);
      if (!ersterTon) {
        ersterTon = true; setze('spricht');
        if (figur) { figur.sprichAudio(ausgang); }
        status((gespraech ? TEXT.spricht : 'Ipi spricht') + ' · erster Ton nach ' +
          ((performance.now() - t0) / 1000).toFixed(1) + ' s');
      }
      absatz.classList.add('gespielt');
    }).catch(function () { if (nr === frageNr) { status('Ton konnte nicht abgespielt werden.', true); } });
  });
  socket.on('ipi_demo_fertig', function (d) {
    if (!d || d.frage !== frageNr) { return; }
    var z = d.zeiten || {};
    zeitenEl.textContent = 'Server: erkannt ' + z.erkennen + ' ms · erster Satz ' + z.erster_satz + ' ms · erster Ton ' +
      z.erster_ton + ' ms · gesamt ' + z.gesamt + ' ms';
    if (typeof d.rest === 'number') { $('rest').textContent = 'Heute noch ' + d.rest + ' Fragen'; }
    if (zustand === 'wartet' || zustand === 'spricht') { endePlanen(null, false); }
  });
  socket.on('ipi_demo_fehler', function (d) {
    if (!d || d.frage !== frageNr || (zustand !== 'wartet' && zustand !== 'spricht')) { return; }
    if (ENDGUELTIG[d.grund]) { gespraech = false; }
    endePlanen(FEHLER[d.grund] || 'Fehler: ' + d.grund, true);
  });
  socket.on('disconnect', function () {
    if (modus() !== 'kette' || (zustand !== 'wartet' && zustand !== 'spricht')) { return; }
    frageNr++;
    zurueck('Verbindung unterbrochen – bitte noch einmal fragen.', true);
  });

  /* ================= Kette: Sprechknopf ================= */
  function ketteDruecken() {
    if (zustand === 'bereit') {
      var lauf = laufNr;
      setze('nimmt'); status('Mikrofon wird eingeschaltet …');       // sofort: kein zweiter Recorder durch Doppeltippen
      audioStart().then(function (s) {
        if (lauf !== laufNr || zustand !== 'nimmt' || rec) { return; }
        recorderStart(s, senden);
        clearTimeout(autoStopp);
        autoStopp = setTimeout(function () { if (lauf === laufNr && zustand === 'nimmt' && rec) { knopfStopp(); } }, MAX_MS);
        status(TEXT.knopfNimmt);
      }).catch(function () {
        if (lauf !== laufNr) { return; }
        recorderVerwerfen(); setze('bereit'); status(FEHLER.mikro, true);
      });
    } else if (zustand === 'nimmt' && rec) {
      knopfStopp();
    }
  }
  function knopfStopp() {
    clearTimeout(autoStopp);
    setze('wartet'); status('Ipi überlegt …');
    wachhundStart();                      // falls der Recorder nie 'stop' meldet
    if (!recorderStoppen()) { zurueck('Die Aufnahme ist fehlgeschlagen.', true); }
  }

  /* ================= Kette: freihändig (Sprechpausen-Erkennung im Browser) ================= */
  var boden = 0.01;                       // geschätztes Grundrauschen (RMS)
  var ueberSeit = 0, stilleSeit = 0, sprachStart = 0, reinSeit = 0;

  function schwelle() { return laut() ? Math.max(0.05, boden * 4) : Math.max(0.02, boden * 3); }

  function hoeren(text, fehler) {         // Mikrofon scharf: Recorder läuft schon, damit der Satzanfang nicht fehlt
    recorderVerwerfen();
    ueberSeit = stilleSeit = reinSeit = 0;
    if (!lebt(stream)) { gespraech = false; setze('bereit'); status(FEHLER.mikro, true); return; }
    try { recorderStart(stream, senden); } catch (e) {
      gespraech = false; setze('bereit'); status('Aufnahme nicht möglich.', true); return;
    }
    setze('hoert'); status(text || TEXT.hoert, fehler);
  }

  function vorlaufErneuern() {            // neue Vorlauf-Aufnahme, Status bleibt stehen
    if (!lebt(stream)) { hoeren(); return; }
    recorderVerwerfen();
    try { recorderStart(stream, senden); } catch (e) { hoeren(); }
  }

  function erkennerTakt(jetzt) {
    var thr = schwelle();
    if (zustand === 'hoert') {
      if (pegel > thr) {
        if (!ueberSeit) { ueberSeit = jetzt; }
        if (jetzt - ueberSeit >= 150) {                      // Sprache beginnt
          if (!rec) { try { recorderStart(stream, senden); } catch (e) { hoeren('Aufnahme nicht möglich.', true); return; } }
          sprachStart = ueberSeit; stilleSeit = 0;
          setze('nimmt'); status(TEXT.nimmt);
        }
      } else {
        ueberSeit = 0;
        boden += (pegel - boden) * (pegel < boden ? 0.1 : 0.01);  // runter schnell, rauf langsam
        boden = Math.min(0.1, Math.max(0.0005, boden));
        if (!rec || jetzt - rec.start > 20000) { vorlaufErneuern(); }   // Vorlauf-Aufnahme klein halten
      }
    } else if (zustand === 'nimmt') {
      if (pegel < 0.7 * thr) { if (!stilleSeit) { stilleSeit = jetzt; } } else { stilleSeit = 0; }
      if (stilleSeit && jetzt - stilleSeit >= pauseMs()) {     // Pause lang genug: Satz zu Ende
        if (stilleSeit - sprachStart < 400) { hoeren(); return; }   // nur ein Geräusch – weiter zuhören
        aufnahmeEnde();
      } else if (jetzt - sprachStart >= MAX_MS) {
        aufnahmeEnde();
      }
    } else if (zustand === 'spricht') {                      // Ipi spricht: nur Reinreden erkennen
      if (pegel > Math.max(0.08, 2.5 * thr)) {
        if (!reinSeit) { reinSeit = jetzt; }
        if (jetzt - reinSeit >= 300) { unterbrechen(jetzt); }
      } else { reinSeit = 0; }
    }
  }

  function aufnahmeEnde() {
    setze('wartet'); status('Ipi überlegt …');
    wachhundStart();                      // falls der Recorder nie 'stop' meldet
    if (!recorderStoppen()) { hoeren('Die Aufnahme ist fehlgeschlagen.', true); }
  }

  function unterbrechen(jetzt) {          // Lehrkraft redet rein: Ipi verstummt, die neue Frage wird aufgenommen
    if (socket.connected) { socket.emit('ipi_demo_stopp', { frage: frageNr }); }
    wachhundStopp(); wiedergabeStopp(); frageNr++;
    recorderVerwerfen();
    try { recorderStart(stream, senden); } catch (e) { hoeren('Aufnahme nicht möglich.', true); return; }
    sprachStart = jetzt - 300; stilleSeit = 0; reinSeit = 0;
    setze('nimmt'); status(TEXT.nimmt);
  }

  /* ================= Echtzeit (WebRTC) ================= */
  var pc = null, kanal = null, spur = null, audioEl = null, fernQuelle = null, ipiZeile = null;
  var verbindet = null, verbindungNr = 0, antwortLaeuft = false, tonLaeuft = false, druckStart = 0;
  var echtWachhund = null, nachlauf = null, sendeUhr = null;

  function schicke(obj) {
    if (!kanal || kanal.readyState !== 'open') { return false; }
    try { kanal.send(JSON.stringify(obj)); return true; } catch (e) { return false; }
  }

  function fernMund(fs) {                 // Ipis Mund folgt dem Ton von OpenAI (das Audio-Element spielt ihn ab)
    if (!ctx) { return; }
    if (fernQuelle) { try { fernQuelle.disconnect(); } catch (e) { /* schon getrennt */ } }
    try { fernQuelle = ctx.createMediaStreamSource(fs); } catch (e) { fernQuelle = null; return; }
    if (figur) { figur.sprichAudio(fernQuelle); }
  }

  function echtzeitVerbinden() {
    if (pc && kanal && kanal.readyState === 'open' && spur && spur.readyState === 'live') { return Promise.resolve(); }
    if (verbindet) { return verbindet; }
    echtzeitTrennen(true);                // halb offene Reste wegräumen
    var nr = ++verbindungNr, neuPc = null, neuKanal = null, neuSpur = null, mikro = null, uhr = null;
    function aktuell() { if (nr !== verbindungNr) { throw new Error('abbruch'); } }

    var ablauf = audioStart().then(function (s) {
      aktuell(); mikro = s;
      return fetch('/lehrer/ipi/echtzeit', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ stimme: $('stimme').value, freihaendig: freihaendig(), pause_ms: pauseMs(), laut: laut() }) });
    }).then(function (r) {
      aktuell();
      return r.json().catch(function () { return { ok: false, fehler: 'dienst' }; });
    }).then(function (k) {
      aktuell();
      if (!k || !k.ok) { throw new Error((k && k.fehler) || 'dienst'); }
      neuPc = new RTCPeerConnection();
      if (!audioEl) { audioEl = new Audio(); audioEl.autoplay = true; }
      neuPc.ontrack = function (e) {
        if (nr !== verbindungNr) { return; }
        var fs = (e.streams && e.streams[0]) || new MediaStream([e.track]);
        audioEl.srcObject = fs;
        var p = audioEl.play(); if (p && p.catch) { p.catch(nichts); }
        fernMund(fs);
      };
      neuPc.onconnectionstatechange = function () {
        var st = neuPc.connectionState;
        if (neuPc === pc && (st === 'failed' || st === 'closed' || st === 'disconnected')) { echtzeitAbgerissen(); }
      };
      neuSpur = mikro.getAudioTracks()[0].clone(); neuSpur.enabled = false;
      neuPc.addTrack(neuSpur, mikro);
      neuKanal = neuPc.createDataChannel('oai-events');
      neuKanal.onmessage = function (m) {
        if (neuKanal !== kanal) { return; }
        var e; try { e = JSON.parse(m.data); } catch (x) { return; }
        ereignis(e);
      };
      return neuPc.createOffer().then(function (o) { return neuPc.setLocalDescription(o); }).then(function () {
        aktuell();
        return fetch('https://api.openai.com/v1/realtime/calls', { method: 'POST', body: neuPc.localDescription.sdp,
          headers: { Authorization: 'Bearer ' + k.schluessel, 'Content-Type': 'application/sdp' } });
      }).then(function (r) { aktuell(); if (!r.ok) { throw new Error('netz'); } return r.text(); })
        .then(function (sdp) { aktuell(); return neuPc.setRemoteDescription({ type: 'answer', sdp: sdp }); })
        .then(function () {
          return new Promise(function (ok, nein) {        // Datenkanal: höchstens 15 s warten
            var t = setTimeout(function () { nein(new Error('zeit')); }, 15000);
            neuKanal.onclose = function () {
              clearTimeout(t);
              if (neuKanal === kanal) { echtzeitAbgerissen(); } else { nein(new Error('netz')); }
            };
            if (neuKanal.readyState === 'open') { clearTimeout(t); ok(); } else { neuKanal.onopen = function () { clearTimeout(t); ok(); }; }
          });
        });
    }).then(function () {
      aktuell();
      pc = neuPc; kanal = neuKanal; spur = neuSpur;       // erst jetzt übernehmen
    });
    ablauf.catch(function () {            // nicht übernommene Verbindung aufräumen
      if (neuPc && neuPc !== pc) { try { neuPc.close(); } catch (e) { /* schon zu */ } }
      if (neuSpur && neuSpur !== spur) { try { neuSpur.stop(); } catch (e) { /* schon aus */ } }
    });
    var zeit = new Promise(function (ok, nein) { uhr = setTimeout(function () { nein(new Error('zeit')); }, 25000); });
    verbindet = Promise.race([ablauf, zeit]).then(function () {
      clearTimeout(uhr);
      if (nr === verbindungNr) { verbindet = null; }
    }, function (e) {
      clearTimeout(uhr);
      if (nr === verbindungNr) { verbindungNr++; verbindet = null; }   // hängenden Ablauf abhängen
      throw e;
    });
    return verbindet;
  }

  function verbindungsFehler(e) {
    var m = (e && e.message) || '';
    if (m === 'abbruch') { return; }
    if (e && (e.name === 'NotAllowedError' || e.name === 'NotFoundError' || e.name === 'SecurityError')) { m = 'mikro'; }
    status(FEHLER[m] || 'Echtzeit-Verbindung fehlgeschlagen.', true);
  }

  function echtzeitTrennen(still) {       // still: nur Verbindung schließen, Bedienzustand nicht anfassen
    verbindungNr++; verbindet = null;
    var altPc = pc, altSpur = spur;
    pc = kanal = spur = null;
    try { if (altPc) { altPc.close(); } } catch (e) { /* schon zu */ }
    try { if (altSpur) { altSpur.stop(); } } catch (e) { /* schon aus */ }
    if (audioEl) { audioEl.srcObject = null; }
    if (fernQuelle) { try { fernQuelle.disconnect(); } catch (e) { /* schon getrennt */ } fernQuelle = null; if (figur) { figur.stumm(); } }
    antwortLaeuft = tonLaeuft = false; ipiZeile = null;
    echtWachhundStopp(); clearTimeout(nachlauf);
    if (!still && modus() === 'echtzeit') {
      clearTimeout(sendeUhr); clearTimeout(autoStopp);
      gespraech = false; laufNr++; setze('bereit');
    }
  }

  function echtzeitAbgerissen() {
    echtzeitTrennen();
    status('Echtzeit-Verbindung getrennt – nächster Start verbindet neu.', true);
  }

  function echtWachhundStart() {          // Echtzeit: 30 s nach Sprechende ohne Antwort -> zurück
    clearTimeout(echtWachhund);
    var lauf = laufNr;
    echtWachhund = setTimeout(function () {
      if (lauf === laufNr && zustand === 'wartet') { echtZurueck('Keine Antwort von Ipi – bitte noch einmal.', true); }
    }, 30000);
  }
  function echtWachhundStopp() { clearTimeout(echtWachhund); echtWachhund = null; }

  function echtZurueck(text, fehler) {
    echtWachhundStopp(); clearTimeout(nachlauf); ipiZeile = null;
    if (gespraech) { setze('hoert'); status(text || TEXT.hoert, fehler); return; }
    if (spur) { spur.enabled = false; }
    setze('bereit'); status(text || 'Bereit für die nächste Frage.', fehler);
  }

  function echtSpricht() {                 // Ipi beginnt zu sprechen (Untertitel oder Ton – was zuerst kommt)
    if (zustand === 'nimmt' || zustand === 'spricht' || (!gespraech && freihaendig())) { return; }
    echtWachhundStopp();
    setze('spricht');
    status((gespraech ? TEXT.spricht : 'Ipi spricht') + ' · erste Antwort nach ' +
      ((performance.now() - t0) / 1000).toFixed(1) + ' s');
    clearTimeout(nachlauf);               // Sicherung, falls weder 'stopped' noch 'response.done' kommt
    nachlauf = setTimeout(function () { if (zustand === 'spricht') { echtZurueck(); } }, 120000);
  }

  function ereignis(e) {
    var t = e.type || '';
    if (t === 'response.created') {
      antwortLaeuft = true;
      if (zustand === 'wartet') { echtWachhundStart(); }   // Antwort kommt – Wartezeit neu beginnen
    } else if (t === 'input_audio_buffer.speech_started') {
      if (!gespraech) { return; }
      clearTimeout(nachlauf);
      if (ipiZeile) { ipiZeile.classList.add('unterbrochen'); ipiZeile = null; }   // OpenAI bricht Ipi selbst ab
      setze('nimmt'); status(TEXT.nimmt);
    } else if (t === 'input_audio_buffer.speech_stopped') {
      if (!gespraech) { return; }
      t0 = performance.now();
      setze('wartet'); status('Ipi überlegt …'); echtWachhundStart();
    } else if (t === 'conversation.item.input_audio_transcription.completed') {
      var p = zeileBauen('Du:', e.transcript || '');
      if (ipiZeile && ipiZeile.parentNode === untertitel) { untertitel.insertBefore(p, ipiZeile); }
      else { untertitel.appendChild(p); }
      untertitel.scrollTop = untertitel.scrollHeight;
    } else if (t === 'response.output_audio_transcript.delta' || t === 'response.audio_transcript.delta') {
      if (!ipiZeile) { ipiZeile = zeile('Ipi:', ''); }
      echtSpricht();
      ipiZeile.appendChild(document.createTextNode(e.delta || ''));
      untertitel.scrollTop = untertitel.scrollHeight;
    } else if (t === 'output_audio_buffer.started') {
      tonLaeuft = true;
      echtSpricht();
    } else if (t === 'output_audio_buffer.stopped' || t === 'output_audio_buffer.cleared') {
      tonLaeuft = false;
      if (zustand === 'spricht') { echtZurueck(); }
    } else if (t === 'response.done') {
      antwortLaeuft = false;
      echtWachhundStopp();
      var st = e.response && e.response.status;
      if (zustand === 'wartet' || zustand === 'spricht') {
        if (!ipiZeile || (st && st !== 'completed')) { echtZurueck(); }   // ohne Ton (oder abgebrochen): sofort zurück
        else {                            // Ton läuft noch – Sicherung, falls 'stopped' nie kommt
          clearTimeout(nachlauf);
          nachlauf = setTimeout(function () { if (zustand === 'spricht') { echtZurueck(); } }, 30000);
        }
      }
    } else if (t === 'error') {
      var f = e.error || {};
      if (f.code === 'response_cancel_not_active') { return; }
      if (!gespraech) {                   // Sprechknopf: Mikrofon aus, zurück auf 'bereit'
        if (spur) { spur.enabled = false; }
        clearTimeout(sendeUhr); clearTimeout(autoStopp);
        if (zustand !== 'spricht') { setze('bereit'); }
      } else if (zustand === 'wartet') {  // freihändig: Gespräch läuft weiter
        echtWachhundStopp(); setze('hoert');
      }
      status('Echtzeit-Fehler: ' + (f.message || 'unbekannt'), true);
    }
  }

  function echtzeitDruecken() {           // Sprechknopf
    if (zustand === 'bereit') {
      var lauf = ++laufNr;
      setze('wartet'); status('Verbinde …');
      echtzeitVerbinden().then(function () {
        if (lauf !== laufNr) { return; }
        if (!spur || !schicke({ type: 'input_audio_buffer.clear' })) { throw new Error('netz'); }
        spur.enabled = true; druckStart = performance.now(); ipiZeile = null;
        setze('nimmt'); status(TEXT.knopfNimmt);
        clearTimeout(autoStopp);
        autoStopp = setTimeout(function () { if (lauf === laufNr && zustand === 'nimmt') { echtzeitDruecken(); } }, MAX_MS);
      }).catch(function (e) {
        if (lauf !== laufNr) { return; }
        setze('bereit'); verbindungsFehler(e);
      });
    } else if (zustand === 'nimmt') {
      clearTimeout(autoStopp);
      if (spur) { spur.enabled = false; }
      if (performance.now() - druckStart < 500) {
        schicke({ type: 'input_audio_buffer.clear' });
        setze('bereit'); status(FEHLER.kurz, true);
        return;
      }
      var lauf2 = laufNr;
      setze('wartet'); status('Ipi überlegt …');
      clearTimeout(sendeUhr);
      sendeUhr = setTimeout(function () {   // 300 ms: letzte Tonpakete kommen noch bei OpenAI an
        if (lauf2 !== laufNr || zustand !== 'wartet') { return; }
        t0 = performance.now();
        if (!schicke({ type: 'input_audio_buffer.commit' }) || !schicke({ type: 'response.create' })) {
          echtzeitAbgerissen(); return;
        }
        echtWachhundStart();
      }, 300);
    }
  }

  /* ================= Gespräch starten / beenden ================= */
  function gespraechStarten() {
    var lauf = ++laufNr;
    gespraech = true;
    if (modus() === 'echtzeit') {
      setze('wartet'); status('Verbinde …');
      echtzeitVerbinden().then(function () {
        if (lauf !== laufNr || !gespraech) { return; }
        if (!spur || !schicke({ type: 'input_audio_buffer.clear' })) { throw new Error('netz'); }
        spur.enabled = true; ipiZeile = null;
        setze('hoert'); status(TEXT.hoert);
      }).catch(function (e) {
        if (lauf !== laufNr) { return; }
        gespraech = false; setze('bereit'); verbindungsFehler(e);
      });
    } else {
      setze('bereit'); status('Mikrofon wird eingeschaltet …');
      audioStart().then(function () {
        if (lauf !== laufNr || !gespraech) { return; }
        hoeren();
      }).catch(function () {
        if (lauf !== laufNr) { return; }
        gespraech = false; setze('bereit'); status(FEHLER.mikro, true);
      });
    }
  }

  function allesStoppen() {               // Gespräch beenden, Aufnahme verwerfen, Ipi verstummt (beide Verfahren)
    laufNr++;
    gespraech = false;
    clearTimeout(autoStopp); clearTimeout(sendeUhr);
    recorderVerwerfen();
    if (socket.connected) { socket.emit('ipi_demo_stopp', { frage: frageNr }); }
    wachhundStopp(); wiedergabeStopp(); frageNr++;
    if (spur) { spur.enabled = false; }
    if (antwortLaeuft) { schicke({ type: 'response.cancel' }); }
    if (tonLaeuft) { schicke({ type: 'output_audio_buffer.clear' }); }
    schicke({ type: 'input_audio_buffer.clear' });
    antwortLaeuft = tonLaeuft = false; ipiZeile = null;
    echtWachhundStopp(); clearTimeout(nachlauf);
    setze('bereit');
  }

  /* ================= Status vom Server ================= */
  var stimmeVorgewaehlt = false;       // einmalig: ElevenLabs bevorzugen, wenn eingerichtet (gemessen ~2 s statt ~4 s)
  function statusLaden() {
    socket.emit('ipi_demo_status', {}, function (s) {
      if (!s || !s.ok) { status(FEHLER[(s && s.fehler) || 'verboten'], true); return; }
      if (!stimmeVorgewaehlt) { stimmeVorgewaehlt = true; if (s.tts.elevenlabs) { $('tts').value = 'elevenlabs'; } }
      [['stt', s.stt], ['tts', s.tts]].forEach(function (p) {
        var sel = $(p[0]);
        Array.prototype.forEach.call(sel.options, function (o) { o.disabled = !p[1][o.value]; });
        if (sel.selectedOptions && sel.selectedOptions[0] && sel.selectedOptions[0].disabled) {
          var frei = Array.prototype.filter.call(sel.options, function (o) { return !o.disabled; })[0];
          if (frei) { sel.value = frei.value; }
        }
      });
      document.querySelector('input[value="echtzeit"]').disabled = !s.echtzeit;
      $('rest').textContent = 'Heute noch ' + s.rest + ' Fragen';
      if (zustand === 'bereit' && !gespraech) { status(s.denken ? bereitText() : FEHLER.ki_aus, !s.denken); }
    });
  }
  socket.on('connect', statusLaden);

  /* ================= Bedienung ================= */
  function ansicht() {
    $('wahl-kette').hidden = modus() !== 'kette';
    $('wahl-pause').hidden = !freihaendig();
    knopfText();
  }

  knopf.addEventListener('click', function () {
    if (freihaendig()) {
      if (gespraech) { allesStoppen(); status('Gespräch beendet.'); } else { gespraechStarten(); }
      return;
    }
    if (modus() === 'echtzeit') { echtzeitDruecken(); } else { ketteDruecken(); }
  });

  function wechsel() {                    // Modus oder Gesprächsart gewechselt: alles neu
    allesStoppen();
    echtzeitTrennen(true);                // Echtzeit-Sitzung kennt die Gesprächsart – neu verbinden
    ansicht(); statusLaden();
  }
  Array.prototype.forEach.call(document.querySelectorAll('input[name="modus"], input[name="art"]'), function (r) {
    r.addEventListener('change', wechsel);
  });

  function einstellungGeaendert() {       // Pause, Umgebung, Stimme: Echtzeit-Sitzung neu aufbauen (Kette liest sie live)
    if (!pc && !verbindet) { return; }
    var lief = modus() === 'echtzeit' && (gespraech || zustand !== 'bereit');
    echtzeitTrennen();
    if (lief) { status('Einstellung geändert – Gespräch bitte neu starten.'); }
  }
  function pauseAnzeigen() { $('pause-wert').textContent = (pauseMs() / 1000).toFixed(1).replace('.', ',') + ' s'; }
  $('pause').addEventListener('input', pauseAnzeigen);
  $('pause').addEventListener('change', einstellungGeaendert);
  $('umgebung').addEventListener('change', einstellungGeaendert);
  $('stimme').addEventListener('change', einstellungGeaendert);    // neue Stimme = neue Echtzeit-Sitzung

  $('neu').addEventListener('click', function () {
    allesStoppen();
    untertitel.textContent = ''; zeitenEl.textContent = '';
    socket.emit('ipi_demo_neu', {}); echtzeitTrennen(true); setze('bereit'); statusLaden();
  });

  pauseAnzeigen(); ansicht();
})();
