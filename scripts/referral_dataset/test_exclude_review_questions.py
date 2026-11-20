import unittest
from exclude_review_questions import question_signals

def q(text,role='患者',lang='zh'):
    return bool(question_signals({'text_original':text,'speaker_role':role,'original_language':lang}))

class QuestionFilterTests(unittest.TestCase):
    def test_punctuation(self):
        self.assertTrue(q('Should I seek another hospital?','患者','en'))
        self.assertTrue(q('三甲医院是否可以做这个检查？'))
    def test_missing_punctuation(self):
        for s in ['南京肝病专科医院哪家好','看癫痫哪里有专科医院','肺炎想转大医院可以吗','请问北京医院如何挂号','这个需要多少钱','Should I seek another hospital']:
            self.assertTrue(q(s,lang='en' if s.startswith('Should') else 'zh'),s)
    def test_advice_is_retained(self):
        for s in ['建议去上级医院进一步诊治。','建议到心内科进一步检查。','与此同时患者还要注意决定一家三甲医院诊病，这样才能获得良好的治疗效果。','需要明确是否有恶性肿瘤，建议到三甲医院检查。','至于武汉哪里有专科医院，需要自行查询。']:
            self.assertFalse(q(s,'医生'),s)
    def test_patient_narrative_retained(self):
        self.assertFalse(q('曾在当地三甲医院住院，治疗后好转。'))
    def test_morphine_not_question_particle(self):
        self.assertFalse(q('患者接受吗啡治疗。','病历'))
    def test_mixed_question_answer_removed_at_record_level(self):
        self.assertTrue(q('看胃病挂什么科？建议到消化内科就诊。','医生'))
    def test_spans_match(self):
        text='没有问号也要识别，请问哪家医院好'
        for s in question_signals({'text_original':text,'speaker_role':'患者','original_language':'zh'}):
            a,b=s['span'];self.assertEqual(text[a:b],s['text'])

if __name__=='__main__':unittest.main()
