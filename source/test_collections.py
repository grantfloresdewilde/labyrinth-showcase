import unittest,tempfile,sqlite3,json,csv,threading,urllib.request,urllib.error
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
import collections_index as C
import labyrinth as L
class IndexedTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.base=Path(self.tmp.name); self.root=self.base/'share'; self.root.mkdir(); self.db=self.base/'catalog.sqlite3'; self.idx=self.base/'index.sqlite3'
  with closing(sqlite3.connect(self.db)) as d,d:
   d.executescript('CREATE TABLE roots(id INTEGER,label TEXT,path TEXT,complete INTEGER,generation TEXT,scanned TEXT); CREATE TABLE files(id INTEGER PRIMARY KEY,root_id INTEGER,rel TEXT,size INTEGER,mtime INTEGER,active INTEGER,seen TEXT);')
   d.execute('INSERT INTO roots VALUES(1,?,?,?,?,?)',('SAMPLE_ARCHIVE',str(self.root),1,'g','2026-12-08'))
   paths=['REV7/Structures/part.sldprt','Photos/frame.jpg','REV7/PowerModule/Module.pdf','Mystery/a.dat','Mystery/b.dat','Mixed/Structures_Module.txt','REV7/#recycle/Module.txt']
   d.executemany('INSERT INTO files VALUES(?,1,?,?,?,1,?)',((i+1,p,100+i,1000+i,'g') for i,p in enumerate(paths)))
   d.execute("INSERT INTO files VALUES(100,2,'Structures/secret.txt',200,1000,1,'g')")
  C.build(self.db,self.root,'SAMPLE_ARCHIVE',self.idx)
 def tearDown(self):self.tmp.cleanup()
 def query(self,c,sort='name',q='',cat=''):
  with closing(L.rodb(self.db)) as d:r=L.root_record(d,'SAMPLE_ARCHIVE',self.root);return C.indexed_search(self.idx,self.db,self.root,'SAMPLE_ARCHIVE',r,q,cat,0,sort,c)
 def test_narrow_rules(self):
  self.assertEqual([r['rel'] for r in self.query('structures')],['REV7/Structures/part.sldprt'])
  self.assertIn('Photos/frame.jpg',[r['rel'] for r in self.query('unclassified')]); self.assertIn('Mixed/Structures_Module.txt',[r['rel'] for r in self.query('unclassified')])
 def test_scope(self):self.assertEqual([r['rel'] for r in self.query('power-module')],['REV7/PowerModule/Module.pdf'])
 def test_revision_sort(self):self.assertEqual([r['rel'] for r in self.query('rev7','size-desc')],['REV7/PowerModule/Module.pdf','REV7/Structures/part.sldprt'])
 def test_filter(self):self.assertEqual(len(self.query('rev7',q='Module',cat='documents')),1);self.assertEqual(len(self.query('rev7',cat='photos')),0)
 def test_stale(self):
  with closing(sqlite3.connect(self.db)) as d,d:d.execute("UPDATE roots SET generation='g2'")
  with self.assertRaises(C.IndexUnavailable):self.query('rev7')
 def test_ai_review(self):
  with patch.object(C,'predict',return_value=(['electrical'],'high','sample')):C.suggest(self.idx,'fake',10,'Mystery')
  self.assertEqual(len(self.query('electrical')),0)
  out=self.base/'review.csv';C.export(self.idx,out)
  with open(out,encoding='utf-8-sig',newline='') as f:rows=list(csv.DictReader(f));fields=list(rows[0])
  rows[0]['decision']='approved'
  with open(out,'w',encoding='utf-8-sig',newline='') as f:w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)
  C.review(self.idx,out);C.build(self.db,self.root,'SAMPLE_ARCHIVE',self.idx)
  self.assertEqual(len(self.query('electrical')),2);self.assertEqual(self.query('electrical')[0]['source'],'reviewed AI / folder')
  with closing(sqlite3.connect(self.db)) as d,d:d.execute("INSERT INTO files VALUES(101,1,'Mystery/c.dat',12,3,1,'g')")
  C.build(self.db,self.root,'SAMPLE_ARCHIVE',self.idx);self.assertEqual(len(self.query('electrical')),0)
 def test_http_index(self):
  s=L.Server(self.root,self.db,'SAMPLE_ARCHIVE',0,self.idx);t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
  try:
   with urllib.request.urlopen(f'http://127.0.0.1:{s.server_port}/search?collection=structures') as r:b=r.read();self.assertIn(b'part.sldprt',b);self.assertNotIn(b'frame.jpg',b)
  finally:s.shutdown();s.server_close();t.join()
 def test_indexed_all_and_category(self):
  self.assertEqual(len(self.query('')),6); self.assertEqual(len(self.query('',cat='photos')),1)
  self.assertEqual(self.query('',sort='size-desc')[0]['rel'],'Mixed/Structures_Module.txt')
  self.assertEqual(len(self.query('',q='Mystery')),2)
  self.assertEqual(len(self.query('',q='#recycle')),0)
  with closing(L.rodb(self.db)) as d:
   counts=C.totals(self.idx,self.db,self.root,'SAMPLE_ARCHIVE',L.root_record(d,'SAMPLE_ARCHIVE',self.root))
  self.assertEqual(counts['all'][0],6);self.assertEqual(counts['type:photos'][0],1)
 def test_manual_folder_review(self):
  with closing(L.rodb(self.idx)) as d:r=d.execute("SELECT * FROM folders WHERE folder='Mystery'").fetchone()
  sig=C.signature(r['folder'],json.loads(r['sample']),r['n'])
  with self.assertRaises(ValueError):C.review_folder(self.idx,'Mystery','wrong',['testing'],'approved')
  C.review_folder(self.idx,'Mystery',sig,['testing'],'approved')
  C.build(self.db,self.root,'SAMPLE_ARCHIVE',self.idx);self.assertEqual(len(self.query('testing')),2)
 def test_ai_does_not_overwrite_concurrent_review(self):
  def concurrent(model,folder,sample):
   C.review_folder(self.idx,folder,C.signature(folder,sample,2),['testing'],'approved');return ['electrical'],'high','fake'
  with patch.object(C,'predict',side_effect=concurrent):C.suggest(self.idx,'fake',1,'Mystery')
  C.build(self.db,self.root,'SAMPLE_ARCHIVE',self.idx);self.assertEqual(len(self.query('testing')),2);self.assertEqual(len(self.query('electrical')),0)
 def test_http_all_and_counts(self):
  s=L.Server(self.root,self.db,'SAMPLE_ARCHIVE',0,self.idx);t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
  try:
   for path,expected in [('/search?all=1&sort=size-desc',b'Structures_Module.txt'),('/search?cat=photos',b'frame.jpg'),('/collections',b'1 files')]:
    with urllib.request.urlopen(f'http://127.0.0.1:{s.server_port}'+path) as r:self.assertIn(expected,r.read())
  finally:s.shutdown();s.server_close();t.join()
 def test_bounded_content_pilot(self):
  import content_evidence as E
  f=self.root/'Mystery';f.mkdir();(f/'note.txt').write_text('PowerModule design notes '+('x'*20000));(f/'password.txt').write_text('do not read');(f/'binary.txt').write_bytes(b'a\x00b');(self.base/'outside.txt').write_text('outside')
  (f/'alias.txt').symlink_to(self.base/'outside.txt')
  snippets=E.excerpts(self.root,'Mystery',['note.txt','password.txt','binary.txt','alias.txt','../outside.txt']);self.assertEqual(len(snippets),1);self.assertLessEqual(len(snippets[0]['excerpt']),4000)
  with closing(sqlite3.connect(self.db)) as d,d:d.execute("INSERT INTO files VALUES(101,1,'Mystery/note.txt',20000,3,1,'g')")
  C.build(self.db,self.root,'SAMPLE_ARCHIVE',self.idx)
  with patch.object(C,'predict',return_value=(['power-module'],'medium','based on notes')) as model:C.suggest(self.idx,'fake',1,'Mystery',self.root)
  self.assertEqual(model.call_args.args[3][0]['name'],'note.txt');self.assertEqual(len(self.query('power-module')),1)
  with closing(L.rodb(self.idx)) as d:r=d.execute("SELECT status,model FROM advice WHERE folder='Mystery'").fetchone();self.assertEqual(r['status'],'pending');self.assertIn('text pilot',r['model'])
 def test_index_is_separate(self):
  with self.assertRaises(ValueError):C.build(self.db,self.root,'SAMPLE_ARCHIVE',self.db)
if __name__=='__main__':unittest.main()
