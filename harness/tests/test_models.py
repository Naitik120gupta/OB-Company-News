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


def test_case_accepted_answers_bare_string_blanks_and_gold_block():
    # A bare string is one answer, not a list of characters.
    assert Case.from_record({"id": "a", "question": "Q?", "accepted_answers": "GefCo"}).accepted_answers == ["GefCo"]
    assert Case.from_record({"id": "b", "question": "Q?",
                             "accepted_answers": ["US$100,000", " ", ""]}).accepted_answers == ["US$100,000"]
    assert Case.from_record({"id": "c", "question": "Q?",
                             "gold": {"accepted_answers": ["RM409,100"]}}).accepted_answers == ["RM409,100"]
    # The same rule applies when a Case is built directly, as `evaluate` does from a stored cell.
    assert Case(id="d", question="Q?", accepted_answers="Oct. 1").accepted_answers == ["Oct. 1"]
