"""Bilder für Ipi mit dem lokalen ComfyUI (Flux schnell).

  python tools/ipi_bilder.py kandidaten                 Porträt-Kandidaten (Seeds 1–8) -> ROH/kandidat_<seed>.png
  python tools/ipi_bilder.py bogen <praefix>            Kontaktbogen aller ROH/<praefix>*.png -> ROH/bogen_<praefix>.jpg
  python tools/ipi_bilder.py rahmen <basis.png> --mund X,Y,W,H --augen X,Y,W,H
                                                        zeichnet die Rechtecke ein -> ROH/rahmen.png (Kontrolle)
  python tools/ipi_bilder.py varianten <basis.png> --mund X,Y,W,H --augen X,Y,W,H
                                                        Inpainting: mund1..3, augen_zu, seite (Seeds 1–3) -> ROH/<name>_s<seed>.png
  python tools/ipi_bilder.py export basis=<datei> [mund1=<datei> mund2=… mund3=… augen_zu=… seite=…]
                                                        -> static/ipi/ipi_<name>.webp + static/ipi/ebenen.json
Rechtecke in Pixeln des Originals (832×1024). Fehlen mund1–3 beim Export, nutzt ipi.js die Notlösung (Verzerrung).
"""
import json
import sys
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

HOST = 'http://127.0.0.1:8188'
WURZEL = Path(__file__).resolve().parent.parent
ROH = Path(r'D:\KI Projekte\3-D Dioramen\ipi_bilder')
ZIEL = WURZEL / 'static' / 'ipi'
BREITE, HOEHE = 832, 1024
EXPORT_BREITE = 640

PORTRAET = ('head-and-shoulders portrait of an ancient Egyptian farmer working as a laborer at the pyramid building site, '
            'about 30 years old, friendly kind face, looking directly at the viewer, sun-tanned brown skin, '
            'short black hair, simple white linen kilt, bare chest, light dust and sweat on the skin, '
            'background: softly blurred half-finished limestone pyramid with a mud-brick ramp and tiny workers, '
            'painterly digital illustration, warm golden afternoon light, rich detail, '
            'Old Kingdom Egypt around 2560 BC, no wheels, no modern objects, no text, no letters, no signature')
NEUTRAL = 'mouth closed, eyes open'
VARIANTEN = {
    'mund1': ('mund', 'mouth slightly open as if speaking a word', 0.65),
    'mund2': ('mund', 'mouth open, speaking, teeth slightly visible', 0.65),
    'mund3': ('mund', 'mouth wide open in a rounded oh shape, speaking', 0.7),
    'augen_zu': ('augen', 'eyes closed, relaxed eyelids, blinking', 0.6),
    'seite': ('augen', 'eyes looking sideways to the left, thoughtful', 0.6),
}


def post(pfad, daten):
    req = urllib.request.Request(HOST + pfad, data=json.dumps(daten).encode(),
                                 headers={'Content-Type': 'application/json'})
    return json.loads(urllib.request.urlopen(req).read())


def hochladen(pfad):
    grenze = uuid.uuid4().hex
    kopf = (f'--{grenze}\r\nContent-Disposition: form-data; name="image"; filename="{Path(pfad).name}"\r\n'
            'Content-Type: image/png\r\n\r\n').encode()
    fuss = (f'\r\n--{grenze}\r\nContent-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n'
            f'--{grenze}--\r\n').encode()
    req = urllib.request.Request(HOST + '/upload/image', data=kopf + Path(pfad).read_bytes() + fuss,
                                 headers={'Content-Type': f'multipart/form-data; boundary={grenze}'})
    return json.loads(urllib.request.urlopen(req).read())['name']


def ausfuehren(workflow, ausgabe_knoten):
    pid = post('/prompt', {'prompt': workflow, 'client_id': str(uuid.uuid4())})['prompt_id']
    while True:
        h = json.loads(urllib.request.urlopen(f'{HOST}/history/{pid}').read())
        if pid in h and h[pid].get('outputs'):
            b = h[pid]['outputs'][ausgabe_knoten]['images'][0]
            q = urllib.parse.urlencode({'filename': b['filename'], 'subfolder': b['subfolder'], 'type': b['type']})
            return urllib.request.urlopen(f'{HOST}/view?{q}').read()
        if pid in h and h[pid].get('status', {}).get('status_str') == 'error':
            raise RuntimeError(json.dumps(h[pid]['status'])[:500])
        time.sleep(0.4)


def wf_basis(prompt, seed):
    return {
        '1': {'class_type': 'CheckpointLoaderSimple', 'inputs': {'ckpt_name': 'flux1-schnell-fp8.safetensors'}},
        '2': {'class_type': 'CLIPTextEncode', 'inputs': {'text': prompt, 'clip': ['1', 1]}},
        '3': {'class_type': 'CLIPTextEncode', 'inputs': {'text': '', 'clip': ['1', 1]}},
        '4': {'class_type': 'EmptySD3LatentImage', 'inputs': {'width': BREITE, 'height': HOEHE, 'batch_size': 1}},
        '5': {'class_type': 'KSampler', 'inputs': {'model': ['1', 0], 'positive': ['2', 0], 'negative': ['3', 0],
              'latent_image': ['4', 0], 'seed': seed, 'steps': 4, 'cfg': 1.0, 'sampler_name': 'euler',
              'scheduler': 'simple', 'denoise': 1.0}},
        '6': {'class_type': 'VAEDecode', 'inputs': {'samples': ['5', 0], 'vae': ['1', 2]}},
        '7': {'class_type': 'SaveImage', 'inputs': {'images': ['6', 0], 'filename_prefix': 'ipi'}},
    }


def wf_inpaint(prompt, seed, bild, maske, denoise):
    """Nur der Maskenbereich wird neu gemalt; ImageCompositeMasked hält alles außerhalb pixelgleich."""
    return {
        '1': {'class_type': 'CheckpointLoaderSimple', 'inputs': {'ckpt_name': 'flux1-schnell-fp8.safetensors'}},
        '2': {'class_type': 'CLIPTextEncode', 'inputs': {'text': prompt, 'clip': ['1', 1]}},
        '3': {'class_type': 'CLIPTextEncode', 'inputs': {'text': '', 'clip': ['1', 1]}},
        '10': {'class_type': 'LoadImage', 'inputs': {'image': bild}},
        '11': {'class_type': 'LoadImage', 'inputs': {'image': maske}},
        '12': {'class_type': 'ImageToMask', 'inputs': {'image': ['11', 0], 'channel': 'red'}},
        '13': {'class_type': 'VAEEncode', 'inputs': {'pixels': ['10', 0], 'vae': ['1', 2]}},
        '14': {'class_type': 'SetLatentNoiseMask', 'inputs': {'samples': ['13', 0], 'mask': ['12', 0]}},
        '5': {'class_type': 'KSampler', 'inputs': {'model': ['1', 0], 'positive': ['2', 0], 'negative': ['3', 0],
              'latent_image': ['14', 0], 'seed': seed, 'steps': 4, 'cfg': 1.0, 'sampler_name': 'euler',
              'scheduler': 'simple', 'denoise': denoise}},
        '6': {'class_type': 'VAEDecode', 'inputs': {'samples': ['5', 0], 'vae': ['1', 2]}},
        '15': {'class_type': 'ImageCompositeMasked', 'inputs': {'destination': ['10', 0], 'source': ['6', 0],
               'x': 0, 'y': 0, 'resize_source': False, 'mask': ['12', 0]}},
        '7': {'class_type': 'SaveImage', 'inputs': {'images': ['15', 0], 'filename_prefix': 'ipi_var'}},
    }


def rechteck(text):
    x, y, w, h = (int(v) for v in text.split(','))
    return x, y, w, h


def maske(rect, pfad):
    """Weiche Ellipse im Rechteck. Innenabstand 20 %, Unschärfe 5 % -> am Rechteckrand ist die Maske 0,
    so dass ipi.js genau dieses Rechteck aus der Variante über das Grundbild legen kann."""
    x, y, w, h = rect
    m = Image.new('L', (BREITE, HOEHE), 0)
    ImageDraw.Draw(m).ellipse([x + w * 0.2, y + h * 0.2, x + w * 0.8, y + h * 0.8], fill=255)
    m.filter(ImageFilter.GaussianBlur(min(w, h) * 0.05)).convert('RGB').save(pfad)


def argumente():
    a = sys.argv[2:]
    werte = {}
    for i, t in enumerate(a):
        if t in ('--mund', '--augen'):
            werte[t[2:]] = rechteck(a[i + 1])
    return a, werte


def cmd_kandidaten():
    for seed in range(1, 9):
        t = time.time()
        daten = ausfuehren(wf_basis(f'{PORTRAET}, {NEUTRAL}', seed), '7')
        (ROH / f'kandidat_{seed}.png').write_bytes(daten)
        print(f'kandidat_{seed}.png  {time.time() - t:.1f}s', flush=True)


def cmd_bogen(praefix):
    dateien = sorted(ROH.glob(f'{praefix}*.png'))
    if not dateien:
        sys.exit(f'keine Dateien {praefix}*.png in {ROH}')
    kw, kh, spalten = 260, 320, 4
    zeilen = (len(dateien) + spalten - 1) // spalten
    bogen = Image.new('RGB', (kw * spalten, (kh + 24) * zeilen), 'white')
    d = ImageDraw.Draw(bogen)
    for i, p in enumerate(dateien):
        x, y = (i % spalten) * kw, (i // spalten) * (kh + 24)
        bogen.paste(Image.open(p).convert('RGB').resize((kw, kh)), (x, y))
        d.text((x + 6, y + kh + 4), p.name, fill='black')
    ziel = ROH / f'bogen_{praefix}.jpg'
    bogen.save(ziel, quality=88)
    print(ziel)


def cmd_rahmen(basis, rects):
    b = Image.open(ROH / basis).convert('RGB')
    d = ImageDraw.Draw(b)
    for name, farbe in (('mund', 'red'), ('augen', 'cyan')):
        x, y, w, h = rects[name]
        d.rectangle([x, y, x + w, y + h], outline=farbe, width=3)
    b.save(ROH / 'rahmen.png')
    print(ROH / 'rahmen.png')


def cmd_varianten(basis, rects):
    name_bild = hochladen(ROH / basis)
    masken = {}
    for teil in ('mund', 'augen'):
        p = ROH / f'maske_{teil}.png'
        maske(rects[teil], p)
        masken[teil] = hochladen(p)
    (ROH / 'regionen.json').write_text(json.dumps({'basis': basis, 'mund': rects['mund'], 'augen': rects['augen']}),
                                       encoding='utf-8')
    for name, (teil, zusatz, denoise) in VARIANTEN.items():
        for seed in (1, 2, 3):
            t = time.time()
            daten = ausfuehren(wf_inpaint(f'{PORTRAET}, {zusatz}', seed, name_bild, masken[teil], denoise), '7')
            (ROH / f'{name}_s{seed}.png').write_bytes(daten)
            print(f'{name}_s{seed}.png  {time.time() - t:.1f}s', flush=True)


def cmd_export(zuordnung):
    regionen = json.loads((ROH / 'regionen.json').read_text(encoding='utf-8'))
    if 'basis' not in zuordnung:
        sys.exit('basis=<datei> fehlt')
    f = EXPORT_BREITE / BREITE
    hoehe = round(HOEHE * f)
    ZIEL.mkdir(parents=True, exist_ok=True)
    bilder = {}
    for name, datei in zuordnung.items():
        b = Image.open(ROH / datei).convert('RGB').resize((EXPORT_BREITE, hoehe), Image.LANCZOS)
        b.save(ZIEL / f'ipi_{name}.webp', quality=84)
        bilder[name] = f'ipi_{name}.webp'

    def skaliert(r):
        x, y, w, h = r
        return {'x': round(x * f), 'y': round(y * f), 'w': round(w * f), 'h': round(h * f)}
    cfg = {'breite': EXPORT_BREITE, 'hoehe': hoehe, 'mund': skaliert(regionen['mund']),
           'augen': skaliert(regionen['augen']), 'bilder': bilder}
    (ZIEL / 'ebenen.json').write_text(json.dumps(cfg, indent=1), encoding='utf-8')
    print(json.dumps(cfg, indent=1))


def main():
    ROH.mkdir(parents=True, exist_ok=True)
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    befehl = sys.argv[1]
    if befehl == 'kandidaten':
        cmd_kandidaten()
    elif befehl == 'bogen':
        cmd_bogen(sys.argv[2])
    elif befehl in ('rahmen', 'varianten'):
        a, rects = argumente()
        if 'mund' not in rects or 'augen' not in rects:
            sys.exit('--mund X,Y,W,H und --augen X,Y,W,H angeben')
        (cmd_rahmen if befehl == 'rahmen' else cmd_varianten)(a[0], rects)
    elif befehl == 'export':
        cmd_export(dict(t.split('=', 1) for t in sys.argv[2:]))
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
