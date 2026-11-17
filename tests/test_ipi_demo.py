import os
import sys
import threading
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
    res = sc.emit('ipi_demo_frage', {'audio': b'x' * 3000, 'mime': 'audio/webm', 'stt': 'openai', 'tts': 'openai',
                                      'nr': 7}, callback=True)
    assert res == {'ok': True}
    pakete = warte(sc, 'ipi_demo_fertig')
    namen = [p['name'] for p in pakete]
    assert 'ipi_demo_text' in namen and namen.count('ipi_demo_ton') == 2 and 'ipi_demo_fertig' in namen
    toene = [p['args'][0] for p in pakete if p['name'] == 'ipi_demo_ton']
    assert toene[0]['text'] == 'Ich bin Ipi, der Schlittenzieher aus dem Dorf.' and toene[1]['text'] == 'Und du?'
    assert toene[0]['audio'].startswith(b'TON:') and toene[0]['nr'] == 0
    fertig = [p['args'][0] for p in pakete if p['name'] == 'ipi_demo_fertig'][0]
    assert set(fertig['zeiten']) >= {'erkennen', 'erster_satz', 'erster_ton', 'gesamt'}
    eigene = [p['args'][0] for p in pakete if p['name'] in ('ipi_demo_text', 'ipi_demo_ton', 'ipi_demo_fertig')]
    assert eigene and all(d['frage'] == 7 for d in eigene)
    assert not fertig.get('abgebrochen')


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
    monkeypatch.setattr(S, 'echtzeit_schluessel',
                        lambda system, stimme, key, vad=None: {'schluessel': 'ek_1', 'ablauf': 1, 'modell': 'm'})
    r = c.post('/lehrer/ipi/echtzeit', json={'stimme': 'ash'})
    assert r.status_code == 200 and r.get_json()['schluessel'] == 'ek_1'
    assert A.app.test_client().post('/lehrer/ipi/echtzeit', json={'stimme': 'ash'}).status_code == 403


def frage(sc, nr=1, **extra):
    daten = {'audio': b'x' * 3000, 'mime': 'audio/webm', 'stt': 'openai', 'tts': 'openai', 'nr': nr}
    daten.update(extra)
    return sc.emit('ipi_demo_frage', daten, callback=True)


def test_baustein_nicht_eingerichtet_zaehlt_nicht(lehrer, monkeypatch):
    _, sc = lehrer
    monkeypatch.delenv('SPRACHDIENST_URL', raising=False)
    vorher = D._rest()
    assert frage(sc, tts='lokal') == {'ok': False, 'fehler': 'aus'}
    assert frage(sc, stt='lokal') == {'ok': False, 'fehler': 'aus'}
    assert D._rest() == vorher


def test_echtzeit_ungueltige_stimme_zaehlt_nicht(lehrer, monkeypatch):
    c, _ = lehrer
    aufrufe = []
    monkeypatch.setattr(S, 'echtzeit_schluessel', lambda *a, **kw: aufrufe.append(1))
    vorher = D._rest()
    r = c.post('/lehrer/ipi/echtzeit', json={'stimme': 'boese', 'freihaendig': True})
    assert r.status_code == 400 and r.get_json()['fehler'] == 'ungueltig'
    assert D._rest() == vorher and not aufrufe


def test_echtzeit_freihaendig_vad(lehrer, monkeypatch):
    c, _ = lehrer
    gesehen = []

    def falsch(system, stimme, key, vad=None):
        gesehen.append(vad)
        return {'schluessel': 'ek_2', 'ablauf': 1, 'modell': 'm'}
    monkeypatch.setattr(S, 'echtzeit_schluessel', falsch)
    r = c.post('/lehrer/ipi/echtzeit', json={'stimme': 'cedar', 'freihaendig': True, 'pause_ms': 99999, 'laut': True})
    assert r.status_code == 200
    vad = gesehen[-1]
    assert vad['type'] == 'server_vad' and vad['silence_duration_ms'] == 3000 and vad['threshold'] == 0.75
    assert vad['create_response'] is True and vad['interrupt_response'] is True and vad['prefix_padding_ms'] == 300
    c.post('/lehrer/ipi/echtzeit', json={'stimme': 'ash', 'freihaendig': True, 'pause_ms': 10})
    assert gesehen[-1]['silence_duration_ms'] == 500 and gesehen[-1]['threshold'] == 0.5
    c.post('/lehrer/ipi/echtzeit', json={'stimme': 'ash', 'freihaendig': True, 'pause_ms': 'viel'})
    assert gesehen[-1]['silence_duration_ms'] == 1200
    c.post('/lehrer/ipi/echtzeit', json={'stimme': 'ash', 'freihaendig': False, 'pause_ms': 800})
    assert gesehen[-1] is None


def test_fehler_beim_sprechen_laesst_verlauf_abwechselnd(lehrer, monkeypatch):
    _, sc = lehrer
    monkeypatch.setattr(S, 'erkennen', lambda audio, mime, anbieter, **kw: 'Hast du Hunger?')
    monkeypatch.setattr(S, 'denken_stream', lambda system, nachr, key, modell: iter(['Ja, immer. Brot gibt es mittags.']))

    def kaputt(text, anbieter, **kw):
        raise S.SprachFehler('netz')
    monkeypatch.setattr(S, 'sprechen', kaputt)
    assert frage(sc, nr=4) == {'ok': True}
    pakete = warte(sc, 'ipi_demo_fehler')
    fehler = [p['args'][0] for p in pakete if p['name'] == 'ipi_demo_fehler']
    assert fehler == [{'grund': 'netz', 'frage': 4}]
    assert all(not v or v[-1]['rolle'] != 'user' for v in D._verlauf.values())


def test_mime_mit_zeilenumbruch_wird_ersetzt(lehrer, monkeypatch):
    _, sc = lehrer
    mimes = []

    def erkennen(audio, mime, anbieter, **kw):
        mimes.append(mime)
        return 'Wer bist du?'
    monkeypatch.setattr(S, 'erkennen', erkennen)
    monkeypatch.setattr(S, 'denken_stream', lambda system, nachr, key, modell: iter(['Ich bin Ipi.']))
    monkeypatch.setattr(S, 'sprechen', lambda text, anbieter, **kw: (b'TON', 'audio/mpeg'))
    assert frage(sc, nr=2, mime='audio/webm\r\nX-Boese: 1') == {'ok': True}
    warte(sc, 'ipi_demo_fertig')
    assert mimes == ['audio/webm']
    assert frage(sc, nr=3, mime='audio/mp4') == {'ok': True}
    warte(sc, 'ipi_demo_fertig')
    assert mimes[-1] == 'audio/mp4'


def test_stopp_bricht_antwort_ab(lehrer, monkeypatch):
    _, sc = lehrer
    gestartet, weiter, gesprochen = threading.Event(), threading.Event(), []
    monkeypatch.setattr(S, 'erkennen', lambda audio, mime, anbieter, **kw: 'Erzähl mir alles!')
    monkeypatch.setattr(S, 'denken_stream', lambda system, nachr, key, modell: iter(
        ['Ich stehe früh auf. ', 'Dann ziehe ich mit den anderen Steine. ', 'Abends gibt es Brot und Bier.']))

    def sprechen(text, anbieter, **kw):
        gesprochen.append(text)
        if len(gesprochen) == 1:
            gestartet.set()
            weiter.wait(3)                  # der erste Satz wird erst fertig, nachdem gestoppt wurde
        return b'TON', 'audio/mpeg'
    monkeypatch.setattr(S, 'sprechen', sprechen)
    assert frage(sc, nr=9) == {'ok': True}
    assert gestartet.wait(3)
    assert sc.emit('ipi_demo_stopp', {'frage': 9}, callback=True) == {'ok': True}
    weiter.set()
    pakete = warte(sc, 'ipi_demo_fertig')
    toene = [p for p in pakete if p['name'] == 'ipi_demo_ton']
    fertig = [p['args'][0] for p in pakete if p['name'] == 'ipi_demo_fertig']
    assert len(toene) < 3 and len(gesprochen) < 3
    assert fertig and fertig[0]['abgebrochen'] is True and fertig[0]['frage'] == 9
    eigener = [v for v in D._verlauf.values() if v and v[-1]['text'] == 'Ich stehe früh auf.']
    assert eigener and [e['rolle'] for e in eigener[0][-2:]] == ['user', 'ki']
    # eine neue Frage (höhere Nummer) läuft danach normal durch
    assert frage(sc, nr=10) == {'ok': True}
    pakete = warte(sc, 'ipi_demo_fertig')
    fertig = [p['args'][0] for p in pakete if p['name'] == 'ipi_demo_fertig']
    assert fertig and not fertig[0].get('abgebrochen')


def test_stopp_nur_fuer_lehrkraft():
    c = A.app.test_client()
    c.post('/login', data={'pseudonym': 'T' + uuid.uuid4().hex[:8]})
    sc = A.socketio.test_client(A.app, flask_test_client=c)
    assert sc.emit('ipi_demo_stopp', {'frage': 1}, callback=True) == {'ok': False, 'fehler': 'verboten'}
