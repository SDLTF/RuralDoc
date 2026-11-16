"""Safety and provenance checks for the bounded, deterministic referral demo."""
import unittest

from ruraldoc.referral import CATALOG, CONDITIONS, ORIGINS, recommend


class ReferralDemoTests(unittest.TestCase):
    def patient(self, **changes):
        values = dict(condition="skin", origin_id="damxung", severity="mild",
                      age=32, pregnant=False, red_flags=[])
        values.update(changes)
        return recommend(**values)

    def test_all_presets_are_executable_and_have_supported_candidates(self):
        for case in CATALOG["cases"]:
            with self.subTest(case=case["id"]):
                result = recommend(**{k: case[k] for k in (
                    "condition", "origin_id", "severity", "age", "pregnant", "red_flags")})
                self.assertTrue(result["initial"])
                self.assertTrue(result["candidates"])
                for item in result["candidates"]:
                    self.assertIn(item["evidence_source"], CATALOG["sources"])
                    self.assertEqual(item["status"], "awaiting_confirmation")

    def test_mild_skin_stays_at_county_general_assessment(self):
        result = self.patient()
        self.assertFalse(result["emergency"])
        self.assertEqual(result["initial"]["hospital_id"], "damxung-people")
        self.assertFalse(result["initial"]["specialty_documented"])
        self.assertFalse(result["needs_transfer"])

    def test_red_flags_override_mild_severity_for_every_condition(self):
        for condition in CONDITIONS:
            with self.subTest(condition=condition):
                r = self.patient(condition=condition, age=7 if condition == "pediatrics" else 32,
                                 pregnant=condition == "obstetrics", red_flags=["shock"])
                self.assertTrue(r["emergency"])
                self.assertEqual(r["urgency"], "立即急救")
                self.assertIn("120", r["action"])

    def test_time_sensitive_conditions_cannot_be_downgraded(self):
        for condition in ("chest", "stroke"):
            self.assertTrue(self.patient(condition=condition)["emergency"])

    def test_critical_patient_not_sent_directly_across_tibet(self):
        r = self.patient(condition="altitude", origin_id="nagqu", severity="critical")
        self.assertEqual(r["initial"]["hospital_id"], "nagqu-people")
        self.assertEqual(r["target"]["hospital_id"], "tibet-people")
        self.assertTrue(r["needs_transfer"])
        self.assertIn("由救治团队", r["headline"])

    def test_county_trauma_has_local_assessment_before_regional_transfer(self):
        r = self.patient(condition="trauma", origin_id="bomi", severity="moderate")
        self.assertEqual(r["initial"]["hospital_id"], "bomi-people")
        self.assertEqual(r["target"]["hospital_id"], "nyingchi-people")
        self.assertEqual([s["kind"] for s in r["steps"]], ["initial", "consult", "transfer"])

    def test_unknown_specialty_is_not_promoted_by_hospital_grade(self):
        r = self.patient(condition="oncology", origin_id="ngari", severity="moderate")
        self.assertEqual(r["initial"]["hospital_id"], "ngari-people")
        self.assertEqual([c["hospital_id"] for c in r["candidates"]], ["tibet-people"])
        self.assertIn("ngari-people", [e["hospital_id"] for e in r["excluded"]])

    def test_severe_stable_skin_prefers_regional_specialist(self):
        r = self.patient(severity="severe", origin_id="chamdo")
        self.assertFalse(r["emergency"])
        self.assertEqual(r["target"]["hospital_id"], "tibet-people")

    def test_bad_values_rejected(self):
        for values in ({"condition":"unknown"}, {"origin_id":"unknown"},
                       {"severity":"unknown"}, {"age":-1}, {"age":121},
                       {"age":True}, {"red_flags":["invented"]},
                       {"condition":"pediatrics","age":25},
                       {"condition":"obstetrics","pregnant":False}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                self.patient(**values)

    def test_source_integrity_and_no_live_capacity_claims(self):
        seen = set()
        for hospital in CATALOG["hospitals"]:
            self.assertNotIn(hospital["id"], seen)
            seen.add(hospital["id"])
            self.assertIn(hospital["origin_id"], ORIGINS)
            for source in [*hospital["sources"], *hospital["capabilities"].values(), hospital["address_source"]]:
                self.assertIn(source, CATALOG["sources"])
            self.assertNotIn("available_beds", hospital)
            self.assertTrue(hospital["unknowns"])
        self.assertEqual(len(seen), 10)
        self.assertEqual(len({h["region"] for h in CATALOG["hospitals"]}), 7)

    def test_ngari_grade_uses_new_official_announcement(self):
        hospital = next(h for h in CATALOG["hospitals"] if h["id"] == "ngari-people")
        self.assertEqual(hospital["level"], "三级甲等")
        self.assertIn("ngari", hospital["sources"])

    def test_same_city_anchor_is_not_reported_as_zero_road_distance(self):
        initial = self.patient()["initial"]
        self.assertIsNone(initial["distance_km_approx"])
        self.assertIn("示意锚点", initial["distance_label"])


if __name__ == "__main__":
    unittest.main()
