"""Bilder für Ipi mit dem lokalen ComfyUI (Flux schnell für das Porträt, AdvancedLivePortrait für Mund/Augen).

  python tools/ipi_bilder.py kandidaten                 Porträt-Kandidaten (Seeds 1–8) -> ROH/kandidat_<seed>.png
  python tools/ipi_bilder.py bogen <praefix>            Kontaktbogen aller ROH/<praefix>*.png -> ROH/bogen_<praefix>.jpg
  python tools/ipi_bilder.py rahmen <basis.png> --mund X,Y,W,H --augen X,Y,W,H
                                                        zeichnet die Rechtecke ein -> ROH/rahmen.png (Kontrolle)
  python tools/ipi_bilder.py varianten <basis.png> --mund X,Y,W,H --augen X,Y,W,H
                                                        LivePortrait-Ausdrücke -> ROH/lp_basis.png + lp_mund1..3, lp_augen_zu, lp_seite
                                                        (Vorschau weich in lp_basis eingeblendet; rohe Ausgaben als lp_<name>_roh.png)
  python tools/ipi_bilder.py export basis=<datei> [mund1=<datei> mund2=… mund3=… augen_zu=… seite=…]
                                                        -> static/ipi/ipi_basis.webp, Varianten als RGBA-Ausschnitt ipi_<name>.webp, ebenen.json
Rechtecke in Pixeln des Originals (832×1024). Fehlen mund1–3 beim Export, nutzt ipi.js die Notlösung (Verzerrung).
Flux-schnell-Inpainting wurde verworfen (graue Flecken, Mund öffnet nicht); LivePortrait braucht die ComfyUI-Erweiterung
„ComfyUI-AdvancedLivePortrait“ (Knoten ExpressionEditor).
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
# LivePortrait ExpressionEditor: Regler je Variante (Rest 0). LivePortrait berechnet das ganze Gesicht neu und
# bewegt beim Mundöffnen den Kopf leicht mit – deshalb wird auch das Grundbild mit LivePortrait erzeugt (alle Regler 0)
# und jede Variante nur innerhalb ihrer weichen Maske eingeblendet.
LP_NULL = dict(rotate_pitch=0, rotate_yaw=0, rotate_roll=0, blink=0, eyebrow=0, wink=0, pupil_x=0, pupil_y=0,
               aaa=0, eee=0, woo=0, smile=0, src_ratio=1, sample_ratio=1, crop_factor=2)
# Mund als Daumenkino: 9 fein gestufte Öffnungen (mund1 … mund9). ipi.js zeigt immer genau EINE Stufe – kein
# Überblenden zweier Mundformen (das ließ Zähne durch geschlossene Lippen scheinen). Ab aaa ≈ 80 senkt sich auch
# der Unterkiefer sichtbar; 120 wirkt bei den unteren Zähnen unnatürlich, daher höchstens 110.
MUND_STUFEN = (12, 24, 36, 48, 61, 73, 85, 97, 110)
VARIANTEN = {
    'basis': (None, {}),
    **{f'mund{i}': ('mund', {'aaa': a}) for i, a in enumerate(MUND_STUFEN, 1)},
    # Mundformen für natürlicheres Sprechen (ipi.js wählt sie nach Klangfarbe bzw. Vokal): gerundet (O/U) und breit
    # (E/I). Stärkeres eee wirkte als Grinsen mit zu vielen Zähnen – daher sanft, die dritte Stufe mit smile -0,3.
    'o1': ('mund', {'woo': 8, 'aaa': 10}), 'o2': ('mund', {'woo': 12, 'aaa': 30}), 'o3': ('mund', {'woo': 15, 'aaa': 55}),
    'e1': ('mund', {'eee': 4, 'aaa': 8}), 'e2': ('mund', {'eee': 6, 'aaa': 20}),
    'e3': ('mund', {'eee': 6, 'aaa': 40, 'smile': -0.3}),
    'augen_zu': ('augen', {'blink': -20}),
    'seite': ('augen', {'pupil_x': 15, 'pupil_y': 8}),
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


def wf_ausdruck(bild, regler):
    return {
        '1': {'class_type': 'LoadImage', 'inputs': {'image': bild}},
        '2': {'class_type': 'ExpressionEditor', 'inputs': dict(LP_NULL, **regler, src_image=['1', 0])},
        '3': {'class_type': 'SaveImage', 'inputs': {'images': ['2', 0], 'filename_prefix': 'ipi_lp'}},
    }


def rechteck(text):
    x, y, w, h = (int(v) for v in text.split(','))
    return x, y, w, h


def maske(rect):
    """Weiche Ellipse im Rechteck. Innenabstand 12 %, Unschärfe σ = 3,5 % (≈ 3σ < 12 %) -> am Rechteckrand ist die
    Maske 0, so dass ipi.js genau dieses Rechteck aus der Variante über das Grundbild legen kann."""
    x, y, w, h = rect
    m = Image.new('L', (BREITE, HOEHE), 0)
    ImageDraw.Draw(m).ellipse([x + w * 0.12, y + h * 0.12, x + w * 0.88, y + h * 0.88], fill=255)
    return m.filter(ImageFilter.GaussianBlur(min(w, h) * 0.035))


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


def cmd_varianten(quelle, rects):
    bild = hochladen(ROH / quelle)
    masken = {teil: maske(rects[teil]) for teil in ('mund', 'augen')}
    (ROH / 'regionen.json').write_text(json.dumps({'quelle': quelle, 'mund': rects['mund'], 'augen': rects['augen']}),
                                       encoding='utf-8')
    grund = None
    for name, (teil, regler) in VARIANTEN.items():        # 'basis' kommt zuerst
        t = time.time()
        roh = ROH / f'lp_{name}_roh.png'                     # unveränderte LivePortrait-Ausgabe (für den Export)
        roh.write_bytes(ausfuehren(wf_ausdruck(bild, regler), '3'))
        b = Image.open(roh).convert('RGB')
        if b.size != (BREITE, HOEHE):
            sys.exit(f'{roh.name}: {b.size[0]}×{b.size[1]} statt {BREITE}×{HOEHE} – Quelle muss {BREITE}×{HOEHE} sein')
        if teil is None:
            grund = b
            b.save(ROH / f'lp_{name}.png')
        else:                                                # Vorschau: weich ins Grundbild eingeblendet
            Image.composite(b, grund, masken[teil]).save(ROH / f'lp_{name}.png')
        print(f'lp_{name}.png  {time.time() - t:.1f}s', flush=True)


def cmd_export(zuordnung):
    """basis als ganzes Bild; Varianten als Ausschnitt ihres Rechtecks mit weicher Alpha-Maske (RGBA-WebP).
    So blendet jede Variante weich ins Grundbild, egal wie die verlustbehaftete Kompression rundet."""
    regionen = json.loads((ROH / 'regionen.json').read_text(encoding='utf-8'))
    if 'basis' not in zuordnung:
        sys.exit('basis=<datei> fehlt')
    f = EXPORT_BREITE / BREITE
    hoehe = round(HOEHE * f)

    def skaliert(r):
        x, y, w, h = r
        return {'x': round(x * f), 'y': round(y * f), 'w': round(w * f), 'h': round(h * f)}
    ZIEL.mkdir(parents=True, exist_ok=True)
    for alt in ZIEL.glob('ipi_*.webp'):
        alt.unlink()
    bilder = {}
    for name, datei in zuordnung.items():
        quelle = ROH / datei
        if name == 'basis':
            Image.open(quelle).convert('RGB').resize((EXPORT_BREITE, hoehe), Image.LANCZOS) \
                .save(ZIEL / 'ipi_basis.webp', quality=86)
        else:
            teil = VARIANTEN[name][0]
            roh = quelle.with_name(quelle.stem + '_roh.png')
            x, y, w, h = regionen[teil]
            ziel = skaliert(regionen[teil])
            stueck = Image.open(roh if roh.exists() else quelle).convert('RGB').crop((x, y, x + w, y + h))
            stueck.putalpha(maske(regionen[teil]).crop((x, y, x + w, y + h)))
            stueck.resize((ziel['w'], ziel['h']), Image.LANCZOS).save(ZIEL / f'ipi_{name}.webp', quality=88)
        bilder[name] = f'ipi_{name}.webp'
    cfg = {'breite': EXPORT_BREITE, 'hoehe': hoehe, 'mund': skaliert(regionen['mund']),
           'augen': skaliert(regionen['augen']), 'ausschnitte': True, 'bilder': bilder}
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
