# Content pipeline

## Inputs

The packaged bank combines two sources:

- `data/curated_questions.jsonl`: original questions written against the April 17, 2026 skills outline and current Microsoft Learn documentation.
- `data/imported_questions.jsonl`: 608 normalized records extracted from the supplied 693-page PDF.

The source PDF is not required at runtime and is not stored in the Git repository.

## Re-extraction

Install development requirements and run:

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
python tools/import_pdf.py '/path/to/AZURE -104.pdf' \
  --output data/imported_questions.jsonl
python tools/validate_bank.py \
  data/curated_questions.jsonl \
  data/imported_questions.jsonl
```

## Heuristics

The importer:

- uses question title coordinates to reconstruct questions that cross page boundaries;
- extracts options, answer letters, explanations, references, and source pages;
- classifies the five official AZ-104 domains by keyword scores;
- detects single-choice, multiple-choice, true/false, hotspot, and drag/drop formats;
- flags terms such as Azure AD, AzureRm, retired MFA providers, Microsoft Monitoring Agent, and classic deployment models;
- marks questions that depend on tables, exhibits, or images;
- calculates a normalized fingerprint for duplicate detection.

## Review policy

Automated parsing cannot guarantee correctness. A question moves to `curated` only after:

1. the prompt is complete;
2. every answer option is machine-readable;
3. the correct answer is verified against current Microsoft documentation;
4. obsolete names are updated without changing the technical meaning;
5. the explanation is concise and technically accurate;
6. at least one current Microsoft Learn reference is attached.

## Adding a current question

Each JSONL line must include:

```json
{
  "source_id": "current-2026-999",
  "prompt": "Question text",
  "options": [{"key": "A", "text": "Option"}],
  "correct_answers": ["A"],
  "answer_text": "A",
  "explanation": "Rationale",
  "references": ["https://learn.microsoft.com/..."],
  "question_type": "single",
  "domain": "networking",
  "topic": "Topic",
  "status": "curated",
  "stale_flags": [],
  "requires_visual": false,
  "source_pages": [],
  "image_paths": [],
  "enabled": true,
  "fingerprint": "stable-value"
}
```

Run validation before committing. The application performs an idempotent upsert at startup.
