/* ipi_demo.js – Seite „Ipi live“ (Lehrkraft). Zwei Modi:
 *  Kette:    MediaRecorder -> Socket 'ipi_demo_frage' -> Server (erkennen, denken, je Satz sprechen) -> 'ipi_demo_ton'
 *            werden der Reihe nach über Web Audio abgespielt; Ipis Mund folgt der Lautstärke (Ipi.sprichAudio).
 *  Echtzeit: kurzlebiger Schlüssel von /lehrer/ipi/echtzeit -> WebRTC direkt mit OpenAI Realtime; Sprechknopf statt
 *            automatischer Erkennung (Mikrofonspur nur beim Sprechen an; dann commit + response.create).
 */
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var socket = io();
  var knopf = $('sprechen'), statusEl = $('status'), zeitenEl = $('zeiten'), untertitel = $('untertitel');
  var figur = null, ctx = null, ausgang = null, stream = null;
  var zustand = 'bereit';            // bereit | nimmt | wartet | spricht
  var FEHLER = {
    verboten: 'Nur für die Lehrkraft.', kurz: 'Das war zu kurz – länger auf dem Knopf sprechen.', lang: 'Zu lang (max. 1 Minute).',
    ki_aus: 'Die KI ist im Dashboard ausgeschaltet.', limit: 'Tageslimit erreicht.', aus: 'Dieser Baustein ist nicht eingerichtet.',
    schluessel: 'Der Anbieter hat den Schlüssel abgelehnt.', netz: 'Keine Verbindung zum Dienst.', dienst: 'Der Dienst meldet einen Fehler.',
    leer: 'Ich habe nichts verstanden – bitte noch einmal.'
  };

  Ipi.erzeuge($('ipi'), window.IPI_BASIS).then(function (f) { figur = f; }).catch(function () {});

  function status(text, fehler) { statusEl.textContent = text || ''; statusEl.classList.toggle('fehler', !!fehler); }
  function modus() { return document.querySelector('input[name="modus"]:checked').value; }
  function zeile(wer, text) {
    var p = document.createElement('p'), w = document.createElement('span');
    w.className = 'wer'; w.textContent = wer; p.appendChild(w); p.appendChild(document.createTextNode(text));
    untertitel.appendChild(p); untertitel.scrollTop = untertitel.scrollHeight; return p;
  }
  function knopfText() {
    knopf.classList.toggle('nimmt', zustand === 'nimmt');
    knopf.disabled = zustand === 'wartet' || zustand === 'spricht';
    knopf.textContent = zustand === 'nimmt' ? '⏹ Fertig – Ipi antwortet' : zustand === 'bereit' ? '🎤 Antippen und fragen'
      : zustand === 'wartet' ? '… Ipi überlegt' : '🔊 Ipi spricht';
    if (figur && zustand !== 'spricht') { figur.zustand(zustand === 'nimmt' ? 'hoert' : zustand === 'wartet' ? 'denkt' : 'wartet'); }
  }
  function setze(z) { zustand = z; knopfText(); }

  function audioStart() {                 // Safari: AudioContext und Mikrofon nur nach einer Berührung
    if (!ctx) {
      ctx = new (window.AudioContext || window.webkitAudioContext)();
      ausgang = ctx.createGain(); ausgang.connect(ctx.destination);
    }
    if (ctx.state === 'suspended') { ctx.resume(); }
    if (stream) { return Promise.resolve(stream); }
    return navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } })
      .then(function (s) { stream = s; return s; });
  }

  function statusLaden() {
    socket.emit('ipi_demo_status', {}, function (s) {
      if (!s || !s.ok) { status(FEHLER[(s && s.fehler) || 'verboten'], true); return; }
      [['stt', s.stt], ['tts', s.tts]].forEach(function (p) {
        var sel = $(p[0]);
        Array.prototype.forEach.call(sel.options, function (o) { o.disabled = !p[1][o.value]; });
        if (sel.selectedOptions[0] && sel.selectedOptions[0].disabled) {
          var frei = Array.prototype.filter.call(sel.options, function (o) { return !o.disabled; })[0];
          if (frei) { sel.value = frei.value; }
        }
      });
      document.querySelector('input[value="echtzeit"]').disabled = !s.echtzeit;
      $('rest').textContent = 'Heute noch ' + s.rest + ' Fragen';
      if (zustand === 'bereit') { status(s.denken ? 'Bereit. Knopf antippen, Frage stellen, nochmal antippen.' : FEHLER.ki_aus, !s.denken); }
    });
  }
  socket.on('connect', statusLaden);

  /* ---------------- Modus Kette ---------------- */
  var recorder = null, teile = [], t0 = 0, naechste = 0, kette = Promise.resolve(), ersterTon = false, endeTimer = null;

  function aufnahmeStart() {
    audioStart().then(function (s) {
      var typ = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/webm'].filter(function (t) {
        return window.MediaRecorder && MediaRecorder.isTypeSupported(t); })[0];
      recorder = new MediaRecorder(s, typ ? { mimeType: typ } : undefined);
      teile = [];
      recorder.ondataavailable = function (e) { if (e.data.size) { teile.push(e.data); } };
      recorder.onstop = senden;
      recorder.start();
      setze('nimmt'); status('Ich höre zu …');
    }).catch(function () { status('Kein Mikrofon-Zugriff (https nötig, Erlaubnis geben).', true); setze('bereit'); });
  }

  function senden() {
    var blob = new Blob(teile, { type: recorder.mimeType || 'audio/webm' });
    setze('wartet'); status('Ipi überlegt …'); t0 = performance.now(); ersterTon = false; zeitenEl.textContent = '';
    blob.arrayBuffer().then(function (buf) {
      socket.emit('ipi_demo_frage', { audio: buf, mime: blob.type, stt: $('stt').value, tts: $('tts').value,
                                      stimme: $('stimme').value }, function (res) {
        if (!res || !res.ok) { setze('bereit'); status(FEHLER[res && res.fehler] || 'Das hat nicht geklappt.', true); }
      });
    });
  }

  socket.on('ipi_demo_text', function (d) { zeile('Du:', d.text); });
  socket.on('ipi_demo_ton', function (d) {
    var absatz = zeile('Ipi:', d.text);
    kette = kette.then(function () {
      return ctx.decodeAudioData(d.audio.slice ? d.audio.slice(0) : d.audio);
    }).then(function (puffer) {
      var q = ctx.createBufferSource(); q.buffer = puffer; q.connect(ausgang);
      naechste = Math.max(naechste, ctx.currentTime + 0.05);
      q.start(naechste); naechste += puffer.duration;
      if (!ersterTon) {
        ersterTon = true; setze('spricht');
        if (figur) { figur.sprichAudio(ausgang); }
        status('Ipi spricht · erster Ton nach ' + ((performance.now() - t0) / 1000).toFixed(1) + ' s');
      }
      absatz.classList.add('gespielt');
    }).catch(function () { status('Ton konnte nicht abgespielt werden.', true); });
  });
  socket.on('ipi_demo_fertig', function (d) {
    var z = d.zeiten || {};
    zeitenEl.textContent = 'Server: erkannt ' + z.erkennen + ' ms · erster Satz ' + z.erster_satz + ' ms · erster Ton ' +
      z.erster_ton + ' ms · gesamt ' + z.gesamt + ' ms';
    $('rest').textContent = 'Heute noch ' + d.rest + ' Fragen';
    kette.then(function () {
      clearTimeout(endeTimer);
      endeTimer = setTimeout(function () { if (figur) { figur.stumm(); } setze('bereit'); status('Bereit für die nächste Frage.'); },
        Math.max(0, (naechste - ctx.currentTime) * 1000) + 250);
    });
  });
  socket.on('ipi_demo_fehler', function (d) { setze('bereit'); if (figur) { figur.stumm(); } status(FEHLER[d.grund] || 'Fehler: ' + d.grund, true); });

  /* ---------------- Modus Echtzeit ---------------- */
  var pc = null, kanal = null, spur = null, ipiZeile = null, audioEl = null, verbindet = null;

  function echtzeitVerbinden() {
    if (verbindet) { return verbindet; }
    verbindet = audioStart().then(function (s) {
      return fetch('/lehrer/ipi/echtzeit', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ stimme: $('stimme').value }) }).then(function (r) { return r.json(); }).then(function (k) {
        if (!k.ok) { throw new Error(k.fehler || 'dienst'); }
        pc = new RTCPeerConnection();
        audioEl = new Audio(); audioEl.autoplay = true;
        pc.ontrack = function (e) {
          audioEl.srcObject = e.streams[0];
          if (figur) { figur.sprichAudio(ctx.createMediaStreamSource(e.streams[0])); }
        };
        spur = s.getAudioTracks()[0].clone(); spur.enabled = false;
        pc.addTrack(spur, s);
        kanal = pc.createDataChannel('oai-events');
        kanal.onmessage = function (m) { ereignis(JSON.parse(m.data)); };
        return pc.createOffer().then(function (o) { return pc.setLocalDescription(o); }).then(function () {
          return fetch('https://api.openai.com/v1/realtime/calls', { method: 'POST', body: pc.localDescription.sdp,
            headers: { Authorization: 'Bearer ' + k.schluessel, 'Content-Type': 'application/sdp' } });
        }).then(function (r) { if (!r.ok) { throw new Error('netz'); } return r.text(); })
          .then(function (sdp) { return pc.setRemoteDescription({ type: 'answer', sdp: sdp }); })
          .then(function () { return new Promise(function (ok) { if (kanal.readyState === 'open') { ok(); } else { kanal.onopen = ok; } }); });
      });
    }).catch(function (e) { echtzeitTrennen(); status(FEHLER[e.message] || 'Echtzeit-Verbindung fehlgeschlagen.', true); throw e; });
    return verbindet;
  }

  function echtzeitTrennen() {
    try { if (pc) { pc.close(); } } catch (e) { /* schon zu */ }
    if (spur) { spur.stop(); }
    pc = kanal = spur = null; verbindet = null;
    if (figur) { figur.stumm(); }
  }

  function ereignis(e) {
    if (e.type === 'conversation.item.input_audio_transcription.completed') { zeile('Du:', e.transcript || ''); }
    else if (e.type === 'response.output_audio_transcript.delta' || e.type === 'response.audio_transcript.delta') {
      if (!ipiZeile) {
        ipiZeile = zeile('Ipi:', ''); setze('spricht');
        status('Ipi spricht · erste Antwort nach ' + ((performance.now() - t0) / 1000).toFixed(1) + ' s');
      }
      ipiZeile.appendChild(document.createTextNode(e.delta || ''));
      untertitel.scrollTop = untertitel.scrollHeight;
    } else if (e.type === 'output_audio_buffer.stopped' || e.type === 'response.done' && !ipiZeile) {
      ipiZeile = null; setze('bereit'); status('Bereit für die nächste Frage.');
    } else if (e.type === 'error') {
      setze('bereit'); status('Echtzeit-Fehler: ' + ((e.error && e.error.message) || 'unbekannt'), true);
    }
  }

  function echtzeitDruecken() {
    if (zustand === 'bereit') {
      setze('wartet'); status('Verbinde …');
      echtzeitVerbinden().then(function () {
        kanal.send(JSON.stringify({ type: 'input_audio_buffer.clear' }));
        spur.enabled = true; setze('nimmt'); status('Ich höre zu …');
      }).catch(function () { setze('bereit'); });
    } else if (zustand === 'nimmt') {
      spur.enabled = false; t0 = performance.now(); ipiZeile = null;
      kanal.send(JSON.stringify({ type: 'input_audio_buffer.commit' }));
      kanal.send(JSON.stringify({ type: 'response.create' }));
      setze('wartet'); status('Ipi überlegt …');
    }
  }

  /* ---------------- Bedienung ---------------- */
  knopf.addEventListener('click', function () {
    if (modus() === 'echtzeit') { echtzeitDruecken(); return; }
    if (zustand === 'bereit') { aufnahmeStart(); }
    else if (zustand === 'nimmt' && recorder) { recorder.stop(); }
  });
  Array.prototype.forEach.call(document.querySelectorAll('input[name="modus"]'), function (r) {
    r.addEventListener('change', function () {
      $('wahl-kette').hidden = modus() !== 'kette';
      if (modus() === 'kette') { echtzeitTrennen(); }
      setze('bereit'); statusLaden();
    });
  });
  $('stimme').addEventListener('change', echtzeitTrennen);        // neue Stimme = neue Echtzeit-Sitzung
  $('neu').addEventListener('click', function () {
    untertitel.textContent = ''; zeitenEl.textContent = '';
    socket.emit('ipi_demo_neu', {}); echtzeitTrennen(); setze('bereit'); statusLaden();
  });
  knopfText();
})();
