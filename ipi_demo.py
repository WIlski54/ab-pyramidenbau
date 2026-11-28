"""„Ipi live“ – Sprach-Demonstrator für die Lehrkraft (Seite /lehrer/ipi).

Modus Kette:    Socket 'ipi_demo_frage' {audio, mime, stt, tts, stimme, nr} -> Hintergrund: erkennen -> denken (gestreamt)
                -> je Satz sprechen -> 'ipi_demo_text' (Frage), 'ipi_demo_ton' {nr, text, audio, mime}, 'ipi_demo_fertig'
                {zeiten} oder 'ipi_demo_fehler' {grund}; alle vier tragen 'frage' = die Fragenummer nr des Browsers
                (so verwirft er Nachzügler einer abgebrochenen Antwort). Verlauf je Socket-Verbindung (nur im Speicher,
                'ipi_demo_neu' leert ihn). 'ipi_demo_stopp' {frage} bricht eine laufende Antwort ab (Unterbrechen,
                Gespräch beenden): vor dem nächsten Satz ist Schluss, 'ipi_demo_fertig' kommt dann mit abgebrochen=True.
Modus Echtzeit: POST /lehrer/ipi/echtzeit {stimme, freihaendig, pause_ms, laut} -> kurzlebiger OpenAI-Schlüssel; der
                Browser spricht per WebRTC direkt mit OpenAI. Freihändig: OpenAI erkennt Sprechpausen selbst
                (server_vad, pause_ms = Stille bis zur Antwort, laut = höhere Schwelle); sonst Sprechknopf.
                Audio wird nirgends gespeichert.
Tageslimit IPI_TAGESLIMIT (Fragen der Kette + Echtzeit-Sitzungen). Angeschlossen in app.py über einbinden(...).
"""
import datetime
import os
import re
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
_abbruch = {}                                      # socket-sid -> höchste abgebrochene Fragenummer
_sperre = threading.Lock()
_MIME = re.compile(r'audio/[a-z0-9.+-]{1,30}(;[ a-z0-9=.,-]{0,40})?', re.I)   # nur ganz (fullmatch): kein CR/LF


def _mime(wert):
    wert = str(wert or '')
    return wert if _MIME.fullmatch(wert) else 'audio/webm'


class _Abbruch(Exception):
    """Die Lehrkraft hat die laufende Antwort abgebrochen ('ipi_demo_stopp')."""


def _abgebrochen(sid, frage_nr):
    with _sperre:
        return frage_nr <= _abbruch.get(sid, -1)


def _zahl(wert, standard, kleinst, groesst):
    try:
        wert = int(wert)
    except (TypeError, ValueError):
        return standard
    return max(kleinst, min(groesst, wert))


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

    def anbieter_da(anbieter, s):
        """Ist der gewählte Erkennungs-/Stimmen-Baustein eingerichtet? (ohne Netzaufruf)"""
        if anbieter == 'openai':
            return bool(s['openai'])
        if anbieter == 'elevenlabs':
            return bool(s['eleven'] and s['eleven_stimme'])
        if anbieter == 'lokal':
            return bool(s['dienst'])
        return False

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
        daten = request.get_json(silent=True)
        daten = daten if isinstance(daten, dict) else {}
        stimme = daten.get('stimme') or 'ash'
        if stimme not in sprache.STIMMEN:                        # erst prüfen, dann zählen
            return jsonify({'ok': False, 'fehler': 'ungueltig'}), 400
        pause_ms = _zahl(daten.get('pause_ms'), 1200, 500, 3000)
        vad = None                                               # None = Sprechknopf
        if daten.get('freihaendig') is True:
            vad = {'type': 'server_vad', 'threshold': 0.75 if daten.get('laut') is True else 0.5,
                   'prefix_padding_ms': 300, 'silence_duration_ms': pause_ms,
                   'create_response': True, 'interrupt_response': True}
        if not schluessel()['openai']:
            return jsonify({'ok': False, 'fehler': 'aus'}), 400
        if not _zaehlen():
            return jsonify({'ok': False, 'fehler': 'limit'}), 429
        try:
            r = sprache.echtzeit_schluessel(ipi_system('sprache'), stimme, schluessel()['openai'], vad=vad)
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
        if not session.get('is_lehrer'):
            return {'ok': False, 'fehler': 'verboten'}
        with _sperre:
            _verlauf.pop(request.sid, None)
        return {'ok': True}

    @socketio.on('ipi_demo_stopp')
    def on_stopp(data=None):
        """Bricht die Antwort mit dieser Fragenummer (und ältere) dieser Verbindung ab."""
        if not session.get('is_lehrer'):
            return {'ok': False, 'fehler': 'verboten'}
        try:
            nr = int(data.get('frage'))
        except (AttributeError, TypeError, ValueError):
            return {'ok': False, 'fehler': 'ungueltig'}
        with _sperre:
            if request.sid not in _abbruch and len(_abbruch) >= 20:    # alte Verbindungen vergessen
                _abbruch.pop(next(iter(_abbruch)))
            _abbruch[request.sid] = max(nr, _abbruch.get(request.sid, nr))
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
        try:
            frage_nr = int(data.get('nr') or 0)
        except (TypeError, ValueError):
            frage_nr = 0
        if not ki_verfuegbar():
            return {'ok': False, 'fehler': 'ki_aus'}
        s = schluessel()
        if not anbieter_da(stt, s) or not anbieter_da(tts, s):    # vor dem Zählen: zählt nicht gegen das Tageslimit
            return {'ok': False, 'fehler': 'aus'}
        if not _zaehlen():
            return {'ok': False, 'fehler': 'limit'}
        socketio.start_background_task(ablauf, request.sid, audio, _mime(data.get('mime')),
                                       stt, tts, str(data.get('stimme') or ''), frage_nr)
        return {'ok': True}

    def ablauf(sid, audio, mime, stt, tts, stimme, frage_nr=0):
        t0, zeiten = time.monotonic(), {}
        s = schluessel()
        verlauf, frage_eintrag, antwort, stuecke, folge = None, None, [], None, None
        try:
            frage = sprache.erkennen(audio, mime, stt, openai_key=s['openai'], dienst_url=s['dienst'])
            zeiten['erkennen'] = _ms(t0)
            if _abgebrochen(sid, frage_nr):          # schon während der Erkennung abgebrochen: gar nicht erst denken
                raise _Abbruch()
            socketio.emit('ipi_demo_text', {'rolle': 'user', 'text': frage, 'frage': frage_nr}, to=sid)
            frage_eintrag = {'rolle': 'user', 'text': frage}
            with _sperre:
                if sid not in _verlauf and len(_verlauf) >= 20:      # alte Verbindungen vergessen
                    _verlauf.pop(next(iter(_verlauf)))
                verlauf = _verlauf.setdefault(sid, [])
                verlauf.append(frage_eintrag)
                del verlauf[:-12]
                while verlauf and verlauf[0]['rolle'] != 'user':
                    verlauf.pop(0)
            k, system = ki(), ipi_system('sprache')
            if k['anbieter'] == 'openai':
                stuecke = sprache.denken_stream(system, list(verlauf), key=k['key'], modell=k['modell'])
            else:
                stuecke = [ki_aufruf(system, list(verlauf))]
            folge = sprache.begrenzen(sprache.saetze(stuecke))   # höchstens 3 Sätze, 1 Frage (Kind nicht überfahren)
            for nr, satz in enumerate(folge):
                if nr == 0:
                    zeiten['erster_satz'] = _ms(t0)
                if _abgebrochen(sid, frage_nr):      # Lehrkraft hat unterbrochen: nichts mehr vertonen
                    raise _Abbruch()
                daten, amime = sprache.sprechen(satz, tts, openai_key=s['openai'], eleven_key=s['eleven'],
                                                eleven_stimme=s['eleven_stimme'], dienst_url=s['dienst'],
                                                stimme=stimme or None)
                if nr == 0:
                    zeiten['erster_ton'] = _ms(t0)
                socketio.emit('ipi_demo_ton', {'nr': nr, 'text': satz, 'audio': daten, 'mime': amime,
                                               'frage': frage_nr}, to=sid)
                antwort.append(satz)
            if not antwort:
                raise sprache.SprachFehler('leer')
            with _sperre:
                verlauf.append({'rolle': 'ki', 'text': ' '.join(antwort)})
            verlauf = None                           # gespeichert – der except-Zweig fasst ihn nicht mehr an
            zeiten['gesamt'] = _ms(t0)
            socketio.emit('ipi_demo_fertig', {'zeiten': zeiten, 'rest': _rest(), 'frage': frage_nr}, to=sid)
        except Exception as e:                       # Abbruch, SprachFehler, KiFehler (mit .grund) oder Unerwartetes
            if verlauf is not None:                  # Rollen bleiben abwechselnd (user, ki, user, …)
                with _sperre:
                    if antwort:                      # schon Gesagtes zählt als Ipis Antwort
                        verlauf.append({'rolle': 'ki', 'text': ' '.join(antwort)})
                    elif verlauf and verlauf[-1] is frage_eintrag:
                        verlauf.pop()
            if isinstance(e, _Abbruch):              # still beenden – der Browser hört schon wieder zu
                zeiten['gesamt'] = _ms(t0)
                socketio.emit('ipi_demo_fertig', {'zeiten': zeiten, 'rest': _rest(), 'frage': frage_nr,
                                                  'abgebrochen': True}, to=sid)
                return
            if not hasattr(e, 'grund'):
                app.logger.exception('ipi_demo')
            socketio.emit('ipi_demo_fehler', {'grund': getattr(e, 'grund', 'dienst'), 'frage': frage_nr}, to=sid)
        finally:                                     # offene Ströme (OpenAI-Verbindung) sofort schließen
            for g in (folge, stuecke):
                if hasattr(g, 'close'):
                    try:
                        g.close()
                    except Exception:
                        pass
