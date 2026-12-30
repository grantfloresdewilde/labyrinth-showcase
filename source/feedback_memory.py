"""Bounded retrieval of human-approved, current folder labels. No model training or source archive reads."""
import argparse, json, math, re
import taxonomy as T
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

# Ignore common archive wrappers, dates, extensions, and generic file terms.
STOP=set('backup archive common resources media photos photo images image videos video old new files file folder folders documents document data misc copy copies project projects rev revised final draft version main computer desktop download downloads jpg jpeg png gif bmp tif tiff mp4 mov wmv avi pdf doc docx xls xlsx csv txt dat zip rar sldprt sldasm slddrw step stp iges igs sim screenshot screen shot dsc img'.split())
MAX_EXAMPLES=4
MAX_EXAMPLE_CHARS=3200

def terms(value):
    # Split separators and camel-case, retain domain acronyms; normalize REV/year and numeric tokens.
    value=re.sub(r'([a-z])([A-Z])',r'\1 \2',str(value))
    return {t for t in re.findall(r'[a-z][a-z0-9]{1,39}',value.casefold()) if t not in STOP and not re.fullmatch(r'rev\d+|\w*\d{4,}',t)}

def features(folder,sample):
    parts=folder.split('/')
    weights={}
    for p,w in [(x,1) for x in parts[:-2]]+[(x,3) for x in parts[-2:]]+[(x,2) for x in sample[:12]]:
        for t in terms(p): weights[t]=max(weights.get(t,0),w)
    return weights

def reserved(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='pilot_holdout'").fetchone():return set()
    return {r[0] for r in db.execute('SELECT folder FROM pilot_holdout')}

def load(db,signature,allowed,scope='',exclude=()):
    """Use only explicit approved rows with still-current sampled evidence."""
    excluded={f.casefold() for f in set(exclude)|reserved(db)}; entries=[]; counts=Counter()
    rows=db.execute('''SELECT a.folder,a.tags,a.signature,f.n,f.sample FROM advice a
                       LEFT JOIN folders f ON f.folder=a.folder WHERE a.status='approved' ORDER BY a.folder''')
    for folder,raw,sig,n,sample in rows:
        if n is None or (scope and scope.casefold() not in folder.casefold()):
            counts['missing_or_outside_scope']+=1;continue
        if folder.casefold() in excluded:counts['excluded']+=1;continue
        try:
            names=json.loads(sample);tags=json.loads(raw)
            if not isinstance(names,list) or not all(isinstance(x,str) for x in names) or not T.valid_tags(tags,allowed):raise ValueError('invalid row')
            if sig!=signature(folder,names,n):counts['stale']+=1;continue
        except (ValueError,TypeError):counts['invalid']+=1;continue
        entries.append({'folder':folder,'filenames':names,'label':T.primary(tags) if T.primary(tags)!='unclassified' else tags[0] if tags else 'unclassified','tags':tags,'signature':sig,'features':features(folder,names)})
        counts['eligible']+=1
    return Memory(entries,counts)

class Memory:
    def __init__(self,entries,counts):
        self.entries=entries;self.counts=counts;self.postings=defaultdict(list)
        for i,e in enumerate(entries):
            for t in e['features']:self.postings[t].append(i)
        self.labels=Counter(e['label'] for e in entries)
    def select(self,folder,sample,limit=MAX_EXAMPLES):
        q=features(folder,sample);hits=defaultdict(float);overlap=defaultdict(set)
        for t,w in q.items():
            ids=self.postings.get(t,[])
            if not ids:continue
            idf=1+math.log((len(self.entries)+1)/(len(ids)+1))
            for i in ids:
                hits[i]+=min(w,self.entries[i]['features'][t])*idf;overlap[i].add(t)
        ranked=[]
        for i,h in hits.items():
            e=self.entries[i];f=e['features']
            if e['folder'].casefold()==folder.casefold():continue
            # A shared generic ancestor alone is not enough. A single strong local token may suffice.
            if not any(min(q[t],f[t])>=2 for t in overlap[i]):continue
            score=h/math.sqrt(sum(q.values())*sum(f.values()))
            if score<0.10:continue
            ranked.append((score,e))
        ranked.sort(key=lambda x:(-x[0],x[1]['folder'].casefold(),x[1]['folder']))
        chosen=[];labels=Counter();seen=set()
        for score,e in ranked:
            # Limit same-label repetition; do not treat identical sampled copies as independent evidence.
            sample_key=(e['label'],tuple(sorted(x.casefold() for x in e['filenames'])))
            if labels[e['label']]>=2 or sample_key in seen:continue
            item={'folder':e['folder'][:360],'filenames':[x[:120] for x in e['filenames'][:5]],'human_label':e['label'],'human_tags':e['tags']}
            trial=chosen+[{'example':item,'source_folder':e['folder'],'signature':e['signature'],'score':round(score,3)}]
            if len(json.dumps([x['example'] for x in trial],ensure_ascii=False))>MAX_EXAMPLE_CHARS:continue
            chosen=trial;labels[e['label']]+=1;seen.add(sample_key)
            if len(chosen)>=min(MAX_EXAMPLES,max(0,limit)):break
        return chosen if limit>0 else []

def main():
    import collections_index as C
    import labyrinth as L
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--index',type=Path,default=C.DEFAULT_INDEX);p.add_argument('--scope',default='');p.add_argument('--folder',help='Preview which examples would be selected for an exact catalog folder');a=p.parse_args()
    with closing(L.rodb(a.index)) as db:
        m=load(db,C.signature,C.RULES,a.scope)
        statuses=dict(db.execute('SELECT status,count(*) FROM advice GROUP BY status'))
        out={'review_statuses':statuses,'feedback_counts':dict(m.counts),'eligible_labels':dict(m.labels),'scope':a.scope or 'all reviewed folders'}
        if a.folder is not None:
            row=db.execute('SELECT sample FROM folders WHERE folder=?',(a.folder,)).fetchone()
            if not row:p.error('Folder not found; use its exact catalog path with / separators.')
            out['examples']=m.select(a.folder,json.loads(row[0]))
        print(json.dumps(out,ensure_ascii=True,indent=2))
if __name__=='__main__':main()
