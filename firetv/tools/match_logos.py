# Step 1 of the logo refresh: match channels.json names to iptv-org ids.
#   curl -o <iptv>/channels.json https://iptv-org.github.io/api/channels.json
#   curl -o <iptv>/logos.json    https://iptv-org.github.io/api/logos.json
#   python firetv/tools/match_logos.py <iptv> channels.json <iptv>/logo_match.json
import json, re, sys
iptv, cat_path, out = sys.argv[1], sys.argv[2], sys.argv[3]
chs = json.load(open(iptv + '/channels.json', encoding='utf-8'))
logos = json.load(open(iptv + '/logos.json', encoding='utf-8'))
CC = {'Hong Kong': 'HK', 'New York': 'US', 'US Cable': 'US', 'Entertainment': 'US', 'Sports': 'US', 'News': 'US', 'UK': 'UK', 'Canada': 'CA'}
def norm(s):
    s = s.lower().replace('&', 'and').replace('+', 'plus')
    s = re.sub(r'\(.*?\)', '', s)
    s = re.sub(r'\b(hd|tv|channel|network|the|east|us|usa|uk)\b', '', s)
    return re.sub(r'[^a-z0-9]', '', s)
by = {}
for c in chs:
    for n in [c['name']] + c.get('alt_names', []):
        by.setdefault(norm(n), []).append(c)
lg = {}
for l in logos:
    if l.get('feed'): continue
    cur = lg.get(l['channel'])
    # prefer wide-ish PNG of decent size, in-use
    score = (l.get('in_use', False), l.get('format') in ('PNG', 'SVG') , min(l.get('width') or 0, 600))
    if not cur or score > cur[0]: lg[l['channel']] = (score, l['url'])
cat = json.load(open(cat_path, encoding='utf-8'))
res = {}
for g in cat['groups']:
    for ch in g['channels']:
        key = norm(ch['name'])
        cands = by.get(key, [])
        if not cands:   # NY locals: "ABC 7 WABC (New York)" -> callsign
            m = re.search(r'\b([KW][A-Z]{3})\b', ch['name'])
            if m: cands = [c for c in chs if c['name'].upper().startswith(m.group(1)) and c['country'] == 'US']
        cands = [c for c in cands if c['id'] in lg]
        pref = [c for c in cands if c['country'] == CC.get(g['name'])]
        pick = (pref or cands or [None])[0]
        res[ch['name']] = {'id': pick['id'] if pick else None, 'logo': lg[pick['id']][1] if pick else None,
                           'existing': ch.get('logo') or None}
json.dump(res, open(out, 'w', encoding='utf-8'), indent=1, ensure_ascii=False)
miss = [k for k, v in res.items() if not v['logo']]
print('matched', len(res) - len(miss), 'of', len(res)); print('missing:', miss)
