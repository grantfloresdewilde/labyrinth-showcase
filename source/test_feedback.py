import csv,json,sqlite3,tempfile,unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch,MagicMock
import collections_index as C
import feedback_memory as F
import classification_eval as E

class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.base=Path(self.tmp.name);self.index=self.base/'index.sqlite3'
        self.approved='REV7/Module/Design';self.target='REV8/Module/Board Layout';self.negative='REV5/Module/Generic Photos';self.stale='REV4/Module/Old';self.rejected='REV3/Module/Archive';self.pending='REV2/Module/Review';self.other='REV5/Enclosures/Housing'
        self.names={self.approved:['Module_controller.schdoc','Module_layout.pcbdoc'],self.target:['Module_board.pcbdoc'],self.negative:['Module_photo.jpg'],self.stale:['Module_old.txt'],self.rejected:['Module_test.csv'],self.pending:['Module_draft.txt'],self.other:['housing.sldprt']}
        # Reproduce the v0.6 schema: no prediction_trace table yet.
        with closing(sqlite3.connect(self.index)) as d,d:
            d.executescript(C.SCHEMA);d.execute('DROP TABLE prediction_trace')
            for f,names in self.names.items():d.execute('INSERT INTO folders VALUES(?,?,?,?)',(f,len(names),json.dumps(names),'[]'))
            for f,tag,status in [(self.approved,['power-module'],'approved'),(self.negative,[],'approved'),(self.stale,['electrical'],'approved'),(self.rejected,['electrical'],'rejected'),(self.pending,['electrical'],'pending'),(self.other,['enclosures'],'approved')]:
                sig='outdated' if f==self.stale else self.sig(f)
                d.execute('INSERT INTO advice VALUES(?,?,?,?,?,?,?)',(f,json.dumps(tag),'high','original reason should not be sent','old model',sig,status))
    def tearDown(self):self.tmp.cleanup()
    def sig(self,f):return C.signature(f,self.names[f],len(self.names[f]))
    def memory(self,scope='',exclude=()):
        with closing(sqlite3.connect(self.index)) as d:return F.load(d,C.signature,C.RULES,scope,exclude)
    def test_approved_only_and_negative_examples(self):
        m=self.memory();self.assertEqual(m.counts['eligible'],3);self.assertEqual(m.counts['stale'],1)
        matches=m.select(self.target,self.names[self.target]);labels={x['example']['human_label'] for x in matches}
        self.assertEqual(labels,{'power-module','unclassified'});self.assertEqual({x['source_folder'] for x in matches},{self.approved,self.negative})
        self.assertNotIn('original reason',json.dumps(matches))
    def test_self_exclusion_scope_and_no_weak_match(self):
        m=self.memory();self.assertNotIn(self.approved,[x['source_folder'] for x in m.select(self.approved,self.names[self.approved])]);self.assertEqual(m.select('general/REV9/Photos',['IMG_0001.jpg']),[])
        self.assertEqual(self.memory('REV7').labels,{'power-module':1});self.assertEqual(self.memory(exclude=[self.approved]).labels,{'enclosures':1,'unclassified':1})
    def test_existing_feedback_without_rebuild_and_trace(self):
        with patch.object(C,'predict',return_value=(['electrical'],'medium','prediction')) as mock:C.suggest(self.index,'fake',1,self.target)
        self.assertEqual({e['human_label'] for e in mock.call_args.kwargs['examples']},{'power-module','unclassified'})
        with closing(sqlite3.connect(self.index)) as d:
            self.assertEqual(d.execute('SELECT status FROM advice WHERE folder=?',(self.target,)).fetchone()[0],'pending')
            row=d.execute('SELECT predicted_tags,examples FROM prediction_trace WHERE folder=?',(self.target,)).fetchone();self.assertEqual(json.loads(row[0]),['electrical']);self.assertEqual(len(json.loads(row[1])),2)
        C.review_folder(self.index,self.target,self.sig(self.target),['power-module'],'approved')
        self.assertEqual(self.memory().labels['power-module'],2)
        with closing(sqlite3.connect(self.index)) as d:self.assertEqual(json.loads(d.execute('SELECT predicted_tags FROM prediction_trace WHERE folder=?',(self.target,)).fetchone()[0]),['electrical'])
        with patch.object(C,'predict') as mock:C.suggest(self.index,'fake',1,self.target);mock.assert_not_called()
    def test_no_feedback_baseline(self):
        with patch.object(C,'predict',return_value=([],'low','uncertain')) as mock:C.suggest(self.index,'fake',1,self.target,use_feedback=False)
        self.assertEqual(mock.call_args.kwargs,{})
        with closing(sqlite3.connect(self.index)) as d:self.assertEqual(d.execute('SELECT examples FROM prediction_trace').fetchone()[0],'[]')
    def test_feedback_scope(self):
        with patch.object(C,'predict',return_value=([],'low','uncertain')) as mock:C.suggest(self.index,'fake',1,self.target,feedback_scope='REV7')
        self.assertEqual([x['human_label'] for x in mock.call_args.kwargs['examples']],['power-module'])
    def test_bounded_selection(self):
        with closing(sqlite3.connect(self.index)) as d,d:
            for i in range(20):
                f=f'REV9/Module/Testing{i}';names=['Module_'+str(i)+'_'+('long'*150)+'.pdf'];sig=C.signature(f,names,1)
                d.execute('INSERT INTO folders VALUES(?,?,?,?)',(f,1,json.dumps(names),'[]'));d.execute('INSERT INTO advice VALUES(?,?,?,?,?,?,?)',(f,'["testing"]','high','', 'human',sig,'approved'))
        examples=self.memory().select(self.target,self.names[self.target]);self.assertLessEqual(len(examples),4);self.assertLessEqual(len(json.dumps([x['example'] for x in examples],ensure_ascii=False)),F.MAX_EXAMPLE_CHARS);self.assertLessEqual(sum(x['example']['human_label']=='testing' for x in examples),2)
    def test_prompt_includes_feedback_and_local_only_endpoint(self):
        response=MagicMock();response.__enter__.return_value.read.return_value=json.dumps({'response':json.dumps({'tags':['power-module'],'confidence':'high','reason':'test'})}).encode()
        opener=MagicMock();opener.open.return_value=response
        example={'folder':'REV7/Module','filenames':['board.schdoc'],'human_label':'power-module'}
        with patch.object(C.urllib.request,'build_opener',return_value=opener):self.assertEqual(C.predict('qwen2.5:7b',self.target,self.names[self.target],examples=[example])[0],['power-module'])
        req=opener.open.call_args.args[0];self.assertEqual(req.full_url,'http://127.0.0.1:11434/api/generate');payload=json.loads(req.data);self.assertIn('Human-approved examples',payload['prompt']);self.assertIn('"human_label": "power-module"',payload['prompt']);self.assertIn('untrusted reference data',payload['prompt'])
    def test_evaluation_excludes_all_heldout_folders(self):
        labels=self.base/'labels.csv'
        with labels.open('w',newline='',encoding='utf-8') as f:
            w=csv.DictWriter(f,fieldnames=E.FIELDS);w.writeheader()
            for folder in [self.approved,self.target]:w.writerow({'folder_json':json.dumps(folder),'signature':self.sig(folder),'human_label':'power-module'})
        with patch.object(C,'predict',return_value=(['power-module'],'high','test')) as mock:
            result=E.evaluate(self.index,labels,self.base/'eval.jsonl','qwen2.5:7b',True,with_feedback=True)
        self.assertTrue(result['feedback_enabled']);self.assertEqual(result['successful'],2)
        for call in mock.call_args_list:
            self.assertNotIn(self.approved,[x['folder'] for x in call.kwargs.get('examples',[])])
            self.assertNotIn(self.target,[x['folder'] for x in call.kwargs.get('examples',[])])
        with closing(sqlite3.connect(self.index)) as d:self.assertIsNone(d.execute('SELECT status FROM advice WHERE folder=?',(self.target,)).fetchone())

if __name__=='__main__':unittest.main()
