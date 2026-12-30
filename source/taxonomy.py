"""Editable archive taxonomy. These labels never grant permissions."""
import hashlib, json, re
from pathlib import Path

PATH=Path(__file__).with_name('taxonomy.json')
RAW=PATH.read_bytes()
DATA=json.loads(RAW)
DIGEST=hashlib.sha256(RAW).hexdigest()
TEAMS={}; COLLECTIONS={}; PARENT={}; ACTIVITIES={}; PURPOSES={}; RULES={}; NAMES={}
LEGACY={'controls':'Legacy controls & software','competition':'Legacy competition & reports'}
KEY=re.compile(r'(?:purpose:)?[a-z][a-z0-9-]{0,48}')
def add(item,target,with_rule=True):
    k=item['id']; name=item['name']
    if not KEY.fullmatch(k) or k in NAMES or k in LEGACY or k in ('all','unclassified') or re.fullmatch(r'rev\d+',k) or not isinstance(name,str) or not name.strip():
        raise ValueError('Invalid or duplicate taxonomy ID/name: '+str(k))
    target[k]=item; NAMES[k]=name
    if with_rule: RULES[k]=item['pattern']
    return k
for team in DATA['teams']:
    t=add(team,TEAMS,False)
    RULES[t]=re.escape(t) if t!='operations' else r'operations|tech[ _-]+ops'
    for item in team['collections']:
        k=add(item,COLLECTIONS);PARENT[k]=t
for item in DATA['activities']:add(item,ACTIVITIES)
for item in DATA['purposes']:add(item,PURPOSES)
NAMES.update(LEGACY)
RULES.update({'controls':r'controls|telemetry|can[ _-]+bus','competition':r'competition|design[ _-]+reports?|ses|scrutineering|tech[ _-]+inspection'})
RX={k:re.compile(r'(?<![a-z0-9])(?:'+v+r')(?![a-z0-9])',re.I) for k,v in RULES.items()}
REVISIONS=['rev'+str(i) for i in range(30)]
REV_RX=re.compile(r'(?<![a-z0-9])rev[ _-]*(0|[1-9]|[12][0-9]|x)(?![a-z0-9])',re.I)
ALLOWED=set(NAMES)|set(REVISIONS)
OWNERS=set(COLLECTIONS)|set(TEAMS)|{'controls'}
def valid_tags(tags,allowed=None):
    return isinstance(tags,list) and len(tags)<=12 and all(isinstance(t,str) and t in (ALLOWED if allowed is None else allowed) for t in tags) and len(set(tags))==len(tags) and sum(t in REVISIONS for t in tags)<=1 and sum(t in OWNERS for t in tags)<=4
def primary(tags):
    return next((t for t in tags if t in OWNERS),'unclassified')
def revision_tags(rel):
    return sorted({'rev'+('10' if m.group(1).lower()=='x' else m.group(1)) for m in REV_RX.finditer(rel)})
def activity_tags(rel):
    return [k for k in ACTIVITIES if RX[k].search(rel)]
def purpose_tags(rel):
    return [k for k in PURPOSES if RX[k].search(rel)]
def owner_hits(part):
    specific=[k for k in COLLECTIONS if RX[k].search(part)]
    if specific:return specific
    return [k for k in TEAMS if RX[k].search(part)]
def infer(rel):
    parts=rel.split('/')
    owner=[]
    for part in reversed(parts):
        found=owner_hits(part)
        if found:
            owner=found if len(found)==1 else []
            break
    return owner+activity_tags(rel)+purpose_tags(rel)+(['competition'] if RX['competition'].search(rel) else [])
def memberships(rel, tags, reviewed=False, full_review=False):
    # Human-approved ownership wins only where filename evidence is compatible.
    owner=[x for x in tags if x in OWNERS]
    direct=owner_hits(rel.rsplit('/',1)[-1])
    compatible=set(owner)|{PARENT[x] for x in owner if x in PARENT}
    if 'controls' in owner:compatible.add('electrical')
    conflict=bool(reviewed and owner and direct and not all(k in compatible or (PARENT.get(k) in owner and PARENT.get(k) in TEAMS) for k in direct))
    if conflict:owner=[]
    result={}
    provenance='reviewed AI / folder' if reviewed else 'path rules'
    for i,k in enumerate(owner):
        result[k]=provenance if i==0 else 'related / reviewed'
        parent=PARENT.get(k,'electrical' if k=='controls' else None)
        if parent:result.setdefault(parent,provenance)
    if not any(k in COLLECTIONS for k in owner):result['unclassified']='conflicting evidence' if conflict else 'ownership needs review'
    if not full_review:
        for k in activity_tags(rel)+purpose_tags(rel):result[k]='path rules'
    for k in tags:
        if k in ACTIVITIES or k in PURPOSES or k=='competition':result[k]=provenance
    revisions=[] if full_review else revision_tags(rel)
    for k in revisions or [k for k in tags if k in REVISIONS]:result[k]='path history' if revisions else provenance
    return result
def prompt_description():
    lines=[]
    for team in TEAMS:
        lines.append(NAMES[team]+': '+', '.join(k+' = '+NAMES[k] for k in COLLECTIONS if PARENT[k]==team))
    return '\n'.join(lines)+'\nActivities: '+', '.join(ACTIVITIES)+'\nPurposes: '+', '.join(PURPOSES)+'\nUse only evidence supplied; ambiguous mixed labels may remain unclassified.'

def primary_sql(column):
    """Internal fixed SQL expression, not a user-input identifier."""
    ids=','.join("'"+k+"'" for k in sorted(OWNERS))
    return f"COALESCE((SELECT value FROM json_each(CASE WHEN json_valid({column}) THEN {column} ELSE '[]' END) WHERE value IN ({ids}) ORDER BY CAST(key AS INTEGER) LIMIT 1),'unclassified')"
def specific_sql(column):
    ids=','.join("'"+k+"'" for k in sorted(COLLECTIONS))
    return primary_sql(column)+f" IN ({ids})"
