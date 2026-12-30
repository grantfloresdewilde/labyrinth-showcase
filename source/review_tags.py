"""Local-only administrator UI: review folder tags without editing CSV or NAS files."""
import argparse, json, sqlite3, tkinter as tk, webbrowser
from contextlib import closing
from pathlib import Path
from tkinter import ttk, messagebox
import collections_index as C
import labyrinth as L
import taxonomy as T

PAGE=150

def list_folders(db,mode,term,offset):
    sql="""SELECT f.folder,f.n,f.sample,f.inferred,a.tags,a.confidence,a.reason,a.status,a.signature,a.model FROM folders f LEFT JOIN advice a ON a.folder=f.folder WHERE 1=1"""
    params=[]
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'pilot_holdout' in tables:sql+=' AND NOT EXISTS(SELECT 1 FROM pilot_holdout h WHERE h.folder=f.folder)'
    if mode=='latest pilot':
        if 'pilot_queue' not in tables:return []
        sql+=" AND a.status='pending' AND EXISTS(SELECT 1 FROM pilot_queue q WHERE q.folder=f.folder AND q.signature=a.signature)"
    elif mode in ('pending','approved','rejected'):sql+=' AND a.status=?';params.append(mode)
    elif mode=='needs refinement':
        sql+=" AND a.status='approved' AND NOT ("+T.specific_sql('a.tags')+")"
    elif mode=='uncertain ownership':
        sql+=" AND NOT ("+T.specific_sql("CASE WHEN a.status IN ('approved','pending') THEN a.tags ELSE f.inferred END")+")"
    elif mode=='unreviewed':sql+=' AND a.folder IS NULL'
    elif mode!='all':raise ValueError('Unknown review mode')
    if term:sql+=" AND instr(lower(f.folder),lower(?))>0";params.append(term)
    if mode=='latest pilot':
        return db.execute(sql+' ORDER BY (SELECT position FROM pilot_queue WHERE folder=f.folder) LIMIT ? OFFSET ?',params+[PAGE+1,offset]).fetchall()
    sql+=(' ORDER BY CASE a.confidence WHEN \'low\' THEN 0 WHEN \'medium\' THEN 1 WHEN \'high\' THEN 2 ELSE 0 END,f.n DESC,f.folder' if mode=='pending' else ' ORDER BY f.n DESC,f.folder')+' LIMIT ? OFFSET ?';params.extend([PAGE+1,offset]);return db.execute(sql,params).fetchall()

class App:
    def __init__(self,root,args):
        self.root=root;self.args=args;self.page=0;self.rows=[];self.current=None
        root.title('Labyrinth | Collection review');root.geometry('1200x880');root.minsize(900,700)
        ttk.Label(root,text='Collection review',font=('Segoe UI',22,'bold'),padding=12).pack(anchor='w')
        ttk.Label(root,text='Approve the primary collection, related collections and independent tags. Reject uses path rules; defer leaves the entry pending. Rebuild to publish.',padding=(12,0,12,10),wraplength=950).pack(anchor='w')
        filters=ttk.Frame(root,padding=8);filters.pack(fill='x');self.mode=tk.StringVar(value='pending');self.term=tk.StringVar()
        ttk.Combobox(filters,textvariable=self.mode,state='readonly',values=['pending','latest pilot','uncertain ownership','unreviewed','approved','needs refinement','rejected','all'],width=21).pack(side='left');ttk.Entry(filters,textvariable=self.term,width=45).pack(side='left',padx=6);ttk.Button(filters,text='Find folders',command=self.reset).pack(side='left');ttk.Button(filters,text='Previous',command=lambda:self.move(-1)).pack(side='right');ttk.Button(filters,text='Next',command=lambda:self.move(1)).pack(side='right')
        pane=ttk.Frame(root,padding=8);pane.pack(fill='both',expand=True)
        self.tree=ttk.Treeview(pane,columns=('folder','n','tag','status'),show='headings',height=7,selectmode='browse')
        for c,w in [('folder',530),('n',70),('tag',150),('status',110)]:self.tree.heading(c,text=c.title());self.tree.column(c,width=w,stretch=c=='folder')
        scroll=ttk.Scrollbar(pane,orient='vertical',command=self.tree.yview);self.tree.configure(yscrollcommand=scroll.set);scroll.pack(side='right',fill='y');self.tree.pack(fill='both',expand=True);self.tree.bind('<<TreeviewSelect>>',self.detail)
        self.evidence=tk.Text(root,height=7,wrap='word',state='disabled');self.evidence.pack(fill='both',expand=True,padx=8,pady=4)
        controls=ttk.LabelFrame(root,text='Corrected classification',padding=8);controls.pack(fill='x',padx=8,pady=4)
        self.primary_keys=['unclassified',*T.TEAMS,*T.COLLECTIONS,'controls']
        self.display={k:('Unclassified / unknown ownership' if k=='unclassified' else T.NAMES[T.PARENT[k]]+' / '+T.NAMES[k] if k in T.PARENT else T.NAMES[k]) for k in self.primary_keys}
        self.primary_by_display={v:k for k,v in self.display.items()}
        self.tag=tk.StringVar(value=self.display['unclassified'])
        ttk.Label(controls,text='Primary collection').grid(row=0,column=0,sticky='w')
        ttk.Combobox(controls,textvariable=self.tag,values=list(self.display.values()),state='readonly',width=45).grid(row=1,column=0,sticky='ew',padx=(0,8))
        self.rev=tk.StringVar(value='No explicit REV')
        ttk.Label(controls,text='Project revision').grid(row=2,column=0,sticky='w',pady=(8,0))
        ttk.Combobox(controls,textvariable=self.rev,values=['No explicit REV',*T.REVISIONS],state='readonly',width=18).grid(row=3,column=0,sticky='w')
        ttk.Label(controls,text='Related collections (up to 3)').grid(row=0,column=1,sticky='w')
        self.related_keys=[*T.TEAMS,*T.COLLECTIONS,'controls']
        related_frame=ttk.Frame(controls);related_frame.grid(row=1,column=1,rowspan=4,sticky='nsew',padx=5)
        self.related=tk.Listbox(related_frame,height=6,selectmode='multiple',exportselection=False,width=43)
        for key in self.related_keys:self.related.insert('end',self.display[key])
        rs=ttk.Scrollbar(related_frame,orient='vertical',command=self.related.yview);self.related.configure(yscrollcommand=rs.set);rs.pack(side='right',fill='y');self.related.pack(fill='both',expand=True)
        ttk.Label(controls,text='Activities & purpose').grid(row=0,column=2,sticky='w')
        self.extra_keys=[*T.ACTIVITIES,*T.PURPOSES,'competition'];self.extra={}
        extra_frame=ttk.Frame(controls);extra_frame.grid(row=1,column=2,rowspan=4,sticky='nw')
        for k in self.extra_keys:
            var=tk.BooleanVar();self.extra[k]=var
            ttk.Checkbutton(extra_frame,text=T.NAMES[k],variable=var).pack(anchor='w')
        controls.columnconfigure(0,weight=1);controls.columnconfigure(1,weight=1)
        bar=ttk.Frame(root,padding=8);bar.pack(fill='x')
        ttk.Button(bar,text='Approve classification',command=lambda:self.save('approved')).pack(side='left',padx=3)
        ttk.Button(bar,text='Reject suggestion',command=lambda:self.save('rejected')).pack(side='left',padx=3)
        ttk.Button(bar,text='Defer',command=lambda:self.save('pending')).pack(side='left',padx=3)
        ttk.Button(bar,text='Open folder in Labyrinth',command=self.open_folder).pack(side='right')
        self.status=tk.StringVar();ttk.Label(root,textvariable=self.status,padding=8,wraplength=1000).pack(anchor='w');self.refresh()
    def check(self):
        with closing(L.rodb(self.args.db)) as d:
            r=L.root_record(d,self.args.label,Path(self.args.root).absolute());C.totals(self.args.index,self.args.db,Path(self.args.root).absolute(),self.args.label,r)
    def reset(self):self.page=0;self.refresh()
    def move(self,n):
        if n>0 and len(self.rows)<=PAGE:return
        self.page=max(0,self.page+n);self.refresh()
    def refresh(self):
        try:
            self.check()
            with closing(L.rodb(self.args.index)) as d:self.rows=list_folders(d,self.mode.get(),self.term.get(),self.page*PAGE)
            self.tree.delete(*self.tree.get_children());self.current=None
            for i,r in enumerate(self.rows[:PAGE]):
                tags=json.loads(r['tags'] or r['inferred']);self.tree.insert('','end',iid=str(i),values=(r['folder'] or '[root]',r['n'],', '.join(tags) or 'unclassified',r['status'] or 'unreviewed'))
            self.set_text('Select a folder to inspect sampled filenames, rule tags, and AI reasoning.');self.status.set(f'Page {self.page+1} · {min(PAGE,len(self.rows))} folders. Approved labels become feedback for the next batch. Rebuild to publish.')
        except Exception as e:self.status.set(str(e));self.current=None
    def set_text(self,text):self.evidence.configure(state='normal');self.evidence.delete('1.0','end');self.evidence.insert('1.0',text);self.evidence.configure(state='disabled')
    def detail(self,*_):
        sel=self.tree.selection()
        if not sel:return
        r=self.rows[int(sel[0])];self.current=r;tags=json.loads(r['tags'] or r['inferred']);self.tag.set(self.display.get(T.primary(tags),self.display['unclassified']))
        self.related.selection_clear(0,'end')
        for i,k in enumerate(self.related_keys):
            if k in tags and k!=T.primary(tags):self.related.selection_set(i)
        for k,v in self.extra.items():v.set(k in tags)
        self.rev.set(next((k for k in tags if k in T.REVISIONS),'No explicit REV'))
        sig=C.signature(r['folder'],json.loads(r['sample']),r['n']);stale=bool(r['signature'] and r['signature']!=sig)
        trace=None
        with closing(L.rodb(self.args.index)) as d:
            full=d.execute('SELECT 1 FROM review_dimensions WHERE folder=? AND signature=? AND tags=?',(r['folder'],sig,r['tags'])).fetchone()
            if not full and not any(k in T.REVISIONS for k in tags):
                found=T.revision_tags(r['folder'])
                if len(found)==1:self.rev.set(found[0])
            if d.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='prediction_trace'").fetchone():
                trace=d.execute('SELECT predicted_tags,examples FROM prediction_trace WHERE folder=? AND signature=?',(r['folder'],sig)).fetchone()
        history=''
        if trace:
            examples=json.loads(trace[1]);history='\nOriginal model label: '+(', '.join(json.loads(trace[0])) or 'unclassified')+'\nFeedback sources: '+('\n  '+'\n  '.join(x['source_folder'] for x in examples) if examples else 'none')+'\n'
        self.set_text(f"Folder: {r['folder'] or '[root]'}\nFiles: {r['n']:,}  |  Rule tags: {r['inferred']}\nAI / human advice: {r['tags'] or 'none'} · {r['confidence'] or 'unknown'}\nModel / provenance: {r['model'] or 'none'}\nReason: {r['reason'] or 'not yet analyzed'}\n{'Evidence changed since prior review. Inspect again. ' if stale else ''}Sample (up to 12 names, not the entire folder):\n"+'\n'.join(json.loads(r['sample']))+history)
    def save(self,decision):
        if self.current is None:return
        r=self.current;tag=self.primary_by_display[self.tag.get()]
        related=[self.related_keys[i] for i in self.related.curselection() if self.related_keys[i]!=tag]
        if decision=='approved' and (len(related)>3 or (tag=='unclassified' and related)):
            messagebox.showerror('Check classification','Choose a primary collection and at most three related collections, or leave ownership unknown.');return
        tags=([tag] if tag!='unclassified' else [])+related+[k for k,v in self.extra.items() if v.get()]
        if self.rev.get() in T.REVISIONS:tags.append(self.rev.get())
        if decision!='approved':tags=json.loads(r['tags'] or r['inferred'])
        if decision=='approved' and not messagebox.askyesno('Review folder',f'Approve {", ".join(T.NAMES.get(k,k) for k in tags) or "unclassified"} for {r["n"]:,} files in this exact folder? Conflicting filename ownership remains unclassified. No NAS files are modified.'):return
        try:
            self.check();C.review_folder(self.args.index,r['folder'],C.signature(r['folder'],json.loads(r['sample']),r['n']),tags,decision);self.refresh();self.status.set('Review saved. Approved labels inform the next AI batch; rebuild to publish.' if decision=='approved' else 'Review saved. This label is not used as a feedback example.')
        except Exception as e:messagebox.showerror('Review not saved',str(e))
    def open_folder(self):
        if self.current is not None:webbrowser.open(f'http://127.0.0.1:{self.args.port}'+L.url('/browse',p=self.current['folder']))

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--index',type=Path,default=C.DEFAULT_INDEX);p.add_argument('--db',type=Path,default=L.DEFAULT_DB);p.add_argument('--root',default=L.DEFAULT_ROOT);p.add_argument('--label',default='SAMPLE_ARCHIVE');p.add_argument('--port',type=int,default=8765);args=p.parse_args()
    root=tk.Tk();App(root,args);root.mainloop()
if __name__=='__main__':main()
