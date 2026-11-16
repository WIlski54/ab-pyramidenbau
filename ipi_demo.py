"""„Ipi live“ – Sprach-Demonstrator für die Lehrkraft (Seite /lehrer/ipi).

Modus Kette:    Socket 'ipi_demo_frage' {audio, mime, stt, tts} -> Hintergrund: erkennen -> denken (gestreamt) ->
                je Satz sprechen -> 'ipi_demo_text' (Frage), 'ipi_demo_ton' {nr, text, audio, mime}, 'ipi_demo_fertig' {zeiten}
                oder 'ipi_demo_fehler' {grund}. Verlauf je Socket-Verbindung (nur im Speicher, 'ipi_demo_neu' leert ihn).
Modus Echtzeit: POST /lehrer/ipi/echtzeit {stimme} -> kurzlebiger OpenAI-Schlüssel; der Browser spricht per WebRTC
                direkt mit OpenAI. Audio wird nirgends gespeichert.
Tageslimit IPI_TAGESLIMIT (Fragen der Kette + Echtzeit-Sitzungen). Angeschlossen in app.py über einbinden(...).
"""
import datetime
import os
import threading
import time
import urllib.request

from flask import jsonify, render_template, request, session

import sprache
from ipi_persona import ipi_system

TAGESLIMIT = int(os.environ.get('IPI_TAGESLIMIT') or 60)
MIN_AUDIO, MAX_AUDIO = 2_000, 1_500_000           # Bytes: kürzer = nichts gesagt; länger = über eine Minute
_zaehler = {'tag': None, 'n': 0}
_verlauf = {}                                      # socket-sid -> [{'rolle', 'text'}]
_sperre = threading.Lock()


def _ms(t0):
    return round((time.monotonic() - t0) * 1000)


def _zaehlen():
    """True und +1, wenn heute noch Fragen übrig sind."""
    with _sperre:
        heute = datetime.date.today()
        if _zaehler['tag'] != heute:
            _zaehler.update(tag=heute, n=0)
        if _zaehler['n'] >= TAGESLIMIT:
            return False
        _zaehler['n'] += 1
        return True


def _rest():
    with _sperre:
        n = _zaehler['n'] if _zaehler['tag'] == datetime.date.today() else 0
    return max(0, TAGESLIMIT - n)


def einbinden(app, socketio, lehrer_required, ki, ki_verfuegbar, ki_aufruf):
    """ki: Funktion, die das KI-Einstellungs-Dict (anbieter, modell, key, an) liefert."""

    def schluessel():
        k = ki()
        return {'openai': (os.environ.get('OPENAI_API_KEY') or (k['key'] if k['anbieter'] == 'openai' else '')).strip(),
                'eleven': (os.environ.get('ELEVENLABS_API_KEY') or '').strip(),
                'eleven_stimme': (os.environ.get('ELEVENLABS_VOICE_ID') or '').strip(),
                'dienst': (os.environ.get('SPRACHDIENST_URL') or '').strip().rstrip('/')}

    def dienst_erreichbar(url):
        if not url:
            return False
        try:
            with urllib.request.urlopen(url + '/status', timeout=2):
                return True
        except Exception:
            return False

    @app.route('/lehrer/ipi')
    @lehrer_required
    def lehrer_ipi():
        return render_template('ipi_demo.html')

    @app.route('/lehrer/ipi/echtzeit', methods=['POST'])
    def lehrer_ipi_echtzeit():
        if not session.get('is_lehrer'):
            return jsonify({'ok': False, 'fehler': 'verboten'}), 403
        stimme = (request.get_json(silent=True) or {}).get('stimme') or 'ash'
        if not _zaehlen():
            return jsonify({'ok': False, 'fehler': 'limit'}), 429
        try:
            r = sprache.echtzeit_schluessel(ipi_system('sprache'), stimme, schluessel()['openai'])
        except sprache.SprachFehler as e:
            return jsonify({'ok': False, 'fehler': e.grund}), 502
        return jsonify(dict(r, ok=True))

    @socketio.on('ipi_demo_status')
    def on_status(data=None):
        if not session.get('is_lehrer'):
            return {'ok': False, 'fehler': 'verboten'}
        s = schluessel()
        lokal = dienst_erreichbar(s['dienst'])
        return {'ok': True, 'denken': ki_verfuegbar(), 'echtzeit': bool(s['openai']), 'rest': _rest(),
                'stt': {'openai': bool(s['openai']), 'lokal': lokal},
                'tts': {'openai': bool(s['openai']), 'elevenlabs': bool(s['eleven'] and s['eleven_stimme']),
                        'lokal': lokal}}

    @socketio.on('ipi_demo_neu')
    def on_neu(data=None):
        if session.get('is_lehrer'):
            _verlauf.pop(request.sid, None)
        return {'ok': True}

    # Bewusst KEIN eigener 'disconnect'-Handler: Flask-SocketIO würde den der App (Online-Liste) ersetzen.
    # Stattdessen bleibt _verlauf klein (siehe ablauf).

    @socketio.on('ipi_demo_frage')
    def on_frage(data):
        if not session.get('is_lehrer'):
            return {'ok': False, 'fehler': 'verboten'}
        if not isinstance(data, dict) or not isinstance(data.get('audio'), (bytes, bytearray)):
            return {'ok': False, 'fehler': 'ungueltig'}
        audio = bytes(data['audio'])
        if len(audio) < MIN_AUDIO:
            return {'ok': False, 'fehler': 'kurz'}
        if len(audio) > MAX_AUDIO:
            return {'ok': False, 'fehler': 'lang'}
        stt = data.get('stt') if data.get('stt') in ('openai', 'lokal') else 'openai'
        tts = data.get('tts') if data.get('tts') in ('openai', 'elevenlabs', 'lokal') else 'openai'
        if not ki_verfuegbar():
            return {'ok': False, 'fehler': 'ki_aus'}
        if not _zaehlen():
            return {'ok': False, 'fehler': 'limit'}
        socketio.start_background_task(ablauf, request.sid, audio, str(data.get('mime') or 'audio/webm')[:60],
                                       stt, tts, str(data.get('stimme') or ''))
        return {'ok': True}

    def ablauf(sid, audio, mime, stt, tts, stimme):
        t0, zeiten = time.monotonic(), {}
        s = schluessel()
        try:
            frage = sprache.erkennen(audio, mime, stt, openai_key=s['openai'], dienst_url=s['dienst'])
            zeiten['erkennen'] = _ms(t0)
            socketio.emit('ipi_demo_text', {'rolle': 'user', 'text': frage}, to=sid)
            if sid not in _verlauf and len(_verlauf) >= 20:          # alte Verbindungen vergessen
                _verlauf.pop(next(iter(_verlauf)))
            verlauf = _verlauf.setdefault(sid, [])
            verlauf.append({'rolle': 'user', 'text': frage})
            del verlauf[:-12]
            while verlauf and verlauf[0]['rolle'] != 'user':
                verlauf.pop(0)
            k, system = ki(), ipi_system('sprache')
            if k['anbieter'] == 'openai':
                stuecke = sprache.denken_stream(system, list(verlauf), key=k['key'], modell=k['modell'])
            else:
                stuecke = [ki_aufruf(system, list(verlauf))]
            antwort = []
            for nr, satz in enumerate(sprache.saetze(stuecke)):
                if nr == 0:
                    zeiten['erster_satz'] = _ms(t0)
                daten, amime = sprache.sprechen(satz, tts, openai_key=s['openai'], eleven_key=s['eleven'],
                                                eleven_stimme=s['eleven_stimme'], dienst_url=s['dienst'],
                                                stimme=stimme or None)
                if nr == 0:
                    zeiten['erster_ton'] = _ms(t0)
                socketio.emit('ipi_demo_ton', {'nr': nr, 'text': satz, 'audio': daten, 'mime': amime}, to=sid)
                antwort.append(satz)
            if not antwort:
                raise sprache.SprachFehler('leer')
            verlauf.append({'rolle': 'ki', 'text': ' '.join(antwort)})
            zeiten['gesamt'] = _ms(t0)
            socketio.emit('ipi_demo_fertig', {'zeiten': zeiten, 'rest': _rest()}, to=sid)
        except Exception as e:                       # SprachFehler, KiFehler (beide mit .grund) oder Unerwartetes
            socketio.emit('ipi_demo_fehler', {'grund': getattr(e, 'grund', 'dienst')}, to=sid)
