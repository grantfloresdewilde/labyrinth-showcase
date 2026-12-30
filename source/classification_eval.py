"""Independent, read-only folder classification evaluation. Never publishes tags."""
import argparse,csv,json,random,time
from collections import defaultdict,Counter,deque
from contextlib import closing
from pathlib import Path
import collections_index as C
import labyrinth as L
import taxonomy as T

FIELDS=['folder_json','files','sample_json','signature','rule_tags','human_label','human_tags_json']
LABELS=T.OWNERS|{'unclassified'}
MODELS={'qwen2.5:3b','qwen2.5:7b'}

def baseline(tags):
    tags=json.loads(tags) if isinstance(tags,str) else tags
    return T.primary(tags)

def sample(index,out,scope,limit,seed):
    if len(scope.strip())<3 or not 1<=limit<=200:raise ValueError('Use a deliberate scope of 3+ characters and 1–200 folders')
    groups=defaultdict(list); rng=random.Random(seed)
    with closing(L.rodb(index)) as d:
        for folder,n,names,inferred in d.execute('SELECT folder,n,sample,inferred FROM folders ORDER BY folder'):
            if scope.casefold() not in folder.casefold():continue
            group=baseline(inferred);groups[group].append((folder,n,names,inferred))
    for g in groups.values():rng.shuffle(g)
    queues={k:deque(v) for k,v in sorted(groups.items())};selected=[]
    while queues and len(selected)<limit:
        for k in list(queues):
            selected.append(queues[k].popleft())
            if not queues[k]:del queues[k]
            if len(selected)==limit:break
    with open(out,'x',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=FIELDS);w.writeheader()
        for folder,n,names,inferred in selected:
            w.writerow(dict(folder_json=json.dumps(folder,ensure_ascii=False),files=n,sample_json=names,signature=C.signature(folder,json.loads(names),n),rule_tags=inferred,human_label='',human_tags_json=''))
    print(f'Sampled {len(selected)} folders. Label each as one of: '+', '.join(sorted(LABELS)))
    print('Optional: enter a complete JSON list of tags (primary first) in human_tags_json; use [] for no tags. Leave it blank for primary-only evaluation. Leave uncertain human_label blank. No model predictions have been generated.')
    return len(selected)

def metrics(pairs):
    n=len(pairs); claims=sum(p!='unclassified' for t,p in pairs);correct=sum(t==p for t,p in pairs);correct_claims=sum(t==p and p!='unclassified' for t,p in pairs); known=sum(t!='unclassified' for t,p in pairs)
    return {'n':n,'exact_accuracy':correct/n if n else None,'coverage':claims/n if n else None,'precision_when_tagged':correct_claims/claims if claims else None,'known_label_recall':correct_claims/known if known else None,'confusion':{f'{t} -> {p}':c for (t,p),c in sorted(Counter(pairs).items())}}

def multi_metrics(pairs):
    n=len(pairs)
    tp=sum(len(set(t)&set(p)) for t,p in pairs);fp=sum(len(set(p)-set(t)) for t,p in pairs);fn=sum(len(set(t)-set(p)) for t,p in pairs)
    return {'n':n,'exact_accuracy':sum(T.primary(t)==T.primary(p) and set(t)==set(p) for t,p in pairs)/n if n else None,'micro_precision':tp/(tp+fp) if tp+fp else None,'micro_recall':tp/(tp+fn) if tp+fn else None,'micro_f1':2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None}
def evaluate(index,labels,out,model,confirm_local,with_feedback=False,feedback_scope=""):
    if model not in MODELS or not confirm_local:raise ValueError('Confirm the daemon is local-only and use an approved local model')
    todo=[];seen=set()
    with open(labels,encoding='utf-8-sig',newline='') as f, closing(L.rodb(index)) as d:
        for row in csv.DictReader(f):
            truth=row['human_label'].strip().casefold()
            if not truth:continue
            if truth not in LABELS:raise ValueError('Unknown human label: '+truth)
            full=row.get('human_tags_json','').strip()
            truth_tags=json.loads(full) if full else None
            if truth_tags is not None and (not T.valid_tags(truth_tags) or T.primary(truth_tags)!=truth):raise ValueError('Invalid or inconsistent human_tags_json')
            folder=json.loads(row['folder_json']);current=d.execute('SELECT n,sample,inferred FROM folders WHERE folder=?',(folder,)).fetchone()
            if folder in seen:raise ValueError('Duplicate evaluation folder')
            seen.add(folder)
            if not current or C.signature(folder,json.loads(current[1]),current[0])!=row['signature']:raise ValueError('Folder changed: regenerate and relabel evaluation set')
            todo.append((folder,json.loads(current[1]),baseline(current[2]),truth,truth_tags))
    if not 1<=len(todo)<=200:raise ValueError('Label 1–200 authorized folders before evaluating')
    memory=None
    if with_feedback:
        import feedback_memory as F
        with closing(L.rodb(index)) as db:memory=F.load(db,C.signature,C.RULES,feedback_scope,exclude=seen)
    base=[];ai=[];errors=0;durations=[];multi=[]
    with open(out,'x',encoding='utf-8') as f:
        for i,(folder,names,rule,truth,truth_tags) in enumerate(todo,1):
            start=time.monotonic()
            try:
                matches=memory.select(folder,names) if memory else []
                kwargs={'examples':[x['example'] for x in matches]} if matches else {}
                tags,confidence,_=C.predict(model,folder,names,**kwargs); predicted=baseline(tags); elapsed=time.monotonic()-start
                base.append((truth,rule));ai.append((truth,predicted));durations.append(elapsed)
                if truth_tags is not None:multi.append((truth_tags,tags))
                record={'folder':folder,'truth':truth,'rules':rule,'prediction':predicted,'truth_tags':truth_tags,'predicted_tags':tags,'confidence':confidence,'seconds':round(elapsed,3),'feedback_sources':[x['source_folder'] for x in matches]}
            except Exception as e:
                errors+=1;record={'folder':folder,'truth':truth,'rules':rule,'error':type(e).__name__}
            f.write(json.dumps(record,ensure_ascii=False)+'\n');f.flush();print(f'{i}/{len(todo)} evaluated; errors {errors}',flush=True)
            if errors>=5:print('Stopped after five inference errors.');break
        summary={'model':model,'feedback_enabled':with_feedback,'eligible_feedback':len(memory.entries) if memory else 0,'selected':len(todo),'successful':len(ai),'errors':errors,'rules_on_successful_subset':metrics(base),'model_metrics':metrics(ai),'multi_label_metrics':multi_metrics(multi),'mean_seconds':sum(durations)/len(durations) if durations else None}
        f.write(json.dumps({'summary':summary})+'\n');f.flush()
    print(json.dumps(summary,indent=2));return summary

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--index',type=Path,default=C.DEFAULT_INDEX);s=p.add_subparsers(dest='cmd',required=True)
    a=s.add_parser('sample');a.add_argument('--scope',required=True);a.add_argument('--limit',type=int,default=60);a.add_argument('--seed',type=int,default=2026);a.add_argument('--out',required=True)
    b=s.add_parser('evaluate');b.add_argument('--labels',required=True);b.add_argument('--out',required=True);b.add_argument('--model',choices=sorted(MODELS),default='qwen2.5:7b');b.add_argument('--confirm-local',action='store_true');b.add_argument('--with-feedback',action='store_true',help='Use approved examples, excluding all evaluation folders');b.add_argument('--feedback-scope',default='')
    args=p.parse_args()
    if args.cmd=='sample':sample(args.index,args.out,args.scope,args.limit,args.seed)
    else:evaluate(args.index,args.labels,args.out,args.model,args.confirm_local,args.with_feedback,args.feedback_scope)
if __name__=='__main__':main()
