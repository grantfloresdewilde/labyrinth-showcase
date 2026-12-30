import csv,json,sqlite3,tempfile,unittest
from collections import Counter
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import pilot as P,collections_index as C,feedback_memory as F,labyrinth as L
from review_tags import list_folders

class PilotTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'idx'
        self.d=C.writer(self.path)
        for k in ['structures','distribution','documentation','unknown']:
            for i in range(20):
                self.add(f'REV{i%2+1}/{k}/{i}',[] if k=='unknown' else [k])
        self.d.commit()
    def tearDown(self):
        self.d.close();self.tmp.cleanup()
    def add(self,f,tags,names=None):
        names=names or [f.split('/')[-1]+'.txt']
        self.d.execute('INSERT INTO folders VALUES(?,?,?,?)',(f,len(names),json.dumps(names),json.dumps(tags)))
    def choose(self,*args,**kw):return P.select(self.d,*args,seed=33,**kw)
    def test_balance(self):
        rows=self.choose()
        self.assertEqual(Counter(x.team for x in rows),{'mechanical':12,'electrical':12,'operations':12,P.UNKNOWN:4})
        self.assertEqual(Counter(x.rev for x in rows),{'rev1':20,'rev2':20})
    def test_targets_and_scope(self):
        self.add('Ops/annual',['finance','testing']);self.d.commit()
        for key in ('testing','finance','operations'):
            self.assertEqual([x.folder for x in self.choose('Targeted',target=key,revision='none')],['Ops/annual'])
        self.assertEqual(len(self.choose('Targeted',target='distribution',revision='rev1')),10)
        self.assertEqual(len(self.choose(scope='REV1/distribution')),10)
        with self.assertRaises(ValueError):self.choose('Targeted')
    def test_rare_collection(self):
        self.add('manual/Enclosures',['enclosures']);self.d.commit()
        x=self.choose('Targeted',1,target='structures')[0]
        C.review_folder(self.path,x.folder,x.signature,['structures'],'approved')
        self.assertEqual(self.choose('Targeted',1,target='mechanical')[0].owner,'enclosures')
    def test_latest_queue(self):
        rows=self.choose('Balanced',4)
        with patch.object(C,'predict',return_value=(['distribution'],'low','test')) as m:P.run(self.path,{},rows,'Balanced','fake')
        self.assertEqual(m.call_count,4)
        self.assertTrue(set(r.folder for r in rows).isdisjoint(x.folder for x in self.choose('Random',100)))
        with closing(L.rodb(self.path)) as d:
            self.assertEqual([r['folder'] for r in list_folders(d,'latest pilot','',0)],[x.folder for x in rows])
        pending=self.choose('Uncertainty',4)
        self.assertTrue(all(x.pending for x in pending))
        with patch.object(C,'predict') as m:P.run(self.path,{},pending,'Uncertainty','fake');m.assert_not_called()
    def test_stale_preview(self):
        x=self.choose(limit=1)[0]
        C.review_folder(self.path,x.folder,x.signature,['testing'],'approved')
        with self.assertRaises(ValueError):P.prepare(self.d,[x],{},'Balanced')
        self.assertEqual(self.d.execute('SELECT status FROM advice').fetchone()[0],'approved')
    def test_duplicates_and_near(self):
        for i in range(2):
            self.add('copy/'+str(i),['cost'])
            self.d.execute('INSERT INTO content_keys VALUES(?,?,?,0)',(i,'copy/'+str(i)+'/part.txt','h:same'))
            self.add('near/'+str(i),['finance'],[str(i)+x+'.txt' for x in 'abc'])
        self.d.commit()
        self.assertEqual(len(self.choose(scope='copy/')),1)
        self.assertEqual(len(self.choose(scope='near/')),1)
    def test_holdout(self):
        out=self.path.parent/'labels.csv'
        rows=self.choose('Reserve evaluation',6)
        P.run(self.path,{},rows,'Reserve evaluation','fake',out)
        self.assertEqual(len(F.reserved(self.d)),6)
        with out.open(encoding='utf-8-sig') as f:self.assertEqual(len(list(csv.DictReader(f))),6)
        self.assertEqual(len(self.choose('Random',100)),74)
        x=rows[0]
        with self.assertRaises(ValueError):C.review_folder(self.path,x.folder,x.signature,['structures'],'approved')
        with patch.object(C,'predict',return_value=(['distribution'],'low','test')) as m:
            C.suggest(self.path,'fake',20,x.folder)
            self.assertNotIn(x.folder,[call.args[1] for call in m.call_args_list])
        self.assertEqual(len(list_folders(self.d,'all','',0)),74)
    def test_export_rollback(self):
        with self.assertRaises(FileExistsError):P.prepare(self.d,self.choose(limit=1),{},'Reserve evaluation',self.path)
        self.assertFalse(F.reserved(self.d))
    def test_random(self):
        self.assertEqual(self.choose('Random',12),self.choose('Random',12))
        self.assertNotEqual(self.choose('Random',12),P.select(self.d,'Random',12,seed=34))
