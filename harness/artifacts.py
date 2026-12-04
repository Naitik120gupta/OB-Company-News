from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any


def read_json(path: Path) -> Any:
    return json.loads(path.read_text())


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(handle, "w") as stream:
            json.dump(payload, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_cases(path: Path) -> list[dict[str, Any]]:
    """Read a question file: a JSON array, an object with cases/samples/items, or JSONL (one object per line).

    Rows without an `id` get one from their 1-based position (q001, q002, ...), so the public
    Hugging Face split, which has only `question` and `answer`, runs as published.
    """
    rows = _read_rows(path)
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise TypeError(f"{path}: question {index} is not a JSON object")
        if not str(row.get("id") or "").strip():
            row["id"] = f"q{index:03d}"
    ids = [str(row["id"]) for row in rows]
    duplicates = sorted({case_id for case_id in ids if ids.count(case_id) > 1})
    if duplicates:
        raise ValueError(f"{path}: duplicate question ids: {', '.join(duplicates)}")
    return rows


def _read_rows(path: Path) -> list[Any]:
    text = path.read_text()
    if path.suffix != ".jsonl":
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            payload = None  # not a single JSON document; try JSONL below
        if isinstance(payload, list):
            return payload
        if isinstance(payload, dict):
            for key in ("cases", "samples", "items"):
                if isinstance(payload.get(key), list):
                    return payload[key]
            raise ValueError("dataset must be a JSON array, an object containing cases/samples/items, or JSONL")
    rows = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as error:
            raise ValueError(f"{path}: line {number} is not valid JSON: {error.msg}") from error
    if not rows:
        raise ValueError(f"{path}: no questions found")
    return rows

