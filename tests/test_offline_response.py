from ruraldoc.offline_response import build_offline_response


def test_offline_response_uses_positive_kg_matches():
    ranked = [
        {
            "disease_name": "Tinea",
            "kg_score": 2,
            "matched_facts": [
                {"relation": "has_symptom", "target": "itch is common"},
                {
                    "relation": "has_visual_feature",
                    "target": "ring-shaped lesion with central clearing",
                },
            ],
        },
        {"disease_name": "Eczema", "kg_score": 0, "matched_facts": []},
    ]
    context = [
        {
            "disease_name": "Tinea",
            "treatment_summary": "topical antifungal treatment may be appropriate",
            "referral_warning": "seek care if extensive",
            "follow_up_questions": "Is it spreading?;Is it itchy?",
        }
    ]

    response = build_offline_response(ranked, context)

    assert response["response_mode"] == "offline"
    assert [item["disease_name"] for item in response["ranked_diseases"]] == ["Tinea"]
    assert response["ranked_diseases"][0]["confidence"] == "medium"
    assert response["follow_up_questions"] == ["Is it spreading?", "Is it itchy?"]


def test_offline_response_does_not_guess_without_matches():
    response = build_offline_response(
        [{"disease_name": "Tinea", "kg_score": 0, "matched_facts": []}],
        [],
    )

    assert response["ranked_diseases"] == []
    assert response["response_mode"] == "offline"
    assert response["follow_up_questions"]
