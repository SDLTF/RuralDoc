import copy,unittest
from apply_referral_review_v3 import validate_review

def fixture():
    base=lambda id:{'record_id':id,'group_id':'G01','source_id':'test','event_status':'建议或计划'}
    meta={'dataset_id':'test','source_sha256':'abc','grouping_version':'v2','records':[base('a'),base('b')],
          'excluded_records':[base('q')],'groups':[{'id':'G01','name':'测试组','count':2}],'exclusion_policy':{'count':1}}
    d={'format':'ruraldoc-review-decisions-v1','dataset_id':'test','source_sha256':'abc','grouping_version':'v2',
       'state':{'groupDefaults':{'G01':'transfer'},'overrides':{'b':'referral'},'notes':{}},
       'groups':[{'id':'G01','count':2,'default_action':'transfer'}],'exclusion_policy':{'count':1},
       'counts':{'done':2,'defer':0,'pending':0,'overrides':1,'active_records':2,'policy_excluded':1,'source_records':3},'records':[]}
    for rid,action,label,origin in [('a','transfer','转院','group'),('b','referral','一般转诊','record'),('q','exclude','剔除','user_question_exclusion_policy')]:
        d['records'].append({'record_id':rid,'group_id':'G01','source_id':'test','original_event_status':'建议或计划','action':action,'action_label':label,'decision_origin':origin,'note':''})
    return d,meta

class ImportTests(unittest.TestCase):
    def test_valid_override_and_policy(self):
        d,m=fixture();r,checked=validate_review(d,m);self.assertEqual(r['b']['action'],'referral');self.assertEqual(checked['actions']['exclude'],1)
    def test_wrong_dataset(self):
        d,m=fixture();d['source_sha256']='wrong'
        with self.assertRaises(ValueError):validate_review(d,m)
    def test_duplicate_id(self):
        d,m=fixture();d['records'][1]['record_id']='a'
        with self.assertRaises(ValueError):validate_review(d,m)
    def test_missing_record(self):
        d,m=fixture();d['records'].pop()
        with self.assertRaises(ValueError):validate_review(d,m)
    def test_conflicting_flat_decision(self):
        d,m=fixture();d['records'][1]['action']='transfer'
        with self.assertRaises(ValueError):validate_review(d,m)
    def test_falsified_summary(self):
        d,m=fixture();d['counts']['done']=3
        with self.assertRaises(ValueError):validate_review(d,m)
    def test_question_cannot_be_restored(self):
        d,m=fixture();d['records'][2]['action']='transfer'
        with self.assertRaises(ValueError):validate_review(d,m)
    def test_source_status_not_changed(self):
        d,m=fixture();d['records'][0]['original_event_status']='文中记载已发生'
        with self.assertRaises(ValueError):validate_review(d,m)
    def test_notes_are_data(self):
        d,m=fixture();d['state']['notes']['a']='这是自由备注';d['records'][0]['note']='这是自由备注'
        self.assertEqual(validate_review(d,m)[0]['a']['note'],'这是自由备注')

if __name__=='__main__':unittest.main()
