import unittest
from reclassify_referrals_v2 import classify, HELD, REVIEW

def record(text, lang='zh', scope='院间或机构转诊', **extra):
    return dict(text_original=text, original_language=lang, referral_scope=scope, **extra)

class ReclassificationTests(unittest.TestCase):
    def test_higher_hospital_advice_is_hospital_transfer(self):
        for text in ['建议去上级医院进一步诊治。', '建议到当地的三甲大医院检查。', '到大医院的皮肤科治疗。', '因麻醉能力有限转入上级医院。']:
            with self.subTest(text=text): self.assertEqual(classify(record(text))['main_class'], '转院')

    def test_specialty_and_ward_without_institution_are_general(self):
        for text in ['建议到心内科进一步检查。', '今转入我科。', '转入ICU。']:
            with self.subTest(text=text):
                r = classify(record(text)); self.assertEqual(r['main_class'], '一般转诊')
                self.assertEqual(r['institution_relation'], '未知')

    def test_same_hospital(self):
        self.assertEqual(classify(record('由本院内科转入本院心内科。'))['main_class'], '一般转诊')

    def test_hospital_in_later_clause_does_not_change_unit_transfer(self):
        text = '患者转到ICU，第三天清醒，转到外科普通病房，医院建议卧床。'
        self.assertEqual(classify(record(text))['main_class'], '一般转诊')

    def test_old_external_label_does_not_force_external(self):
        self.assertEqual(classify(record('The patient was referred to our clinic.', 'en'))['main_class'], '一般转诊')

    def test_english_hospital_destination(self):
        for text in ['The patient was transferred to another hospital.', 'He was referred to the Chris Hani Baragwanath Hospital.', 'She was referred to a tertiary care center.', 'He was referred to our hospital.']:
            with self.subTest(text=text): self.assertEqual(classify(record(text, 'en'))['main_class'], '转院')

    def test_hospital_mention_not_hospital_transfer(self):
        for text in ["He was transferred to the hospital's cardiology department.", 'He was transferred to the ICU at our hospital.', 'At the hospital he was referred to a cardiologist.']:
            with self.subTest(text=text): self.assertEqual(classify(record(text, 'en'))['main_class'], '一般转诊')

    def test_specialty_abbreviations(self):
        self.assertEqual(classify(record('He referred me to an ENT.', 'en'))['main_class'], '一般转诊')

    def test_translation_not_used(self):
        r = record('Please consult a cardiologist.', 'en'); r['text_zh'] = '请转院。'
        self.assertEqual(classify(r)['main_class'], '一般转诊')

    def test_held_out_first(self):
        r = record('建议转院。', scope='去向待核实')
        self.assertEqual(classify(r)['status'], HELD)
        self.assertIsNone(classify(r)['main_class'])

    def test_structured_physician_referral_is_not_explicit_hospital_change(self):
        r = record('admission_location=PHYSICIAN REFERRAL', 'en', source_kind='structured_ehr', source_id='mimic_iv_demo')
        self.assertEqual(classify(r)['main_class'], '一般转诊')

    def test_structured_other_hospital(self):
        r = record('unitadmitsource=Other Hospital', 'en', source_kind='structured_ehr', source_id='eicu_demo')
        self.assertEqual(classify(r)['main_class'], '转院')

    def test_structured_care_facility(self):
        r = record('hospitaldischargelocation=Nursing Home', 'en', source_kind='structured_ehr', source_id='eicu_demo')
        cl = classify(r); self.assertEqual(cl['main_class'], '一般转诊'); self.assertEqual(cl['institution_relation'], '跨机构')

    def test_status_is_not_rewritten(self):
        for text, status in [('无需转院。', '否定或未实施'), ('患者拒绝转院。', '拒绝转诊'), ('如果加重应转院。', '条件性建议')]:
            r = record(text, event_status=status); original = dict(r)
            self.assertEqual(classify(r)['main_class'], '转院'); self.assertEqual(r, original)

    def test_noise(self):
        for text, lang in [('心理状态转至良好。', 'zh'), ('A silicon impression with the transfer caps was taken.', 'en'), ('He was transferred to a wheelchair.', 'en')]:
            with self.subTest(text=text): self.assertEqual(classify(record(text, lang))['status'], REVIEW)

    def test_noise_does_not_remove_separate_referral(self):
        self.assertEqual(classify(record('He underwent embryo transfer and was referred to another hospital.', 'en'))['main_class'], '转院')

    def test_evidence_offsets_recover_original(self):
        r = record('患者腹痛，建议去上级医院进一步诊治。')
        for e in classify(r)['evidence']:
            a,b = e['span']; self.assertEqual(r['text_original'][a:b], e['text'])

if __name__ == '__main__': unittest.main()
