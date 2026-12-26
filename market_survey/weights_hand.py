import json, sys, random, collections, math
D = sys.argv[1]
rows = json.load(open(f'{D}/coded.json'))['rows']
hand = {}
for line in open(f'{D}/hand_labels.txt'):
    i, t, s, c = line.split(); hand[int(i)] = (t, s, set() if c == '-' else set(c.split(',')))
E = [i for i, h in hand.items() if h[0] == 'E']
PAIN = {'Proof before trust': {'wrong', 'verify'}, 'Specification and context': {'context', 'effort'}, 'Ladder and vendor formats': {'ladder', 'data'},
        'Safety and liability': {'safety'}, 'Confidential data, no cloud': {'confid'}, 'Understand existing code': {'explain'}}
PTS = {'TIA MCP': [2,1,2,2,1,2], 'T-IA Connect': [1,1,2,0,1,1], 'AnyAutomation': [2,0,1,1,2,2], 'Coilmind': [1,1,2,2,0,2],
       'Siemens Eigen': [2,2,2,1,0,1], 'Ours (planned)': [2,0,1,2,2,1]}   # order = PAIN order
pains = list(PAIN)
def counts(ids): return {p: sum(bool(hand[i][2] & cs) for i in ids) for p, cs in PAIN.items()}
def weights(ids):
    c = counts(ids); s = sum(c.values()) or 1; return {p: 100*v/s for p, v in c.items()}
def score(w, pts): return sum(w[p]*pts[k] for k, p in enumerate(pains))/2
c = counts(E); W = weights(E)
res = {'n_E': len(E), 'counts': c, 'weights': {p: round(v, 1) for p, v in W.items()}, 'scores': {n: round(score(W, v), 1) for n, v in PTS.items()}}
# cluster bootstrap by thread
by_t = collections.defaultdict(list)
for i in E: by_t[rows[i]['thread']].append(i)
ts = list(by_t); random.seed(11); B = 4000
boots = {n: [] for n in PTS}; wb = {p: [] for p in pains}; rk = {n: collections.Counter() for n in PTS if 'Ours' not in n}
for _ in range(B):
    ids = [i for _ in ts for i in by_t[random.choice(ts)]]; w = weights(ids)
    for p in pains: wb[p].append(w[p])
    sc = {n: score(w, v) for n, v in PTS.items()}
    for n in PTS: boots[n].append(sc[n])
    order = sorted(rk, key=lambda n: -sc[n])
    for k, n in enumerate(order): rk[n][k+1] += 1
q = lambda a, p: sorted(a)[int(p*(len(a)-1))]
res['weights_ci'] = {p: (round(q(v, .025), 1), round(q(v, .975), 1)) for p, v in wb.items()}
res['boot'] = {n: (round(q(v, .025), 1), round(q(v, .5), 1), round(q(v, .975), 1)) for n, v in boots.items()}
res['rank'] = {n: {k: round(v/B, 3) for k, v in sorted(r.items())} for n, r in rk.items()}
res['threads_in_E'] = len(ts)
json.dump(res, open(f'{D}/weights_hand.json', 'w'), indent=1); json.dump(boots, open(f'{D}/boots_hand.json', 'w'))
for k, v in res.items(): print(k, v)
