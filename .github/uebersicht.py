"""Sucht alle Ordner mit index.html, ergänzt apps.json und versions.json und macht fehlende Vorschaubilder.

Eine App kann selbst festlegen, wie ihre Karte aussieht (alles freiwillig, im <head>):
  <title>Name</title>
  <meta name="description" content="Ein kurzer Satz.">
  <meta name="theme-color" content="#2f5fc9">
  <meta name="app:symbol" content="M4 4h16v16H4z">   SVG-Pfad, 24 x 24
  <meta name="app:kategorie" content="musik">       musik, technik, wissen oder spiele
Von Hand gemachte Bilder ("auto": false) bleiben, automatische werden bei jeder Änderung der App erneuert.
Bild neu machen lassen: vorschau/<ordner>.webp löschen."""
import colorsys, datetime, functools, hashlib, html.parser, http.server, io, json, os, pathlib, re, threading

ROOT = pathlib.Path(__file__).resolve().parent.parent
os.chdir(ROOT)
SYMBOLE = [
    (r'druck|etikett|label', 'M7 8V3h10v5M7 17H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1h16a1 1 0 0 1 1 1v7a1 1 0 0 1-1 1h-3M7 14h10v7H7z'),
    (r'foto|bild|kamera|video|display', 'M4 7h3.5L9 4.5h6L16.5 7H20a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V8a1 1 0 0 1 1-1zM16 13a4 4 0 1 1-8 0 4 4 0 0 1 8 0'),
    (r'musik|lied|song|gesang|audio|ton\b', 'M9 18V5l11-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0M20 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0'),
    (r'schicht|kalender|termin|urlaub|datum', 'M4 5h16v16H4zM4 10h16M8 3v4M16 3v4M8 14h2M14 14h2M8 17.5h2'),
    (r'reparatur|werkzeug|wartung|instandhalt|ersatzteil', 'M14.5 6.5a4.5 4.5 0 0 0-6 5.600L3 17.600 6.400 21l5.500-5.500a4.500 4.500 0 0 0 5.600-6L14.500 12 12 9.500z'),
    (r'mess|sensor|monitor|kurve|analy|statistik', 'M3 3v18h18M6 15l4-5 4 3 6-8'),
    (r'karte|\bort|gps|route', 'M12 21s7-6.500 7-12A7 7 0 0 0 5 9c0 5.500 7 12 7 12zM14.500 9a2.500 2.500 0 1 1-5 0 2.500 2.500 0 0 1 5 0'),
    (r'backup|sicher|daten|speicher|lader|download', 'M12 3v11M7.500 10 12 14.500 16.500 10M4 17v4h16v-4'),
    (r'buch|bibel|lesen|lern|anki', 'M12 6.5C10 5 7 4.5 3 4.5v14c4 0 7 .5 9 2 2-1.5 5-2 9-2v-14c-4 0-7 .5-9 2zM12 6.5v14'),
    (r'rechn|kosten|preis|geld|zahl', 'M5 3h14v18H5zM8 7h8M8 12h.01M12 12h.01M16 12h.01M8 16h.01M12 16h.01M16 16h.01'),
    (r'licht|lampe|smart|haus|home', 'M3 11 12 4l9 7M6 9v11h12V9M10 20v-6h4v6'),
]
STANDARD = 'M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z'

# Kategorien der Startseite. Ohne eigene Angabe entscheidet das erste passende Stichwort.
KATEGORIEN = [
    ('spiele', r'spiel|party|quiz|rätsel|familie|stammbaum|weihnacht'),
    ('musik', r'musik|lied|song|gesang|melodie|noten|akkord|audio|licht|bühne|dmx|beamer'),
    ('wissen', r'lern|wissen|erklär|buch|bibel|bibliothek|anki|karteikart|foto'),
    ('technik', r''),
]


class Kopf(html.parser.HTMLParser):
    """Liest Titel und Meta-Angaben."""
    def __init__(self):
        super().__init__(); self.meta, self.title, self._t = {}, '', False
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'title' and not self.title: self._t = True
        if tag == 'meta' and a.get('name') and a.get('content'): self.meta.setdefault(a['name'].lower(), a['content'].strip())
    def handle_endtag(self, tag):
        if tag == 'title': self._t = False
    def handle_data(self, d):
        if self._t: self.title += d


def lies(p):
    try: return json.loads(pathlib.Path(p).read_text('utf8'))
    except (OSError, ValueError): return {}


def farbe(ordner, wunsch):
    """Weißes Symbol muss lesbar sein, sonst eine feste Farbe aus dem Ordnernamen."""
    if re.fullmatch(r'#[0-9a-fA-F]{6}', wunsch or ''):
        r, g, b = (int(wunsch[i:i + 2], 16) for i in (1, 3, 5))
        if 25 < .3 * r + .59 * g + .11 * b < 150: return wunsch.lower()
    h = int(hashlib.sha256(ordner.encode()).hexdigest()[:4], 16) / 65535
    return '#%02x%02x%02x' % tuple(round(x * 255) for x in colorsys.hls_to_rgb(h, .36, .55))


def satz(t):
    t = re.sub(r'\s+', ' ', t).strip(); m = re.match(r'.{15,}?[.!?](?=\s|$)', t); t = m[0] if m else t
    return t if len(t) <= 110 else t[:107].rsplit(' ', 1)[0] + ' …'


alt = {a['id']: a for a in lies('apps.json').get('apps', []) if 'id' in a}
versionen = lies('versions.json')
heute = datetime.date.today().isoformat()
apps, bilder = [], []
ordner = [d.name for d in sorted(ROOT.iterdir()) if d.is_dir() and re.fullmatch(r'[A-Za-z0-9][\w-]*', d.name) and (d / 'index.html').is_file()]
for o in [i for i in alt if i in ordner] + [i for i in ordner if i not in alt]:
    s = (ROOT / o / 'index.html').read_text('utf8', 'replace')
    h, a = hashlib.sha256(s.encode()).hexdigest()[:12], alt.get(o)
    bild = pathlib.Path('vorschau', o + '.webp')
    if a is None or a.get('auto'):
        k = Kopf(); k.feed(s[:200000])
        name = re.sub(r'\s+', ' ', k.title).strip()[:40] or o.replace('-', ' ').capitalize()
        text = satz(k.meta.get('description') or k.meta.get('claude:search') or '')
        symbol = k.meta.get('app:symbol', '')
        if not re.fullmatch(r'[MmLlHhVvCcSsQqTtAaZz0-9 ,.\-]{4,1500}', symbol):
            symbol = next((p for r, p in SYMBOLE if re.search(r, (o + ' ' + name + ' ' + text).lower())), STANDARD)
        a = {'id': o, 'name': name, 'text': text, 'farbe': farbe(o, k.meta.get('theme-color')), 'symbol': symbol, 'auto': True, 'seit': (a or {}).get('seit', heute), 'hash': (a or {}).get('hash', ''), 'kat': (a or {}).get('kat', '')}
    if not bild.is_file() or a.get('auto') and a['hash'] != h: bilder.append((a, bild))
    if a.get('kat') not in [k for k, _ in KATEGORIEN]:
        k = Kopf(); k.feed(s[:200000]); wunsch = k.meta.get('app:kategorie', '')
        a['kat'] = wunsch if wunsch in [x for x, _ in KATEGORIEN] else next(x for x, p in KATEGORIEN if re.search(p, (o + ' ' + a['name'] + ' ' + a['text']).lower()))
    a['hash'] = h; apps.append(a)
    v = re.search(r'''APP_VERSION\s*=\s*["'](\d+(?:\.\d+)*)["']''', s) or re.search(r'const A = \{"id": "[\w-]+", "v": "(\d+(?:\.\d+)*)"', s)
    if v: versionen[o] = v[1]
v = re.search(r'const A = \{"id": "uebersicht", "v": "(\d+(?:\.\d+)*)"', (ROOT / 'index.html').read_text('utf8'))
if v: versionen['uebersicht'] = v[1]
versionen = {k: v for k, v in versionen.items() if k in ordner or k == 'uebersicht'}

if bilder:
    from PIL import Image
    from playwright.sync_api import sync_playwright
    class Still(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a): pass
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Still, directory=str(ROOT)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    pathlib.Path('vorschau').mkdir(exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(channel=os.environ.get('BROWSER_KANAL', 'chrome') or None, args=['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'])
        for a, bild in bilder:
            c = b.new_context(viewport={'width': 412, 'height': 560}, device_scale_factor=1.6, locale='de-DE', timezone_id='Europe/Berlin')
            try:
                g = c.new_page(); g.goto(f"http://127.0.0.1:{srv.server_port}/{a['id']}/", wait_until='domcontentloaded', timeout=90000); g.wait_for_timeout(5000)
                Image.open(io.BytesIO(g.screenshot(timeout=90000))).convert('RGB').save(bild, quality=80, method=6)
                a['bild'] = hashlib.sha256(bild.read_bytes()).hexdigest()[:8]; print('Bild gemacht:', a['id'])
            except Exception as e:
                a['hash'] = ''  # beim nächsten Lauf noch einmal versuchen
                print(f"::warning::Kein Bild für {a['id']}: {str(e)[:200]}")
            c.close()
        b.close()
for a in apps:
    bild = pathlib.Path('vorschau', a['id'] + '.webp'); a['bild'] = hashlib.sha256(bild.read_bytes()).hexdigest()[:8] if bild.is_file() else ''
for bild in pathlib.Path('vorschau').glob('*.webp'):
    if bild.stem not in ordner: bild.unlink()
pathlib.Path('apps.json').write_text(json.dumps({'apps': apps}, ensure_ascii=False, indent=1) + '\n', 'utf8')
pathlib.Path('versions.json').write_text(json.dumps(versionen, indent=2) + '\n', 'utf8')
print(len(apps), 'Apps')
