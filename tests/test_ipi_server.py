import os
import sys
import time
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('LEHRER_PASSWORD', 'test')
os.environ['ASYNC_MODE'] = 'threading'
import app as A  # noqa: E402


@pytest.fixture
def schueler(monkeypatch):
    monkeypatch.setitem(A.KI, 'key', 'test-schluessel-123')   # unabhängig von .env und Import-Reihenfolge
    monkeypatch.setitem(A.KI, 'an', True)
    c = A.app.test_client()
    c.post('/login', data={'pseudonym': 'T' + uuid.uuid4().hex[:8]})
    sc = A.socketio.test_client(A.app, flask_test_client=c)
    sc.emit('schueler_join', {})
    sc.get_received()
    A.ki_letzte.clear()
    yield sc
    sc.disconnect()


def warte_auf(sc, name, bedingung, sekunden=3.0):
    ende = time.time() + sekunden
    while time.time() < ende:
        for p in sc.get_received():
            if p['name'] == name and bedingung(p['args'][0]):
                return p['args'][0]
        time.sleep(0.05)
    return None


def test_ki_system_nimmt_ipi_fuer_aufgabe_6():
    s = A.ki_system('egal', A.IPI_AUFGABE)
    assert A.IPI_AUFGABE == '6'
    assert 'Ipi' in s and 'Lernhilfe' not in s


def test_ipi_frage_ohne_freigabe(schueler, monkeypatch):
    gesehen = []

    def falsche_ki(system, nachrichten, **kw):
        gesehen.append(system)
        return 'Ich bin Ipi, der Schlittenzieher.'
    monkeypatch.setattr(A, 'ki_aufruf', falsche_ki)
    res = schueler.emit('ki_frage', {'aufgabe': '6', 'text': 'Wer bist du?'}, callback=True)
    assert res == {'ok': True}
    m = warte_auf(schueler, 'ki_nachricht', lambda d: d.get('rolle') == 'ki')
    assert m is not None
    assert m['aufgabe'] == '6' and m['text'].startswith('Ich bin Ipi')
    assert 'Ipi' in gesehen[0]


def test_andere_aufgaben_brauchen_weiter_freigabe(schueler):
    res = schueler.emit('ki_frage', {'aufgabe': '5', 'text': 'Hilfe?'}, callback=True)
    assert res == {'ok': False, 'fehler': 'nicht_freigegeben'}


def test_ipi_folgt_dem_ein_aus_schalter(schueler, monkeypatch):
    monkeypatch.setitem(A.KI, 'an', False)
    res = schueler.emit('ki_frage', {'aufgabe': '6', 'text': 'Wer bist du?'}, callback=True)
    assert res == {'ok': False, 'fehler': 'ki_aus'}
