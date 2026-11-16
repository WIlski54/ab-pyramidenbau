# Ipi live – Sprach-Demonstrator – Implementierungsplan (Plan 2 von 2)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Eine Lehrer-Seite `/lehrer/ipi`, auf der man Ipi per Mikrofon befragt und er mit Stimme und Lippenbewegung antwortet. Es gibt zwei Modi zum Vergleich: **Kette** (Spracherkennung → Sprachmodell → Sprachausgabe, Bausteine umschaltbar) und **Echtzeit** (OpenAI Realtime per WebRTC).

**Architecture:** Die Sprach-Bausteine liegen als reine Funktionen in `sprache.py` (nur urllib, Schlüssel als Parameter). `ipi_demo.py` hängt Seite, Socket-Ereignisse, Tageslimit und Gesprächsverlauf an die App, nach dem Muster von `tafel_einbinden`. Im Modus Kette schickt das iPad die Aufnahme per Socket. Der Server erkennt den Text, lässt das Sprachmodell gestreamt antworten, vertont Satz für Satz und schickt die Tonstücke zurück. Im Modus Echtzeit holt die Seite beim Server einen kurzlebigen Schlüssel (`ek_…`) und spricht per WebRTC direkt mit OpenAI. Gesprochen wird per Sprechknopf, ohne automatische Erkennung des Sprechendes (VAD). Die Figur `Ipi` aus `static/ipi/ipi.js` bewegt den Mund über `sprichAudio()`. Der **lokale Sprachdienst** (`sprachdienst/`, Whisper + XTTS auf der 4090) ist ein eigenes Programm. Er kommt zuletzt und ist optional.

**Tech Stack:** Flask/Flask-SocketIO (vorhanden), urllib, OpenAI (`gpt-4o-mini-transcribe`, `gpt-4o-mini-tts`, `gpt-realtime`, Chat Completions mit Stream), ElevenLabs (`eleven_flash_v2_5`), Web Audio, MediaRecorder, WebRTC. Lokal: Python 3.13, torch (CUDA), faster-whisper, coqui-tts (XTTS-v2).

**Spec:** `docs/superpowers/specs/2026-11-16-ipi-interview-design.md`, Abschnitt 3. Abweichungen, die seither mit Stephan entschieden wurden:
- **Sprachmodell:** Das „Gehirn“ ist der eingestellte KI-Anbieter (Stephan: OpenAI `gpt-4.1-mini`), nicht fest Claude.
- **XTTS-Stimme:** Zuerst eine eingebaute XTTS-Sprecherstimme. Eine eigene Sprachprobe ist optional.
- **Bausteine wählen:** Erkennung und Stimme werden auf der Seite gewählt (Auswahllisten). Die Einstellungen `STT_ANBIETER`/`TTS_ANBIETER` aus der Spec entfallen. Nicht eingerichtete Bausteine sind ausgegraut.

**Bereits geprüft (16.11.2026):**
- `POST /v1/realtime/client_secrets` liefert mit Stephans Schlüssel `ek_…`.
- Die Sitzungseinstellung `audio.input.turn_detection: null` und die Transkription mit `language: 'de'` werden angenommen.
- Python 3.13 ist vorhanden (3.14 hat noch kein torch).
- ffmpeg ist installiert, die RTX 4090 hat etwa 20 GB frei.
- `ELEVENLABS_API_KEY` steht in `D:\KI Projekte\3-D Dioramen\.env`, es gibt noch keine `ELEVENLABS_VOICE_ID`.

**Arbeitsordner:** `D:\KI Projekte\Einfaches digitales AB\pyramidenbau\` (Git, `main`). Zu Beginn den Zweig `ipi-sprache` anlegen. Shell ist Git Bash. **pytest nur bei gestopptem Dev-Server ausführen**, denn die Tests importieren `app.py` und leeren dabei `data/ab.db`.

---

## Dateistruktur

| Datei | Neu/Ändern | Verantwortung |
|---|---|---|
| `sprache.py` | neu | Sprachbausteine: `erkennen`, `sprechen`, `denken_stream`, `saetze`, `echtzeit_schluessel`, `SprachFehler` |
| `tests/test_sprache.py` | neu | Unit-Tests mit nachgebautem `urlopen` |
| `ipi_demo.py` | neu | `einbinden(...)`: Route `/lehrer/ipi`, `POST /lehrer/ipi/echtzeit`, Socket `ipi_demo_status` / `ipi_demo_frage` / `ipi_demo_neu`, Tageslimit, Verlauf, Ablauf im Hintergrund |
| `tests/test_ipi_demo.py` | neu | Zugriffsschutz, Ablauf mit nachgebauten Bausteinen, Limit, Echtzeit-Schlüssel |
| `app.py` | ändern | `ipi_demo.einbinden(...)` vor `if __name__ == '__main__':` |
| `templates/ipi_demo.html` | neu | Seite „Ipi live“ |
| `static/ipi/ipi_demo.js` | neu | Aufnahme, Wiedergabe in Reihe, Echtzeit per WebRTC, Anzeige |
| `static/ipi/ipi_demo.css` | neu | Aussehen (Beamer-tauglich) |
| `templates/dashboard.html` | ändern | Knopf „🎙️ Ipi live“ |
| `tools/ipi_demo_probe.py` | neu | Ende-zu-Ende-Messung der Kette ohne Mikrofon (echte Dienste) |
| `.dockerignore` | ändern | `sprachdienst/` gehört nicht ins Server-Image |
| `sprachdienst/dienst.py`, `requirements.txt`, `start.bat`, `pruefen.py` | neu (Task 7) | Lokaler Whisper/XTTS-Dienst auf Port 8090 |

---

### Task 0: Zweig anlegen

- [ ] `cd "D:/KI Projekte/Einfaches digitales AB/pyramidenbau" && git checkout -b ipi-sprache` → `git branch --show-current` zeigt `ipi-sprache`.

---

### Task 1: Sprachbausteine `sprache.py`

**Files:** Create `sprache.py`, Test `tests/test_sprache.py`

- [ ] **Step 1: Failing Test** – `tests/test_sprache.py`

```python
import io
import json
import os
import sys
import urllib.error

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sprache as S  # noqa: E402


class Antwort(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def netz(monkeypatch):
    """Nachgebautes urlopen: merkt sich die Anfragen, liefert der Reihe nach die vorgegebenen Antworten."""
    gesendet, antworten = [], []

    def falsch(req, timeout=None):
        gesendet.append(req)
        a = antworten.pop(0)
        if isinstance(a, Exception):
            raise a
        return Antwort(a)
    monkeypatch.setattr(S.urllib.request, 'urlopen', falsch)
    return gesendet, antworten


def test_saetze_fasst_stuecke_zusammen():
    stuecke = ['Hallo! Ich bin Ipi. Ich ', 'ziehe Steine. Und du?']
    assert list(S.saetze(stuecke)) == ['Hallo! Ich bin Ipi. Ich ziehe Steine.', 'Und du?']


def test_saetze_leer():
    assert list(S.saetze([])) == []


def test_erkennen_openai(netz):
    gesendet, antworten = netz
    antworten.append(json.dumps({'text': ' Bist du ein Sklave? '}).encode())
    assert S.erkennen(b'RIFF..', 'audio/webm;codecs=opus', 'openai', openai_key='sk-x') == 'Bist du ein Sklave?'
    req = gesendet[0]
    assert req.full_url == 'https://api.openai.com/v1/audio/transcriptions'
    assert req.get_header('Authorization') == 'Bearer sk-x'
    assert b'name="model"' in req.data and S.STT_MODELL.encode() in req.data
    assert b'filename="frage.webm"' in req.data and b'RIFF..' in req.data


def test_erkennen_lokal(netz):
    gesendet, antworten = netz
    antworten.append(json.dumps({'text': 'Wer bist du?'}).encode())
    assert S.erkennen(b'xx', 'audio/mp4', 'lokal', dienst_url='http://127.0.0.1:8090') == 'Wer bist du?'
    assert gesendet[0].full_url == 'http://127.0.0.1:8090/stt' and b'filename="frage.mp4"' in gesendet[0].data


def test_erkennen_ohne_schluessel_und_leer(netz):
    with pytest.raises(S.SprachFehler) as e:
        S.erkennen(b'xx', 'audio/webm', 'openai', openai_key='')
    assert e.value.grund == 'aus'
    netz[1].append(json.dumps({'text': '  '}).encode())
    with pytest.raises(S.SprachFehler) as e:
        S.erkennen(b'xx', 'audio/webm', 'openai', openai_key='sk-x')
    assert e.value.grund == 'leer'


def test_fehlercodes(netz):
    netz[1].append(urllib.error.HTTPError('u', 401, 'x', {}, None))
    with pytest.raises(S.SprachFehler) as e:
        S.sprechen('Hallo.', 'openai', openai_key='sk-x')
    assert e.value.grund == 'schluessel'
    netz[1].append(urllib.error.URLError('weg'))
    with pytest.raises(S.SprachFehler) as e:
        S.sprechen('Hallo.', 'openai', openai_key='sk-x')
    assert e.value.grund == 'netz'


def test_sprechen_openai(netz):
    gesendet, antworten = netz
    antworten.append(b'MP3DATEN')
    assert S.sprechen('Ich bin Ipi.', 'openai', openai_key='sk-x', stimme='cedar') == (b'MP3DATEN', 'audio/mpeg')
    body = json.loads(gesendet[0].data)
    assert gesendet[0].full_url == 'https://api.openai.com/v1/audio/speech'
    assert body['voice'] == 'cedar' and body['input'] == 'Ich bin Ipi.' and 'Ipi' in body['instructions']


def test_sprechen_elevenlabs(netz):
    gesendet, antworten = netz
    antworten.append(b'MP3')
    assert S.sprechen('Hallo.', 'elevenlabs', eleven_key='el-1', eleven_stimme='Abc123XYZdef')[1] == 'audio/mpeg'
    req = gesendet[0]
    assert req.full_url.startswith('https://api.elevenlabs.io/v1/text-to-speech/Abc123XYZdef?')
    assert req.get_header('Xi-api-key') == 'el-1'
    with pytest.raises(S.SprachFehler):
        S.sprechen('Hallo.', 'elevenlabs', eleven_key='el-1', eleven_stimme='../boese')


def test_sprechen_lokal(netz):
    gesendet, antworten = netz
    antworten.append(b'WAV')
    assert S.sprechen('Hallo.', 'lokal', dienst_url='http://127.0.0.1:8090') == (b'WAV', 'audio/wav')
    assert json.loads(gesendet[0].data)['text'] == 'Hallo.'


def test_denken_stream(netz):
    gesendet, antworten = netz
    sse = (b'data: {"choices":[{"delta":{"role":"assistant"}}]}\n\n'
           b'data: {"choices":[{"delta":{"content":"Ich bin "}}]}\n\n'
           b'data: {"choices":[{"delta":{"content":"Ipi."}}]}\n\n'
           b'data: [DONE]\n\n')
    antworten.append(sse)
    stuecke = list(S.denken_stream('SYS', [{'rolle': 'user', 'text': 'Wer?'}], key='sk-x', modell='gpt-4.1-mini'))
    assert stuecke == ['Ich bin ', 'Ipi.']
    body = json.loads(gesendet[0].data)
    assert body['stream'] is True and body['messages'][0] == {'role': 'system', 'content': 'SYS'}


def test_echtzeit_schluessel(netz):
    gesendet, antworten = netz
    antworten.append(json.dumps({'value': 'ek_123', 'expires_at': 99}).encode())
    r = S.echtzeit_schluessel('SYS', 'ash', key='sk-x')
    assert r == {'schluessel': 'ek_123', 'ablauf': 99, 'modell': S.ECHTZEIT_MODELL}
    sitzung = json.loads(gesendet[0].data)['session']
    assert sitzung['audio']['input']['turn_detection'] is None
    assert sitzung['audio']['output']['voice'] == 'ash' and sitzung['instructions'] == 'SYS'
    with pytest.raises(S.SprachFehler):
        S.echtzeit_schluessel('SYS', 'boese stimme', key='sk-x')
```

- [ ] **Step 2:** `python -m pytest tests/test_sprache.py -q` → FAIL (`No module named 'sprache'`)

- [ ] **Step 3: `sprache.py` schreiben**

```python
"""Sprachbausteine für den Ipi-Sprach-Demonstrator (nur Lehrkraft).

  erkennen(audio, mime, anbieter, …)    -> Text            anbieter: 'openai' | 'lokal' (Sprachdienst, 4090-PC)
  sprechen(text, anbieter, …)           -> (bytes, mime)   anbieter: 'openai' | 'elevenlabs' | 'lokal'
  denken_stream(system, nachrichten, …) -> Textstücke      (OpenAI Chat Completions, stream=True)
  saetze(stuecke)                       -> ganze Sätze     (zum satzweisen Vertonen)
  echtzeit_schluessel(system, stimme, …) -> kurzlebiger OpenAI-Realtime-Schlüssel (ek_…) für WebRTC im Browser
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
        body, ct = _multipart({'model': STT_MODELL, 'language': 'de', 'response_format': 'json'},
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
    if not text:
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


def saetze(stuecke, mindestlaenge=25):
    """Fasst Textstücke zu Sätzen zusammen; sehr kurze Sätze („Hallo!“) werden mit dem nächsten vertont."""
    puffer = ''
    for s in stuecke:
        puffer += s
        while True:
            schnitt = next((m.end() for m in _ENDE.finditer(puffer) if m.end() >= mindestlaenge), None)
            if schnitt is None:
                break
            satz, puffer = puffer[:schnitt].strip(), puffer[schnitt:]
            if satz:
                yield satz
    if puffer.strip():
        yield puffer.strip()


def echtzeit_schluessel(system, stimme, key):
    if not key:
        raise SprachFehler('aus')
    if stimme not in STIMMEN:
        raise SprachFehler('dienst')
    sitzung = {'type': 'realtime', 'model': ECHTZEIT_MODELL, 'instructions': system,
               'audio': {'input': {'turn_detection': None, 'transcription': {'model': STT_MODELL, 'language': 'de'}},
                         'output': {'voice': stimme}}}
    kopf = {'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'}
    with _anfrage(f'{OPENAI}/realtime/client_secrets', json.dumps({'session': sitzung}).encode(), kopf) as r:
        antwort = _json(r)
    wert = str(antwort.get('value') or '')
    if not wert.startswith('ek_'):
        raise SprachFehler('dienst')
    return {'schluessel': wert, 'ablauf': antwort.get('expires_at'), 'modell': ECHTZEIT_MODELL}
```

- [ ] **Step 4:** `python -m pytest tests/test_sprache.py -q` → `11 passed`

- [ ] **Step 5: Commit** – `git add sprache.py tests/test_sprache.py && git commit -m "Sprachbausteine für Ipi live (OpenAI, ElevenLabs, lokal, Realtime-Schlüssel)"` (mit Co-Authored-By-Zeile)

---

### Task 2: Server-Anbindung `ipi_demo.py`

**Files:** Create `ipi_demo.py`, `tests/test_ipi_demo.py`; Modify `app.py` (vor `if __name__ == '__main__':`), `templates/dashboard.html` (nach Zeile mit `id="tafel-knopf"`), `.dockerignore`

- [ ] **Step 1: Failing Test** – `tests/test_ipi_demo.py`

```python
import os
import sys
import time
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('LEHRER_PASSWORD', 'test')
os.environ['ASYNC_MODE'] = 'threading'
import app as A  # noqa: E402
import ipi_demo as D  # noqa: E402
import sprache as S  # noqa: E402


@pytest.fixture
def lehrer(monkeypatch):
    monkeypatch.setitem(A.KI, 'key', 'sk-test')
    monkeypatch.setitem(A.KI, 'anbieter', 'openai')
    monkeypatch.setitem(A.KI, 'an', True)
    monkeypatch.setattr(D, 'TAGESLIMIT', 60)
    D._zaehler.update(tag=None, n=0)
    c = A.app.test_client()
    c.post('/lehrer/login', data={'password': os.environ['LEHRER_PASSWORD']})
    sc = A.socketio.test_client(A.app, flask_test_client=c)
    yield c, sc
    sc.disconnect()


def warte(sc, name, sekunden=3.0):
    ende, gesehen = time.time() + sekunden, []
    while time.time() < ende:
        gesehen += sc.get_received()
        if any(p['name'] == name for p in gesehen):
            return gesehen
        time.sleep(0.05)
    return gesehen


def test_seite_nur_fuer_lehrkraft(lehrer):
    assert A.app.test_client().get('/lehrer/ipi').status_code == 302
    assert lehrer[0].get('/lehrer/ipi').status_code == 200


def test_schueler_darf_nicht_fragen():
    c = A.app.test_client()
    c.post('/login', data={'pseudonym': 'T' + uuid.uuid4().hex[:8]})
    sc = A.socketio.test_client(A.app, flask_test_client=c)
    assert sc.emit('ipi_demo_frage', {'audio': b'x' * 3000, 'mime': 'audio/webm'}, callback=True) == \
        {'ok': False, 'fehler': 'verboten'}


def test_kette_ablauf(lehrer, monkeypatch):
    _, sc = lehrer
    monkeypatch.setattr(S, 'erkennen', lambda audio, mime, anbieter, **kw: 'Wer bist du?')
    monkeypatch.setattr(S, 'denken_stream', lambda system, nachr, key, modell: iter(['Ich bin Ipi, der ', 'Schlittenzieher aus dem Dorf. Und du?']))
    monkeypatch.setattr(S, 'sprechen', lambda text, anbieter, **kw: (b'TON:' + text.encode(), 'audio/mpeg'))
    res = sc.emit('ipi_demo_frage', {'audio': b'x' * 3000, 'mime': 'audio/webm', 'stt': 'openai', 'tts': 'openai'},
                  callback=True)
    assert res == {'ok': True}
    pakete = warte(sc, 'ipi_demo_fertig')
    namen = [p['name'] for p in pakete]
    assert 'ipi_demo_text' in namen and namen.count('ipi_demo_ton') == 2 and 'ipi_demo_fertig' in namen
    toene = [p['args'][0] for p in pakete if p['name'] == 'ipi_demo_ton']
    assert toene[0]['text'] == 'Ich bin Ipi, der Schlittenzieher aus dem Dorf.' and toene[1]['text'] == 'Und du?'
    assert toene[0]['audio'].startswith(b'TON:') and toene[0]['nr'] == 0
    fertig = [p['args'][0] for p in pakete if p['name'] == 'ipi_demo_fertig'][0]
    assert set(fertig['zeiten']) >= {'erkennen', 'erster_satz', 'erster_ton', 'gesamt'}


def test_tageslimit(lehrer, monkeypatch):
    _, sc = lehrer
    monkeypatch.setattr(D, 'TAGESLIMIT', 0)
    res = sc.emit('ipi_demo_frage', {'audio': b'x' * 3000, 'mime': 'audio/webm', 'stt': 'openai', 'tts': 'openai'},
                  callback=True)
    assert res == {'ok': False, 'fehler': 'limit'}


def test_zu_kurz_und_status(lehrer):
    _, sc = lehrer
    assert sc.emit('ipi_demo_frage', {'audio': b'x', 'mime': 'audio/webm'}, callback=True)['fehler'] == 'kurz'
    st = sc.emit('ipi_demo_status', {}, callback=True)
    assert st['ok'] and st['stt']['openai'] and st['echtzeit'] and st['rest'] == 60


def test_echtzeit_schluessel(lehrer, monkeypatch):
    c, _ = lehrer
    monkeypatch.setattr(S, 'echtzeit_schluessel', lambda system, stimme, key: {'schluessel': 'ek_1', 'ablauf': 1, 'modell': 'm'})
    r = c.post('/lehrer/ipi/echtzeit', json={'stimme': 'ash'})
    assert r.status_code == 200 and r.get_json()['schluessel'] == 'ek_1'
    assert A.app.test_client().post('/lehrer/ipi/echtzeit', json={'stimme': 'ash'}).status_code == 403
```

- [ ] **Step 2:** Dev-Server stoppen, dann `python -m pytest tests/test_ipi_demo.py -q` → FAIL (`No module named 'ipi_demo'`)

- [ ] **Step 3: `ipi_demo.py` schreiben**

```python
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
```

- [ ] **Step 4: In `app.py` direkt vor `if __name__ == '__main__':` einfügen**

```python
# „Ipi live“: Sprach-Demonstrator für die Lehrkraft (ipi_demo.py, sprache.py)
import ipi_demo  # noqa: E402
ipi_demo.einbinden(app, socketio, lehrer_required, lambda: KI, ki_verfuegbar, ki_aufruf)
```

- [ ] **Step 5: `templates/ipi_demo.html` als Platzhalter** (vollständig in Task 3), damit der Seitentest läuft:

```html
<!DOCTYPE html><html lang="de"><head><meta charset="UTF-8"><title>Ipi live</title></head><body>Ipi live</body></html>
```

- [ ] **Step 6: Dashboard-Knopf** – in `templates/dashboard.html` direkt nach der Zeile mit `id="tafel-knopf"`:

```html
    <a class="knopf hell" href="{{ url_for('lehrer_ipi') }}" target="_blank" rel="noopener" title="Sprach-Demonstrator: Ipi per Mikrofon befragen">🎙️ Ipi live</a>
```

- [ ] **Step 7: `.dockerignore`** – Zeile `sprachdienst/` anhängen.

- [ ] **Step 8:** `python -m pytest tests -q` → alle grün (13 bisherige + 11 + 6 = **30 passed**). Danach `rm -rf data .pytest_cache` und `__pycache__` löschen.

- [ ] **Step 9: Commit** – `git add ipi_demo.py tests/test_ipi_demo.py app.py templates/ipi_demo.html templates/dashboard.html .dockerignore && git commit -m "Ipi live: Server-Anbindung (Kette, Echtzeit-Schlüssel, Tageslimit)"`

---

### Task 3: Seite „Ipi live“ (Template, JS, CSS)

**Files:** Modify `templates/ipi_demo.html`; Create `static/ipi/ipi_demo.js`, `static/ipi/ipi_demo.css`

- [ ] **Step 1: `templates/ipi_demo.html`**

```html
<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Ipi live – Sprach-Demonstrator</title>
<link rel="stylesheet" href="{{ url_for('static', filename='ipi/ipi_demo.css', v=v) }}">
</head>
<body>
<header class="kopf">
  <h1>🎙️ Ipi live</h1>
  <span class="hinweis">Sprach-Demonstrator · nur Lehrkraft · Bitte keine echten Namen nennen.</span>
  <a href="{{ url_for('lehrer_dashboard') }}">← Dashboard</a>
</header>
<main class="buehne">
  <div class="figur">
    <canvas id="ipi" role="img" aria-label="Ipi, ein Arbeiter auf der Pyramiden-Baustelle"></canvas>
    <div class="ki-hinweis">KI-Illustration · Antworten und Stimme kommen von einer KI</div>
  </div>
  <section class="steuerung">
    <div class="modus" role="radiogroup" aria-label="Modus">
      <label><input type="radio" name="modus" value="kette" checked> Kette</label>
      <label><input type="radio" name="modus" value="echtzeit"> Echtzeit (OpenAI)</label>
    </div>
    <div class="wahl" id="wahl-kette">
      <label>Erkennung <select id="stt"><option value="openai">OpenAI</option><option value="lokal">Lokal (Whisper)</option></select></label>
      <label>Stimme <select id="tts"><option value="openai">OpenAI</option><option value="elevenlabs">ElevenLabs</option><option value="lokal">Lokal (XTTS)</option></select></label>
    </div>
    <div class="wahl">
      <label>OpenAI-Stimme <select id="stimme"><option>ash</option><option>cedar</option><option>ballad</option><option>echo</option><option>verse</option></select></label>
    </div>
    <button id="sprechen" class="sprechknopf" type="button">🎤 Antippen und fragen</button>
    <div id="status" class="status" aria-live="polite">Lädt …</div>
    <div id="zeiten" class="zeiten"></div>
    <div id="untertitel" class="untertitel" aria-live="polite"></div>
    <div class="unten"><button id="neu" type="button">Neues Gespräch</button><span id="rest"></span></div>
  </section>
</main>
<script src="{{ url_for('static', filename='vendor/socket.io-4.7.5.min.js') }}"></script>
<script src="{{ url_for('static', filename='ipi/ipi.js', v=v) }}"></script>
<script>window.IPI_BASIS = {{ url_for('static', filename='ipi/')|tojson }};</script>
<script src="{{ url_for('static', filename='ipi/ipi_demo.js', v=v) }}"></script>
</body>
</html>
```

- [ ] **Step 2: `static/ipi/ipi_demo.css`**

```css
:root{--sand:#f7ecd6;--rand:#d9bf8c;--braun:#7a5216;--knopf:#a8691d}
*{box-sizing:border-box}
body{margin:0;font-family:"Segoe UI",system-ui,-apple-system,sans-serif;background:#efe6d3;color:#3b2a14}
.kopf{display:flex;flex-wrap:wrap;gap:6px 16px;align-items:baseline;padding:10px 18px;background:var(--sand);
  border-bottom:2px solid var(--rand)}
.kopf h1{margin:0;font-size:22px}.kopf .hinweis{font-size:14px;opacity:.8;flex:1}.kopf a{color:var(--braun);font-weight:700}
.buehne{display:grid;grid-template-columns:minmax(260px,46vh) minmax(300px,1fr);gap:22px;max-width:1200px;
  margin:18px auto;padding:0 16px;align-items:start}
@media (max-width:760px){.buehne{grid-template-columns:1fr}.figur{max-width:360px;margin:0 auto}}
.figur canvas{display:block;width:100%;height:auto;border-radius:16px;background:#e9dcc0;box-shadow:0 8px 24px rgba(60,40,10,.2)}
.ki-hinweis{font-size:12px;opacity:.7;margin-top:6px}
.steuerung{display:flex;flex-direction:column;gap:12px}
.modus,.wahl{display:flex;flex-wrap:wrap;gap:8px 18px;font-size:16px}
.wahl select{font:inherit;padding:4px 6px;border:1.5px solid var(--rand);border-radius:8px;background:#fff}
.wahl option:disabled{color:#aaa}
.sprechknopf{min-height:84px;border:0;border-radius:999px;font:700 24px inherit;font-family:inherit;color:#fff;
  background:var(--knopf);box-shadow:0 6px 0 #7d4c12;cursor:pointer;touch-action:manipulation}
.sprechknopf.nimmt{background:#b3261e;box-shadow:0 6px 0 #7a1712;animation:puls 1.2s infinite}
.sprechknopf:disabled{opacity:.55;cursor:default;animation:none}
@keyframes puls{50%{transform:scale(1.02)}}
.status{min-height:1.4em;font-size:17px;color:var(--braun)}.status.fehler{color:#b3261e}
.zeiten{font:13px ui-monospace,Consolas,monospace;opacity:.85}
.untertitel{min-height:120px;max-height:40vh;overflow-y:auto;background:#fff;border:1.5px solid var(--rand);border-radius:12px;
  padding:10px 14px;font-size:20px;line-height:1.45}
.untertitel p{margin:0 0 8px}.untertitel .wer{font-weight:700;font-size:14px;opacity:.7;margin-right:6px}
.unten{display:flex;gap:14px;align-items:center;font-size:14px}
.unten button{font:inherit;padding:6px 12px;border:1.5px solid var(--rand);border-radius:8px;background:#fff;cursor:pointer}
```

- [ ] **Step 3: `static/ipi/ipi_demo.js`**

```js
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
```

- [ ] **Step 4:** `node --check static/ipi/ipi_demo.js` → keine Ausgabe; `python -m pytest tests -q` (Server gestoppt) → `30 passed`.

- [ ] **Step 5: Sichtprüfung im Browser** (Dev-Server starten, als Lehrkraft anmelden, `/lehrer/ipi`): Seite lädt ohne Konsolenfehler, Ipi wird gezeichnet, Auswahllisten zeigen nicht eingerichtete Bausteine ausgegraut, Restanzeige „Heute noch 60 Fragen“, Dashboard hat den Knopf „🎙️ Ipi live“. Das Mikrofon kann der eingebaute Browser nicht freigeben – den Sprechtest macht Stephan (Task 5).

- [ ] **Step 6: Commit** – `git add templates/ipi_demo.html static/ipi/ipi_demo.js static/ipi/ipi_demo.css && git commit -m "Ipi live: Seite mit Kette und Echtzeit"`

---

### Task 4: Ende-zu-Ende-Messung ohne Mikrofon `tools/ipi_demo_probe.py`

**Files:** Create `tools/ipi_demo_probe.py`

- [ ] **Step 1: Skript schreiben** – erzeugt eine gesprochene Testfrage mit OpenAI-TTS, schickt sie durch die echte Kette (In-Prozess-Socket, Dev-Server vorher stoppen) und misst die Zeiten.

```python
"""Misst die Kette von „Ipi live“ ohne Mikrofon: OpenAI spricht eine Testfrage, die Kette beantwortet sie.

Aufruf (Dev-Server vorher stoppen – importiert app.py):
  python tools/ipi_demo_probe.py [stt] [tts]      stt: openai|lokal, tts: openai|elevenlabs|lokal (Standard openai openai)
Kostet je Lauf etwa einen Cent. Schreibt die Antwort-Tonstücke nach tools/probe_antwort_<n>.mp3|wav (nicht im Repo).
"""
import os
import sys
import time
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL))
os.chdir(WURZEL)
os.environ.setdefault('LEHRER_PASSWORD', 'probe')
os.environ['ASYNC_MODE'] = 'threading'
import app as A  # noqa: E402
import sprache as S  # noqa: E402

stt = sys.argv[1] if len(sys.argv) > 1 else 'openai'
tts = sys.argv[2] if len(sys.argv) > 2 else 'openai'
key = os.environ.get('OPENAI_API_KEY') or (A.KI['key'] if A.KI['anbieter'] == 'openai' else '')
frage, _ = S.sprechen('Ipi, bist du ein Sklave, oder bekommst du einen Lohn?', 'openai', openai_key=key, stimme='coral')
c = A.app.test_client()
c.post('/lehrer/login', data={'password': os.environ['LEHRER_PASSWORD']})
sc = A.socketio.test_client(A.app, flask_test_client=c)
print('Status:', sc.emit('ipi_demo_status', {}, callback=True))
t0 = time.time()
print('Frage gesendet:', sc.emit('ipi_demo_frage', {'audio': frage, 'mime': 'audio/mpeg', 'stt': stt, 'tts': tts}, callback=True))
fertig, n = False, 0
while not fertig and time.time() - t0 < 60:
    for p in sc.get_received():
        d = p['args'][0] if p['args'] else {}
        if p['name'] == 'ipi_demo_text':
            print(f'{time.time() - t0:5.2f}s  Du : {d["text"]}')
        elif p['name'] == 'ipi_demo_ton':
            endung = '.wav' if 'wav' in d['mime'] else '.mp3'
            (WURZEL / 'tools' / f'probe_antwort_{n}{endung}').write_bytes(d['audio'])
            print(f'{time.time() - t0:5.2f}s  Ipi: {d["text"]}  ({len(d["audio"]) // 1024} KB)')
            n += 1
        elif p['name'] == 'ipi_demo_fertig':
            print('Zeiten (Server, ms):', d['zeiten']); fertig = True
        elif p['name'] == 'ipi_demo_fehler':
            print('FEHLER:', d['grund']); fertig = True
    time.sleep(0.05)
```

- [ ] **Step 2:** `.gitignore` um `tools/probe_antwort_*` ergänzen. Dev-Server stoppen, dann `PYTHONIOENCODING=utf8 python tools/ipi_demo_probe.py` → Erwartet: „Du: … Sklave …“, 2–4 Zeilen „Ipi: …“ in der Rolle, `erster_ton` unter 3000 ms. Danach `rm -rf data`.

- [ ] **Step 3:** Eine `probe_antwort_0.mp3` anhören (Stephan) – Stimme passend? Sonst `IPI_TTS_STIMME` / Stimmenliste anpassen.

- [ ] **Step 4: Commit** – `git add tools/ipi_demo_probe.py .gitignore && git commit -m "Ipi live: Ende-zu-Ende-Messung ohne Mikrofon"`

---

### Task 5: ElevenLabs und Mikrofontest (Haltepunkt mit Stephan) ⏸

- [ ] **Step 1:** Stephan fragen, ob die Zeile `ELEVENLABS_API_KEY=…` aus `D:\KI Projekte\3-D Dioramen\.env` in die `.env` des AB kopiert werden darf. Nur kopieren, nicht anzeigen.
- [ ] **Step 2: Stimme wählen.** Per `GET https://api.elevenlabs.io/v1/voices` (Kopf `xi-api-key`) die verfügbaren Stimmen auflisten (Name, Merkmale), Stephan 2–3 männliche Stimmen vorschlagen. Die gewählte ID kommt als `ELEVENLABS_VOICE_ID=…` in die `.env`.
- [ ] **Step 3:** `python tools/ipi_demo_probe.py openai elevenlabs` → `erster_ton` vergleichen. Stephan hört Proben an.
- [ ] **Step 4: Mikrofontest durch Stephan** in Chrome am PC: `http://localhost:5091/lehrer/ipi`. localhost zählt als sichere Seite, das Mikrofon geht also.
  - Kette mit OpenAI-Stimme und mit ElevenLabs testen.
  - Echtzeit mit `ash` und `cedar` testen.
  - Rückmeldung: Verständlichkeit, Wartezeit, Mundbewegung, Stimme.
- [ ] **Step 5:** Befunde einarbeiten, Commit.

---

### Task 6: Abschluss-Review Plan 2 (Teil Cloud)

- [ ] Code-Review-Agent über `git diff main...ipi-sprache` (ohne `docs/`). Prüfen: Schlüssel nie im Browser außer `ek_`, Lehrer-Schutz an allen Einstiegen, Limit, Fehlerwege, iOS-Safari-Besonderheiten (AudioContext, MediaRecorder-Format `audio/mp4`, WebRTC).
- [ ] Befunde beheben, Tests grün, Commit. Danach Stephan fragen, ob `ipi-sprache` nach `main` gemergt werden soll.

---

### Task 7: Lokaler Sprachdienst (optional, Haltepunkt mit Stephan) ⏸

Vor dem Start **ausdrücklich fragen**, mit Größe und Lizenz:
- **Downloads:** torch mit CUDA (ca. 2,5–3 GB), faster-whisper `large-v3-turbo` (ca. 1,6 GB), XTTS-v2 (ca. 1,9 GB).
- **Lizenz:** XTTS-v2 steht unter der Coqui Public Model License, nur nicht-kommerzielle Nutzung. Zustimmung per `COQUI_TOS_AGREED=1`. Das ist Stephans Entscheidung.

**Files:** Create `sprachdienst/requirements.txt`, `sprachdienst/dienst.py`, `sprachdienst/start.bat`, `sprachdienst/pruefen.py`

- [ ] **Step 1: Umgebung** (nach Stephans Ja):

```bash
cd "D:/KI Projekte/Einfaches digitales AB/pyramidenbau/sprachdienst"
py -3.13 -m venv .venv
.venv/Scripts/python -m pip install --upgrade pip
.venv/Scripts/python -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu128
.venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```
Erwartet: `… True`. Falls `coqui-tts` sich mit Python 3.13 nicht installieren lässt: Fehlermeldung zeigen, mit Stephan entscheiden, ob Python 3.12 nachinstalliert wird oder nur Whisper lokal läuft.

`sprachdienst/requirements.txt`:
```
flask>=3.0
faster-whisper>=1.1
coqui-tts>=0.26
numpy
```

- [ ] **Step 2: `sprachdienst/dienst.py`**

```python
"""Lokaler Sprachdienst für „Ipi live“ – läuft nur auf dem PC mit der RTX 4090 (Port 8090, nur 127.0.0.1).

  GET  /status                                  -> {"stt": …, "tts": …, "sprecher": …}
  POST /stt   multipart: audio (Datei), sprache -> {"text": …}          (faster-whisper large-v3-turbo, Deutsch)
  POST /tts   JSON: {"text", "sprache"}         -> audio/wav            (XTTS-v2; Sprecher: IPI_XTTS_SPRECHER
                                                                           oder eigene Probe IPI_STIMME_WAV)
Start: start.bat. Die AB-App findet den Dienst über SPRACHDIENST_URL=http://127.0.0.1:8090.
"""
import io
import os
import tempfile
import threading
import wave

import torch  # noqa: F401  – zuerst laden: bringt die CUDA/cuDNN-Bibliotheken für faster-whisper mit
import numpy as np
from faster_whisper import WhisperModel
from flask import Flask, Response, jsonify, request
from TTS.api import TTS

app = Flask(__name__)
GERAET = 'cuda' if torch.cuda.is_available() else 'cpu'
SPRECHER = os.environ.get('IPI_XTTS_SPRECHER') or 'Damien Black'
STIMME_WAV = os.environ.get('IPI_STIMME_WAV') or ''
_sperre = threading.Lock()                         # GPU-Modelle nacheinander benutzen

print('Lade Whisper …', flush=True)
WHISPER = WhisperModel('large-v3-turbo', device=GERAET, compute_type='float16' if GERAET == 'cuda' else 'int8')
print('Lade XTTS-v2 …', flush=True)
XTTS = TTS('tts_models/multilingual/multi-dataset/xtts_v2').to(GERAET)
RATE = XTTS.synthesizer.output_sample_rate
print(f'Bereit auf {GERAET}. Sprecher: {STIMME_WAV or SPRECHER}', flush=True)


@app.get('/status')
def status():
    return jsonify({'stt': 'faster-whisper large-v3-turbo', 'tts': 'xtts_v2', 'geraet': GERAET,
                    'sprecher': STIMME_WAV or SPRECHER, 'alle_sprecher': list(getattr(XTTS, 'speakers', None) or [])})


@app.post('/stt')
def stt():
    datei = request.files.get('audio')
    if not datei:
        return jsonify({'fehler': 'audio fehlt'}), 400
    endung = os.path.splitext(datei.filename or '')[1] or '.webm'
    with tempfile.NamedTemporaryFile(suffix=endung, delete=False) as f:
        datei.save(f)
        pfad = f.name
    try:
        with _sperre:
            teile, _ = WHISPER.transcribe(pfad, language=request.form.get('sprache') or 'de', beam_size=1, vad_filter=True)
            text = ' '.join(t.text.strip() for t in teile)
    finally:
        os.unlink(pfad)
    return jsonify({'text': text})


@app.post('/tts')
def tts():
    daten = request.get_json(silent=True) or {}
    text = str(daten.get('text') or '').strip()[:600]
    if not text:
        return jsonify({'fehler': 'text fehlt'}), 400
    with _sperre:
        if STIMME_WAV:
            wav = XTTS.tts(text=text, language=daten.get('sprache') or 'de', speaker_wav=STIMME_WAV)
        else:
            wav = XTTS.tts(text=text, language=daten.get('sprache') or 'de', speaker=SPRECHER)
    pcm = (np.clip(np.asarray(wav, dtype=np.float32), -1, 1) * 32767).astype('<i2').tobytes()
    puffer = io.BytesIO()
    with wave.open(puffer, 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(pcm)
    return Response(puffer.getvalue(), mimetype='audio/wav')


if __name__ == '__main__':
    app.run(host='127.0.0.1', port=int(os.environ.get('SPRACHDIENST_PORT') or 8090), threaded=True)
```

- [ ] **Step 3: `sprachdienst/start.bat`**

```bat
@echo off
cd /d "%~dp0"
rem Zustimmung zur Coqui Public Model License (nicht-kommerziell) – von Stephan erteilt am ____
set COQUI_TOS_AGREED=1
.venv\Scripts\python.exe dienst.py
pause
```

- [ ] **Step 4: `sprachdienst/pruefen.py`** – Rundlauf TTS → STT mit Zeiten:

```python
"""Rundlauf-Test des lokalen Sprachdienstes: Text -> XTTS -> Whisper -> Text (Dienst muss laufen)."""
import json
import time
import urllib.request
import uuid

URL = 'http://127.0.0.1:8090'
SATZ = 'Ich bin Ipi und ziehe mit meiner Mannschaft die Steine zur Pyramide.'

print(json.load(urllib.request.urlopen(URL + '/status', timeout=5)))
t = time.time()
req = urllib.request.Request(URL + '/tts', data=json.dumps({'text': SATZ, 'sprache': 'de'}).encode(),
                             headers={'Content-Type': 'application/json'})
wav = urllib.request.urlopen(req, timeout=120).read()
print(f'TTS: {len(wav) // 1024} KB in {time.time() - t:.2f} s')
open('probe_xtts.wav', 'wb').write(wav)
grenze = uuid.uuid4().hex
body = (f'--{grenze}\r\nContent-Disposition: form-data; name="audio"; filename="probe.wav"\r\nContent-Type: audio/wav\r\n\r\n'
        .encode() + wav + f'\r\n--{grenze}--\r\n'.encode())
t = time.time()
req = urllib.request.Request(URL + '/stt', data=body, headers={'Content-Type': f'multipart/form-data; boundary={grenze}'})
text = json.load(urllib.request.urlopen(req, timeout=120))['text']
print(f'STT: „{text}“ in {time.time() - t:.2f} s')
print('OK' if 'Ipi' in text and 'Pyramide' in text else 'ABWEICHUNG – bitte anhören: probe_xtts.wav')
```

- [ ] **Step 5:** `sprachdienst/start.bat` starten (eigenes Fenster), dann `sprachdienst/.venv/Scripts/python sprachdienst/pruefen.py` → `OK`, Zeiten notieren. Stephan hört `probe_xtts.wav`. Für andere Sprecher listet `/status` → `alle_sprecher`; Wahl per `IPI_XTTS_SPRECHER` in `start.bat`.
- [ ] **Step 6:** In der AB-`.env` `SPRACHDIENST_URL=http://127.0.0.1:8090` eintragen. `python tools/ipi_demo_probe.py lokal lokal` → Zeiten mit der Cloud-Kette vergleichen.
- [ ] **Step 7:** `.gitignore` um `sprachdienst/.venv/` und `sprachdienst/probe_xtts.wav` ergänzen. Commit `sprachdienst/` (ohne `.venv`).

---

## Nicht Teil dieses Plans

Online-Stellen über Coolify. Dafür braucht es ein GitHub-Repo, Umgebungsvariablen, https und einen Test auf dem iPad, das passiert nur auf Stephans Wunsch. Ebenfalls nicht enthalten: ein Tunnel zur 4090 aus dem Schulnetz und Sprachmodus für Schüler-iPads.
