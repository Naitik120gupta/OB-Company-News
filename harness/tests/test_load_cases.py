import json

import pytest

from harness.artifacts import load_cases
from harness.models import Case

# Same shape as data/eval.jsonl in the public Hugging Face split: JSONL, `question` and `answer` only.
PUBLIC_ROWS = [
    {"question": "How much did MaxQ Medical raise in its latest funding round?", "answer": "$31.5 million"},
    {"question": "How much did Higgsfield raise in its latest funding round?", "answer": "$400 million"},
]


def _write_jsonl(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return path


def test_public_split_jsonl_loads_and_grades_on_its_answer(tmp_path):
    rows = load_cases(_write_jsonl(tmp_path / "eval.jsonl", PUBLIC_ROWS))
    cases = [Case.from_record(row) for row in rows]
    assert [case.id for case in cases] == ["q001", "q002"]
    assert cases[0].expected_answer == "$31.5 million"
    # Without a cell the judge's "every gold cell is present" rule would pass any answer.
    assert [cell.value for cell in cases[0].cells] == ["$31.5 million"]
    assert "answer" not in cases[0].metadata


def test_jsonl_without_jsonl_suffix_and_blank_lines(tmp_path):
    path = tmp_path / "eval.json"
    path.write_text(json.dumps(PUBLIC_ROWS[0]) + "\n\n" + json.dumps(PUBLIC_ROWS[1]) + "\n")
    assert [row["id"] for row in load_cases(path)] == ["q001", "q002"]


def test_json_array_and_cases_object_still_load(tmp_path):
    rows = [{"id": "a", "question": "Q?"}]
    (tmp_path / "array.json").write_text(json.dumps(rows))
    (tmp_path / "object.json").write_text(json.dumps({"cases": rows}))
    assert load_cases(tmp_path / "array.json") == rows
    assert load_cases(tmp_path / "object.json") == rows


def test_existing_ids_and_cells_are_kept(tmp_path):
    row = {"id": "x1", "question": "Who?", "expected_answer": "Ada Lovelace",
           "cells": [{"label": "person", "value": "Ada"}]}
    case = Case.from_record(load_cases(_write_jsonl(tmp_path / "eval.jsonl", [row]))[0])
    assert case.id == "x1"
    assert [(cell.label, cell.value) for cell in case.cells] == [("person", "Ada")]


def test_bad_line_and_duplicate_ids_are_reported(tmp_path):
    bad = tmp_path / "bad.jsonl"
    bad.write_text(json.dumps(PUBLIC_ROWS[0]) + "\n{not json\n")
    with pytest.raises(ValueError, match="line 2"):
        load_cases(bad)
    dup = _write_jsonl(tmp_path / "dup.jsonl", [{"id": "a", "question": "Q?"}, {"id": "a", "question": "R?"}])
    with pytest.raises(ValueError, match="duplicate question ids: a"):
        load_cases(dup)
