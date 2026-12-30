"""Metadata-only folder selection. Preview never contacts Ollama or writes a DB."""
import csv, hashlib, json, random, re
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
import collections_index as C
import labyrinth as L
import taxonomy as T
import feedback_memory as F

MODES=('Balanced','Targeted','Uncertainty','Random','Reserve evaluation')
UNKNOWN='Shared / uncertain'
@dataclass
class Candidate:
    folder:str
    signature:str
    owner:str
    team:str
    rev:str
    score:int
    nearby:tuple
    pending:bool
    fingerprint:str=''
    parent:str=''

def checked(index,db,root,label):
    with closing(L.rodb(db)) as src,closing(L.rodb(index)) as d:
        C.verify_meta(d,db,root,label,L.root_record(src,label,root))
        return dict(d.execute('SELECT k,v FROM meta'))

def fingerprints(d):
    # Compare all files directly in each folder. Only fully hashed folders qualify.
    grouped=defaultdict(list)
    for rel,key in d.execute('SELECT rel,key FROM content_keys'):
        f=rel.rpartition('/')[0]
        grouped[f].append(key)
    return {f:hashlib.sha256(json.dumps(sorted(keys)).encode()).hexdigest()
            for f,keys in grouped.items() if all(k.startswith('h:') for k in keys)}

def select(d,mode='Balanced',limit=40,revision='',target='',scope='',seed=None):
    if mode not in MODES or not 1<=limit<=500:raise ValueError('Choose 1–500 folders and a valid mode.')
    if revision and revision not in T.REVISIONS+['none']:raise ValueError('Unknown project revision.')
    if mode=='Targeted' and target not in {*T.COLLECTIONS,*T.ACTIVITIES,*T.TEAMS}:raise ValueError('Choose a target team, collection or activity.')
    if mode=='Reserve evaluation' and limit>200:raise ValueError('Reserve up to 200 folders per evaluation.')
    rng=random.Random(seed)
    counts=Counter()
    seen=set();near=set();reserved=F.reserved(d)
    reserved_hashes={r[0] for r in d.execute('SELECT fingerprint FROM pilot_holdout WHERE fingerprint != ? LIMIT -1',('',))} if reserved else set()
    candidates=[]
    for f,n,raw,inf,prior,status,conf,old in d.execute("""SELECT f.folder,f.n,f.sample,f.inferred,a.tags,a.status,a.confidence,a.signature
        FROM folders f LEFT JOIN advice a ON f.folder=a.folder ORDER BY f.folder"""):
        names=json.loads(raw);sig=C.signature(f,names,n)
        actual=status and sig==old
        pending=actual and status=='pending' and mode=='Uncertainty'
        if actual and status=='approved' and f not in reserved:
            try:tags=json.loads(prior)
            except ValueError:tags=[]
            if T.valid_tags(tags):counts[T.primary(tags)]+=1
        if f in reserved or (status and not pending):
            seen.add(f);continue
        if scope.casefold() not in f.casefold():continue
        revs=T.revision_tags(f)
        if revision=='none' and revs:continue
        if revision and revision!='none' and revision not in revs:continue
        rules=json.loads(inf);owner=T.primary(rules)
        if owner=='unclassified' and not rules:
            owner=T.primary(T.infer(f))
        team=T.PARENT.get(owner,owner if owner in T.TEAMS else UNKNOWN)
        if mode=='Targeted' and target not in [owner,team,*rules]:continue
        score=1 if owner not in T.COLLECTIONS else 0
        if pending:
            try:prediction=T.primary(json.loads(prior))
            except (TypeError,ValueError):continue
            score=2+int(conf=='low')*3+int(prediction!=owner)*2+int(conf=='medium')
        # Only collapse similar filename sets when several names provide evidence.
        normalized=tuple(sorted(set(re.sub(r'\d+','#',x.casefold()) for x in names)))
        key=(owner,n,normalized) if len(names)>=3 and len(normalized)>=2 else ()
        candidates.append(Candidate(f,sig,owner,team,revs[0] if revs else 'none',score,key,bool(pending),parent=f.rpartition('/')[0]))
    rng.shuffle(candidates)
    if not candidates:return []
    if mode=='Uncertainty':candidates.sort(key=lambda x:-x.score)
    hashes=fingerprints(d)
    blocked={hashes[f] for f in seen if f in hashes}|reserved_hashes
    chosen=[];used=set();branches=Counter();revs=Counter()
    def take(x):
        h=hashes.get(x.folder,'')
        if h and (h in blocked or h in used):return False
        if mode not in ('Random','Reserve evaluation') and x.nearby and x.nearby in near:return False
        x.fingerprint=h
        if h:used.add(h)
        if x.nearby:near.add(x.nearby)
        chosen.append(x);counts[x.owner]+=1;branches[x.parent]+=1;revs[x.rev]+=1
        return True
    if mode in ('Random','Reserve evaluation','Uncertainty'):
        for x in candidates:
            if take(x) and len(chosen)==limit:break
        return chosen
    pools=defaultdict(lambda:defaultdict(lambda:defaultdict(list)))
    for x in candidates:pools[x.team][x.owner][x.rev].append(x)
    assigned=Counter()
    while pools and len(chosen)<limit:
        # Weighted round robin. Reallocate any shortfalls to remaining teams.
        team=min(pools,key=lambda k:(assigned[k]+.5)/(1 if k==UNKNOWN else 3))
        owners=pools[team]
        owner=min(owners,key=lambda k:(counts[k],k not in T.COLLECTIONS))
        lanes=owners[owner];rev=min(lanes,key=lambda k:revs[k])
        q=lanes[rev]
        j=min(range(max(0,len(q)-12),len(q)),key=lambda j:branches[q[j].parent])
        q[j],q[-1]=q[-1],q[j]
        if take(q.pop()):assigned[team]+=1
        if not q:del lanes[rev]
        if not lanes:del owners[owner]
        if not owners:del pools[team]
    return chosen

def prepare(d,chosen,meta,mode,out=None):
    """Check preview and commit only the review queue or the evaluation reservation."""
    import classification_eval as E
    if not chosen:raise ValueError('No matching folders.')
    with d:
        d.execute('BEGIN IMMEDIATE')
        if dict(d.execute('SELECT k,v FROM meta'))!=meta:raise ValueError('Index changed. Preview again.')
        held=F.reserved(d)
        records=[]
        for x in chosen:
            row=d.execute('SELECT n,sample,inferred FROM folders WHERE folder=?',(x.folder,)).fetchone()
            prior=d.execute('SELECT status,signature FROM advice WHERE folder=?',(x.folder,)).fetchone()
            if not row or C.signature(x.folder,json.loads(row[1]),row[0])!=x.signature or x.folder in held or (prior and tuple(prior)!=('pending',x.signature)) or bool(prior)!=x.pending:
                raise ValueError('Folder or review changed. Preview again.')
            records.append((json.dumps(x.folder,ensure_ascii=False),row[0],row[1],x.signature,row[2],'',''))
        if mode=='Reserve evaluation':
            if not out or any(x.pending for x in chosen):raise ValueError('Choose a new CSV and unreviewed folders.')
            d.executemany('INSERT INTO pilot_holdout VALUES(?,?,?)',[(x.folder,x.signature,x.fingerprint) for x in chosen])
            # Also quarantine same-content copies in the current snapshot.
            keys={x.fingerprint for x in chosen if x.fingerprint}
            if keys:
                d.executemany('INSERT OR IGNORE INTO pilot_holdout VALUES(?,?,?)',((f,'copy',h) for f,h in fingerprints(d).items() if h in keys))
            with open(out,'x',encoding='utf-8-sig',newline='') as f:
                w=csv.writer(f);w.writerow(E.FIELDS);w.writerows(records)
        else:
            d.execute('DELETE FROM pilot_queue')
            d.executemany('INSERT INTO pilot_queue VALUES(?,?,?)',[(x.folder,x.signature,i) for i,x in enumerate(chosen)])

def run(index,meta,chosen,mode,model,out=None):
    with closing(C.writer(index)) as d:prepare(d,chosen,meta,mode,out)
    if mode=='Reserve evaluation':return f'Reserved {len(chosen)} evaluation folders. Label the new CSV locally.'
    fresh=[(x.folder,x.signature) for x in chosen if not x.pending]
    saved=C.suggest(index,model,len(fresh),'',selection=fresh,expected_meta=meta) if fresh else 0
    return f'{saved} new suggestions and {len(chosen)-len(fresh)} existing pending. Open review_tags.py → latest pilot.'
