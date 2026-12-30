import unittest,tempfile,sqlite3,csv,json
from pathlib import Path
from unittest.mock import patch
import classification_eval as E
import collections_index as C

class EvalTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.base=Path(self.tmp.name);self.index=self.base/'index.sqlite3';self.labels=self.base/'labels.csv'
        with sqlite3.connect(self.index) as db:
            db.executescript(C.SCHEMA)
            db.executemany('INSERT INTO folders VALUES(?,?,?,?)',[('REV7/structures',5,'["frame.sldprt"]','["structures"]'),('REV7/photos',4,'["frame.jpg"]','[]'),('Private',2,'["private.txt"]','[]')])
    def tearDown(self):self.tmp.cleanup()
    def label(self):
        self.assertEqual(E.sample(self.index,self.labels,'REV7',60,2026),2)
        with self.labels.open(encoding='utf-8-sig') as f:rows=list(csv.DictReader(f))
        for r in rows:r['human_label']='structures' if 'structures' in r['folder_json'] else 'unclassified'
        with self.labels.open('w',encoding='utf-8-sig',newline='') as f:w=csv.DictWriter(f,fieldnames=E.FIELDS);w.writeheader();w.writerows(rows)
    def test_evaluate_independent(self):
        self.label();out=self.base/'result.jsonl'
        def pred(model,folder,sample):return (['structures'] if 'structures' in folder else [],'high','test')
        with patch.object(C,'predict',side_effect=pred):r=E.evaluate(self.index,self.labels,out,'qwen2.5:7b',True)
        self.assertEqual(r['model_metrics']['exact_accuracy'],1);self.assertEqual(r['model_metrics']['coverage'],.5)
        with sqlite3.connect(self.index) as db:self.assertEqual(db.execute('SELECT count(*) FROM advice').fetchone()[0],0)
        self.assertNotIn('Private',out.read_text())
    def test_refuse_stale_and_unconfirmed(self):
        self.label()
        with self.assertRaises(ValueError):E.evaluate(self.index,self.labels,self.base/'bad','qwen2.5:7b',False)
        with sqlite3.connect(self.index) as d:d.execute('UPDATE folders SET n=7')
        with self.assertRaises(ValueError):E.evaluate(self.index,self.labels,self.base/'bad','qwen2.5:7b',True)
    def test_metrics(self):
        m=E.metrics([('structures','unclassified'),('structures','enclosures'),('unclassified','unclassified'),('enclosures','enclosures')]);self.assertEqual(m['exact_accuracy'],.5);self.assertEqual(m['precision_when_tagged'],.5);self.assertAlmostEqual(m['known_label_recall'],1/3)
if __name__=='__main__':unittest.main()
