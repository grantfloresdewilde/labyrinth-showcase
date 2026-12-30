import io,tempfile,unittest,threading,urllib.request,urllib.error,sqlite3
from pathlib import Path
from contextlib import closing
import thumbnails as T
import labyrinth as L

@unittest.skipUnless(T.available(),'Pillow is optional')
class ThumbTests(unittest.TestCase):
    def test_thumbnail_and_cache(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'photo.png';T.Image.new('RGB',(1200,800),'red').save(p);c=T.Cache()
            data=c.get(p,p.lstat());self.assertEqual(T.Image.open(io.BytesIO(data)).size,(480,320));self.assertEqual(len(c.data),1)
            self.assertEqual(c.get(p,p.lstat()),data)
            T.Image.new('RGB',(200,400),'blue').save(p);data2=c.get(p,p.lstat());self.assertNotEqual(data,data2)
            self.assertEqual(T.Image.open(io.BytesIO(data2)).size,(200,400))
            q=Path(t)/'bad.png';q.write_bytes(b'not an image');self.assertRaises(Exception,c.get,q,q.lstat())
            self.assertEqual(len(T.Cache(max_bytes=1).data),0)
            tiny=T.Cache(max_bytes=1);tiny.get(p,p.lstat());self.assertEqual(len(tiny.data),0)
    def test_http_thumbnail_and_scope(self):
        with tempfile.TemporaryDirectory() as t:
            base=Path(t);root=base/'share';root.mkdir();p=root/'photo.png';T.Image.new('RGB',(1200,800),'red').save(p);db=base/'db.sqlite'
            with closing(sqlite3.connect(db)) as d,d:
                d.executescript('CREATE TABLE roots(id INTEGER,label TEXT,path TEXT,complete INTEGER,generation TEXT,scanned TEXT); CREATE TABLE files(id INTEGER PRIMARY KEY,root_id INTEGER,rel TEXT,size INTEGER,mtime INTEGER,active INTEGER,seen TEXT);')
                d.execute('INSERT INTO roots VALUES(1,?,?,?,?,?)',('SAMPLE_ARCHIVE',str(root),1,'g','2026-12-09'));d.execute('INSERT INTO files VALUES(1,1,?,?,?,1,?)',('photo.png',p.stat().st_size,p.stat().st_mtime_ns,'g'))
            server=L.Server(root,db,'SAMPLE_ARCHIVE',0,thumbs=True);th=threading.Thread(target=server.serve_forever,daemon=True);th.start();origin=f'http://127.0.0.1:{server.server_port}'
            try:
                with urllib.request.urlopen(origin+'/thumb?p=photo.png') as r:self.assertEqual(r.headers['Content-Type'],'image/jpeg');self.assertTrue(r.read().startswith(b'\xff\xd8'))
                with urllib.request.urlopen(origin+'/search?cat=photos&view=gallery') as r:self.assertIn(b'/thumb?',r.read())
                with self.assertRaises(urllib.error.HTTPError):urllib.request.urlopen(origin+'/thumb?p=../photo.png')
                with urllib.request.urlopen(origin+'/image?p=photo.png') as r:self.assertEqual(r.read(),p.read_bytes())
            finally:server.shutdown();server.server_close();th.join()
if __name__=='__main__':unittest.main()
