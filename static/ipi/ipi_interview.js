/* ipi_interview.js – Bühne für die Aufgabe „Interview mit Ipi“ (nur Schüleransicht).
 *
 * Baut das Gesprächsfeld ERST bei DOMContentLoaded, also nach AB.start(): ab.js zählt es dadurch nicht als AB-Feld
 * (die Tafel-Vorbelegung bleibt richtig). Die Aufgabe trägt data-ki-eigen, damit ab.js dort keine Lernhilfe-Box baut.
 * Mit KI:  Fragen über die vorhandene KI-Leitung (socket 'ki_frage'); der Server spielt bei dieser Aufgabe Ipi.
 * Ohne KI: Fragekarten mit festen Antworten aus fragekarten.json.
 */
(function () {
  'use strict';

  var FEHLER = {
    ki_aus: 'Ipi ruht sich gerade aus. Nimm die Fragekarten.',
    warten: 'Ipi überlegt noch …',
    zu_schnell: 'Nicht so schnell – Ipi braucht eine Atempause.',
    limit: 'Du hast alle Fragen gestellt. Jetzt fülle dein Protokoll aus!',
    ungueltig: 'Schreibe eine kurze Frage (höchstens 500 Zeichen).',
    nicht_freigegeben: 'Das Interview ist gerade nicht möglich.'
  };
  var MS_PRO_ZEICHEN = 45;

  function el(tag, klasse, text) {
    var e = document.createElement(tag);
    if (klasse) { e.className = klasse; }
    if (text != null) { e.textContent = text; }
    return e;
  }

  function starte(wrap) {
    var nr = wrap.closest('[data-aufgabe]').getAttribute('data-aufgabe');
    var basis = wrap.getAttribute('data-basis');
    var ki = window.AB_KI || { verlauf: {}, verfuegbar: false };
    var verfuegbar = !!ki.verfuegbar;
    var socket = window.AB.socket();
    var figur = null, denkt = false;

    var bild = el('div', 'ipi-bild');
    var canvas = el('canvas');
    canvas.setAttribute('role', 'img');
    canvas.setAttribute('aria-label', 'Ipi, ein Arbeiter auf der Pyramiden-Baustelle');
    bild.appendChild(canvas);
    bild.appendChild(el('div', 'ipi-ki-hinweis', 'KI-Illustration · Ipi wird von einer KI gespielt'));
    var rechts = el('div', 'ipi-gespraech');
    var verlauf = el('div', 'ipi-verlauf');
    verlauf.setAttribute('aria-live', 'polite');
    var status = el('div', 'ipi-status');
    var form = el('form', 'ipi-form');
    var ta = el('textarea');
    ta.rows = 2; ta.maxLength = 500; ta.placeholder = 'Deine Frage an Ipi …';
    ta.setAttribute('aria-label', 'Deine Frage an Ipi');
    var knopf = el('button', null, 'Fragen');
    knopf.type = 'submit';
    form.appendChild(ta); form.appendChild(knopf);
    var karten = el('div', 'ipi-karten');
    rechts.appendChild(verlauf); rechts.appendChild(status); rechts.appendChild(form); rechts.appendChild(karten);
    wrap.appendChild(bild); wrap.appendChild(rechts);

    Ipi.erzeuge(canvas, basis).then(function (f) { figur = f; aktualisieren(''); })
      .catch(function () { bild.classList.add('ohne-bild'); });

    function runter() { verlauf.scrollTop = verlauf.scrollHeight; }

    function blase(rolle, id) {
      var b = el('div', 'ipi-msg ' + (rolle === 'user' ? 'frage' : 'antwort'));
      if (id != null) { b.setAttribute('data-id', id); }
      b.appendChild(el('span', 'ipi-wer', rolle === 'user' ? 'Du' : 'Ipi'));
      var t = el('div', 'ipi-text');
      b.appendChild(t);
      verlauf.appendChild(b);
      return { blase: b, text: t };
    }

    function vorlesen(text) {
      window.speechSynthesis.cancel();
      var u = new SpeechSynthesisUtterance(text);
      u.lang = 'de-DE'; u.rate = 0.95; u.pitch = 0.8;
      var stimme = window.speechSynthesis.getVoices().filter(function (v) { return /^de/i.test(v.lang); })[0];
      if (stimme) { u.voice = stimme; }
      u.onstart = function () { if (figur) { figur.sprichText(text, 70); } };
      u.onend = u.onerror = function () { if (figur) { figur.stumm(); } };
      window.speechSynthesis.speak(u);
    }

    function vorleseKnopf(b, text) {
      if (!('speechSynthesis' in window)) { return; }
      var k = el('button', 'ipi-vorlesen', '🔊 Vorlesen');
      k.type = 'button';
      k.addEventListener('click', function () { vorlesen(text); });
      b.appendChild(k);
    }

    function antwortZeigen(text, id, neu) {
      var t = blase('ki', id);
      if (!neu) { t.text.textContent = text; vorleseKnopf(t.blase, text); runter(); return; }
      var woerter = text.split(/(\s+)/), i = 0;
      if (figur) { figur.sprichText(text, MS_PRO_ZEICHEN); }
      (function weiter() {
        if (i >= woerter.length) { vorleseKnopf(t.blase, text); runter(); return; }
        var w = woerter[i++];
        t.text.textContent += w;
        runter();
        setTimeout(weiter, Math.max(1, w.length) * MS_PRO_ZEICHEN);
      })();
    }

    function nachricht(m, neu) {
      if (m.id != null && verlauf.querySelector('[data-id="' + m.id + '"]')) { return; }
      if (m.rolle === 'user') { blase('user', m.id).text.textContent = m.text; runter(); }
      else { antwortZeigen(m.text, m.id, neu); }
    }

    function aktualisieren(fehler) {
      form.hidden = !verfuegbar;
      karten.hidden = verfuegbar;
      knopf.disabled = denkt; ta.disabled = denkt;
      status.textContent = fehler || (denkt ? 'Ipi denkt nach …'
        : (verfuegbar ? '' : 'Ipi wird gerade nicht von der KI gespielt – stelle ihm eine Frage von den Karten.'));
      status.classList.toggle('fehler', !!fehler);
      if (figur && !figur.spricht()) {
        figur.zustand(denkt ? 'denkt' : (document.activeElement === ta ? 'hoert' : 'wartet'));
      }
    }

    function fragen() {
      var text = ta.value.trim();
      if (!text || denkt) { return; }
      socket.emit('ki_frage', { aufgabe: nr, text: text }, function (res) {
        if (res && res.ok) { ta.value = ''; aktualisieren(''); }
        else { aktualisieren(FEHLER[res && res.fehler] || 'Das hat gerade nicht geklappt.'); }
      });
    }
    form.addEventListener('submit', function (ev) { ev.preventDefault(); fragen(); });
    ta.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter' && !ev.shiftKey) { ev.preventDefault(); fragen(); }
    });
    ta.addEventListener('focus', function () { aktualisieren(''); });
    ta.addEventListener('blur', function () { aktualisieren(''); });

    fetch(basis + 'fragekarten.json').then(function (r) { return r.json(); }).then(function (liste) {
      liste.forEach(function (k) {
        var b = el('button', 'ipi-karte', k.frage);
        b.type = 'button';
        b.addEventListener('click', function () {
          if (figur && figur.spricht()) { return; }
          blase('user').text.textContent = k.frage;
          antwortZeigen(k.antwort, null, true);
        });
        karten.appendChild(b);
      });
    }).catch(function () { /* ohne Karten bleibt nur der Hinweistext */ });

    ((ki.verlauf || {})[nr] || []).forEach(function (m) { nachricht(m, false); });
    socket.on('ki_nachricht', function (d) { if (String(d.aufgabe) === nr) { nachricht(d, true); } });
    socket.on('ki_denkt', function (d) { if (String(d.aufgabe) === nr) { denkt = !!d.aktiv; aktualisieren(''); } });
    socket.on('ki_fehler', function (d) {
      if (String(d.aufgabe) === nr) { denkt = false; aktualisieren('Ipi hat dich gerade nicht verstanden. Frag gleich nochmal.'); }
    });
    socket.on('ki_verfuegbar', function (d) { verfuegbar = !!d.verfuegbar; aktualisieren(''); });
    var erster = !socket.connected;
    socket.on('connect', function () {                       // iPad war eingeschlafen: verpasste Antworten holen
      if (erster) { erster = false; return; }
      socket.emit('annotationen_laden', {}, function (res) {
        if (!res || !res.ok) { return; }
        verfuegbar = !!res.ki_verfuegbar;
        ((res.ki || {})[nr] || []).forEach(function (m) { nachricht(m, false); });
        aktualisieren('');
      });
    });
    aktualisieren('');
  }

  document.addEventListener('DOMContentLoaded', function () {
    if ((window.AB_MODUS || 'schueler') !== 'schueler' || !window.AB || !window.AB.socket || !window.Ipi) { return; }
    document.querySelectorAll('[data-ipi-buehne]').forEach(starte);
  });
})();
