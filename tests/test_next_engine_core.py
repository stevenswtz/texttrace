import unittest
from tt_next.spans import segment,analyze,digest,context_features
from tt_next.evaluation import evaluate,disjoint,upper95,select_high
from tt_next.rewrite import preview,apply_preview
from tt_next.mixed import splice
from tt_next.baseline import fit_development,score

H='The student recorded the measurements carefully before discussing the results with her supervisor.'
A='The proposed system provides a detailed overview of the current operational requirements and constraints.'
def row(g,d,i,y,s,txt=H): return dict(group=g,document=d,sentence_id=i,label=y,score=s,target=txt,previous=[],next=[])
class MockCoach:
    @staticmethod
    def light_edit(t,locked=()): return t.replace('in order to','to')
    @staticmethod
    def protect(t,locked): return t,[]
    @staticmethod
    def restore(t,v): return t
    @staticmethod
    def check_revision(a,b,locked):
        if any(a.count(x)!=b.count(x) for x in locked): raise ValueError('lock lost')
        return []
class MockProvider:
    name='fixture_only'
    def generate(self,i,p): return 'The study examined the topic.'
class Tests(unittest.TestCase):
    def test_offsets(self):
        t='  😀 Dr. Chan recorded 3.14 as a value. '+H+'\r\n\r\n'+A+'  '
        s=segment(t); self.assertEqual(len(s),3)
        for x in s:
            self.assertEqual(t[x.start:x.end],x.text)
            self.assertEqual(t.encode('utf-16-le')[2*x.start_utf16:2*x.end_utf16].decode('utf-16-le'),x.text)
        self.assertIn('Dr. Chan',s[0].text)
    def test_short_and_refs(self):
        s=segment('Hello.\n\nReferences\n\n'+A); self.assertTrue(all(not x.eligible for x in s))
    def test_empty(self):
        with self.assertRaises(ValueError):segment('  ')
    def test_non_prose(self): self.assertFalse(segment('# '+H)[0].eligible)
    def test_context(self):
        s=segment(H+' '+A+'\n\n'+H); self.assertEqual(context_features(s,1)['next'],[])
    def test_fenced_code(self):
        s=segment("```py\n"+H+"\n\n"+A+"\n```\n\n"+H); self.assertEqual([x.eligible for x in s],[False,False,True])
    def test_no_model(self):
        r=analyze(H); self.assertEqual(r['spans'][0]['label'],'unavailable'); self.assertIsNone(r['spans'][0]['score'])
    def test_score(self):
        r=analyze(H,lambda x:.5,model_id='test_only',low=.2,high=.8); self.assertEqual(r['spans'][0]['label'],'inconclusive')
    def test_bad_score(self):
        with self.assertRaises(ValueError):analyze(H,lambda x:float('nan'),model_id='test',low=.2,high=.8)
    def test_threshold_required(self):
        with self.assertRaises(ValueError):analyze(H,lambda x:.5)
    def test_metrics(self):
        r=[row('h','h',0,0,.9),row('h','h',1,0,.1),row('a','a',0,1,None),row('b','b',0,1,.9)]
        m=evaluate(r,.2,.8); self.assertEqual(m['human_fpr'],.5); self.assertEqual(m['human_document_any_flag_rate'],1); self.assertEqual(m['ai_recall'],.5); self.assertEqual(m['coverage'],.75)
    def test_ci(self): self.assertLessEqual(upper95(0,299),.01); self.assertGreater(upper95(0,298),.01)
    def test_leakage(self):
        with self.assertRaises(ValueError):disjoint([row('g','a',0,0,.1)],[row('g','b',0,1,.9)])
    def test_duplicate(self):
        r=row('a','a',0,0,.1)
        with self.assertRaises(ValueError):evaluate([r,r],.2,.8)
    def test_calibration_fail_closed(self):self.assertIsNone(select_high([row('h','h',0,0,.1)],low=.2))
    def test_calibration(self):
        r=[row('h','h',0,0,.4),row('a','a',0,1,.9)]; self.assertEqual(select_high(r,low=.2,min_groups=1)['high'],.9)
    def test_splice(self):
        t=H+' '+H; r=splice(t,A,group='test',source_ids=['h','a'],replace_indices=[1]); self.assertEqual(r['text'],H+' '+A); self.assertEqual(r['text'][r['gold_spans'][1]['start']:r['gold_spans'][1]['end']],A)
    def test_splice_reject(self):
        with self.assertRaises(ValueError):splice(H,A,group='g',source_ids=['h','a'],replace_indices=[0])
    def test_rewrite_unavailable(self): self.assertEqual(preview(H,0,len(H),coach=MockCoach)['status'],'unavailable')
    def test_rewrite_apply(self):
        t='We worked in order to learn. '+H; p=preview(t,0,28,mode='grammar',strength='light',coach=MockCoach); self.assertEqual(apply_preview(t,p,confirmed=True),t.replace('in order to','to'))
        with self.assertRaises(ValueError):apply_preview(t+'!',p,confirmed=True)
        with self.assertRaises(ValueError):apply_preview(t,p)
    def test_rewrite_lock(self):
        with self.assertRaises(ValueError):preview(H,0,len(H),locked=['supervisor'],provider=MockProvider(),coach=MockCoach)
    def test_rewrite_model(self):
        r=preview(H,0,len(H),provider=MockProvider(),coach=MockCoach); self.assertEqual(r['status'],'review_required'); self.assertEqual(r['revision'],'The study examined the topic.')
    def test_baseline_smoke(self):
        def make(prefix):return [row(prefix+str(i),prefix+str(i),0,i%2,None,H if i%2==0 else A) for i in range(8)]
        t,c=make('t'),make('c'); m,k=fit_development(t,c,context=False); self.assertEqual(len(score(m,k,c)),8)
        m,k=fit_development(t,c,context=True); self.assertEqual(len(score(m,k,c)),8)
        # Synthetic fixtures only: no accuracy assertions, no real model training results.
if __name__=='__main__':unittest.main()
