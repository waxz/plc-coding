"""Convert the deck's slide HTML into one Markdown file for Typst (cmarker).
Usage: html2md.py <deck_project_dir> <out_dir> <local_sha.txt> <asset_sha.txt>"""
import json, re, sys, os, shutil, hashlib, html
from html.parser import HTMLParser
proj, out, local_sha, asset_sha = sys.argv[1:5]
os.makedirs(f'{out}/svg', exist_ok=True); os.makedirs(f'{out}/img', exist_ok=True)
sha2file = dict(l.split()[::1][:2] for l in open(local_sha))            # sha -> local path
blob2sha = dict(l.split()[:2] for l in open(asset_sha))                  # blob id -> sha
class Node:
    def __init__(s, tag, attrs, parent): s.tag, s.attrs, s.parent, s.kids = tag, dict(attrs), parent, []
VOID = {'img', 'br', 'hr', 'meta', 'line', 'rect', 'circle', 'path', 'polygon', 'polyline', 'ellipse', 'stop', 'use'}
class P(HTMLParser):
    def __init__(s): super().__init__(convert_charrefs=True); s.root = Node('root', [], None); s.cur = s.root
    def handle_starttag(s, t, a):
        n = Node(t, a, s.cur); s.cur.kids.append(n)
        if t not in VOID: s.cur = n
    def handle_startendtag(s, t, a): s.cur.kids.append(Node(t, a, s.cur))
    def handle_endtag(s, t):
        n = s.cur
        while n is not s.root and n.tag != t: n = n.parent
        if n is not s.root: s.cur = n.parent
    def handle_data(s, d): s.cur.kids.append(d)
def cls(n): return n.attrs.get('class', '') or ''
def style(n): return n.attrs.get('style', '') or ''
def esc(t): return re.sub(r'([\\*_`\[\]<>#|])', r'\\\1', t)
def inline(n):
    if isinstance(n, str): return esc(re.sub(r'\s+', ' ', n))
    t = n.tag
    if t == 'br': return ' '
    if t in ('svg', 'img', 'aside'): return ''
    inner = ''.join(inline(k) for k in n.kids)
    if t in ('b', 'strong') and inner.strip(): return f'**{inner.strip()}** ' if inner.endswith(' ') else f'**{inner.strip()}**'
    if t in ('i', 'em') and inner.strip(): return f'*{inner.strip()}*'
    return inner
def text(n): return re.sub(r'\s+', ' ', inline(n)).strip()
SVGN = [0]
def px(st, k):
    m = re.search(r'(?<![-\w])' + k + r':\s*(-?[\d.]+)px', st); return float(m.group(1)) if m else None
def lines_of(n):
    out, cur = [], []
    def rec(x):
        if isinstance(x, str): cur.append(re.sub(r'\s+', ' ', x)); return
        if x.tag == 'br' or x.tag in ('p', 'div', 'h3', 'li'):
            if ''.join(cur).strip(): out.append(''.join(cur).strip()); cur.clear()
        if x.tag == 'br': return
        bold = x.tag in ('b', 'strong', 'h3')
        if bold: cur.append('\u0001')
        for k in x.kids: rec(k)
        if bold: cur.append('\u0002')
        if x.tag in ('p', 'div', 'h3', 'li') and ''.join(cur).strip(): out.append(''.join(cur).strip()); cur.clear()
    rec(n)
    if ''.join(cur).strip(): out.append(''.join(cur).strip())
    return [l for l in out if l.replace('\u0001', '').replace('\u0002', '').strip()]
def labels_for(svgn):
    """positioned siblings of the svg (left/top in px) become svg text and boxes"""
    par = svgn.parent; items = []
    ox, oy = px(style(svgn), 'left') or 0, px(style(svgn), 'top') or 0
    for sib in par.kids:
        if isinstance(sib, str) or sib is svgn or sib.tag in ('svg', 'img'): continue
        st = style(sib); l, t = px(st, 'left'), px(st, 'top')
        if l is None or t is None: continue
        l, t = l - ox, t - oy
        w = px(st, 'width') or 200; h = px(st, 'height')
        fs = px(st, 'font-size') or next((px(style(y), 'font-size') for y in walk(sib) if not isinstance(y, str) and px(style(y), 'font-size')), None) or 22
        al = 'middle' if 'text-align:center' in st.replace(' ', '') else ('end' if 'text-align:right' in st.replace(' ', '') else 'start')
        boxed = ('card' in cls(sib).split()) or re.search(r'background:\s*#', st) or 'border:' in st
        fill = (re.search(r'background:\s*(#[0-9A-Fa-f]{3,6})', st) or [None, '#FFFDF9'])[1]
        items.append((l, t, w, h, fs, al, boxed, fill, lines_of(sib))); sib.attrs['data-insvg'] = '1'
    return items
def svg_file(n, sid, labels=()):
    def ser(x):
        if isinstance(x, str): return html.escape(x, quote=False)
        a = ''.join(f' {k}="{html.escape(v or "")}"' for k, v in x.attrs.items())
        if x.tag in VOID and not x.kids: return f'<{x.tag}{a}/>'
        return f'<{x.tag}{a}>' + ''.join(ser(k) for k in x.kids) + f'</{x.tag}>'
    s = ser(n)
    if 'xmlns=' not in s[:200]: s = s.replace('<svg', '<svg xmlns="http://www.w3.org/2000/svg"', 1)
    if labels:
        vb = re.search(r'viewBox="([-\d.]+) ([-\d.]+) ([\d.]+) ([\d.]+)"', s)
        x0, y0, vw, vh = map(float, vb.groups()) if vb else (0, 0, float(n.attrs.get('width', 660)), float(n.attrs.get('height', 460)))
        add = []; X1, Y1 = x0 + vw, y0 + vh; X0, Y0 = x0, y0
        for (l, t, w, h, fs, al, boxed, fill, lines) in labels:
            lh = fs * 1.2; hh = h or (len(lines) * lh + (fs * 0.8 if boxed else 0))
            if boxed: add.append(f'<rect x="{l}" y="{t}" width="{w}" height="{hh}" rx="10" fill="{fill}" stroke="#E2DED4" stroke-width="2"/>')
            tx = l + (w / 2 if al == 'middle' else (w if al == 'end' else (14 if boxed else 0)))
            for k, ln in enumerate(lines):
                segs = re.split(r'(\u0001|\u0002)', ln); out_t = []; b = False
                for sg in segs:
                    if sg == '\u0001': b = True; continue
                    if sg == '\u0002': b = False; continue
                    if sg: out_t.append(f'<tspan font-weight="{"bold" if b else "normal"}" fill="{"#18212F" if b else "#3E4A5C"}">{html.escape(sg)}</tspan>')
                add.append(f'<text x="{tx}" y="{t + (fs*0.6 if boxed else 0) + fs + k*lh}" font-size="{fs}" text-anchor="{al}" font-family="Liberation Sans, sans-serif">{"".join(out_t)}</text>')
            X0, Y0, X1, Y1 = min(X0, l), min(Y0, t), max(X1, l + w), max(Y1, t + hh)
        s = re.sub(r'viewBox="[^"]*"', f'viewBox="{X0} {Y0} {X1-X0} {Y1-Y0}"', s, 1) if vb else s.replace('<svg', f'<svg viewBox="{X0} {Y0} {X1-X0} {Y1-Y0}"', 1)
        s = re.sub(r"(<svg[^>]*?) width=\"[^\"]*\"", r"\1", s, count=1); s = re.sub(r'(<svg[^>]*?) height="[^"]*"', r'\1', s, 1)
        s = s.replace('</svg>', ''.join(add) + '</svg>')
    s = s.replace("font-family=\"Inter, Arial, sans-serif\"", 'font-family="Liberation Sans, sans-serif"').replace("Space Grotesk", "Liberation Sans")
    SVGN[0] += 1; fn = f'svg/{sid}_{SVGN[0]}.svg'; open(f'{out}/{fn}', 'w').write(s); return fn
def image_md(n, sid):
    src, alt = n.attrs.get('src', ''), n.attrs.get('alt', '')
    m = re.search(r'_blob/([0-9a-f]{32})', src)
    path = sha2file.get(blob2sha.get(m.group(1), '')) if m else None
    if path:
        fn = 'img/' + os.path.basename(path); shutil.copy(path, f'{out}/{fn}')
        return f'![{esc(alt)}]({fn})'
    return f'> *Vendor screenshot (not redistributed): {esc(alt)}*'
def card_cell(n):
    parts = []
    for k in n.kids:
        if isinstance(k, str):
            if k.strip(): parts.append(esc(k.strip()))
        elif k.tag == 'h3': parts.append(f'**{text(k)}**')
        elif k.tag == 'ul': parts += ['• ' + text(li) for li in k.kids if not isinstance(li, str) and li.tag == 'li']
        elif k.tag in ('p', 'div', 'span', 'b'): 
            t = text(k)
            if t: parts.append(t)
    return ' '.join(parts).replace('|', '\\|')
def ncols(n):
    c = cls(n); st = style(n)
    for g, k in (('grid2', 2), ('grid3', 3), ('grid4', 4)):
        if g in c.split(): return k
    m = re.search(r'grid-template-columns:\s*([^;]+)', st)
    if not m: return None
    v = m.group(1); r = re.search(r'repeat\((\d+)', v); extra = len(re.findall(r'\d+px|\d+(\.\d+)?fr', re.sub(r'repeat\([^)]*\)', '', v)))
    return (int(r.group(1)) if r else 0) + extra or None
def table_md(n):
    rows = [tr for tr in walk(n) if not isinstance(tr, str) and tr.tag == 'tr']
    out_rows = [[text(td).replace('|', '\\|') for td in tr.kids if not isinstance(td, str) and td.tag in ('td', 'th')] for tr in rows]
    w = max(len(r) for r in out_rows); out_rows = [r + [''] * (w - len(r)) for r in out_rows]
    md = ['| ' + ' | '.join(out_rows[0]) + ' |', '|' + '---|' * w] + ['| ' + ' | '.join(r) + ' |' for r in out_rows[1:]]
    return '\n'.join(md)
def walk(n):
    for k in n.kids:
        yield k
        if not isinstance(k, str): yield from walk(k)
def matrix(sec):
    items = []
    for x in sec.kids:
        if isinstance(x, str) or x.tag in ('svg', 'img', 'aside', 'h1', 'h2') or x.attrs.get('data-title'): continue
        c = cls(x).split()
        if 'eyebrow' in c or 'foot' in c: continue
        if any(not isinstance(y, str) and y.tag in ('svg', 'img') for y in walk(x)): continue
        l, t = px(style(x), 'left'), px(style(x), 'top')
        if l is not None and t is not None: items.append((t, l, x))
    if len(items) < 12: return None
    rows = sorted({round(t / 20) for t, l, x in items}); cols = sorted({round(l / 20) for t, l, x in items})
    grid = [[''] * len(cols) for _ in rows]
    for t, l, x in items:
        grid[rows.index(round(t / 20))][cols.index(round(l / 20))] = (card_cell(x) if x.tag == 'div' else text(x)).replace('|', '\\|')
        x.attrs['data-insvg'] = '1'
    filled = sum(1 for r in grid for c in r if c.strip())
    if filled < 0.6 * len(rows) * len(cols):
        for t, l, x in items: x.attrs.pop('data-insvg', None)
        return None
    grid = [r for r in grid if any(c.strip() for c in r)]
    if not any(grid[0][1:]) or grid[0][0]: grid = [[''] * len(cols)] + grid
    return '| ' + ' | '.join(grid[0]) + ' |\n' + '|' + '---|' * len(cols) + '\n' + '\n'.join('| ' + ' | '.join(r) + ' |' for r in grid[1:])
def block(n, sid, acc):
    if isinstance(n, str):
        if n.strip(): acc.append(esc(n.strip()))
        return
    t, c, st = n.tag, cls(n), style(n)
    if t == 'aside' or 'foot' in c.split() or 'eyebrow' in c.split() or t in ('h1', 'h2') or n.attrs.get('data-title') or n.attrs.get('data-insvg'): return
    if t == 'svg':
        shapes = {y.tag for y in walk(n) if not isinstance(y, str)}
        if not shapes & {'rect', 'polygon', 'circle', 'text', 'ellipse', 'polyline'}: return   # connector arrows only
        acc.append(f'![diagram]({svg_file(n, sid, labels_for(n))})'); return
    if t == 'img': acc.append(image_md(n, sid)); return
    if t == 'table': acc.append(table_md(n)); return
    if t == 'ul': acc.append('\n'.join('- ' + text(li) for li in n.kids if not isinstance(li, str) and li.tag == 'li')); return
    k = ncols(n) if t == 'div' else None
    kids = [x for x in n.kids if not (isinstance(x, str) and not x.strip())]
    if k and kids:
        if any(not isinstance(x, str) and (x.tag == 'svg' or any(not isinstance(y, str) and y.tag in ('img', 'svg') for y in walk(x))) for x in kids):
            for x in kids: block(x, sid, acc)
            return
        cells = [card_cell(x) if not isinstance(x, str) else esc(x.strip()) for x in kids]
        rows = [cells[i:i + k] for i in range(0, len(cells), k)]; rows[-1] += [''] * (k - len(rows[-1]))
        if len(rows) == 1: rows = [[''] * k] + rows; head = 'none'
        acc.append('| ' + ' | '.join(rows[0]) + ' |\n' + '|' + '---|' * k + '\n' + '\n'.join('| ' + ' | '.join(r) + ' |' for r in rows[1:])); return
    if t == 'div' and ('card' in c.split()):
        acc.append(card_cell(n)); return
    if t == 'div' and re.search(r'background:\s*(#14213D|var\(--navy\))', st, re.I):
        acc.append('> ' + text(n)); return
    if t in ('p', 'h3'):
        tx = text(n)
        if tx: acc.append(f'**{tx}**' if t == 'h3' else tx)
        return
    for x in n.kids: block(x, sid, acc)
d = json.load(open(f'{proj}/deck.json'))
md = ['<!-- Generated from the slide HTML by html2md.py; edit this file and rebuild with build.py -->\n']
for sid in d['order']:
    p = P(); p.feed(open(f'{proj}/slides/{sid}.html').read()); sec = next(k for k in p.root.kids if not isinstance(k, str))
    h = next((x for x in walk(sec) if not isinstance(x, str) and x.tag in ('h1', 'h2')), None)
    if h is None: h = next((x for x in walk(sec) if not isinstance(x, str) and 'big' in cls(x).split()), None)
    if h is not None: h.attrs['data-title'] = '1'
    eb = next((x for x in walk(sec) if not isinstance(x, str) and 'eyebrow' in cls(x).split()), None)
    foot = next((x for x in walk(sec) if not isinstance(x, str) and 'foot' in cls(x).split()), None)
    aside = next((x for x in walk(sec) if not isinstance(x, str) and x.tag == 'aside'), None)
    acc = []; mx = matrix(sec)
    if mx: acc.append(mx)
    block(sec, sid, acc)
    kind = 'title' if sid == 'cover' else 'slide'
    md.append(f'<!-- slide: {sid} | {kind} -->')
    if eb: md.append(f'<!-- kicker: {text(eb)} -->')
    md.append(('# ' if kind == 'title' else '## ') + (text(h) if h else sid) + '\n')
    md.append('\n\n'.join(a for a in acc if a.strip()) + '\n')
    if foot:
        ft = text(next((x for x in foot.kids if not isinstance(x, str) and x.tag == 'p'), foot))
        if ft: md.append(f'<!-- source: {ft} -->')
    if aside: md.append('<!-- notes: ' + re.sub(r'\s+', ' ', aside_text := ''.join(k if isinstance(k, str) else text(k) for k in aside.kids)).strip().replace('--', '–') + ' -->')
    md.append('')
# card grids: tables whose header row is empty become header-only tables; deck.typ draws them as cards
lines = '\n'.join(md).split('\n'); res = []; i = 0
while i < len(lines):
    l = lines[i]
    if re.match(r'^\|(\s*\|)+\s*$', l) and i + 2 < len(lines) and lines[i + 1].startswith('|---'):
        j = i + 2; body = []
        while j < len(lines) and lines[j].startswith('|'): body.append(lines[j]); j += 1
        res += [body[0], lines[i + 1]] + body[1:]
        i = j; continue
    res.append(l); i += 1
open(f'{out}/deck.md', 'w').write('\n'.join(res)); print(len(d['order']), 'slides;', SVGN[0], 'svg files')
