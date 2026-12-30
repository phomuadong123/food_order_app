"""Actual R2 private source methods under deterministic, no-network injection."""
import ast,json,pathlib,unittest
from datetime import datetime,timedelta
from types import SimpleNamespace as S
from food_order_app.vptutq_events import domain as d,government_reply_contract as g
from test_r77_government_integration import load,Row
ROOT=pathlib.Path(__file__).resolve().parents[1]/"food_order_app"
NOW=datetime(2026,12,30,9)
FIELDS=("account_key","actor_zalo","notice_key","response_epoch","cutoff")

def make_row(**kw):
    row=dict(state="Planned",attempt_count=0,retry_requested_on=None,attempted_on=None,accepted_on=None,verified_on=None,verification_next_on=None,verification_attempt_count=0,due_on=NOW-timedelta(hours=1),evaluated_on=None,failure_code=None,delivery_progress=None); row.update(kw);return Row(row)

class Legacy:
    def allow_begin(self,row):return row.state=="Planned"
    def eligible_begin(self,row,now):return self.allow_begin(row)
    def begin_progress(self,row):return self._progress(row)
    def _progress(self,row):return json.loads(row.delivery_progress or "{}")

class Recovery(unittest.TestCase):
    def setUp(self):
        ns=load("vptutq_events/government_worker.py",["_zero_attempt","_scope_digest","_waiting"],{"WAIT_REASONS":("gov_no_relevant_reply","past_milestone"),"g":g,"d":d,"b":S(SCOPE_FIELDS=FIELDS),"get_datetime":lambda v:v,"sha256":__import__('hashlib').sha256})
        source=ast.parse((ROOT/'vptutq_events/government_worker.py').read_text(encoding='utf8')); cls=next(n for n in source.body if isinstance(n,ast.ClassDef) and n.name=='GovStore')
        selected={'hold_metadata','eligible_begin','allow_begin','allow_late','begin_progress'}
        body=[n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name in selected]
        cls=ast.ClassDef(name='Gov',bases=[ast.Name(id='Legacy',ctx=ast.Load())],keywords=[],body=body,decorator_list=[]);ast.fix_missing_locations(cls)
        ns.update(Legacy=Legacy,_utc_ms=lambda v:int(v.timestamp()*1000));exec(compile(ast.Module(body=[cls],type_ignores=[]),'synthetic','exec'),ns);self.ns=ns
        self.store=ns['Gov']();self.store.hint={'scope':{'account_key':'a','actor_zalo':'person','notice_key':'notice','response_epoch':'epoch1','cutoff':NOW+timedelta(hours=1)},'purpose':'Invitation','before':NOW+timedelta(hours=1),'title':'Synthetic','file':None};self.store.context=None;self.store.plan=None;self.store.recovery=False
    def marker(self):
        vals=self.store.hold_metadata(make_row(),NOW,'gov_no_relevant_reply',False);self.assertIn('delivery_progress',vals)
        return make_row(state='Needs review',failure_code='gov_no_relevant_reply',evaluated_on=NOW,delivery_progress=vals['delivery_progress'])
    def test_only_zero_claim_marker_and_original_eval(self):
        row=self.marker(); marker=self.ns['_waiting'](row); self.assertEqual(marker['first_on'],str(NOW))
        self.assertFalse(self.store.eligible_begin(row,NOW));self.assertFalse(self.store.allow_begin(row));self.assertEqual(self.store.begin_progress(row),json.loads(row.delivery_progress))
        for bad in ({'attempt_count':1},{'attempt_count':True},{'attempted_on':NOW},{'accepted_on':NOW},{'verification_attempt_count':1},{'retry_requested_on':NOW},{'failure_code':'provider_uncertain'},{'state':'Sending'},{'evaluated_on':NOW+timedelta(seconds=1)}):
            self.assertIsNone(self.ns['_waiting'](Row(row|bad)))
        for bad in ({'attempt_count':1},{'accepted_on':NOW},{'delivery_progress':'{"receipts":{}}'}):
            self.assertEqual(self.store.hold_metadata(make_row(**bad),NOW,'gov_no_relevant_reply',False),{})
        raw=json.loads(row.delivery_progress);raw['receipts']={};self.assertIsNone(self.ns['_waiting'](Row(row|{'delivery_progress':json.dumps(raw)})))
    def test_lateness_exact_new_request_zero_attempt_current_cutoff(self):
        row=self.marker(); self.store.recovery=True;self.store.context=S(occurred_ms=int(NOW.timestamp()*1000)); self.store.plan=object()
        self.assertTrue(self.store.eligible_begin(row,NOW+timedelta(minutes=5)));self.assertTrue(self.store.allow_late(row,NOW+timedelta(minutes=5)));self.assertEqual(self.store.begin_progress(row),{})
        self.assertFalse(self.store.allow_late(row,NOW+timedelta(hours=2)));self.assertFalse(self.store.allow_late(Row(row|{'attempt_count':1}),NOW))
        self.store.context=S(occurred_ms=int((row.due_on-timedelta(seconds=1)).timestamp()*1000));self.assertFalse(self.store.allow_late(row,NOW))
        before=self.ns['_scope_digest'](self.store.hint);self.store.hint['scope']['response_epoch']='epoch2';self.assertNotEqual(before,self.ns['_scope_digest'](self.store.hint))
    def test_no_context_wait_does_not_begin_or_send(self):
        calls=[]
        class Store:
            def __init__(self,s):self.wait={'scope_digest':'x'};self.recovery=False
            def prepare(self,ref):calls.append('prepare')
            def touch_wait(self,ref):calls.append('touch')
            def begin(self,*a,**kw):raise AssertionError('must not claim')
        ns=load('vptutq_events/government_worker.py',['_run_one'],{'GovStore':Store})
        self.assertEqual(ns['_run_one'](None,None,None,('Event','Wait')),'waiting_request');self.assertEqual(calls,['prepare','touch'])
    def test_standalone_wait_is_per_child_and_never_claimed(self):
        ns=load('vptutq_events/government_conference.py',['_wait_child','_wait_digest'],{'g':g,'d':d,'b':S(SCOPE_FIELDS=FIELDS)})
        base={'state':'waiting_request','reason':'gov_no_relevant_reply','wait_scope':'a'*64,'wait_first_on':str(NOW),'checked_on':str(NOW)}
        self.assertIsNotNone(ns['_wait_child'](base))
        for fields in ({'state':'uncertain'},{'state':'claimed'},{'claimed_on':str(NOW)},{'attempted_ms':1},{'provider_message_id':'x'},{'action_hashes':{}},{'wait_scope':'bad'},{'checked_on':str(NOW-timedelta(seconds=1))}):
            self.assertIsNone(ns['_wait_child'](base|fields))
        scope=self.store.hint['scope'];previous=ns['_wait_digest'](scope,'Lunch');self.assertNotEqual(previous,ns['_wait_digest'](scope|{'notice_key':'other-child'},'Lunch'))
        calls=[];ns=load('vptutq_events/government_conference.py',['_process_child'],{'_prepare':lambda *a,**kw:({'safe':'hint'},None),'_defer_child':lambda *a,**kw:calls.append(kw['recovery']),'_claim_child':lambda *a,**kw:(_ for _ in ()).throw(AssertionError('must not claim'))})
        ns['_process_child']('event','child',None,None,None,True,recovery=True);self.assertEqual(calls,[True])

    def test_old_due_open_object_not_cut_by_inbound_48h(self):
        import types
        source=ast.parse((ROOT/'vptutq_events/government_worker.py').read_text(encoding='utf8')); cls=next(n for n in source.body if isinstance(n,ast.ClassDef) and n.name=='GovStore')
        base=type('Base',(),{'due':lambda self,now,limit:[]});method=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=='due')
        c=ast.ClassDef(name='Candidate',bases=[ast.Name(id='Base',ctx=ast.Load())],keywords=[],body=[method],decorator_list=[]);ast.fix_missing_locations(c)
        queries=[];old=NOW-timedelta(days=4);cutover=NOW-timedelta(days=10)
        def sql(query,params,**kw):
            queries.append((query,params));return [Row(name='old-open',checked=str(old),due_on=old,evaluated_on=old)]
        ns={'Base':base,'n':S(TABLES=('VPTUTQ Event Notice','VPTUTQ Meal Notice')),'a':S(NOTICE='VPTUTQ Event Notice'),'frappe':S(db=S(sql=sql,rollback=lambda:None)),'datetime':datetime,'timedelta':timedelta,'WAIT_REASONS':('gov_no_relevant_reply','past_milestone')}
        exec(compile(ast.Module(body=[c],type_ignores=[]),'actual source','exec'),ns);store=ns['Candidate']();store.settings=S(government_cutover=cutover)
        self.assertEqual(len(store.due(NOW,20)),2);self.assertEqual(len(queries),2)
        for q,p in queries:self.assertIn('w.creation>=%s',q);self.assertEqual(p[3],cutover);self.assertEqual(p[4:6],(NOW,NOW));self.assertNotIn(NOW-timedelta(hours=48),p)
        self.assertIn('e.response_deadline>%s',queries[0][0]);self.assertIn('c.deadline>%s',queries[1][0])
        row=Row(self.marker()|{'due_on':old});self.store.recovery=True;self.store.plan=object();self.store.context=S(occurred_ms=int(NOW.timestamp()*1000))
        self.assertTrue(self.store.allow_late(row,NOW+timedelta(minutes=59,seconds=59)))
        self.assertFalse(self.store.allow_late(row,NOW+timedelta(hours=1)))


if __name__=='__main__':unittest.main()
