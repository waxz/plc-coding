import json, re, sys, collections
d = json.load(open(sys.argv[1]))
T = {
 'explain/document code':   r'\b(explain|comment(s|ing)? (the )?code|document(ation|ing)?|summari[sz]e|understand (someone|old|legacy|existing))',
 'manuals/datasheets/search':r'\b(manual|datasheet|data sheet|spec sheet|look(ing)? up|search engine|google|instead of google|find (the )?(info|documentation))',
 'scripts/python/excel/text':r'\b(python|vba|excel|macro|script|regex|powershell|c#|sql|tag (list|import)|csv|email)',
 'ST/SCL generation ok':     r'\b(structured text|\bst\b|scl).{0,60}(good|decent|works|helpful|useful|fine|ok\b|okay)',
 'ladder poor':              r'\b(ladder|lad\b|rung).{0,80}(can\'?t|cannot|bad|terrible|useless|garbage|poor|struggl|not good|doesn\'?t|wrong)|(can\'?t|cannot|bad at|terrible|useless|struggl).{0,40}ladder',
 'hallucination/wrong':      r'\b(hallucinat|made up|makes? (stuff|things) up|confident(ly)? wrong|wrong answer|incorrect|nonsense|invent(ed|s)? (functions|instructions)|doesn\'?t exist)',
 'needs expert to check':    r'\b(verify|double.?check|check (it|everything|the output)|know what you\'?re doing|already know|have to (fix|correct)|review)',
 'process/machine knowledge':r'\b(process knowledge|understand(ing)? the (process|machine)|on site|in the field|commissioning|walk the line|customer (doesn\'?t|does not) know|spec(ification)?s? (are|is) (bad|wrong|vague))',
 'safety/liability':         r'\b(safety|liabilit|liable|injur|kill (someone|somebody)|lawsuit|sign off|stamp|e-?stop|sil\b|osha)',
 'confidential/IP/offline':  r'\b(confidential|proprietary|\bip\b|intellectual property|nda|data (leak|privacy)|security|air.?gap|offline|on.?prem|not allowed|company (policy|bans?|blocks?))',
 'training data scarce':     r'\b(training data|not enough (code|data|examples)|closed source|proprietary (format|software)|isn\'?t (much|enough) (code|data)|l5x|xml)',
 'vendor IDE lock / no API':  r'\b(no api|closed (ecosystem|format)|studio 5000|tia portal|openness|export|import|copy.?paste)',
 'job threat: no':           r'\b(jobs? (are|is) safe|won\'?t replace|not (going to|gonna) replace|not replac|never replace)',
 'job threat: yes/concern':  r'\b(will replace|replace (us|me|jobs)|lose (our|my) jobs?|out of (a )?job|fewer (engineers|jobs))',
 'productivity gain':        r'\b(saves? (me )?(a lot of )?time|faster|productiv|speed(s)? up|boilerplate|repetitive|tedious)',
 'Rockwell Copilot':         r'\b(factorytalk|design studio|rockwell).{0,40}co-?pilot|co-?pilot.{0,40}(rockwell|factorytalk)',
 'Siemens AI':               r'\b(siemens).{0,60}(copilot|ai|chatgpt|gpt)|industrial copilot',
 'clients ask for AI (hype)':r'\b(hype|buzzword|management wants|boss wants|client(s)? want|customers? want|sales(people)?).{0,60}\bai\b|\bai\b.{0,40}(hype|buzzword)',
 'testing/simulation':       r'\b(simulat|emulat|plcsim|test(ing)? (it|the code)|unit test|digital twin|virtual commission)',
}
C = {k: re.compile(v, re.I) for k, v in T.items()}
cnt = collections.Counter(); thr = collections.defaultdict(set); ex = collections.defaultdict(list)
N = 0
for t in d:
    items = ([{'text': t['post'], 'score': t['score']}] if t['post'] else []) + t['comments']
    for c in items:
        N += 1
        for k, r in C.items():
            if r.search(c['text']):
                cnt[k] += 1; thr[k].add(t['id'])
                ex[k].append((c['score'] or 0, t['id'], c['text']))
print(f'{N} posts+comments, {len(d)} threads')
for k, v in cnt.most_common():
    print(f'{v:4d} comments  {len(thr[k]):2d} threads  {k}')
json.dump({k: sorted(v, reverse=True)[:6] for k, v in ex.items()}, open(sys.argv[2], 'w'), indent=1, ensure_ascii=False)
