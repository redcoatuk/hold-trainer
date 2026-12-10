"""Build freqs.json (UK airfield frequencies) from OurAirports open data.
Usage: python3 tools/build_freqs.py airports.csv airport-frequencies.csv navaids.csv freq-overrides.json freqs.json"""
import csv, json, re, sys, collections

ap_csv, fq_csv, nav_csv, ovr_path, out_path = sys.argv[1:6]
UK = ('GB', 'GG', 'JE', 'IM')
MIL_NAME = re.compile(r'\b(RAF|RNAS|MOD|MoD|Army|Royal Marines|AAC|Air Station)\b')
MIL_ICAO = re.compile(r'^EG(D[A-FH-Z]|O|Q|U|V|W|X|Y)')

def channel(mhz):
    """DME/TACAN channel paired with a VHF nav frequency (ICAO Annex 10 pairing)."""
    if mhz is None or not (108.0 <= mhz <= 117.95): return ''
    if mhz < 112.3:
        n = round((mhz - 108.0) * 20); return f'{17 + n // 2:03d}{"Y" if n % 2 else "X"}'
    n = round((mhz - 112.3) * 20); return f'{70 + n // 2:03d}{"Y" if n % 2 else "X"}'

def category(t, d):
    T, D = t.upper().strip(), (d or '').lower()
    if 'talkdown' in D or T in ('PAR', 'GCA', 'TALKDOWN'): return 'Talkdown'
    if T.startswith('ATIS') or 'atis' in D: return 'ATIS'
    if T in ('GND', 'GRN', 'CLD', 'DEL', 'GROUND') or 'ground' in D or 'delivery' in D: return 'Ground'
    if T.startswith('TWR') or T == 'TOWER' or 'tower' in D: return 'Tower'
    if T.startswith('APP') or T.startswith('DEP') or T == 'RAD/APP' or 'approach' in D: return 'Approach'
    if T in ('RDR', 'RAD', 'RADAR', 'DIR', 'LARS', 'CAC') or 'radar' in D or 'director' in D or 'lars' in D: return 'Radar'
    if T == 'ZONE' or 'zone' in D: return 'Approach'
    return 'Other'

aps = {r['ident']: r for r in csv.DictReader(open(ap_csv, encoding='utf-8'))
       if r['iso_country'] in UK and r['type'] != 'closed'}
out = {}
fixed = dropped = 0
for r in csv.DictReader(open(fq_csv, encoding='utf-8')):
    a = r['airport_ident']
    if a not in aps: continue
    try: f = float(r['frequency_mhz'])
    except ValueError: dropped += 1; continue
    note = ''
    if 22.5 <= f < 40:          # military UHF stored without its last digit's decimal shift, e.g. 27.572 -> 275.72
        f = round(f * 10, 3); note = 'corrected'; fixed += 1
    if not (108 <= f <= 137 or 225 <= f <= 400): dropped += 1; continue
    ap = aps[a]
    if r['type'].upper().startswith('ILS') or 'ils' in (r['description'] or '').lower():
        e = out.setdefault(a, {'n': ap['name'], 'm': ap['municipality'], 'g': ap['gps_code'] or a,
                               'mil': bool(MIL_ICAO.match(a) or MIL_NAME.search(ap['name'])), 'f': []})
        e.setdefault('nav', []).append(['ILS', '', f'{f:.2f}', channel(f), (r['description'] or r['type']).strip()])
        continue
    e = out.setdefault(a, {'n': ap['name'], 'm': ap['municipality'], 'g': ap['gps_code'] or a,
                           'mil': bool(MIL_ICAO.match(a) or MIL_NAME.search(ap['name'])), 'f': []})
    e['f'].append([category(r['type'], r['description']), round(f, 3), (r['description'] or r['type']).strip(), r['type'].strip(), note])

for r in csv.DictReader(open(nav_csv, encoding='utf-8')):
    a = r['associated_airport']
    if a not in aps or r['iso_country'] not in UK: continue
    ap = aps[a]
    e = out.setdefault(a, {'n': ap['name'], 'm': ap['municipality'], 'g': ap['gps_code'] or a,
                           'mil': bool(MIL_ICAO.match(a) or MIL_NAME.search(ap['name'])), 'f': []})
    t = r['type']; khz = float(r['frequency_khz'] or 0)
    freq = f'{khz:.0f} kHz' if t.startswith('NDB') else (f'{khz/1000:.2f}' if khz else '')
    ch = (r['dme_channel'] or '').strip()
    if ch and ch[:-1].isdigit(): ch = f'{int(ch[:-1]):03d}{ch[-1]}'
    e.setdefault('nav', []).append([t, r['ident'], freq, ch, r['name']])

try:
    ovr = json.load(open(ovr_path, encoding='utf-8'))
except FileNotFoundError:
    ovr = {}
for icao, v in ovr.items():
    if icao.startswith('_'): continue
    e = out.setdefault(icao, {'n': v.get('name', icao), 'm': '', 'g': icao, 'mil': bool(MIL_ICAO.match(icao)), 'f': []})
    if 'name' in v: e['n'] = v['name']
    if 'mil' in v: e['mil'] = v['mil']
    if v.get('replace'): e['f'] = []
    for x in v.get('remove', []): e['f'] = [q for q in e['f'] if abs(q[1] - x) > 0.0005]
    for x in v.get('add', []): e['f'].append([x['cat'], x['mhz'], x.get('desc', x['cat']), x['cat'], 'local'])
    for x in v.get('ils', []):
        e.setdefault('nav', []).append(['ILS', x.get('ident', ''), f"{x['mhz']:.2f}", x.get('ch') or channel(x['mhz']), ('Runway ' + x['rwy']) if x.get('rwy') else x.get('desc', '')])
    for x in v.get('nav', []):
        e.setdefault('nav', []).append([x.get('type', ''), x.get('ident', ''), x.get('freq', ''), x.get('ch', ''), x.get('desc', '')])

# freq-entries.csv (next to the overrides file): any airfield listed here has its OurAirports
# frequencies replaced by these rows. Category ILS adds an ILS line (channel worked out from MHz).
import os
ent_path = os.path.join(os.path.dirname(ovr_path) or '.', 'freq-entries.csv')
CATS = {'atis': 'ATIS', 'ground': 'Ground', 'gnd': 'Ground', 'tower': 'Tower', 'twr': 'Tower', 'approach': 'Approach', 'app': 'Approach',
        'radar': 'Radar', 'talkdown': 'Talkdown', 'par': 'Talkdown', 'other': 'Other', 'ils': 'ILS'}
if os.path.exists(ent_path):
    rows = [r for r in csv.DictReader(open(ent_path, encoding='utf-8-sig')) if (r.get('ICAO') or '').strip()]
    seen = set()
    for r in rows:
        icao = r['ICAO'].strip().upper()
        cat = CATS.get((r.get('Category') or '').strip().lower())
        try: mhz = float((r.get('MHz') or '').strip())
        except ValueError: print('skipped (bad MHz):', r); continue
        if not cat: print('skipped (unknown category):', r); continue
        e = out.setdefault(icao, {'n': aps[icao]['name'] if icao in aps else icao, 'm': aps[icao]['municipality'] if icao in aps else '',
                                  'g': icao, 'mil': bool(MIL_ICAO.match(icao)), 'f': []})
        if icao not in seen:
            seen.add(icao); e['f'] = []; e['nav'] = [n for n in e.get('nav', []) if n[0] != 'ILS']
        desc = (r.get('Description') or '').strip()
        if cat == 'ILS':
            rwy = (r.get('Runway') or '').strip()
            e.setdefault('nav', []).append(['ILS', (r.get('ILS Ident') or '').strip(), f'{mhz:.2f}', channel(mhz), ('Runway ' + rwy) if rwy else desc])
        else:
            e['f'].append([cat, round(mhz, 3), desc or cat, cat, 'local'])
    print(f'{len(rows)} rows from freq-entries.csv for {len(seen)} airfields')

for e in out.values():
    e['f'].sort(key=lambda q: (q[1] > 200, q[1]))
json.dump(out, open(out_path, 'w', encoding='utf-8'), separators=(',', ':'), ensure_ascii=False)
print(f'{len(out)} airfields, {sum(len(e["f"]) for e in out.values())} frequencies, {fixed} UHF corrected, {dropped} dropped')
