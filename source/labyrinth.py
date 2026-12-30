#!/usr/bin/env python3
"""Labyrinth: loopback-only, read-only browser for one approved local archive."""
import argparse, html, os, re, sqlite3, stat
import thumbnails
import taxonomy as T
from pathlib import Path
from contextlib import closing
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs, urlencode, quote

VERSION='0.8.1'
DEFAULT_DB=Path(__file__).resolve().parents[1]/'.demo'/'catalog.sqlite3'
DEFAULT_ROOT=Path(__file__).resolve().parents[1]/'.demo'/'archive'
PAGE=100
TYPES={'cad': 'sldprt sldasm slddrw step stp igs iges dxf dwg ipt iam prt asm catpart catproduct', 'electrical':'schdoc pcbdoc kicad_pcb kicad_sch brd sch', 'documents':'pdf doc docx ppt pptx txt md rtf', 'data':'csv xls xlsx mat json', 'photos':'jpg jpeg png gif webp bmp tif tiff heic', 'video':'mp4 mov avi mkv wmv m4v mts m2ts mpg mpeg', 'archives':'zip 7z rar tar gz', 'code':'py c cpp h hpp m js ino' }
IMAGE_TYPES={'jpg':'image/jpeg','jpeg':'image/jpeg','png':'image/png','gif':'image/gif','webp':'image/webp'}
TEXT_TYPES=set('txt md csv log py c cpp h hpp m ino json'.split())
BLOCKED={'#recycle','$recycle.bin','system volume information','@eadir','thumbs.db','desktop.ini','.ds_store','crack','cracks','keygen','keygens'}

def esc(s): return html.escape(str(s),quote=True)
def url(route,**args): return route+('?' + urlencode(args) if args else '')
def a(route,label,**args): return f'<a href="{esc(url(route,**args))}">{esc(label)}</a>'
def parts(raw):
    if not raw: return []
    if '\\' in raw or ':' in raw or '\x00' in raw or raw.startswith('/') or len(raw)>8192: raise ValueError('Invalid path')
    p=raw.split('/')
    for x in p:
        if not allowed(x): raise ValueError('Path not available')
    return p

def allowed(x):
    return bool(x and x not in ('.','..') and not x.startswith('.') and x.casefold() not in BLOCKED and not any(c in x for c in '/\\:\x00') and not any(ord(c)<32 for c in x) and not x.endswith((' ','.')) and not re.fullmatch(r'(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?',x,re.I))
def linked(s): return stat.S_ISLNK(s.st_mode) or bool(getattr(s,'st_file_attributes',0)&0x400)
def safe(root,raw):
    p=root
    if linked(root.lstat()): raise ValueError('Root changed')
    for x in parts(raw):
        p=p/x
        s=p.lstat()
        if linked(s): raise ValueError('Links are not available')
    if not p.resolve().is_relative_to(root.resolve()): raise ValueError('Outside share')
    return p

def byte_range(value,size):
    if len(value)>100 or size<=0:return None
    m=re.fullmatch(r'bytes=(\d*)-(\d*)',value)
    if not m or not any(m.groups()):return None
    lo,hi=m.groups()
    if not lo:
        n=int(hi)
        return (max(0,size-n),size-1) if n>0 else None
    start=int(lo);end=min(int(hi),size-1) if hi else size-1
    return (start,end) if start<=end else None

def catalog_rel(raw):
    p=raw.replace('\\','/')
    try: parts(p); return p
    except ValueError: return None

def bytesfmt(n):
    for u in ('B','KB','MB','GB','TB'):
        if n<1000 or u=='TB': return f'{n:,.0f} B' if u=='B' else f'{n:,.1f} {u}'
        n/=1000

def when(ns):
    try: return datetime.fromtimestamp(ns/1e9).strftime('%Y-%m-%d')
    except (ValueError,OSError,OverflowError): return '—'
def ext(name): return name.rsplit('.',1)[-1].lower() if '.' in name else ''
def kind(name):
    e=ext(name)
    for key,vals in TYPES.items():
        if e in vals.split(): return key.capitalize()
    return (e.upper()+' file') if e else 'File'
def rodb(path):
    db=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=3)
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA query_only=ON')
    return db

def normpath(p): return str(p).replace('\\','/').rstrip('/').casefold() if os.name=='nt' else str(p)
def root_record(db,label,root):
    r=db.execute('SELECT id,path,complete,generation,scanned FROM roots WHERE label=?',(label,)).fetchone()
    if not r or normpath(r['path'])!=normpath(root) or not r['complete']: raise ValueError('Catalog has no completed scan for this configured share')
    return r

# Virtual collections: conservative filename/path heuristics. No NAS moves.
COLLECTIONS={k:(name,T.RULES[k]) for k,name in T.NAMES.items()}
def valid_collection(c):
    return c in COLLECTIONS or c=='unclassified' or c in T.REVISIONS or bool(re.fullmatch(r'20(?:0[5-9]|[12][0-9]|30)',c))
def collection_name(c):
    return COLLECTIONS[c][0] if c in COLLECTIONS else 'Unclassified ownership' if c=='unclassified' else c.upper()
SORTS={'name':'Name A–Z','name-desc':'Name Z–A','size-desc':'Largest first','size':'Smallest first','date-desc':'Newest modified','date':'Oldest modified'}
ORDER={'name':'basename(rel) COLLATE NOCASE ASC','name-desc':'basename(rel) COLLATE NOCASE DESC','size-desc':'size DESC','size':'size ASC','date-desc':'mtime DESC','date':'mtime ASC'}
def collection_pattern(c):
    if c in COLLECTIONS:return r'(?<![a-z0-9])(?:'+COLLECTIONS[c][1]+r')[a-z]*(?![a-z0-9])'
    if c in T.REVISIONS:return r'(?<![a-z0-9])rev[ _-]*'+('(?:10|x)' if c=='rev10' else c[3:])+r'(?![a-z0-9])'
    if re.fullmatch(r'20(?:0[5-9]|[12][0-9]|30)',c):return r'(?<![0-9])'+c+r'(?![0-9])'
    return None

def search(db,r,q,cat,offset,sort='name',collection=''):
    sql='SELECT rel,size,mtime FROM files WHERE root_id=? AND active=1 AND seen=?'
    vals=[r['id'],r['generation']]
    for term in q.split()[:8]:
        sql+=" AND lower(rel) LIKE ? ESCAPE '!'"; vals.append('%'+term.lower().replace('!','!!').replace('%','!%').replace('_','!_')+'%')
    if cat in TYPES:
        es=TYPES[cat].split(); sql+=' AND ('+' OR '.join("lower(rel) LIKE ? ESCAPE '!'" for _ in es)+')'; vals.extend('%.'+e.replace('_','!_') for e in es)
    # Filter all disallowed path components before pagination. Scope stays one root.
    db.create_function('visible',1,lambda x: int(catalog_rel(x) is not None),deterministic=True)
    db.create_function('basename',1,lambda x:x.replace(chr(92),'/').rsplit('/',1)[-1],deterministic=True)
    sql+=' AND visible(rel)=1'
    if collection:
        pattern=collection_pattern(collection)
        if not pattern:raise ValueError('Unknown collection')
        rx=re.compile(pattern,re.I)
        db.create_function('in_collection',1,lambda x:int(bool(rx.search(x))),deterministic=True)
        sql+=' AND in_collection(rel)=1'
    sql+=' ORDER BY '+ORDER.get(sort,ORDER['name'])+',id LIMIT ? OFFSET ?'; vals.extend([PAGE+1,offset]); return db.execute(sql,vals).fetchall()

def sortbar(route,sort,**kw):
    opts=''.join(f'<option value="{k}"{" selected" if sort==k else ""}>{esc(v)}</option>' for k,v in SORTS.items())
    hidden=''.join(f'<input type="hidden" name="{esc(k)}" value="{esc(v)}">' for k,v in kw.items())
    return f'<form class="toolbar" action="{esc(route)}" method="get">{hidden}<label for="sort">Sort by</label><select id="sort" name="sort">{opts}</select><button>Apply</button></form>'

def gallery(rows,thumbs=False):
    cards=[]
    for x in rows:
        rel=catalog_rel(x['rel'])
        if not rel:continue
        name=rel.rsplit('/',1)[-1]
        # Lazy-load small originals only; larger photos retain full preview on click.
        preview=f'<img loading="lazy" decoding="async" src="{esc(url("/thumb" if thumbs else "/image",p=rel))}" alt="{esc(name)}">' if ext(name) in IMAGE_TYPES and x['size']<=(thumbnails.MAX_SOURCE if thumbs else 2_000_000) else '<div class="placeholder">PHOTO / Open preview</div>'
        copy_note=f" · {x['copies']} copies" if "copies" in x.keys() and x["copies"]>1 else ""
        cards.append(f'<a class="photo" href="{esc(url("/file",p=rel))}">{preview}<strong>{esc(name)}</strong><small>{bytesfmt(x["size"])} · {when(x["mtime"])}{copy_note}</small></a>')
    return '<div class="gallery">'+(''.join(cards) or '<p>No matching files.</p>')+'</div>'

def tile(key,counts):
    context=' · Cross-team resource' if T.COLLECTIONS.get(key,{}).get('shared') else ''
    return f'<a class="tile" href="{esc(url("/search",collection=key))}"><strong>{esc(collection_name(key))}</strong><span>{esc(collection_count(counts,key)+context)}</span></a>'

def collection_tiles(counts=None,overview=False):
    sections=[]
    for team in T.TEAMS:
        children=[k for k in T.COLLECTIONS if T.PARENT[k]==team]
        if overview:
            sections.append(f'<a class="team-card" href="{esc(url("/collections",team=team))}"><strong>{esc(T.NAMES[team])}</strong><span>{len(children)} collections · {esc(collection_count(counts,team))}</span></a>')
        else:
            sections.append(f'<section class="team-section" id="{esc(team)}"><div class="sectionhead"><h2>{esc(T.NAMES[team])}</h2>{a("/search","View all",collection=team)}</div><div class="tiles">'+''.join(tile(k,counts) for k in children)+'</div></section>')
    if overview:return '<div class="team-grid">'+''.join(sections)+'</div>'
    return ''.join(sections)+'<h2>Cross-team activities</h2><div class="tiles">'+''.join(tile(k,counts) for k in T.ACTIVITIES)+'</div><h2>File purpose</h2><div class="tiles">'+''.join(tile(k,counts) for k in T.PURPOSES)+'</div><h2>Needs refinement</h2><div class="tiles">'+''.join(tile(k,counts) for k in ['unclassified',*T.LEGACY])+'</div>'

def team_tiles(team,counts):
    if team not in T.TEAMS:raise ValueError('Unknown team')
    return '<div class="chips">'+a('/collections','All teams')+a('/search','All '+T.NAMES[team]+' files',collection=team)+'</div><div class="tiles">'+''.join(tile(k,counts) for k in T.COLLECTIONS if T.PARENT[k]==team)+'</div>'

def select_options(values,current,empty):
    return '<option value="">'+esc(empty)+'</option>'+''.join(f'<option value="{esc(k)}"'+(' selected' if current==k else '')+'>'+esc(collection_name(k))+'</option>' for k in values)
def collection_count(counts,key):
    if counts is None:return 'Explore collection →'
    n,b=counts.get(key,(0,0)); return f'{n:,} files · {bytesfmt(b)}'

def history_tiles():
    return '<h2>Project revisions</h2><div class="chips">'+''.join(a('/search','REV'+str(i),collection='rev'+str(i)) for i in range(0,5))+'</div><h2>Years in filenames and paths</h2><div class="chips">'+''.join(a('/search',str(i),collection=str(i)) for i in range(2026,2021,-1))+'</div><p class="note">Inferred from paths, not verified project-year assignments or file creation dates. Empty collections are possible.</p>'

def bread(p):
    out=[a('/browse','SAMPLE_ARCHIVE')]; xs=parts(p)
    for i,x in enumerate(xs): out.append(a('/browse',x,p='/'.join(xs[:i+1])))
    return '<nav class="crumb">'+' <span>/</span> '.join(out)+'</nav>'

def file_row(p,size,mtime,source="",copies=1):
    name=p.rsplit('/',1)[-1]; folder=p.rsplit('/',1)[0] if '/' in p else ''
    return f'<tr><td><span class="glyph">▤</span> {a("/file",name,p=p)}<small>{a("/browse",folder or "SAMPLE_ARCHIVE",p=folder)}{(" · "+esc(source)) if source else ""}{(f" · {copies} matching copies") if copies>1 else ""}</small></td><td>{esc(kind(name))}</td><td>{bytesfmt(size)}</td><td>{when(mtime)}</td><td>{a("/download","Download",p=p)}</td></tr>'

def table(rows,route=None,sort="name",**kw):
    def heading(label,key):
        if not route:return label
        target=key+"-desc" if sort==key else key
        arrow=" ↑" if sort==key else " ↓" if sort==key+"-desc" else ""
        return a(route,label+arrow,sort=target,**kw)
    return '<div class="tablewrap"><table><thead><tr><th>'+heading("Name / location","name")+'</th><th>Type</th><th>'+heading("Size","size")+'</th><th>'+heading("Modified","date")+'</th><th></th></tr></thead><tbody>'+(''.join(rows) if rows else '<tr><td colspan="5" class="empty">No matching files.</td></tr>')+'</tbody></table></div>'

def pagination(route,offset,more,**kw):
    out=[]
    if offset: out.append(a(route,'← Previous',offset=max(0,offset-PAGE),**kw))
    if more: out.append(a(route,'Next →',offset=offset+PAGE,**kw))
    return '<div class="pages">'+''.join(out)+'</div>'

def layout(title,body,q='',cat=''):
    opts='<option value="">All file types</option>'+''.join(f'<option value="{k}"{" selected" if cat==k else ""}>{k.capitalize()}</option>' for k in TYPES)
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(title)} · Labyrinth</title><link rel="stylesheet" href="/style.css"><script src="/portal.js" defer></script></head><body><a class="skip" href="#main">Skip to content</a><header><a class="brand" href="/"><img class="brand-logo" src="/brand.svg" alt="Labyrinth"><span>LABYRINTH<small>LOCAL ENGINEERING ARCHIVE</small></span></a><span class="local">LOCAL PREVIEW · READ ONLY</span></header><div class="shell"><aside><div class="navlabel">DISCOVER</div><nav>{a('/','Overview')}{a('/collections','Teams & collections')}{a('/history','Project history')}{a('/library','Engineering library')}{a('/search','Media gallery',cat='photos',view='gallery')}{a('/browse','All files')}{a('/search','Recently modified',all=1,sort='date-desc')}{a('/search','Largest files',all=1,sort='size-desc')}{a('/search','Search')}{a('/saved','Saved files')}{a('/classification','Classification status')}{a('/help','Help')}</nav><div class="sidebar-foot">DEMO KNOWLEDGE BASE<br><small>SQLite metadata index</small></div></aside><main id="main"><form class="search" action="/search" method="get"><input type="search" name="q" aria-label="Search filenames and paths" placeholder="Search designs, reports, photos…" id="global-search" maxlength="160" value="{esc(q)}"><select name="cat" aria-label="File type">{opts}</select><button>Search</button></form>{body}<div id="notice" role="status" aria-live="polite"></div><footer>Labyrinth {VERSION} · Read-only archive · Collection labels are inferred or reviewed. Duplicate matches are cached, not live-verified.</footer></main></div></body></html>'''

class Handler(BaseHTTPRequestHandler):
    server_version='Labyrinth/'+VERSION
    sys_version=''
    def log_message(self,*args): pass  # no filenames or queries written to access log
    def respond_headers(self,mime,length,code=200,extra=None):
        self.send_response(code); self.send_header('Content-Type',mime); self.send_header('Content-Length',str(length)); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Referrer-Policy','no-referrer'); self.send_header('X-Frame-Options','DENY'); self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        for k,v in (extra or {}).items(): self.send_header(k,v)
        self.end_headers()
    def html(self,title,body,code=200,q='',cat=''):
        data=layout(title,body,q,cat).encode(); self.respond_headers('text/html; charset=utf-8',len(data),code); self.wfile.write(data)
    def do_GET(self):
        # Reject DNS-rebinding hostnames. Reverse proxy must forward a loopback Host.
        host=self.headers.get('Host','').lower(); port=self.server.server_address[1]
        if host not in (f'127.0.0.1:{port}',f'localhost:{port}','127.0.0.1','localhost'):
            self.send_error(403,'Invalid host'); return
        try: self.route()
        except (BrokenPipeError,ConnectionResetError): pass
        except (ValueError,FileNotFoundError,NotADirectoryError,PermissionError): self.html('Unavailable','<h1>Not available</h1><p>This path is invalid, inaccessible, or no longer exists. Reconnect to the NAS if necessary.</p>',404)
        except (OSError,sqlite3.Error): self.html('Unavailable','<h1>Archive temporarily unavailable</h1><p>Check the local folder or catalog, then try again.</p>',503)
    def route(self):
        u=urlsplit(self.path); params=parse_qs(u.query); get=lambda k,d='':params.get(k,[d])[0]
        route=u.path; root=self.server.root; p=get('p'); q=get('q')[:160]; cat=get('cat'); offset=int(get('offset','0')); sort=get('sort','name'); collection=get('collection'); revision=get('revision'); activity=get('activity'); view=get('view','list'); collapse=get('duplicates','hide')!='show'
        if sort not in SORTS: raise ValueError('Invalid sort')
        if not 0<=offset<=10_000_000: raise ValueError('Invalid offset')
        if route in ('/style.css','/brand.svg','/portal.js'):
            data=Path(__file__).with_name(route[1:]).read_bytes(); self.respond_headers({'/style.css':'text/css; charset=utf-8','/brand.svg':'image/svg+xml','/portal.js':'text/javascript; charset=utf-8'}[route],len(data)); self.wfile.write(data); return
        if route=='/saved':
            self.html('Saved files','<h1>Saved files</h1><p class="muted">Files you explicitly save on this browser. No NAS files are changed. These bookmarks are not synced to other devices or accounts.</p><div id="saved-list" class="saved-list"></div><noscript>Enable JavaScript for browser-local bookmarks.</noscript>');return
        if route=='/help':
            self.html('Help','<h1>Find the right file</h1><div class="helpgrid"><section><h2>Search</h2><p>Search for a project, revision, subsystem or part of a filename. All entered words must occur in the indexed path. Filter by format and sort by name, size or modified date. Press / to focus search.</p><p>Example: <a href="/search?q=REV7+structures">REV7 structures</a>.</p></section><section><h2>Explore collections</h2><p>Subsystem and revision labels are inferred or reviewed. Missing or incorrect tags do not mean a file is absent. Use All files or search if a collection looks incomplete.</p></section><section><h2>Save and share</h2><p>Open a file and choose Save file or Copy link. Saved files stay on this browser. Links are path-based and will stop working if the file moves. Localhost links work only on this machine.</p></section><section><h2>Open engineering files</h2><p>Photo and text previews are available for supported sizes. Download CAD files for use in the appropriate application; an individual assembly download may omit required dependencies. Treat old executable files as untrusted.</p></section><section><h2>Something missing?</h2><p>Check the sample folder or refresh the generated demo index. The current prototype searches names and paths, not document contents. For an incorrect tag, send the folder path and desired subsystem to the archive curator.</p></section></div>');return
        if route in ('/','/collections'):
            counts=None
            if self.server.index is not None:
                from collections_index import totals, IndexUnavailable
                try:
                    with closing(rodb(self.server.db)) as db: counts=totals(self.server.index,self.server.db,root,self.server.label,root_record(db,self.server.label,root))
                except (IndexUnavailable,sqlite3.Error,OSError,ValueError): pass
        if route=='/':
            statline='Catalog unavailable; live browsing may still work.'
            try:
                with closing(rodb(self.server.db)) as db:
                    r=root_record(db,self.server.label,root); statline='Catalog scanned: '+esc((r['scanned'] or 'unknown')[:10])+' · Search uses indexed filenames and paths.'
            except (OSError,ValueError,sqlite3.Error): pass
            tiles=''.join(f'<a class="tile" href="{esc(url("/search",cat=k))}"><strong>{k.capitalize()}</strong><span>{esc(" / ".join(TYPES[k].split()[:3]).upper())}</span></a>' for k in TYPES)
            self.html('Home',f'<section class="hero"><div class="eyebrow">ENGINEERING KNOWLEDGE BASE</div><h1>Find engineering knowledge.</h1><p>Explore historical designs, project documentation, engineering data and sample media.</p><a class="primary" href="/browse">Browse all folders →</a></section><div class="note">{statline}</div><div class="sectionhead"><h2>Explore by team</h2></div>{collection_tiles(counts,overview=True)}<div class="chips">{a("/collections","All collections")}{a("/search","Manufacturing",collection="manufacturing")}{a("/search","Testing",collection="testing")}</div><h2>Explore by file type</h2><div class="tiles">{tiles}</div>'); return
        if route=='/collections':
            team=get('team')
            title=T.NAMES.get(team,'Teams & collections')
            body=team_tiles(team,counts) if team else collection_tiles(counts)
            if counts is None and self.server.index is not None:body='<p class="note">Collection index is missing or out of date. Run Upgrade_v08.bat for an existing v0.7 index, or Build_Collections.bat to refresh.</p>'+body
            self.html(title,'<h1>'+esc(title)+'</h1><p class="muted">Virtual collections can overlap. Counts include original paths, not unique files. Labels never grant access.</p>'+body); return
        if route=='/classification':
            from collections_index import verify_meta, IndexUnavailable
            from classification_status import dashboard
            if not self.server.index:
                self.html('Classification status','<h1>Classification status</h1><p>Build the collections index first.</p>',503);return
            try:
                with closing(rodb(self.server.db)) as src,closing(rodb(self.server.index)) as d:
                    verify_meta(d,self.server.db,root,self.server.label,root_record(src,self.server.label,root))
                    body=dashboard(d,esc)
                self.html('Classification status',body)
            except (IndexUnavailable,OSError,sqlite3.Error):
                self.html('Classification status','<h1>Classification status</h1><p>Run Build_Collections.bat first.</p>',503)
            return
        if route=='/history':
            self.html('Project history','<h1>Project history</h1>'+history_tiles()); return
        if route=='/library':
            tiles=''.join(f'<a class="tile" href="{esc(url("/search",cat=k))}"><strong>{k.capitalize()}</strong><span>{esc(" / ".join(TYPES[k].split()[:3]).upper())}</span></a>' for k in TYPES)
            self.html('Engineering library','<h1>Engineering library</h1><p class="muted">Browse indexed files by format.</p><div class="tiles">'+tiles+'</div>'); return
        if route=='/browse':
            path=safe(root,p); entries=[]; skipped=0
            with os.scandir(path) as it:
                for e in it:
                    if not allowed(e.name): continue
                    try:
                        s=e.stat(follow_symlinks=False)
                        if linked(s) or not (stat.S_ISREG(s.st_mode) or stat.S_ISDIR(s.st_mode)): continue
                        entries.append((not stat.S_ISDIR(s.st_mode),e.name,s.st_size,s.st_mtime_ns))
                    except OSError: skipped+=1
            dirs=[x for x in entries if not x[0]]; files=[x for x in entries if x[0]]
            key=(lambda x:x[2]) if sort.startswith('size') else (lambda x:x[3]) if sort.startswith('date') else (lambda x:x[1].casefold())
            dirs.sort(key=(lambda x:x[3]) if sort.startswith('date') else (lambda x:x[1].casefold()),reverse=sort.endswith('-desc') and not sort.startswith('size')); files.sort(key=lambda x:x[1].casefold()); files.sort(key=key,reverse=sort.endswith('-desc')); entries=dirs+files; rows=[]
            for isfile,name,size,mtime in entries[offset:offset+PAGE]:
                rel=(p+'/' if p else '')+name
                rows.append(file_row(rel,size,mtime) if isfile else f'<tr><td><span class="glyph">▰</span> {a("/browse",name,p=rel)}</td><td>Folder</td><td>—</td><td>{when(mtime)}</td><td>{a("/browse","Open",p=rel)}</td></tr>')
            self.html('Browse',bread(p)+f'<h1>{esc(p.rsplit("/",1)[-1] or "All folders")}</h1><p class="muted">{len(entries):,} visible items · Live NAS view'+(f' · {skipped} inaccessible entries' if skipped else '')+'</p>'+sortbar('/browse',sort,p=p)+table(rows,'/browse',sort,p=p)+pagination('/browse',offset,len(entries)>offset+PAGE,p=p,sort=sort)); return
        if route=='/search':
            if not q.strip() and cat not in TYPES and not collection and not revision and not activity and not get('all'):
                self.html('Search','<h1>Search the archive</h1><p>Enter a project, subsystem, filename or select a file type.</p>'); return
            if collection and not valid_collection(collection):raise ValueError('Unknown collection')
            if revision and revision not in T.REVISIONS:raise ValueError('Unknown revision')
            if activity and activity not in T.ACTIVITIES:raise ValueError('Unknown activity')
            grouped=False
            with closing(rodb(self.server.db)) as db:
                r=root_record(db,self.server.label,root)
                if self.server.index is not None:
                    from collections_index import indexed_search, IndexUnavailable
                    try:
                        result=indexed_search(self.server.index,self.server.db,root,self.server.label,r,q,cat,offset,sort,collection,collapse,revision,activity); grouped=collapse
                    except (IndexUnavailable,sqlite3.OperationalError):
                        if collection or revision or activity:
                            self.html('Collections index needed','<h1>Build the collections index</h1><p>Run Build_Collections.bat on this machine. Existing search and browsing still work. No NAS files are changed.</p>',503); return
                        result=search(db,r,q,cat,offset,sort,collection)
                else:
                    if revision or activity:
                        self.html('Collections index needed','<h1>Build the collections index</h1><p>Revision and activity filters require Build_Collections.bat.</p>',503);return
                    result=search(db,r,q,cat,offset,sort,collection)
            rows=[]
            for x in result[:PAGE]:
                rel=catalog_rel(x['rel'])
                if rel: rows.append(file_row(rel,x['size'],x['mtime'],x['source'] if 'source' in x.keys() else '',x['copies'] if 'copies' in x.keys() else 1))
            title=collection_name(collection) if collection else 'Media gallery' if view=='gallery' else 'Search results'
            kw=dict(q=q,cat=cat,collection=collection,view=view,revision=revision,activity=activity,all=get('all'),duplicates='hide' if collapse else 'show')
            scoped=''
            if collection or self.server.index is not None:
                opts='<option value="">All formats</option>'+''.join(f'<option value="{k}"{" selected" if k==cat else ""}>{esc(k.capitalize())}</option>' for k in TYPES)
                duplicate_value=kw['duplicates']
                facets='<label class="facet">Revision<select name="revision">'+select_options(T.REVISIONS,revision,'Any REV')+'</select></label><label class="facet">Activity<select name="activity">'+select_options(T.ACTIVITIES,activity,'Any activity')+'</select></label>' if self.server.index is not None else ''
                scoped=f'<form class="search scoped" action="/search"><input type="hidden" name="collection" value="{esc(collection)}"><input type="hidden" name="sort" value="{esc(sort)}"><input type="hidden" name="duplicates" value="{esc(duplicate_value)}"><input type="hidden" name="all" value="1"><input type="hidden" name="view" value="{esc(view)}"><input type="search" name="q" aria-label="Search within collection" placeholder="Search within this collection…" maxlength="160" value="{esc(q)}"><select name="cat" aria-label="Filter collection by type">{opts}</select>{facets}<button>Filter</button></form>'
            toggle='<div class="chips">'+a('/search','Show every original path' if collapse else 'Group exact copies',**dict(kw,duplicates='show' if collapse else 'hide'),sort=sort)+'</div>'
            if cat=='photos':
                toggle+='<div class="chips">'+a('/search','List view',**dict(kw,view='list'),sort=sort)+a('/search','Gallery view',**dict(kw,view='gallery'),sort=sort)+'</div>'
            self.html('Search',f'<h1>{esc(title)}</h1><p class="muted">Showing {offset+1 if result else 0:,}–{offset+min(len(result),PAGE) if result else 0:,} · Indexed filenames and paths · Not document contents · Results may be stale'+(' · Cached exact copies grouped within results' if grouped else ' · Original paths shown')+(' · Virtual collection; labels may be uncertain' if collection else '')+'</p>'+scoped+sortbar('/search',sort,**kw)+toggle+(gallery(result[:PAGE],self.server.thumbs is not None) if view=='gallery' and cat=='photos' else table(rows,'/search',sort,**kw))+pagination('/search',offset,len(result)>PAGE,**kw,sort=sort),q=q,cat=cat); return
        if route in ('/file','/download','/image','/thumb'):
            path=safe(root,p); s=path.lstat()
            if linked(s) or not stat.S_ISREG(s.st_mode): raise ValueError('Not a file')
            e=ext(path.name)
            if route=='/thumb':
                if self.server.thumbs is None or e not in IMAGE_TYPES:raise ValueError('Thumbnail unavailable')
                try:data=self.server.thumbs.get(path,s)
                except thumbnails.Busy:
                    self.html('Preview busy','<h1>Preview busy</h1><p>Refresh or open the original preview.</p>',503);return
                except Exception:raise ValueError('Thumbnail unavailable')
                self.respond_headers('image/jpeg',len(data));self.wfile.write(data);return
            if route=='/file':
                folder=p.rsplit('/',1)[0] if '/' in p else ''; preview=''
                if e in IMAGE_TYPES and s.st_size<=20_000_000: preview=f'<img class="preview" alt="File preview" src="{esc(url("/image",p=p))}">'
                elif e in TEXT_TYPES and s.st_size<=1_000_000:
                    with path.open('rb') as f: sample=f.read(32768).decode('utf-8',errors='replace')
                    preview='<pre>'+esc(sample)+'</pre>'
                else: preview='<p class="note">Preview unavailable for this format or size. Download to open with your preferred application.</p>'
                related_html='';labels_html=''
                if self.server.index is not None:
                    from collections_index import related, file_labels, IndexUnavailable
                    try:
                        with closing(rodb(self.server.db)) as db:
                            r=root_record(db,self.server.label,root); count,paths=related(self.server.index,self.server.db,root,self.server.label,r,p);tags=file_labels(self.server.index,self.server.db,root,self.server.label,r,p)
                        if tags:labels_html='<div class="chips file-labels" aria-label="Virtual collection labels">'+''.join(a('/search',collection_name(k),collection=k) for k in tags)+'</div>'
                        if count>1:
                            related_html='<section class="duplicate-locations"><h2>'+str(count)+' cached matching locations</h2><p class="muted">Identical SHA-256, size and extension at indexing time. Locations are not live-verified; project dependencies may differ.</p><ul>'+''.join('<li>'+a('/file',x,p=x)+'</li>' for x in paths if x!=p)+'</ul>'+('<p>First 100 locations shown.</p>' if count>100 else '')+'</section>'
                    except (IndexUnavailable,sqlite3.Error,OSError,ValueError):pass
                self.html(path.name,bread(folder)+f'<h1>{esc(path.name)}</h1><p class="muted">{esc(kind(path.name))} · {bytesfmt(s.st_size)} · Modified {when(s.st_mtime_ns)}</p><div class="fileactions"><a class="primary" href="{esc(url("/download",p=p))}">Download file ↓</a><button class="secondary" type="button" data-save="{esc(p)}" aria-pressed="false">Save file</button><button class="secondary" type="button" id="copy-link">Copy link</button>{a("/browse","Open containing folder",p=folder)}</div>'+labels_html+preview+related_html); return
            if route=='/image' and (e not in IMAGE_TYPES or s.st_size>20_000_000): raise ValueError('Preview unavailable')
            with path.open('rb') as f:
                actual=os.fstat(f.fileno())
                if not stat.S_ISREG(actual.st_mode) or actual.st_size!=s.st_size: raise ValueError('File changed')
                mime=IMAGE_TYPES[e] if route=='/image' else 'application/octet-stream'; disposition='inline' if route=='/image' else 'attachment'
                headers={'Content-Disposition':disposition+"; filename*=UTF-8''"+quote(path.name,safe='')}
                start,end=0,actual.st_size-1; code=200
                if route=='/download':
                    headers['Accept-Ranges']='bytes'
                    requested=self.headers.get('Range')
                    if requested and not self.headers.get('If-Range'):
                        selected=byte_range(requested,actual.st_size)
                        if selected is None:
                            self.respond_headers('text/plain',0,416,{'Content-Range':f'bytes */{actual.st_size}','Accept-Ranges':'bytes'});return
                        start,end=selected;code=206
                        headers['Content-Range']=f'bytes {start}-{end}/{actual.st_size}'
                remaining=end-start+1
                f.seek(start)
                self.respond_headers(mime,remaining,code,headers)
                while remaining:
                    chunk=f.read(min(1024*1024,remaining))
                    if not chunk: break
                    self.wfile.write(chunk); remaining-=len(chunk)
            return
        self.html('Not found','<h1>Page not found</h1>',404)
    def do_POST(self): self.send_error(405,'Read-only')
    do_PUT=do_DELETE=do_PATCH=do_POST

class Server(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,root,db,label,port=8765,index=None,thumbs=False):
        self.index=index
        self.thumbs=thumbnails.Cache() if thumbs and thumbnails.available() else None
        self.root=Path(root).absolute(); self.db=Path(db); self.label=label
        if linked(self.root.lstat()) or not self.root.is_dir(): raise ValueError('Approved share must be a real accessible directory')
        super().__init__(('127.0.0.1',port),Handler)

def snapshot(src,dst):
    src=Path(src).resolve(); dst=Path(dst).resolve()
    if src==dst or dst.exists(): raise ValueError('Snapshot destination must be new and separate')
    with closing(rodb(src)) as s, closing(sqlite3.connect(dst)) as d: s.backup(d,pages=256,sleep=.05)

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--root',default=DEFAULT_ROOT); p.add_argument('--db',type=Path,default=DEFAULT_DB); p.add_argument('--label',default='SAMPLE_ARCHIVE'); p.add_argument('--port',type=int,default=8765); p.add_argument('--snapshot',type=Path,help='Create new consistent copy of catalog and exit'); p.add_argument('--index',type=Path,default=DEFAULT_DB.parent/'collections.sqlite3'); p.add_argument('--thumbs',action='store_true',help='Enable optional Pillow in-memory thumbnails'); a=p.parse_args()
    if a.snapshot: snapshot(a.db,a.snapshot); print('Catalog snapshot created.'); return
    with Server(a.root,a.db,a.label,a.port,a.index,a.thumbs) as s:
        if a.thumbs and s.thumbs is None:print('Pillow not installed; original gallery behavior retained.',flush=True)
        print(f'Labyrinth {VERSION}: http://127.0.0.1:{a.port} (local only; Ctrl+C to stop)',flush=True)
        try:s.serve_forever()
        except KeyboardInterrupt:pass
if __name__=='__main__': main()
