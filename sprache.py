"""Sprachbausteine für den Ipi-Sprach-Demonstrator (nur Lehrkraft).

  erkennen(audio, mime, anbieter, …)    -> Text            anbieter: 'openai' | 'lokal' (Sprachdienst, 4090-PC)
  sprechen(text, anbieter, …)           -> (bytes, mime)   anbieter: 'openai' | 'elevenlabs' | 'lokal'
  denken_stream(system, nachrichten, …) -> Textstücke      (OpenAI Chat Completions, stream=True)
  saetze(stuecke)                       -> ganze Sätze     (zum satzweisen Vertonen)
  echtzeit_schluessel(system, stimme, …, vad) -> kurzlebiger OpenAI-Realtime-Schlüssel (ek_…) für WebRTC im Browser
                                           (vad: Sprechpausen-Erkennung des Servers oder None = Sprechknopf)
Schlüssel werden als Parameter übergeben, stehen nie in Fehlermeldungen und verlassen den Server nie
(Ausnahme: der kurzlebige ek_-Schlüssel, genau dafür ist er da). Nur urllib – keine neuen Abhängigkeiten.
"""
import json
import os
import re
import urllib.error
import urllib.request
import uuid

OPENAI = 'https://api.openai.com/v1'
ELEVEN = 'https://api.elevenlabs.io/v1'
STT_MODELL = os.environ.get('IPI_STT_MODELL') or 'gpt-4o-mini-transcribe'
# Kontext für die Spracherkennung: Kurze Grüße („Hallo Ipi“) wurden sonst trotz language=de als Chinesisch erkannt.
STT_HINWEIS = ('Ein Schulkind spricht Deutsch mit Ipi, einem Arbeiter beim Bau der Cheops-Pyramide im alten Ägypten. '
               'Hallo Ipi!')
_LATEIN = re.compile(r'[A-Za-zÄÖÜäöüß]')
_FREMDSCHRIFT = re.compile(r'[぀-ヿ㐀-鿿가-힯Ѐ-ӿ؀-ۿ]')   # CJK, Kyrillisch, Arabisch
TTS_MODELL = os.environ.get('IPI_TTS_MODELL') or 'gpt-4o-mini-tts'
TTS_STIMME = os.environ.get('IPI_TTS_STIMME') or 'ash'
ECHTZEIT_MODELL = os.environ.get('IPI_ECHTZEIT_MODELL') or 'gpt-realtime'
ELEVEN_MODELL = os.environ.get('ELEVENLABS_MODEL') or 'eleven_flash_v2_5'
TTS_ANWEISUNG = ('Du bist Ipi, ein etwa dreißigjähriger Bauer und Arbeiter im alten Ägypten. Sprich warm, freundlich, '
                 'etwas rau und bodenständig, in ruhigem Tempo, wie zu einem elfjährigen Kind.')
STIMMEN = ('alloy', 'ash', 'ballad', 'cedar', 'coral', 'echo', 'marin', 'sage', 'shimmer', 'verse')
ZEITLIMIT = 40
_ELEVEN_ID = re.compile(r'^[A-Za-z0-9]{8,40}$')
_ENDE = re.compile(r'[.!?…]+[“”"»«]?\s+')
_ENDUNG = {'webm': '.webm', 'mp4': '.mp4', 'mpeg': '.mp3', 'ogg': '.ogg', 'wav': '.wav', 'aac': '.m4a'}


class SprachFehler(Exception):
    def __init__(self, grund):
        super().__init__(grund)
        self.grund = grund       # aus | schluessel | limit | netz | dienst | leer


def _anfrage(url, daten, kopf):
    req = urllib.request.Request(url, data=daten, headers=kopf, method='POST')
    try:
        return urllib.request.urlopen(req, timeout=ZEITLIMIT)
    except urllib.error.HTTPError as e:
        raise SprachFehler('schluessel' if e.code in (401, 403) else 'limit' if e.code == 429 else 'dienst')
    except (urllib.error.URLError, TimeoutError, OSError):
        raise SprachFehler('netz')


def _json(antwort):
    try:
        return json.loads(antwort.read().decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        raise SprachFehler('dienst')


def _endung(mime):
    for k, v in _ENDUNG.items():
        if k in (mime or ''):
            return v
    return '.webm'


def _multipart(felder, datei_feld, dateiname, daten, mime):
    grenze = uuid.uuid4().hex
    teile = [f'--{grenze}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
             for k, v in felder.items()]
    teile.append(f'--{grenze}\r\nContent-Disposition: form-data; name="{datei_feld}"; filename="{dateiname}"\r\n'
                 f'Content-Type: {(mime or "").split(";")[0]}\r\n\r\n'.encode() + daten + b'\r\n')
    teile.append(f'--{grenze}--\r\n'.encode())
    return b''.join(teile), f'multipart/form-data; boundary={grenze}'


def erkennen(audio, mime, anbieter, openai_key='', dienst_url=''):
    name = 'frage' + _endung(mime)
    if anbieter == 'openai':
        if not openai_key:
            raise SprachFehler('aus')
        body, ct = _multipart({'model': STT_MODELL, 'language': 'de', 'prompt': STT_HINWEIS, 'response_format': 'json'},
                              'file', name, audio, mime)
        url, kopf = f'{OPENAI}/audio/transcriptions', {'Authorization': f'Bearer {openai_key}', 'Content-Type': ct}
    elif anbieter == 'lokal':
        if not dienst_url:
            raise SprachFehler('aus')
        body, ct = _multipart({'sprache': 'de'}, 'audio', name, audio, mime)
        url, kopf = f'{dienst_url}/stt', {'Content-Type': ct}
    else:
        raise SprachFehler('aus')
    with _anfrage(url, body, kopf) as r:
        text = str(_json(r).get('text') or '').strip()
    if not _LATEIN.search(text) or _FREMDSCHRIFT.search(text):   # leer oder falsche Sprache erkannt („哈喽,EP“)
        raise SprachFehler('leer')
    return text[:500]


def sprechen(text, anbieter, openai_key='', eleven_key='', eleven_stimme='', dienst_url='', stimme=None):
    if anbieter == 'openai':
        if not openai_key:
            raise SprachFehler('aus')
        url, mime = f'{OPENAI}/audio/speech', 'audio/mpeg'
        kopf = {'Authorization': f'Bearer {openai_key}', 'Content-Type': 'application/json'}
        body = {'model': TTS_MODELL, 'voice': stimme if stimme in STIMMEN else TTS_STIMME, 'input': text,
                'instructions': TTS_ANWEISUNG, 'response_format': 'mp3'}
    elif anbieter == 'elevenlabs':
        if not eleven_key or not _ELEVEN_ID.match(eleven_stimme or ''):
            raise SprachFehler('aus')
        url, mime = f'{ELEVEN}/text-to-speech/{eleven_stimme}?output_format=mp3_44100_128', 'audio/mpeg'
        kopf = {'xi-api-key': eleven_key, 'Content-Type': 'application/json', 'Accept': 'audio/mpeg'}
        body = {'text': text, 'model_id': ELEVEN_MODELL}
    elif anbieter == 'lokal':
        if not dienst_url:
            raise SprachFehler('aus')
        url, mime, kopf = f'{dienst_url}/tts', 'audio/wav', {'Content-Type': 'application/json'}
        body = {'text': text, 'sprache': 'de'}
    else:
        raise SprachFehler('aus')
    with _anfrage(url, json.dumps(body).encode(), kopf) as r:
        daten = r.read()
    if not daten:
        raise SprachFehler('leer')
    return daten, mime


def denken_stream(system, nachrichten, key, modell, max_tokens=300):
    """OpenAI Chat Completions mit stream=True; liefert die Textstücke, sobald sie ankommen."""
    body = {'model': modell, 'stream': True, 'max_completion_tokens': max_tokens,
            'messages': [{'role': 'system', 'content': system}] +
                        [{'role': 'user' if n['rolle'] == 'user' else 'assistant', 'content': n['text']}
                         for n in nachrichten]}
    kopf = {'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'}
    with _anfrage(f'{OPENAI}/chat/completions', json.dumps(body).encode(), kopf) as r:
        for zeile in r:
            zeile = zeile.decode('utf-8', 'replace').strip()
            if not zeile.startswith('data:'):
                continue
            daten = zeile[5:].strip()
            if daten == '[DONE]':
                break
            try:
                stueck = json.loads(daten)['choices'][0]['delta'].get('content')
            except (ValueError, KeyError, IndexError, TypeError):
                continue
            if stueck:
                yield stueck


def saetze(stuecke, mindestlaenge=25, erste_mindestlaenge=8):
    """Fasst Textstücke zu Sätzen zusammen; sehr kurze Sätze („Hallo!“) werden mit dem nächsten vertont.
    Der erste Satz darf kürzer sein (erste_mindestlaenge): Er geht sofort in die Sprachausgabe -> früher erster Ton."""
    puffer, grenze = '', erste_mindestlaenge
    for s in stuecke:
        puffer += s
        while True:
            schnitt = next((m.end() for m in _ENDE.finditer(puffer) if m.end() >= grenze), None)
            if schnitt is None:
                break
            satz, puffer = puffer[:schnitt].strip(), puffer[schnitt:]
            if satz:
                grenze = mindestlaenge
                yield satz
    if puffer.strip():
        yield puffer.strip()


def begrenzen(stuecke, max_saetze=3, max_fragen=1):
    """Sicherheitsnetz fürs Sprechen: höchstens max_saetze Sätze und max_fragen Fragen. Eine Frage nach Erzähltem
    beendet die Antwort (sie steht am Ende); eine Rückfrage als erster Satz („Ein Handy?“) zählt als die eine Frage.
    So wird ein Kind nicht „überfahren“, auch wenn das Sprachmodell die Längenregel im Prompt nicht einhält."""
    saetze_n, fragen_n, erzaehlt = 0, 0, False
    for stueck in stuecke:
        behalten, ende = [], False
        for teil in (t.strip() for t in re.split(r'(?<=[.!?…])\s+', stueck.strip()) if t.strip()):
            frage = teil.rstrip('“”"»«').endswith('?')
            if frage and fragen_n >= max_fragen:
                ende = True
                break
            behalten.append(teil)
            saetze_n += 1
            if frage:
                fragen_n += 1
                if erzaehlt:
                    ende = True
                    break
            else:
                erzaehlt = True
            if saetze_n >= max_saetze:
                ende = True
                break
        if behalten:
            yield ' '.join(behalten)
        if ende:
            return


def echtzeit_schluessel(system, stimme, key, vad=None):
    """vad: Dict für audio.input.turn_detection (z. B. server_vad, freihändig) oder None (Sprechknopf)."""
    if not key:
        raise SprachFehler('aus')
    if stimme not in STIMMEN:
        raise SprachFehler('dienst')
    erkennung = dict(vad) if isinstance(vad, dict) else None
    sitzung = {'type': 'realtime', 'model': ECHTZEIT_MODELL, 'instructions': system,
               'audio': {'input': {'turn_detection': erkennung,
                                   'transcription': {'model': STT_MODELL, 'language': 'de', 'prompt': STT_HINWEIS}},
                         'output': {'voice': stimme}}}
    kopf = {'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'}
    with _anfrage(f'{OPENAI}/realtime/client_secrets', json.dumps({'session': sitzung}).encode(), kopf) as r:
        antwort = _json(r)
    wert = str(antwort.get('value') or '')
    if not wert.startswith('ek_'):
        raise SprachFehler('dienst')
    return {'schluessel': wert, 'ablauf': antwort.get('expires_at'), 'modell': ECHTZEIT_MODELL}
