from harness.models import Case


def test_case_accepts_legacy_gold_shape():
    case = Case.from_record({
        "id": "one", "question": "What happened?", "recipe": "hires",
        "gold": {"domain": "example.com", "primary_url": "https://example.com/news",
                 "cells": [{"label": "person", "value": "Ada"}]},
        "ground_truth": "Ada was hired",
    })
    assert case.company_domain == "example.com"
    assert case.pattern == "hires"
    assert case.cells[0].value == "Ada"



def test_case_reads_optional_accepted_answers():
    case = Case.from_record({"id": "two", "question": "When?", "expected_answer": "August 2026",
                             "accepted_answers": ["August 2026", "August"]})
    assert case.accepted_answers == ["August 2026", "August"]
    assert "accepted_answers" not in case.metadata
    assert Case.from_record({"id": "three", "question": "Who?"}).accepted_answers == []
