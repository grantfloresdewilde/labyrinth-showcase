"""Labyrinth v0.8.1 pilot configuration and review queue."""
import argparse,queue,threading,tkinter as tk
from tkinter import ttk,messagebox,filedialog
from collections import Counter
from contextlib import closing
from pathlib import Path
import pilot as P, taxonomy as T, labyrinth as L, collections_index as C

class Pilot:
    def __init__(self,root,args):
        self.root=root;self.args=args;self.busy=False;self.plan=None;self.events=queue.Queue()
        root.title('Labyrinth  •  AI Pilot 0.8.1');root.geometry('980x690');root.minsize(780,580)
        root.protocol('WM_DELETE_WINDOW',self.close)
        top=tk.Frame(root,bg='#16384b');top.pack(fill='x')
        tk.Label(top,text='LABYRINTH    /    REVIEW PILOT',bg='#16384b',fg='#e8eef6',font=('Segoe UI',10,'bold')).pack(anchor='w',padx=20,pady=(12,0))
        tk.Label(top,text='Plan a review batch',bg='#16384b',fg='white',font=('Segoe UI',19,'bold')).pack(anchor='w',padx=18,pady=(0,12))
        f=ttk.Frame(root,padding=16);f.pack(fill='x')
        self.revs={'All REVs + unnumbered':'','No REV in folder path':'none',**{k.upper():k for k in T.REVISIONS}}
        self.targets={'Choose a target':'',**{T.NAMES[k]:k for k in [*T.TEAMS,*T.COLLECTIONS,*T.ACTIVITIES]}}
        self.vars=[]
        def field(i,title,values,default):
            row,col=divmod(i,3);f.columnconfigure(col,weight=1)
            ttk.Label(f,text=title).grid(row=2*row,column=col,sticky='w')
            v=tk.StringVar(value=default);self.vars.append(v)
            w=ttk.Combobox(f,textvariable=v,values=list(values),state='readonly',width=24) if values else ttk.Entry(f,textvariable=v,width=22)
            w.grid(row=2*row+1,column=col,padx=(0,10),pady=(3,9),sticky='ew')
            v.trace_add('write',self.invalidate)
            return w
        field(0,'Sampling mode',P.MODES,'Balanced')
        field(1,'Folders (1–500)',None,str(args.limit))
        field(2,'Revision',self.revs,next(iter(self.revs)))
        self.target=field(3,'Targeted mode only',self.targets,next(iter(self.targets)))
        field(4,'Path contains (blank = entire catalog)',None,'')
        field(5,'Local model',['qwen2.5:7b','qwen2.5:3b'],'qwen2.5:7b')
        self.status=tk.StringVar()
        ttk.Label(root,textvariable=self.status,padding=(16,2),wraplength=750).pack(anchor='w')
        bottom=ttk.Frame(root,padding=14);bottom.pack(side='bottom',fill='x')
        self.go=ttk.Button(bottom,text='Run pilot',command=self.run);self.go.pack(side='right')
        self.preview=ttk.Button(bottom,text='Preview selection',command=self.load);self.preview.pack(side='right',padx=8)
        ttk.Label(bottom,text='Prior decisions and evaluation folders are protected.').pack(side='left')
        frame=ttk.Frame(root,padding=14);frame.pack(fill='both',expand=True)
        tree=self.tree=ttk.Treeview(frame,columns=('team','label','rev','state','path'),show='headings')
        for k,name,width in [('team','Estimated team',125),('label','Collection',165),('rev','REV',60),('state','Action',82),('path','Folder',415)]:
            tree.heading(k,text=name);tree.column(k,width=width,stretch=k=='path')
        for axis,side,fill in [('y','right','y'),('x','bottom','x')]:
            bar=ttk.Scrollbar(frame,orient='vertical' if axis=='y' else 'horizontal',command=getattr(tree,axis+'view'))
            tree.configure(**{axis+'scrollcommand':bar.set});bar.pack(side=side,fill=fill)
        tree.pack(fill='both',expand=True)
        self.invalidate();root.after(150,self.poll)
    def close(self):
        if self.busy:messagebox.showinfo('Pilot active','Allow the current task to finish before closing this window.')
        else:self.root.destroy()
    def invalidate(self,*_):
        self.plan=None;self.go.config(state='disabled');self.tree.delete(*self.tree.get_children())
        mode=self.vars[0].get()
        self.target.config(state='readonly' if mode=='Targeted' else 'disabled')
        self.go.config(text='Reserve and export' if mode=='Reserve evaluation' else 'Run pilot')
        self.status.set({'Balanced':'Target 12 Mechanical, 12 Electrical, 12 Operations and 4 uncertain per 40, subject to availability.',
            'Targeted':'Select a team, collection or activity. Use the path field to narrow the search.',
            'Uncertainty':'Review low-confidence or conflicting pending predictions first, then classify unknown folders.',
            'Random':'Shuffle eligible folders. Previously seen folders and verified duplicate sets are excluded.',
            'Reserve evaluation':'Reserve up to 200 random folders for independent CSV labeling. No Ollama calls.'}[mode])
    def start(self,fn):
        self.busy=True;self.go.config(state='disabled');self.preview.config(state='disabled')
        def worker():
            try:self.events.put(('done',fn()))
            except Exception as exc:self.events.put(('error',str(exc)))
        threading.Thread(target=worker).start()
    def check(self):
        a=self.args
        return P.checked(a.index,a.db,Path(a.root).absolute(),a.label)
    def load(self):
        self.invalidate();values=[v.get() for v in self.vars]
        mode,n,rev,target,scope,model=values
        self.status.set('Checking the local index and comparing folder contents…')
        def work():
            meta=self.check()
            with closing(L.rodb(self.args.index)) as d:
                rows=P.select(d,mode,int(n),self.revs[rev],self.targets[target],scope.strip())
            return values,meta,rows
        self.start(work)
    def run(self):
        if not self.plan:return
        values,meta,rows=self.plan
        mode,n,rev,target,scope,model=values;out=None
        if mode=='Reserve evaluation':
            out=filedialog.asksaveasfilename(defaultextension='.csv',initialfile='heldout.csv',title='Choose a NEW local CSV')
            if not out:return
            if not messagebox.askyesno('Reserve folders',f'Reserve {len(rows)} folders and their verified copies from future pilots and feedback? This persists across rebuilds.'):return
        elif not messagebox.askyesno('Confirm local inference',f'Use the {len(rows)} previewed folders? Scope: {scope or "entire local catalog"}, {rev}.\n\nI have permission to use these metadata and approved examples from this catalog, and have verified cloud is disabled on my local Ollama server.'):return
        self.plan=None;self.status.set('Working… See the console for progress. Saved predictions remain pending.')
        def work():
            if self.check()!=meta:raise ValueError('Index changed. Preview again.')
            return P.run(self.args.index,meta,rows,mode,model,out)
        self.start(work)
    def poll(self):
        self.root.after(150,self.poll)
        try:kind,data=self.events.get_nowait()
        except queue.Empty:return
        self.busy=False;self.preview.config(state='normal')
        if kind=='error':
            self.status.set('Task stopped. '+data);messagebox.showerror('AI Pilot',data);return
        if isinstance(data,str):self.status.set(data);return
        values,meta,rows=data
        if values!=[v.get() for v in self.vars]:self.invalidate();return
        counts=Counter(x.team for x in rows)
        self.status.set(f'{len(rows)} of {values[1]} folders available for this batch. Estimated mix  •  '+'  /  '.join(f'{T.NAMES.get(k,k)} {counts[k]}' for k in [*T.TEAMS,P.UNKNOWN]))
        for x in rows:
            action='Reserve' if values[0]=='Reserve evaluation' else 'Review' if x.pending else 'Classify'
            self.tree.insert('','end',values=(T.NAMES.get(x.team,x.team),T.NAMES.get(x.owner,'Unknown'),x.rev.upper(),action,x.folder or '[root]'))
        if rows:self.plan=data;self.go.config(state='normal')
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--index',type=Path,default=C.DEFAULT_INDEX);parser.add_argument('--db',type=Path,default=L.DEFAULT_DB)
    parser.add_argument('--root',default=L.DEFAULT_ROOT);parser.add_argument('--label',default='SAMPLE_ARCHIVE');parser.add_argument('--limit',type=int,default=40)
    window=tk.Tk();Pilot(window,parser.parse_args());window.mainloop()
