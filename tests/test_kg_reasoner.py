from ruraldoc.config import KG_EDGES_CSV
from ruraldoc.kg.kg_reasoner import KGReasoner, SCORING_RELATIONS


def test_score_candidates_returns_all_candidates_in_ranked_order():
    reasoner = KGReasoner(KG_EDGES_CSV)
    candidates = [
        "Eczema",
        "Psoriasis",
        "Tinea corporis",
        "Contact dermatitis",
        "Scabies",
    ]

    results = reasoner.score_candidates(
        symptom_text="itchy circular rash with raised border",
        candidate_diseases=candidates,
    )

    assert len(results) == len(candidates)
    assert results == sorted(results, key=lambda item: item["kg_score"], reverse=True)
    assert set(results[0]) == {
        "disease_name",
        "kg_score",
        "matched_facts",
        "all_facts",
    }
    assert all(
        fact["relation"] in SCORING_RELATIONS
        for result in results
        for fact in result["matched_facts"]
    )


def test_missing_file_and_empty_text_are_handled_gracefully(tmp_path):
    reasoner = KGReasoner(tmp_path / "missing.csv")

    results = reasoner.score_candidates("", ["Unknown disease"])

    assert results == [
        {
            "disease_name": "Unknown disease",
            "kg_score": 0,
            "matched_facts": [],
            "all_facts": [],
        }
    ]
