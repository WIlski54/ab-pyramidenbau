"""Misst die Kette von „Ipi live“ ohne Mikrofon: OpenAI spricht eine Testfrage, die Kette beantwortet sie.

Das Skript nutzt eine eigene Wegwerf-Datenbank (AB_DB_PATH) – die Daten der laufenden App bleiben unberührt,
es kann also auch bei laufendem Dev-Server gestartet werden.

Aufruf:
  python tools/ipi_demo_probe.py [stt] [tts]      stt: openai|lokal, tts: openai|elevenlabs|lokal (Standard openai openai)
Kostet je Lauf etwa einen Cent. Schreibt die Antwort-Tonstücke nach tools/probe_antwort_<n>.mp3|wav (nicht im Repo).
"""
import atexit
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WURZEL))
os.chdir(WURZEL)
_ORDNER = tempfile.mkdtemp(prefix='ab_probe_')                       # eigene Datenbank, nicht data/ab.db
atexit.register(shutil.rmtree, _ORDNER, True)
os.environ['AB_DB_PATH'] = os.path.join(_ORDNER, 'ab_probe.db')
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
