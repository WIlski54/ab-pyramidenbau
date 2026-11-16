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
