# data

No question files are committed to this folder.

## Public vs. held-out evaluation sets

- **Public split:** Published on Hugging Face at [`openbenchmarks/OB-News-Websearch`](https://huggingface.co/datasets/openbenchmarks/OB-News-Websearch).
- **Held-out split (private):** The evaluation set used for the published leaderboard stays private so tools cannot train on it. Pass your own dataset file with `python -m harness run --dataset <path>`.

## Files and schema

A JSON array, or a JSON object with the array under `cases`, `samples`, or `items`.

Required fields per question:

| Field | Type | Description |
|---|---|---|
| `id` | string | Unique question identifier. |
| `question` | string | Exact question sent to web search tools. |

Ground-truth fields used by `judge/`:

| Field | Type | Description |
|---|---|---|
| `expected_answer` | string | Expected answer in plain text. |
| `cells` | array | Required facts that must all appear for an answer to count as correct. |
| `ground_truth_url` | string | Source URL containing the verified answer. |
| `accepted_answers` | array | Optional. Other forms of the same fact the judge also accepts (for example `"August"` for `"August 2026"`). |

Optional fields, kept on each result for analysis:

| Field | Type | Description |
|---|---|---|
| `company_domain` | string | Target company domain. |
| `pattern` | string | Event category (for example, `hires` or `acquires`). |

Legacy field names (`ground_truth`, `recipe`, `gold.cells`, `gold.domain`, `gold.primary_url`) are also accepted.
