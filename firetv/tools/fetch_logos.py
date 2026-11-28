# Step 2: download, trim, fit to 200x120 and write firetv/assets/logos/*.png + logos.json.
#   python firetv/tools/fetch_logos.py <iptv> <iptv>/logo_match.json channels.json firetv/assets/logos
# Already-present names are skipped (delete logos.json to refetch all). Manual light-tile fixes live in LIGHT below.
import json, sys, io, os, re, time, urllib.request
from PIL import Image
iptv, match_path, cat_path, outdir = sys.argv[1:5]
logos = json.load(open(iptv + '/logos.json', encoding='utf-8'))
match = json.load(open(match_path, encoding='utf-8'))
OVR = {'USA Network': 'USANetwork.us', 'The Weather Channel': 'TheWeatherChannel.us', 'Global': 'GlobalTelevisionNetwork.ca',
       'HOY Info 78': 'HOY78.hk', 'TVB Jade North America': 'Jade.hk', 'ESPN News': 'ESPNews.us',
       'Al Jazeera English': 'AlJazeera.qa', 'DW English': 'DW.de', 'France 24 English': 'France24.fr',
       'ABC 7 WABC (New York)': 'ABC.us', 'CBS 2 New York': 'CBS.us', 'Fox 5 WNYW (New York)': 'Fox.us', 'MSNBC': 'MSNOW.us',
       'Global News National': 'GlobalNews.ca', 'Global News Toronto': 'GlobalNews.ca', 'Global News BC': 'GlobalNewsBC1.ca',
       'Global News Calgary': 'GlobalNews.ca', 'Global News Edmonton': 'GlobalNews.ca', 'Global News Montreal': 'GlobalNews.ca', 'Gusto TV': 'GustoTV.ca'}
def cands(cid):
    ls = [l for l in logos if l['channel'] == cid]
    ls.sort(key=lambda l: (l.get('feed') in (None, 'English'), l.get('in_use', False), 'wikimedia' in l['url'] or 'imgur' in l['url'],
                           min(l.get('width') or 0, 600)), reverse=True)
    return [l['url'] for l in ls]
def get(url, tries=4):
    for i in range(tries):
        try:
            time.sleep(1.2)
            return _get(url)
        except urllib.error.HTTPError as e:
            if e.code != 429 or i == tries - 1: raise
            time.sleep(8 * (i + 1))
def _get(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (logo fetch)'})
    return urllib.request.urlopen(req, timeout=20).read()
os.makedirs(outdir, exist_ok=True)
cat = json.load(open(cat_path, encoding='utf-8'))
prev = os.path.join(outdir, '..', 'logos.json')
result, fails = (json.load(open(prev, encoding='utf-8')) if os.path.exists(prev) else {}), []
for g in cat['groups']:
    for ch in g['channels']:
        name = ch['name']
        if name in result: continue
        cid = OVR.get(name) or match[name]['id']
        urls = (cands(cid) if cid else []) + ([ch['logo']] if ch.get('logo') else [])
        ok = False
        for u in urls:
            try:
                im = Image.open(io.BytesIO(get(u))).convert('RGBA')
            except Exception:
                continue
            bbox = im.getbbox()
            if bbox: im = im.crop(bbox)
            # opaque white background logos: knock nothing out, just flag as light
            im.thumbnail((200, 120), Image.LANCZOS)
            px = [p for p in im.get_flattened_data() if p[3] > 128]
            if not px: continue
            lum = sum(0.2126*p[0] + 0.7152*p[1] + 0.0722*p[2] for p in px) / len(px) / 255
            opaque = len(px) / (im.width * im.height)
            slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')
            im.save(os.path.join(outdir, slug + '.png'), optimize=True)
            # dark artwork on transparency vanishes on a dark tile -> light tile
            result[name] = {'f': 'logos/' + slug + '.png', 'light': bool(lum < 0.38 and opaque < 0.9)}
            ok = True; break
        if not ok: fails.append(name)
# hand-checked: dark artwork the luminance test misses
LIGHT = {'TVB Pearl', 'TVB News', 'CTV', 'Comedy Central'}
import colorsys
for n, v in result.items():
    if n in LIGHT: v['light'] = True
    # brand colour = most common saturated, mid-lightness colour; drives the ambient glow
    im = Image.open(os.path.join(outdir, os.path.basename(v['f']))).convert('RGBA'); im.thumbnail((60, 60))
    buckets = {}
    for r, g, b, a in im.getdata():
        if a < 160: continue
        h, l, s_ = colorsys.rgb_to_hls(r/255, g/255, b/255)
        if l < 0.18 or l > 0.88 or s_ < 0.35: continue
        e = buckets.setdefault((r//32, g//32, b//32), [0, 0, 0, 0]); e[0] += r; e[1] += g; e[2] += b; e[3] += 1
    if buckets:
        r, g, b, c = max(buckets.values(), key=lambda e: e[3]); v['c'] = '%d,%d,%d' % (r//c, g//c, b//c)
    else:
        v.pop('c', None)
json.dump(result, open(os.path.join(outdir, '..', 'logos.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
print('ok', len(result), 'fail', fails)
