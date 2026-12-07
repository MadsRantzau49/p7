"""Compare the hand labels with the system's clusters (route-difference experiment).

For every pair of labelled traversals from the same area pair:
  same label and same cluster      -> correct merge   (TP)
  different label, same cluster    -> wrong merge     (FP, a real route difference was lost)
  same label, different cluster    -> wrong split     (FN, one route was split)
  different label and cluster      -> correct split   (TN)
Precision = TP / (TP + FP): when the system groups two traversals, how often they share a label.
Recall    = TP / (TP + FN): when two traversals share a label, how often the system groups them.

Run from the repository root after labelling:
    venv/bin/python experiments/route_labelling/score.py [path/to/labels.csv]
"""

import csv
import json
import sys
from itertools import combinations
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "output"
EXCLUDED = {"", "Unclear"}


def ratio(numerator, denominator):
    return "-" if denominator == 0 else f"{100 * numerator / denominator:.1f}%"


def count_pairs(ids, labels, hidden, epsilon):
    tp = fp = fn = tn = 0
    for first, second in combinations(ids, 2):
        same_label = labels[first] == labels[second]
        same_cluster = hidden[first]["clusters"][epsilon] == hidden[second]["clusters"][epsilon]
        if same_label and same_cluster:
            tp += 1
        elif same_cluster:
            fp += 1
        elif same_label:
            fn += 1
        else:
            tn += 1
    return tp, fp, fn, tn


def main():
    labels_path = Path(sys.argv[1]) if len(sys.argv) > 1 else OUT / "labels.csv"
    hidden = json.loads((OUT / "hidden_clusters.json").read_text(encoding="utf-8"))
    with labels_path.open(newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))

    labels = {row["id"]: row["bridge"].strip() for row in rows}
    epsilons = list(next(iter(hidden.values()))["clusters"])
    lines = [f"Labels from {labels_path}", ""]

    groups = {}
    for label_id, item in hidden.items():
        groups.setdefault(item["areas"], []).append(label_id)

    for areas, ids in groups.items():
        used = [i for i in ids if labels.get(i, "") not in EXCLUDED]
        missing = [i for i in ids if labels.get(i, "") == ""]
        unclear = [i for i in ids if labels.get(i, "") == "Unclear"]
        distribution = {}
        for i in used:
            distribution[labels[i]] = distribution.get(labels[i], 0) + 1
        lines.append(f"## {areas} areas: {len(used)} labelled traversals used "
                     f"({len(unclear)} unclear, {len(missing)} not labelled)")
        lines.append("Labels: " + ", ".join(f"{k} {v}" for k, v in sorted(distribution.items())))
        lines.append("")
        lines.append("| eps (m) | correct merge | wrong merge | wrong split | correct split | precision | recall "
                     "| clusters among sample |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for epsilon in epsilons:
            tp, fp, fn, tn = count_pairs(used, labels, hidden, epsilon)
            clusters = len({hidden[i]["clusters"][epsilon] for i in used})
            lines.append(f"| {epsilon} | {tp} | {fp} | {fn} | {tn} | {ratio(tp, tp + fp)} | {ratio(tp, tp + fn)} "
                         f"| {clusters} |")
        lines.append("")
        lines.append("Clusters per label (how many clusters each bridge is split into):")
        for epsilon in epsilons:
            parts = []
            for label in sorted(distribution):
                members = [i for i in used if labels[i] == label]
                parts.append(f"{label} {len({hidden[i]['clusters'][epsilon] for i in members})}")
            lines.append(f"- eps {epsilon} m: " + ", ".join(parts))
        lines.append("")

    text = "\n".join(lines)
    (OUT / "results.md").write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
