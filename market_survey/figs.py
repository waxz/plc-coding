import json, sys, math
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
D = sys.argv[1]; F = f'{D}/fig'
A = json.load(open(f'{D}/analysis.json')); H = json.load(open(f'{D}/weights_hand.json'))
TEAL, AMBER, NAVY, INK, MUTED, GRID = '#12707F', '#A4561A', '#14213D', '#18212F', '#5F6878', '#E2DED4'
GREY, LGREY, SLATE = '#9AA1AC', '#D9D5CC', '#6C7A93'
plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 13, 'axes.edgecolor': GRID, 'axes.labelcolor': MUTED,
                     'xtick.color': MUTED, 'ytick.color': INK, 'axes.spines.top': False, 'axes.spines.right': False,
                     'savefig.facecolor': '#F6F4EF', 'axes.facecolor': '#F6F4EF', 'figure.facecolor': '#F6F4EF'})
def save(fig, name): fig.savefig(f'{F}/{name}.png', dpi=200, bbox_inches='tight'); plt.close(fig)
# F1 topic mix by year (hand sample)
yrs = ['2023', '2024', '2025']; T = A['topics']
cats = [('E', 'AI for engineering work', TEAL), ('P', 'AI inside the plant', SLATE), ('J', 'Jobs, future', GREY), ('O', 'Off-topic, banter', LGREY)]
fig, ax = plt.subplots(figsize=(8.6, 3.0))
for k, y in enumerate(yrs):
    n = sum(T[y].values()); left = 0
    for c, lab, col in cats:
        v = 100*T[y].get(c, 0)/n
        ax.barh(k, v, left=left, color=col, height=0.62, edgecolor='#F6F4EF', linewidth=2)
        if v >= 9: ax.text(left+v/2, k, f'{v:.0f}%', ha='center', va='center', fontsize=12, color='white' if c in 'EP' else INK)
        left += v
    ax.text(101, k, f'n = {n}', va='center', fontsize=12, color=MUTED)
ax.set_yticks(range(3), yrs); ax.invert_yaxis(); ax.set_xlim(0, 112); ax.set_xticks([0, 25, 50, 75, 100], ['0', '25', '50', '75', '100%'])
ax.legend(handles=[plt.Rectangle((0,0),1,1,color=c) for _,_,c in cats], labels=[l for _,l,_ in cats], ncol=4, loc='lower center', bbox_to_anchor=(0.45, 1.0), frameon=False, fontsize=11.5)
save(fig, 'f1_topics')
# F2 stance among engineering-work comments by year
S = A['stance_E']; rowsS = ['2023', '2024', '2025', 'all']
fig, ax = plt.subplots(figsize=(8.6, 3.2))
for k, y in enumerate(rowsS):
    s = S[y]; n = sum(s.values()); neg, mix, neu, pos = [100*s.get(x, 0)/n for x in ['-', 'm', '0', '+']]
    mid = mix + neu
    segs = [(-neg - mid/2, neg, AMBER, 'Negative'), (-mid/2, mix, '#C9B79C', 'Mixed'), (-mid/2+mix, neu, LGREY, 'Neutral'), (mid/2, pos, TEAL, 'Positive')]
    for x0, w, col, lab in segs:
        ax.barh(k, w, left=x0, color=col, height=0.6, edgecolor='#F6F4EF', linewidth=2)
    ax.text(-neg - mid/2 - 1.5, k, f'{neg:.0f}%', ha='right', va='center', fontsize=12, color=INK)
    ax.text(mid/2 + pos + 1.5, k, f'{pos:.0f}%', ha='left', va='center', fontsize=12, color=INK)
    ax.text(78, k, f'n = {n}', va='center', fontsize=12, color=MUTED)
ax.axvline(0, color=GRID, lw=1.5); ax.set_xlim(-80, 92); ax.set_yticks(range(4), ['2023', '2024', '2025', 'All years']); ax.invert_yaxis()
ax.set_xticks([]); ax.spines['bottom'].set_visible(False)
ax.legend(handles=[plt.Rectangle((0,0),1,1,color=c) for c in [AMBER, '#C9B79C', LGREY, TEAL]], labels=['Negative', 'Mixed', 'Neutral', 'Positive'], ncol=4, loc='lower center', bbox_to_anchor=(0.45, 1.0), frameon=False, fontsize=11.5)
save(fig, 'f2_stance')
# F3 hand-coded prevalence among engineering-work comments, Wilson 95% CI
P = A['prevalence_E']['codes']; nE = A['prevalence_E']['n']
LAB = {'gencode': 'Generating PLC code', 'wrong': 'Wrong or broken output', 'verify': 'Must check, can’t trust', 'ladder': 'Ladder logic quality',
       'scripts': 'Scripts, Excel, emails, docs', 'context': 'Lacks process or customer context', 'lookup': 'Manuals and look-up', 'hype': 'Hype, marketing',
       'data': 'Too little PLC training data', 'effort': 'Prompting takes effort', 'safety': 'Safety, liability', 'confid': 'Confidential data, cloud, IP',
       'juniors': 'Deskilling juniors', 'explain': 'Explain existing code', 'debug': 'Troubleshooting'}
FAM = {'gencode': 'use', 'scripts': 'use', 'lookup': 'use', 'explain': 'use', 'debug': 'use'}
items = sorted(P.items(), key=lambda kv: kv[1][0])
fig, ax = plt.subplots(figsize=(8.6, 6.4))
for k, (c, (p, lo, hi, cnt)) in enumerate(items):
    col = TEAL if FAM.get(c) == 'use' else AMBER
    ax.plot([100*lo, 100*hi], [k, k], color=col, lw=2.2, alpha=0.55, solid_capstyle='round')
    ax.plot(100*p, k, 'o', color=col, ms=9, mec='#F6F4EF', mew=2)
    ax.text(100*hi + 1.2, k, f'{100*p:.0f}%  ({cnt})', va='center', fontsize=11.5, color=INK)
ax.set_yticks(range(len(items)), [LAB[c] for c, _ in items]); ax.set_xlim(0, 50); ax.set_xticks([0, 10, 20, 30, 40], ['0', '10', '20', '30', '40%'])
ax.grid(axis='x', color=GRID, lw=1); ax.set_axisbelow(True)
ax.legend(handles=[plt.Line2D([0],[0], marker='o', color=c, lw=2, ms=8) for c in [TEAL, AMBER]], labels=['Use', 'Concern'], loc='lower right', frameon=False)
save(fig, 'f3_prevalence')
# F5 tools per 100 comments by year
TL = A['tools']; series = [('ChatGPT/OpenAI', 'ChatGPT', TEAL, '-'), ('Rockwell/FactoryTalk', 'Rockwell', NAVY, '-'), ('Siemens', 'Siemens', AMBER, '-'),
                           ('Copilot (generic)', 'Copilot', SLATE, '--'), ('Claude', 'Claude', GREY, ':')]
fig, ax = plt.subplots(figsize=(6.2, 4.4))
xs = [2023, 2024, 2025]; ends = []
for key, lab, col, ls in series:
    ys = [TL[str(y)].get(key, 0) for y in xs]
    ax.plot(xs, ys, ls, color=col, lw=2.2, marker='o', ms=7, mec='#F6F4EF', mew=1.5)
    ends.append([ys[-1], lab])
ends.sort(); 
for k in range(1, len(ends)):
    if ends[k][0] - ends[k-1][0] < 0.75: ends[k][0] = ends[k-1][0] + 0.75
for y, lab in ends: ax.text(2025.08, y, lab, va='center', fontsize=12, color=INK)
ax.set_xticks(xs, ['2023', '2024', '2025']); ax.set_xlim(2022.8, 2025.6); ax.set_ylim(0, 15)
ax.set_ylabel('mentions per 100 posts'); ax.grid(axis='y', color=GRID, lw=1); ax.set_axisbelow(True)
save(fig, 'f5_tools')
# F6 data-derived pain weights with 95% CI
W = H['weights']; WC = H['weights_ci']; pains = list(W)
fig, ax = plt.subplots(figsize=(7.4, 3.9))
for k, p in enumerate(pains[::-1]):
    ax.barh(k, W[p], color=AMBER if k >= 3 else '#C98A55', height=0.55, edgecolor='#F6F4EF')
    lo, hi = WC[p]; ax.plot([lo, hi], [k, k], color=INK, lw=1.6); ax.plot([lo, lo], [k-.12, k+.12], color=INK, lw=1.6); ax.plot([hi, hi], [k-.12, k+.12], color=INK, lw=1.6)
    ax.text(hi + 1.2, k, f'{W[p]:.0f}', va='center', fontsize=12, color=INK, fontweight='bold')
ax.set_yticks(range(len(pains)), pains[::-1]); ax.set_xlim(0, 60); ax.set_xticks([0, 20, 40, 60], ['0', '20', '40', '60'])
ax.set_xlabel('weight (sums to 100), bar = estimate, line = 95% range'); ax.grid(axis='x', color=GRID); ax.set_axisbelow(True)
save(fig, 'f6_weights')
# F7 bootstrap scores per product
Bt = H['boot']; R = H['rank']
names = ['Siemens Eigen', 'TIA MCP', 'AnyAutomation', 'Coilmind', 'T-IA Connect', 'Ours (planned)']
fig, ax = plt.subplots(figsize=(8.4, 4.0))
for k, n in enumerate(names[::-1]):
    lo, med, hi = Bt[n]; ours = 'Ours' in n; col = TEAL if ours else NAVY
    ax.plot([lo, hi], [k, k], color=col, lw=7, alpha=0.28 if not ours else 0.35, solid_capstyle='round')
    ax.plot(med, k, 'o', color=col, ms=11, mew=2.5, mfc=col if not ours else '#F6F4EF', mec=col)
    note = f'{med:.0f}' + ('' if ours else f'   first in {100*R[n].get('1',0):.0f}%' if R[n].get('1', 0) > 0 else '')
    ax.text(hi + 1.2, k, note, va='center', fontsize=12, color=INK)
ax.set_yticks(range(len(names)), names[::-1]); ax.set_xlim(40, 112); ax.set_xticks([40, 50, 60, 70, 80, 90, 100])
ax.set_xlabel('pain-weighted score, 0–100 (dot = median, band = 95% of 4,000 resamples)'); ax.grid(axis='x', color=GRID); ax.set_axisbelow(True)
save(fig, 'f7_robust')
print('ok')
