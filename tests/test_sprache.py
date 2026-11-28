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
    assert list(S.saetze(stuecke)) == ['Hallo! Ich bin Ipi.', 'Ich ziehe Steine. Und du?']


def test_erster_satz_frueh_raus():
    # der erste Satz darf kurz sein (schneller erster Ton), danach werden kurze Sätze zusammengelegt
    stuecke = ['Ich bin kein Sklave. Ich bin Bauer. ', 'Ja. Und du?']
    assert list(S.saetze(stuecke)) == ['Ich bin kein Sklave.', 'Ich bin Bauer. Ja. Und du?']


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
    assert b'name="prompt"' in req.data and 'Ipi'.encode() in req.data   # Kontext gegen falsche Spracherkennung


def test_erkennen_falsche_schrift_gilt_als_nicht_verstanden(netz):
    for falsch in ('哈喽,EP', '哈喽', 'こんにちは', '…'):            # echter Fall vom 28.11.: „Hallo Ipi“ -> „哈喽,EP“
        netz[1].append(json.dumps({'text': falsch}).encode())
        with pytest.raises(S.SprachFehler) as e:
            S.erkennen(b'xx', 'audio/webm', 'openai', openai_key='sk-x')
        assert e.value.grund == 'leer', falsch
    netz[1].append(json.dumps({'text': 'Hallo Ipi, wie geht’s?'}).encode())
    assert S.erkennen(b'xx', 'audio/webm', 'openai', openai_key='sk-x') == 'Hallo Ipi, wie geht’s?'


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


def test_echtzeit_schluessel_freihaendig(netz):
    gesendet, antworten = netz
    antworten.append(json.dumps({'value': 'ek_9'}).encode())
    vad = {'type': 'server_vad', 'threshold': 0.75, 'prefix_padding_ms': 300, 'silence_duration_ms': 1200,
           'create_response': True, 'interrupt_response': True}
    S.echtzeit_schluessel('SYS', 'cedar', key='sk-x', vad=vad)
    eingang = json.loads(gesendet[0].data)['session']['audio']['input']
    assert eingang['turn_detection'] == vad
    assert eingang['transcription']['language'] == 'de'


def test_begrenzen_hoechstens_drei_saetze():
    stuecke = ['Ich bin Ipi. Ich ziehe Steine.', 'Der Nil ist hoch. Das ist gut.']
    assert list(S.begrenzen(stuecke)) == ['Ich bin Ipi. Ich ziehe Steine.', 'Der Nil ist hoch.']


def test_begrenzen_eine_frage_am_ende():
    # Frage am Ende beendet die Antwort; was danach kommt, wird nicht mehr gesprochen
    assert list(S.begrenzen(['Wir ziehen Schlitten.', 'Willst du mehr wissen?', 'Der Nil ist hoch.'])) == \
        ['Wir ziehen Schlitten.', 'Willst du mehr wissen?']
    # echte Antwort vom 28.11.: zweite Frage wird nicht mehr gesprochen
    stuecke = ['Das kenne ich nicht. Ist das ein Spiel mit einem Ball?',
               'Bei uns spielen die Kinder mit Tonkugeln. Du schaust doch oft zu, oder?']
    assert list(S.begrenzen(stuecke)) == ['Das kenne ich nicht. Ist das ein Spiel mit einem Ball?']


def test_begrenzen_rueckfrage_am_anfang():
    # Rückfrage als erster Satz zählt als die eine Frage; danach darf erzählt werden, aber nicht mehr gefragt
    stuecke = ['Ein Handy? Das kenne ich nicht.', 'Bei uns ruft man laut. Wie sieht es aus?']
    assert list(S.begrenzen(stuecke)) == ['Ein Handy? Das kenne ich nicht.', 'Bei uns ruft man laut.']


def test_begrenzen_leer_und_kurz():
    assert list(S.begrenzen([])) == []
    assert list(S.begrenzen(['Ja.'])) == ['Ja.']
