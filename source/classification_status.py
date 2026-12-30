"""Read-only classifier health and review agreement (not independent accuracy)."""
import json
from collections import Counter
import taxonomy as T
def summarize(d):
    from collections_index import signature
    totals={r[0]:r[1] for r in d.execute('SELECT collection,n FROM totals')}
    counts=Counter();primary=Counter();agree=Counter()
    for folder,n,sample,tags,sig,status,model,pred in d.execute('''SELECT a.folder,f.n,f.sample,a.tags,a.signature,a.status,a.model,p.predicted_tags
       FROM advice a LEFT JOIN folders f ON f.folder=a.folder LEFT JOIN prediction_trace p ON p.folder=a.folder AND p.signature=a.signature'''):
        try:
            current=n is not None and signature(folder,json.loads(sample),n)==sig
            tags=json.loads(tags)
            if not T.valid_tags(tags):raise ValueError()
        except (ValueError,TypeError):counts['invalid']+=1;continue
        if not current:counts['stale']+=1;continue
        counts[status]+=1
        if status!='approved':continue
        owner=T.primary(tags);primary[owner]+=1
        if owner not in T.COLLECTIONS:counts['needs_refinement']+=1
        if pred and (' / taxonomy '+T.DIGEST[:12]) in (model or ''):
            try:prediction=json.loads(pred)
            except (ValueError,TypeError):continue
            if not T.valid_tags(prediction):continue
            agree['n']+=1
            agree['primary']+=T.primary(prediction)==owner
            agree['exact']+=(T.primary(prediction)==owner and set(prediction)==set(tags))
    return {'files':totals.get('all',0),'unclassified':totals.get('unclassified',0),'counts':dict(counts),'approved_primary':dict(primary),'agreement':dict(agree)}
def dashboard(d,esc):
    s=summarize(d);c=s['counts'];a=s['agreement'];n=a.get('n',0)
    coverage=(s['files']-s['unclassified'])/s['files'] if s['files'] else 0
    def metric(name,value):return '<article><strong>'+esc(value)+'</strong><span>'+esc(name)+'</span></article>'
    cards=[('Indexed files',f"{s['files']:,}"),('Specific collection coverage',f'{coverage:.1%}'),('Current approved folders',str(c.get('approved',0))),('Pending folders',str(c.get('pending',0))),('Approved but broad / unknown',str(c.get('needs_refinement',0))),('Stale or invalid advice',str(c.get('stale',0)+c.get('invalid',0)))]
    out='<h1>Classification status</h1><p class="muted">Folder review progress and published file coverage. Counts are not model accuracy.</p><div class="metric-grid">'+''.join(metric(*x) for x in cards)+'</div>'
    out+='<h2>AI versus final human review</h2><div class="metric-grid">'+metric('Current-taxonomy reviewed predictions',str(n))+metric('Primary label agreement',f"{a.get('primary',0)/n:.1%}" if n else '—')+metric('Exact multi-label agreement',f"{a.get('exact',0)/n:.1%}" if n else '—')+'</div><p class="note">Agreement is on reviewed suggestions only, not an independent or representative accuracy estimate. For held-out accuracy, use classification_eval.py. Rejected suggestions are not ground truth.</p>'
    out+='<h2>Approved folder labels</h2><div class="tablewrap"><table><thead><tr><th>Primary label</th><th>Folders</th></tr></thead><tbody>'+''.join('<tr><td>'+esc(T.NAMES.get(k,k))+'</td><td>'+str(v)+'</td></tr>' for k,v in sorted(s['approved_primary'].items(),key=lambda x:(-x[1],x[0])))+'</tbody></table></div>'
    return out
