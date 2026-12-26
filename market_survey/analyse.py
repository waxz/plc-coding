import json, sys, math, random, collections
D = sys.argv[1]
cj = json.load(open(f'{D}/coded.json')); rows = cj['rows']
hand = {}
for line in open(f'{D}/hand_labels.txt'):
    i, topic, stance, codes = line.split()
    hand[int(i)] = (topic, stance, set() if codes == '-' else set(codes.split(',')))
R2H = {'U_scripts':'scripts','U_explain':'explain','U_lookup':'lookup','U_gencode':'gencode','U_ladder':'ladder','U_debug':'debug',
       'B_wrong':'wrong','B_verify':'verify','B_safety':'safety','B_confid':'confid','B_context':'context','B_effort':'effort',
       'B_data':'data','B_juniors':'juniors','B_hype':'hype'}
def wilson(k, n, z=1.96):
    if n == 0: return (0, 0, 0)
    p = k/n; den = 1+z*z/n; c = (p + z*z/(2*n))/den; h = z*math.sqrt(p*(1-p)/n + z*z/(4*n*n))/den
    return (p, max(0, c-h), min(1, c+h))
out = {}
# 1. rule validation on the hand sample (all 151)
val = {}
for rc, hc in R2H.items():
    tp = fp = fn = 0
    for i, (tpc, st, codes) in hand.items():
        r = rc in rows[i]['codes']; h = hc in codes
        tp += r and h; fp += r and not h; fn += h and not r
    val[hc] = {'tp': tp, 'fp': fp, 'fn': fn, 'precision': tp/(tp+fp) if tp+fp else None, 'recall': tp/(tp+fn) if tp+fn else None, 'n_hand': tp+fn}
out['validation'] = val
# 2. topic composition by year (2026 folded into 2025)
yr = lambda i: min(rows[i]['year'], 2025)
comp = collections.defaultdict(collections.Counter)
for i, (t, s, c) in hand.items(): comp[yr(i)][t] += 1
out['topics'] = {y: dict(c) for y, c in sorted(comp.items())}
# 3. stance among engineering-work comments by year
st = collections.defaultdict(collections.Counter)
for i, (t, s, c) in hand.items():
    if t == 'E': st[yr(i)][s] += 1; st['all'][s] += 1
out['stance_E'] = {str(y): dict(c) for y, c in st.items()}
# 4. hand-coded prevalence among E comments
E = [i for i, h in hand.items() if h[0] == 'E']
prev = {}
for hc in set(R2H.values()):
    k = sum(hc in hand[i][2] for i in E); prev[hc] = wilson(k, len(E)) + (k,)
out['prevalence_E'] = {'n': len(E), 'codes': prev}
# combined: errors or checking among generated-code comments
gen = [i for i in E if hand[i][2] & {'gencode', 'ladder'}]
k = sum(bool(hand[i][2] & {'wrong', 'verify'}) for i in gen)
out['gen_with_wrong_or_verify'] = wilson(k, len(gen)) + (k, len(gen))
gst = collections.Counter(hand[i][1] for i in gen); out['gen_stance'] = dict(gst)
# 5. tools mentioned per 100 comments by year (full corpus)
tools = collections.defaultdict(collections.Counter); ny = collections.Counter()
for r in rows:
    y = min(r['year'], 2025); ny[y] += 1
    for t in r['tools']: tools[y][t] += 1
out['tools'] = {y: {t: round(100*c/ny[y], 1) for t, c in tools[y].items()} for y in sorted(tools)}
out['n_by_year'] = dict(ny)
# 6. thread-level pain weights + bootstrap rank stability
PAIN = {'Understand existing code': ['U_explain'], 'Proof before trust': ['B_wrong', 'B_verify'], 'Safety and liability': ['B_safety'],
        'Confidential data, no cloud': ['B_confid'], 'Specification effort': ['B_context', 'B_effort'], 'Ladder and vendor formats': ['U_ladder', 'B_data']}
threads = sorted({r['thread'] for r in rows})
tcodes = collections.defaultdict(set)
for r in rows:
    for c in r['codes']: tcodes[r['thread']].add(c)
def weights(ts):
    w = {p: sum(any(c in tcodes[t] for c in cs) for t in ts) for p, cs in PAIN.items()}
    s = sum(w.values()); return {p: 100*v/s for p, v in w.items()}
W = weights(threads); out['weights'] = {p: round(v, 1) for p, v in W.items()}
out['weights_threads'] = {p: sum(any(c in tcodes[t] for c in cs) for t in threads) for p, cs in PAIN.items()}
PTS = {  # product cell points, from vendor documentation (see v_pain notes)
 'TIA MCP':        [2,2,2,1,1,2], 'T-IA Connect': [1,1,0,1,1,2], 'AnyAutomation': [2,2,1,2,0,1],
 'Coilmind':       [2,1,2,0,1,2], 'Siemens Eigen': [1,2,1,0,2,2], 'Ours (planned)': [1,2,2,2,0,1]}
pains = list(PAIN)
def score(w, pts): return sum(w[p]*pts[k] for k, p in enumerate(pains))/2
out['scores'] = {n: round(score(W, v), 1) for n, v in PTS.items()}
random.seed(7); B = 2000; boots = {n: [] for n in PTS}; first = collections.Counter(); ranks = {n: collections.Counter() for n in PTS}
for _ in range(B):
    ts = [random.choice(threads) for _ in threads]; w = weights(ts)
    sc = {n: score(w, v) for n, v in PTS.items()}
    order = sorted([n for n in PTS if 'Ours' not in n], key=lambda n: -sc[n])
    first[order[0]] += 1
    for k, n in enumerate(order): ranks[n][k+1] += 1
    for n in PTS: boots[n].append(sc[n])
def q(a, p): a = sorted(a); return a[int(p*(len(a)-1))]
out['boot'] = {n: {'lo': round(q(v, .025), 1), 'med': round(q(v, .5), 1), 'hi': round(q(v, .975), 1)} for n, v in boots.items()}
out['p_first'] = {n: round(c/B, 3) for n, c in first.items()}
out['rank_dist'] = {n: {k: round(c/B, 3) for k, c in sorted(r.items())} for n, r in ranks.items()}
json.dump(out, open(f'{D}/analysis.json', 'w'), indent=1, default=float)
json.dump(boots, open(f'{D}/boots.json', 'w'))
for k in ['validation', 'topics', 'stance_E', 'gen_with_wrong_or_verify', 'gen_stance', 'tools', 'n_by_year', 'weights', 'weights_threads', 'scores', 'boot', 'p_first', 'rank_dist']:
    print(k, json.dumps(out[k], default=float)[:900])
print('prev', {k: (round(v[0],2), v[3]) for k, v in sorted(out['prevalence_E']['codes'].items(), key=lambda x: -x[1][0])}, 'nE', out['prevalence_E']['n'])
