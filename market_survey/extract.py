import re, html, sys, json, glob, os
def text(s):
    s = re.sub(r'<br\s*/?>|</p>', '\n', s)
    s = re.sub(r'<[^>]+>', '', s)
    return re.sub(r'\n\s*\n+', '\n', html.unescape(s)).strip()
out = []
for f in sorted(glob.glob(sys.argv[1] + '/*.html')):
    s = open(f, errors='ignore').read()
    tid = os.path.basename(f)[:-5]
    t = re.search(r'<title>(.*?)</title>', s, re.S)
    title = html.unescape(t.group(1)).replace(' : r/PLC', '').strip() if t else ''
    created = re.search(r'created-timestamp="([^"]+)"', s)
    ncom = re.search(r'comment-count="(\d+)"', s)
    score = re.search(r'\bscore="(-?\d+)"', s)
    body = re.search(r'<div[^>]*slot="text-body"[^>]*>(.*?)</div>\s*</div>', s, re.S)
    post = text(body.group(1)) if body else ''
    comments = []
    for m in re.finditer(r'<shreddit-comment\b([^>]*)>(.*?)(?=<shreddit-comment\b|</shreddit-comment-tree>)', s, re.S):
        attrs, inner = m.groups()
        sc = re.search(r'\bscore="(-?\d+)"', attrs); dp = re.search(r'\bdepth="(\d+)"', attrs)
        cb = re.search(r'<div[^>]*slot="comment"[^>]*>(.*?)</div>', inner, re.S)
        if cb:
            c = text(cb.group(1))
            if c: comments.append({'score': int(sc.group(1)) if sc else None, 'depth': int(dp.group(1)) if dp else None, 'text': c[:1500]})
    if not comments:  # old.reddit layout
        for m in re.finditer(r'<div class="entry[^"]*">.*?<div class="md">(.*?)</div>', s, re.S):
            c = text(m.group(1))
            if c: comments.append({'score': None, 'depth': None, 'text': c[:1500]})
        if comments and not post: post = comments.pop(0)['text']
    out.append({'id': tid, 'title': title, 'created': created.group(1)[:10] if created else None,
                'num_comments': int(ncom.group(1)) if ncom else None, 'score': int(score.group(1)) if score else None,
                'url': f'https://www.reddit.com/r/PLC/comments/{tid}/', 'post': post[:3000], 'comments': comments})
json.dump(out, open(sys.argv[2], 'w'), indent=1, ensure_ascii=False)
for o in out: print(o['id'], o['created'], o['num_comments'], len(o['comments']), o['title'][:70])
