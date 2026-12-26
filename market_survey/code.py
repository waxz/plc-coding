"""Code r/PLC comments with a rule codebook. Usage: code.py threads.json out_dir"""
import json, re, sys, random, collections
src, out = sys.argv[1], sys.argv[2]
d = json.load(open(src))
# dates: missing ones interpolated from base36 thread ids (reddit ids increase with time)
def b36(s): return int(s, 36)
known = sorted((b36(t['id']), t['created']) for t in d if t['created'])
import datetime as dt
def interp(i):
    xs = [k for k, _ in known]; ds = [dt.date.fromisoformat(v) for _, v in known]
    for (x0, d0), (x1, d1) in zip(zip(xs, ds), zip(xs[1:], ds[1:])):
        if x0 <= i <= x1:
            f = (i - x0) / (x1 - x0); return (d0 + (d1 - d0) * f).isoformat()
    return None
CODES = {
 # family, workflow step, regex
 'U_scripts':   ('use', 'around', r'\b(python|vba|excel|macro|scripts?|scripting|emails?|powershell|regex|csv|c#|sql)\b'),
 'U_explain':   ('use', 'run/change', r'\b(explain\w*|sequence of operations?|what (the|this|a) (program|code|routine) does|document\w*|comment(s|ing)? (the |your )?code|understand\w* (old|legacy|existing|someone|other)\w*)'),
 'U_lookup':    ('use', 'around', r'\b(manuals?|datasheets?|data sheets?|look(ing)? (it |things |stuff )?up|search\w*|google\w*)\b'),
 'U_gencode':   ('use', 'write', r'\b(generat\w* (the |some |plc |ladder )?(code|logic|ladder|program)|writ\w* (the |some |plc |my )?(code|logic|ladder|program|st\b|scl)|structured text|\bst\b|\bstx\b|\bscl\b|aois?\b)'),
 'U_ladder':    ('use', 'write', r'\b(ladder|lad\b|rungs?|seal.?in|latch)\b'),
 'U_debug':     ('use', 'commission', r'\b(troubleshoot\w*|diagnos\w*|debug\w*|fault\w*)\b'),
 'U_learn':     ('use', 'around', r'\b(learn\w*|students?|training|teach\w*|tutor\w*)\b'),
 'B_wrong':     ('barrier', 'test', r'(hallucinat\w*|\bwrong\b|incorrect|made up|makes? (stuff|things|shit) up|bullshit|nonsense|mistakes?\b|garbage|\btrash\b|doesn.?t work|didn.?t work|useless)'),
 'B_verify':    ('barrier', 'test', r'\b(verif\w*|double.?check\w*|check (it|everything|the (result|output|code)|carefully)|review\w*|scrutini\w*|vett?ed|know what you.?re doing|already know|trust)\b'),
 'B_safety':    ('barrier', 'commission', r'\b(safety|liab\w*|kill\w*|injur\w*|lawsuits?|licen[cs]e|sign.?off|osha|sil\d?\b|e-?stops?|dangerous|incident)\b'),
 'B_confid':    ('barrier', 'around', r'\b(cloud|confidential\w*|proprietary|intellectual property|\bip\b|nda|leak\w*|cyber\w*|security|air.?gap\w*|offline|on.?prem\w*|internet)\b'),
 'B_context':   ('barrier', 'specify', r'\b(process knowledge|context|real world|on.?site|in the field|commission\w*|customer\w*|specs?\b|specifications?|scope)\b'),
 'B_effort':    ('barrier', 'specify', r'(explain\w* what you want|prompt\w*|faster to (do|write|code) it|easier to (code|write|do) it|takes? longer|hassle|more time (debugging|fixing)|spend more time)'),
 'B_data':      ('barrier', 'write', r'(training data|trained on|not enough (code|data|examples)|paywall\w*|closed.?source|stack ?overflow|locked up|public(ly)? (available )?code)'),
 'B_juniors':   ('barrier', 'around', r'\b(juniors?|lazy|crutch|deskill\w*|won.?t learn|new guys?)\b'),
 'B_hype':      ('barrier', 'around', r'\b(hype\w*|buzz.?words?|marketing|snake oil|management|sales\w*|hr\b)\b'),
 'T_plantAI':   ('topic', 'plant', r'\b(vision|machine learning|\bml\b|predictive|optimi[sz]\w*|anomal\w*|digital twin|pid loops?|cognex|ocr)\b'),
 'T_jobs':      ('topic', 'jobs', r'\b(jobs?|replac\w*|unemploy\w*|career)\b'),
}
TOOLS = {
 'ChatGPT/OpenAI': r'\b(chat ?gpt|gpt-?\d?|openai|o1|o3)\b', 'Claude': r'\b(claude|anthropic|sonnet)\b',
 'Copilot (generic)': r'\bco-?pilot\b', 'Gemini/Google': r'\b(gemini|bard)\b', 'Grok/DeepSeek/other LLM': r'\b(grok|deepseek|llama|mistral|perplexity|windsurf|cursor)\b',
 'Rockwell/FactoryTalk': r'\b(rockwell|factorytalk|design studio|studio 5000|allen.?bradley|\bab\b)', 'Siemens': r'\b(siemens|tia\b|tia portal|step ?7)\b',
}
AI = re.compile(r'\b(ai|a\.i\.|llms?|chat ?gpt|gpt|claude|co-?pilot|gemini|grok|deepseek|openai|model|bots?|agents?)\b', re.I)
C = {k: re.compile(v[2], re.I) for k, v in CODES.items()}
T = {k: re.compile(v, re.I) for k, v in TOOLS.items()}
rows = []
for t in d:
    date = t['created'] or interp(b36(t['id']))
    items = ([('post', t['post'])] if t['post'] else []) + [('c', c['text']) for c in t['comments']]
    for n, (kind, txt) in enumerate(items):
        r = {'thread': t['id'], 'date': date, 'year': int(date[:4]), 'kind': kind, 'n': n, 'text': txt,
             'ai': bool(AI.search(txt)), 'len': len(txt)}
        r['codes'] = [k for k, rx in C.items() if rx.search(txt)]
        r['tools'] = [k for k, rx in T.items() if rx.search(txt)]
        rows.append(r)
json.dump({'codes': {k: v[:2] for k, v in CODES.items()}, 'rows': rows}, open(f'{out}/coded.json', 'w'), ensure_ascii=False)
yc = collections.Counter(r['year'] for r in rows); tc = collections.Counter((r['year']) for r in rows if r['kind']=='post')
print('rows', len(rows), 'by year', dict(sorted(yc.items())), 'threads/yr', dict(sorted(tc.items())))
# stratified random sample for hand labelling: 50 per year, comments longer than 30 chars
random.seed(20261227)
samp = []
for y in sorted(yc):
    pool = [i for i, r in enumerate(rows) if r['year'] == y and r['len'] > 30]
    samp += random.sample(pool, min(50, len(pool)))
with open(f'{out}/sample.txt', 'w') as f:
    for i in samp:
        r = rows[i]; f.write(f"#{i} [{r['year']}|{r['thread']}] {r['text'][:600].replace(chr(10),' ')}\n")
json.dump(samp, open(f'{out}/sample_ids.json', 'w'))
print('sample', len(samp))
