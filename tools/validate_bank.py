from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

DOMAINS = {"identities_governance", "storage", "compute", "networking", "monitoring_backup"}
TYPES = {"single", "multiple", "true_false", "hotspot", "drag_drop"}
STATUSES = {"curated", "candidate", "needs_review", "legacy"}


def validate(path: Path) -> tuple[int, list[str], Counter[str]]:
    errors: list[str] = []
    stats: Counter[str] = Counter()
    seen_ids: set[str] = set()
    seen_fingerprints: set[str] = set()
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            item = json.loads(line)
            source_id = str(item.get("source_id", ""))
            if not source_id or source_id in seen_ids:
                errors.append(f"{path}:{line_number}: missing or duplicate source_id")
            seen_ids.add(source_id)
            fingerprint = str(item.get("fingerprint", ""))
            if fingerprint and fingerprint in seen_fingerprints:
                stats["duplicate_fingerprint"] += 1
            seen_fingerprints.add(fingerprint)
            if item.get("domain") not in DOMAINS:
                errors.append(f"{path}:{line_number}: invalid domain")
            if item.get("question_type") not in TYPES:
                errors.append(f"{path}:{line_number}: invalid question_type")
            if item.get("status") not in STATUSES:
                errors.append(f"{path}:{line_number}: invalid status")
            option_keys = {option.get("key") for option in item.get("options", [])}
            for answer in item.get("correct_answers", []):
                if answer not in option_keys:
                    errors.append(f"{path}:{line_number}: answer {answer!r} is not an option")
            if item.get("status") in {"curated", "candidate"} and not item.get("correct_answers"):
                errors.append(
                    f"{path}:{line_number}: enabled status without a machine-grade answer"
                )
            stats[f"domain:{item.get('domain')}"] += 1
            stats[f"status:{item.get('status')}"] += 1
            stats[f"type:{item.get('question_type')}"] += 1
    return len(seen_ids), errors, stats


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs="+", type=Path)
    args = parser.parse_args()
    all_errors: list[str] = []
    for path in args.paths:
        count, errors, stats = validate(path)
        print(f"{path}: {count} questions")
        for key, value in sorted(stats.items()):
            print(f"  {key}: {value}")
        all_errors.extend(errors)
    if all_errors:
        print("\nValidation errors:")
        print("\n".join(all_errors))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
