import tempfile, unittest, threading, sqlite3, urllib.request, urllib.error, os
from pathlib import Path
from contextlib import closing
from labyrinth import Server, snapshot, parts, url, rodb

class PortalTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.base=Path(self.tmp.name); self.root=self.base/'share'; self.root.mkdir(); (self.root/'REV7').mkdir(); (self.root/'REV7'/'Frame.SLDASM').write_bytes(b'CAD'); (self.root/'Notes <review>.txt').write_text('<script>alert(1)</script>'); (self.root/'photo.png').write_bytes(b'\x89PNG\r\n\x1a\n'); (self.root/'#recycle').mkdir(); (self.root/'#recycle'/'private.txt').write_text('secret'); (self.base/'outside.txt').write_text('outside'); self.db=self.base/'catalog.sqlite3'
        with closing(sqlite3.connect(self.db)) as d, d:
            d.executescript('CREATE TABLE roots(id INTEGER,label TEXT,path TEXT,complete INTEGER,generation TEXT,scanned TEXT); CREATE TABLE files(id INTEGER PRIMARY KEY,root_id INTEGER,rel TEXT,size INTEGER,mtime INTEGER,active INTEGER,seen TEXT);')
            d.execute('INSERT INTO roots VALUES(1,?,?,?,?,?)',('SAMPLE_ARCHIVE',str(self.root),1,'g','2026-12-08'))
            d.execute('INSERT INTO roots VALUES(2,?,?,?,?,?)',('OTHER',str(self.base),1,'g','2026-12-08'))
            for rid,rel,active,seen in [(1,'REV7\\Frame.SLDASM',1,'g'),(1,'Notes <review>.txt',1,'g'),(1,'photo.png',1,'g'),(1,'#recycle\\private.txt',1,'g'),(2,'secret-other.txt',1,'g'),(1,'stale.txt',0,'g'),(1,'old.txt',1,'old')]:
                d.execute('INSERT INTO files(root_id,rel,size,mtime,active,seen) VALUES(?,?,3,0,?,?)',(rid,rel,active,seen))
        self.s=Server(self.root,self.db,'SAMPLE_ARCHIVE',0); self.thread=threading.Thread(target=self.s.serve_forever,daemon=True); self.thread.start(); self.origin=f'http://127.0.0.1:{self.s.server_port}'
    def tearDown(self): self.s.shutdown(); self.s.server_close(); self.thread.join(); self.tmp.cleanup()
    def request(self,path,**kw):
        try:
            with urllib.request.urlopen(urllib.request.Request(self.origin+path,**kw),timeout=5) as r: return r.status,r.read(),r.headers
        except urllib.error.HTTPError as e: return e.code,e.read(),e.headers
    def test_home(self): self.assertIn(b'Find engineering knowledge',self.request('/')[1])
    def test_browse(self):
        s,b,h=self.request('/browse'); self.assertEqual(s,200); self.assertIn(b'REV7',b); self.assertNotIn(b'#recycle',b); self.assertIn(b'Notes &lt;review&gt;',b)
    def test_search(self):
        s,b,h=self.request('/search?q=frame&cat=cad'); self.assertEqual(s,200); self.assertIn(b'Frame.SLDASM',b); self.assertNotIn(b'photo.png',b)
    def test_scope(self):
        for q in ['secret-other','stale','old','private']:
            self.assertIn(b'No matching files',self.request('/search?q='+q)[1])
    def test_text_preview(self):
        s,b,h=self.request(url('/file',p='Notes <review>.txt')); self.assertEqual(s,200); self.assertIn(b'&lt;script&gt;',b); self.assertNotIn(b'<script>',b)
    def test_download(self):
        s,b,h=self.request(url('/download',p='REV7/Frame.SLDASM')); self.assertEqual((s,b),(200,b'CAD')); self.assertTrue(h['Content-Disposition'].startswith('attachment'))
    def test_image(self):
        s,b,h=self.request('/image?p=photo.png'); self.assertEqual(s,200); self.assertEqual(h['Content-Type'],'image/png'); self.assertEqual(self.request('/image?p=REV7%2FFrame.SLDASM')[0],404)
    def test_traversal(self):
        for p in ['../outside.txt','REV7/../../outside.txt','/etc/passwd','C:/Windows','REV7\\Frame.SLDASM','#recycle/private.txt','photo.png:stream']:
            self.assertEqual(self.request(url('/download',p=p))[0],404,p)
    def test_link(self):
        try:(self.root/'alias.txt').symlink_to(self.base/'outside.txt')
        except OSError:self.skipTest('Cannot create symlink')
        self.assertEqual(self.request('/download?p=alias.txt')[0],404)
    def test_no_write(self):
        self.assertEqual(self.request('/download?p=photo.png',method='DELETE')[0],405); self.assertTrue((self.root/'photo.png').exists())
    def test_host_guard(self): self.assertEqual(self.request('/',headers={'Host':'evil.example'})[0],403)
    def test_snapshot(self):
        dst=self.base/'snapshot.sqlite3'; snapshot(self.db,dst)
        with closing(rodb(dst)) as d:self.assertEqual(d.execute('SELECT count(*) FROM files').fetchone()[0],7)
    def add_file(self,rel,data,mtime):
        f=self.root.joinpath(*rel.split('/')); f.parent.mkdir(parents=True,exist_ok=True); f.write_bytes(data); os.utime(f,ns=(mtime,mtime))
        with closing(sqlite3.connect(self.db)) as d,d:d.execute('INSERT INTO files(root_id,rel,size,mtime,active,seen) VALUES(1,?,?,?,1,?)',(rel,len(data),mtime,'g'))
    def test_global_sorts(self):
        self.add_file('ZZZ.txt',b'x'*500,1_700_000_000_000_000_000)
        self.add_file('AAA.txt',b'x'*50,1_600_000_000_000_000_000)
        for sort,first,second in [('size-desc',b'ZZZ.txt',b'AAA.txt'),('size',b'AAA.txt',b'ZZZ.txt'),('date-desc',b'ZZZ.txt',b'AAA.txt'),('date',b'AAA.txt',b'ZZZ.txt'),('name',b'AAA.txt',b'ZZZ.txt'),('name-desc',b'ZZZ.txt',b'AAA.txt')]:
            for route in ['/search?cat=documents&sort=','/browse?sort=']:
                code,b,_=self.request(route+sort); self.assertEqual(code,200); self.assertLess(b.index(first),b.index(second))
    def test_global_page_order(self):
        with closing(sqlite3.connect(self.db)) as d,d:
            for i in range(110):d.execute('INSERT INTO files(root_id,rel,size,mtime,active,seen) VALUES(1,?,?,0,1,?)',(f'page_{i:03}.bin',i,'g'))
        code,b,_=self.request('/search?q=page_&sort=size-desc'); self.assertEqual(code,200); self.assertIn(b'page_109.bin',b); self.assertNotIn(b'page_009.bin',b); self.assertIn(b'sort=size-desc',b)
        self.assertIn(b'page_009.bin',self.request('/search?q=page_&sort=size-desc&offset=100')[1])
    def test_collections(self):
        self.add_file('2018/REV7/PowerModule/Module.txt',b'test',0)
        for c in ['power-module','rev7','2018']:
            code,b,_=self.request('/search?collection='+c); self.assertEqual(code,200); self.assertIn(b'Module.txt',b)
        self.assertNotIn(b'Module.txt',self.request('/search?collection=rev1')[1]); self.assertEqual(self.request('/search?collection=invalid')[0],404)
        for route in ['/collections','/history','/library']:self.assertEqual(self.request(route)[0],200)
    def test_gallery(self):
        code,b,_=self.request('/search?cat=photos&view=gallery&sort=date-desc'); self.assertEqual(code,200); self.assertIn(b'loading="lazy"',b); self.assertIn(b'photo.png',b); self.assertNotIn(b'Frame.SLDASM',b)
    def test_filter_hidden_before_paging(self):
        with closing(sqlite3.connect(self.db)) as d,d:
            d.execute('INSERT INTO files(root_id,rel,size,mtime,active,seen) VALUES(1,?,?,0,1,?)',('REV7/#recycle/hidden.txt',999,'g'))
        self.assertNotIn(b'hidden.txt',self.request('/search?cat=documents&sort=size-desc')[1])
    def test_assets(self):
        self.assertEqual(self.request('/brand.svg')[2]['Content-Type'],'image/svg+xml'); self.assertIn(b'--navy',self.request('/style.css')[1]); self.assertEqual(self.request('/search?cat=photos&sort=oops')[0],404)
    def test_readonly_db(self):
        with closing(rodb(self.db)) as d:
            with self.assertRaises(sqlite3.OperationalError): d.execute('DELETE FROM files')
if __name__=='__main__':unittest.main(verbosity=2)
