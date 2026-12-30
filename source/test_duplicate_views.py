import tempfile,unittest,sqlite3,threading,urllib.request,json,hashlib
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
import collections_index as C
import labyrinth as L
import ollama_check as O

class DuplicateViews(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.base=Path(self.t.name);self.root=self.base/'share';self.root.mkdir();self.db=self.base/'catalog.sqlite3';self.idx=self.base/'index.sqlite3'
        self.rows=[('backup/duplicates/old.jpg',b'aa'),('canonical/photos/new.jpg',b'aa'),('Another/other.jpg',b'aa'),('Another/new.jpg',b'bb'),('Another/missing.jpg',None),('Another/empty.jpg',b''),('More/empty.jpg',b''),('More/file.pdf',b'aa'),('general/archive/Random/picture.jpg',b'cc')]
        with closing(sqlite3.connect(self.db)) as d,d:
            d.executescript('CREATE TABLE roots(id INTEGER,label TEXT,path TEXT,complete INTEGER,generation TEXT,scanned TEXT); CREATE TABLE files(id INTEGER PRIMARY KEY,root_id INTEGER,rel TEXT,size INTEGER,mtime INTEGER,sha TEXT,active INTEGER,seen TEXT);')
            d.execute('INSERT INTO roots VALUES(1,?,?,?,?,?)',('SAMPLE_ARCHIVE',str(self.root),1,'g','2026-12-09'))
            for i,(p,b) in enumerate(self.rows,1):
                path=self.root/p;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b if b is not None else b'aa')
                d.execute('INSERT INTO files VALUES(?,1,?,?,?,?,1,?)',(i,p,len(b) if b is not None else 2,1000+i,hashlib.sha256(b).hexdigest() if b is not None else None,'g'))
        C.build(self.db,self.root,'SAMPLE_ARCHIVE',self.idx)
    def tearDown(self):self.t.cleanup()
    def query(self,q='',cat='',collapse=True,sort='name',offset=0):
        with closing(L.rodb(self.db)) as d:r=L.root_record(d,'SAMPLE_ARCHIVE',self.root);return C.indexed_search(self.idx,self.db,self.root,'SAMPLE_ARCHIVE',r,q,cat,offset,sort,'',collapse)
    def test_group_and_preference(self):
        rows=self.query(cat='photos');self.assertEqual(len(rows),6);self.assertEqual(next(r['rel'] for r in rows if r['copies']==3),self.rows[1][0]);self.assertEqual(len(self.query(cat='photos',collapse=False)),8)
    def test_filter_and_pagination(self):
        rows=self.query('old.jpg');self.assertEqual([r['rel'] for r in rows],[self.rows[0][0]])
        with patch.object(L,'PAGE',2):
            p1=self.query(cat='photos',sort='date-desc');p2=self.query(cat='photos',sort='date-desc',offset=2)
            self.assertEqual(p1[2]['rel'],p2[0]['rel']);self.assertNotEqual(p1[0]['rel'],p2[0]['rel'])
    def test_generic_team_root_not_competition(self):self.assertEqual(C.tags_for(self.rows[-1][0]),[])
    def test_other_extension_and_zero_distinct(self):
        rows=self.query();self.assertEqual(len(rows),7);self.assertEqual(sum(r['rel'].endswith('empty.jpg') for r in rows),2);self.assertTrue(any(r['rel'].endswith('.pdf') for r in rows))
    def test_http_toggle_and_locations(self):
        s=L.Server(self.root,self.db,'SAMPLE_ARCHIVE',0,self.idx);t=threading.Thread(target=s.serve_forever,daemon=True);t.start();base=f'http://127.0.0.1:{s.server_port}'
        try:
            with urllib.request.urlopen(base+'/search?cat=photos') as r:body=r.read();self.assertIn(b'3 matching copies',body);self.assertNotIn(b'old.jpg',body)
            with urllib.request.urlopen(base+'/search?cat=photos&duplicates=show') as r:self.assertIn(b'old.jpg',r.read())
            with urllib.request.urlopen(base+L.url('/file',p=self.rows[1][0])) as r:body=r.read();self.assertIn(b'3 cached matching locations',body);self.assertIn(b'old.jpg',body)
        finally:s.shutdown();s.server_close();t.join()
    def test_index_backup_and_block_crack(self):
        import backup_index as B
        dst=B.backup(self.idx)
        with closing(L.rodb(dst)) as d:self.assertEqual(d.execute('SELECT count(*) FROM content_keys').fetchone()[0],9)
        self.assertIsNone(L.catalog_rel('software/Crack/file.sys'))
    def test_check_model(self):
        responses=[{'models':[{'name':'qwen2.5:7b'}]},{'response':'{"ready":true}'},{'models':[{'name':'qwen2.5:7b','size':100,'size_vram':100}]}]
        with patch.object(O,'api',side_effect=responses) as a:self.assertEqual(O.check('qwen2.5:7b')['size_vram'],100);self.assertEqual(a.call_count,3)
if __name__=='__main__':unittest.main()
