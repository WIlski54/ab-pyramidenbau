import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('LEHRER_PASSWORD', 'test')
os.environ['ASYNC_MODE'] = 'threading'
import app as A  # noqa: E402


class FalscheAntwort(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_openai_steht_in_der_anbieterliste():
    assert A.KI_ANBIETER['openai']['modell'] == 'gpt-4.1-mini'


def test_ki_aufruf_openai(monkeypatch):
    gesendet = {}

    def falsches_urlopen(req, timeout=None):
        gesendet['url'] = req.full_url
        gesendet['kopf'] = dict(req.header_items())
        gesendet['body'] = json.loads(req.data.decode())
        return FalscheAntwort(json.dumps({'choices': [{'message': {'content': ' Ich bin Ipi. '}}]}).encode())
    monkeypatch.setattr(A.urllib.request, 'urlopen', falsches_urlopen)
    text = A.ki_aufruf('SYSTEM', [{'rolle': 'user', 'text': 'Wer bist du?'}, {'rolle': 'ki', 'text': 'Ipi.'},
                                  {'rolle': 'user', 'text': 'Und?'}],
                       anbieter='openai', modell='gpt-4.1-mini', key='sk-test-123456')
    assert text == 'Ich bin Ipi.'
    assert gesendet['url'] == 'https://api.openai.com/v1/chat/completions'
    assert gesendet['kopf']['Authorization'] == 'Bearer sk-test-123456'
    b = gesendet['body']
    assert b['model'] == 'gpt-4.1-mini' and b['max_completion_tokens'] == A.KI_MAX_TOKENS
    assert [m['role'] for m in b['messages']] == ['system', 'user', 'assistant', 'user']
    assert b['messages'][0]['content'] == 'SYSTEM'
