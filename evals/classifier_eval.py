"""Evaluate rule-only filing classification against labeled filing content, independent of the live database."""
from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path

from finn.feed.classify import TYPES, rule_classify
from finn.feed.score import TYPE_WEIGHTS

ROOT = Path(__file__).resolve().parent


def run(labels: Path) -> dict:
    rows = list(csv.DictReader(labels.open(encoding="utf-8", newline="")))
    matrix = Counter()
    predictions = []
    for row in rows:
        predicted = rule_classify(row.get("category"), row.get("subcategory"), row.get("subject"),
                                  row.get("summary")) or "other"
        truth = row["true_type"]
        matrix[truth, predicted] += 1
        material = row.get("material", "").strip().lower() == "yes"
        priority = TYPE_WEIGHTS.get(predicted, 0.3) >= 0.7
        predictions.append({"filing_id": row["filing_id"], "symbol": row["symbol"], "truth": truth,
                            "predicted": predicted, "material": material, "priority": priority,
                            "subject": row["subject"]})

    correct = sum(matrix[label, label] for label in TYPES)
    material = [row for row in predictions if row["material"]]
    priority = [row for row in predictions if row["priority"]]
    material_recall = sum(row["priority"] for row in material) / len(material) if material else None
    priority_precision = sum(row["material"] for row in priority) / len(priority) if priority else None
    macro_f1 = []
    for label in TYPES:
        tp = matrix[label, label]
        support = sum(matrix[label, predicted] for predicted in TYPES)
        predicted_count = sum(matrix[truth, label] for truth in TYPES)
        if support:
            precision = tp / predicted_count if predicted_count else 0
            recall = tp / support
            macro_f1.append(2 * precision * recall / (precision + recall) if precision + recall else 0)
    return {"n": len(rows), "accuracy": round(correct / len(rows), 4),
            "macro_f1": round(sum(macro_f1) / len(macro_f1), 4) if macro_f1 else None,
            "material_recall_at_priority": round(material_recall, 4) if material_recall is not None else None,
            "priority_material_precision": round(priority_precision, 4) if priority_precision is not None else None,
            "errors": [row for row in predictions if row["truth"] != row["predicted"]],
            "confusion": {f"{truth} -> {predicted}": count for (truth, predicted), count in matrix.items()
                          if truth != predicted}}


def main() -> int:
    results = {name: run(ROOT / filename) for name, filename in (
        ("tuning", "filings_labeled.csv"), ("holdout", "filings_holdout.csv"))}
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
