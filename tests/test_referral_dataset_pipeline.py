"""Guard against consequential false positives and source-schema mistakes."""
import io,json,sys,tempfile,unittest,zipfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import build_referral_dataset as m
from package_referral_dataset import Groups,enrich
from translate_referral_dataset import qa

class ReferralMiningTests(unittest.TestCase):
    def test_improved_discharge_is_not_transfer(self):
        self.assertIsNone(m.classify('患者治疗后好转出院。','zh'))
    def test_previous_hospital_alone_is_not_referral(self):
        self.assertIsNone(m.classify('在当地医院抗过敏治疗后皮损有所好转。','zh'))
    def test_resource_reason_preserved(self):
        r=m.classify('因麻醉能力有限转入上级医院。','zh')
        self.assertEqual(r['event_status'],'文中记载已发生')
        self.assertEqual(r['referral_scope'],'院间或机构转诊')
    def test_question_not_completed_transfer(self):
        self.assertEqual(m.classify('我是否需要转院？','zh','患者')['event_status'],'患者询问')
    def test_conditional_not_completed_transfer(self):
        self.assertEqual(m.classify('如果病情加重，建议转院。','zh','医生')['event_status'],'条件性建议')
    def test_refused_and_negated_referral(self):
        self.assertEqual(m.classify('患者拒绝转院。','zh')['event_status'],'拒绝转诊')
        self.assertEqual(m.classify('目前无需转院。','zh')['event_status'],'否定或未实施')
        self.assertEqual(m.classify('The patient declined referral to a specialist.','en')['event_status'],'拒绝转诊')
    def test_physical_transfer_is_not_referral(self):
        self.assertIsNone(m.classify('The patient was transferred to a chair by a physical therapist.','en'))
    def test_biological_transfer_is_not_referral(self):
        self.assertIsNone(m.classify('The patient underwent embryo transfer.','en'))
        self.assertIsNone(m.classify('This refers to downward displacement of the cerebellum.','en'))
    def test_referred_pain_is_not_referral(self):
        self.assertIsNone(m.classify('The patient had referred pain in the shoulder.','en'))
    def test_pmc_literal_newline_spans(self):
        s='He was referred to our hospital.\\nHe was transferred to the ICU.'
        parts=[s[a:b] for a,b in m.sentence_spans(s,'en')]
        self.assertEqual(parts,['He was referred to our hospital.','He was transferred to the ICU.'])
    def test_chinese_archive_encoding(self):
        b=io.BytesIO()
        with zipfile.ZipFile(b,'w') as z:z.writestr('x.csv','ask,answer\n胸痛,建议转院'.encode('gb18030'))
        with zipfile.ZipFile(b) as z:self.assertIn('建议转院',m.ztext(z,'x.csv').read())
    def test_group_union_propagates(self):
        g=Groups();g.union('a','b');g.union('b','c');self.assertEqual(g.find('a'),g.find('c'))
    def test_translation_flags_numbers_and_negation(self):
        self.assertIn('数字表达需核对',qa('The child was 3 years old.','孩子四岁。'))
        self.assertIn('否定表达需核对',qa('She was not transferred.','她被转诊了。'))
    def test_generated_icliniq_answers_excluded(self):
        old=m.BASE
        try:
            with tempfile.TemporaryDirectory(dir='E:/RuralDocData/referral_dataset') as td:
                m.BASE=Path(td);p=m.BASE/'raw/icliniq';p.mkdir(parents=True)
                (p/'icliniq.json').write_text(json.dumps([{'input':'pain','answer_icliniq':'observed answer','answer_chatgpt':'generated answer','answer_chatdoctor':'generated answer'}]),encoding='utf-8')
                r=list(m.iter_records({'id':'icliniq'}))[0]
                self.assertEqual([s['text'] for s in r['segments']],['pain','observed answer'])
        finally:m.BASE=old
    def test_template_qa_does_not_become_explicit_referral(self):
        r={'text_original':'For more information consult a cardiologist online.','original_language':'en','source_kind':'consultation','referral_scope':'专科转诊','evidence_strength':'间接就医线索','evidence_window_truncated':False}
        self.assertEqual(enrich(r)['data_tier'],'间接线索与待复核')

if __name__=='__main__':unittest.main()
