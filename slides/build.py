"""Build the slides from deck.md with Typst: a PDF, one SVG per slide, and an HTML viewer.
Usage: python build.py [out_dir]   (needs: pip install typst)"""
import html, json, os, re, sys
import typst

here = os.path.dirname(os.path.abspath(__file__))
out = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, 'build'))
os.makedirs(os.path.join(out, 'svg'), exist_ok=True)
typ = os.path.join(here, 'deck.typ')

pdf = typst.compile(typ)
open(os.path.join(out, 'deck.pdf'), 'wb').write(pdf)
pages = typst.compile(typ, format='svg')
pages = pages if isinstance(pages, list) else [pages]
for f in os.listdir(os.path.join(out, 'svg')):
    os.remove(os.path.join(out, 'svg', f))
for i, svg in enumerate(pages, 1):
    open(os.path.join(out, 'svg', f'slide-{i:02d}.svg'), 'wb').write(svg)

md = open(os.path.join(here, 'deck.md'), encoding='utf-8').read()
def unmd(t):
    t = re.sub(r'\\(.)', r'\1', t)
    return re.sub(r'\*\*?([^*]+)\*\*?', r'\1', t).strip()
slides = []
for part in md.split('<!-- slide: ')[1:]:
    get = lambda k: (re.search(r'<!-- ' + k + r': (.*?) -->', part) or [None, ''])[1]
    title = (re.search(r'(?m)^#{1,2} (.*)$', part) or [None, ''])[1]
    body = re.sub(r'<!--.*?-->', '', part.split('\n', 1)[1], flags=re.S)
    body = re.sub(r'(?m)^#{1,2} .*$', '', body)
    body = re.sub(r'!\[([^\]]*)\]\([^)]*\)', r'[Figure: \1]', body)
    body = re.sub(r'(?m)^\|?-{3}.*$', '', body)
    lines = [unmd(l.strip('| ').replace(' | ', ' · ')) for l in body.splitlines() if l.strip()]
    slides.append({'title': unmd(title), 'kicker': unmd(get('kicker')), 'notes': unmd(get('notes')),
                   'source': unmd(get('source')), 'text': lines})
assert len(slides) == len(pages), (len(slides), len(pages))

esc = lambda s: html.escape(s, quote=True)
items = []
for i, s in enumerate(slides, 1):
    items.append(f'''<section class="slide" id="s{i}" aria-label="Slide {i}: {esc(s['title'])}">
<img src="svg/slide-{i:02d}.svg" alt="" loading="{'eager' if i <= 2 else 'lazy'}">
<div class="text"><p class="k">{esc(s['kicker'])}</p><h2>{esc(s['title'])}</h2>{''.join(f'<p>{esc(l)}</p>' for l in s['text'])}<p class="src">{esc(s['source'])}</p></div>
<div class="notes"><h3>Speaker notes</h3><p>{esc(s['notes']) or '—'}</p></div>
</section>''')
page = f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>AI for TIA Portal: competitor analysis and business plan (slides)</title>
<style>
:root {{ --bg:#F6F4EF; --ink:#18212F; --muted:#5F6878; --navy:#14213D; --line:#E2DED4; --teal:#12707F; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:#E9E6DF; color:var(--ink); font-family:"Liberation Sans", Arial, sans-serif; }}
header {{ display:flex; gap:12px; align-items:center; padding:8px 16px; background:var(--navy); color:#F2EFE8; font-size:14px; }}
header a, header button {{ color:#F2EFE8; background:none; border:1px solid #33466F; border-radius:6px; padding:4px 10px; font:inherit; cursor:pointer; text-decoration:none; }}
header button:hover, header a:hover {{ background:#1E2D4F; }}
header .count {{ margin-left:auto; font-variant-numeric:tabular-nums; }}
main {{ max-width:min(96vw, calc((100vh - 60px) * 16 / 9)); margin:10px auto; }}
.slide {{ display:none; }}
.slide.on {{ display:block; }}
.slide img {{ width:100%; aspect-ratio:16/9; display:block; background:var(--bg); box-shadow:0 2px 10px rgba(20,33,61,.18); border-radius:4px; }}
.text {{ position:absolute; width:1px; height:1px; overflow:hidden; clip:rect(0 0 0 0); }}
.notes {{ display:none; margin-top:10px; background:#FFFDF9; border:1px solid var(--line); border-radius:6px; padding:10px 16px; font-size:15px; line-height:1.5; }}
body.shownotes .notes {{ display:block; }}
.notes h3 {{ margin:0 0 4px; font-size:13px; color:var(--muted); text-transform:uppercase; letter-spacing:1px; }}
body.grid main {{ max-width:96vw; display:grid; grid-template-columns:repeat(auto-fill, minmax(260px, 1fr)); gap:12px; }}
body.grid .slide {{ display:block; cursor:pointer; }}
body.grid .slide img {{ box-shadow:none; border:2px solid transparent; }}
body.grid .slide.on img {{ border-color:var(--teal); }}
body.grid .notes {{ display:none; }}
.help {{ color:#C9CFDA; font-size:12px; }}
</style></head>
<body>
<header>
<button id="prev" aria-label="Previous slide">←</button><button id="next" aria-label="Next slide">→</button>
<button id="notes" aria-pressed="false">Notes (N)</button><button id="grid" aria-pressed="false">Overview (G)</button>
<a href="deck.pdf">PDF</a><span class="help">Arrow keys or space to move · built with Typst from Markdown</span>
<span class="count" aria-live="polite"><span id="n">1</span> / {len(slides)}</span>
</header>
<main>
{chr(10).join(items)}
</main>
<script>
const S=[...document.querySelectorAll('.slide')]; let i=0;
function show(k, push=true){{ i=Math.max(0,Math.min(S.length-1,k)); S.forEach((s,j)=>s.classList.toggle('on',j===i));
  document.getElementById('n').textContent=i+1; if(push) history.replaceState(null,'','#'+(i+1));
  if(document.body.classList.contains('grid')) S[i].scrollIntoView({{block:'nearest'}}); }}
function toggle(cls,btn){{ const on=document.body.classList.toggle(cls); document.getElementById(btn).setAttribute('aria-pressed',on); show(i,false); }}
document.getElementById('prev').onclick=()=>show(i-1); document.getElementById('next').onclick=()=>show(i+1);
document.getElementById('notes').onclick=()=>toggle('shownotes','notes'); document.getElementById('grid').onclick=()=>toggle('grid','grid');
S.forEach((s,j)=>s.addEventListener('click',()=>{{ if(document.body.classList.contains('grid')){{ toggle('grid','grid'); show(j); }} }}));
document.addEventListener('keydown',e=>{{ if(e.target.closest('input,textarea')) return;
  if(['ArrowRight','PageDown',' '].includes(e.key)){{ e.preventDefault(); show(i+1); }}
  else if(['ArrowLeft','PageUp'].includes(e.key)){{ e.preventDefault(); show(i-1); }}
  else if(e.key==='Home') show(0); else if(e.key==='End') show(S.length-1);
  else if(e.key==='n'||e.key==='N') toggle('shownotes','notes'); else if(e.key==='g'||e.key==='G') toggle('grid','grid'); }});
show((parseInt(location.hash.slice(1))||1)-1,false);
</script>
</body></html>'''
open(os.path.join(out, 'index.html'), 'w', encoding='utf-8').write(page)
size = sum(os.path.getsize(os.path.join(out, 'svg', f)) for f in os.listdir(os.path.join(out, 'svg')))
print(f'{len(slides)} slides -> {out}: deck.pdf ({os.path.getsize(os.path.join(out, "deck.pdf"))//1024} KB), svg/ ({size//1024} KB), index.html')
