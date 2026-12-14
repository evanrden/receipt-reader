"""
Does the maths check catch the AI's mistakes? Uses cached predictions from
evaluate_cord.py, so it needs no GPU.

    python scripts/check_flags.py results/validation/ollama_qwen2.5vl_7b__v2-lines.jsonl

A receipt counts as "wrong" when the total is wrong, a labelled item is
missing, an extra item was read, or an item's line price is missing or wrong.
The question is how many wrong receipts get flagged for review (caught), and how many right ones are flagged needlessly.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pyarrow.parquet as pq  # noqa: E402
from evaluate_cord import ROOT, pair_items, real_predictions, reinterpret, truth_from_cord  # noqa: E402

from receipt_reader.checks import check  # noqa: E402
from receipt_reader.schema import Receipt  # noqa: E402


def is_wrong(truth: dict, pred: dict) -> bool:
    """Total wrong, or a labelled item missing (by name) or with the wrong line price."""
    if truth.get("total") is not None and truth["total"] != pred.get("total"):
        return True
    truth_items = [t for t in truth.get("items") or [] if (t.get("total_price") or 0) >= 0]  # CORD lists some
    pred_items = real_predictions(truth, pred.get("items") or [])                           # discounts as items
    pairs = pair_items(truth_items, pred_items)
    if len(pairs) < len(truth_items) or len(pred_items) > len(truth.get("items") or []):
        return True     # an item missed, or an extra one read (a payment line, a duplicate)
    return any(t.get("total_price") is not None and p.get("total_price") != t["total_price"] for t, p in pairs)


def main(path: str):
    rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    rows = [r for r in rows if r.get("pred")]
    split = Path(path).parent.name
    labels = pq.read_table(ROOT / "data" / "cord" / f"{split}.parquet", columns=["ground_truth"]).column(0).to_pylist()
    for r in rows:
        r["truth"] = truth_from_cord(json.loads(labels[r["index"]])["gt_parse"])
        if FIRST:
            r["pred"] = r.get("pred_first", r["pred"])
        if r["pred"].get("summary_lines"):
            r["pred"] = reinterpret(r["pred"])     # current rules, as evaluate_cord.py scores them
    caught = missed = false_alarm = quiet_right = 0
    for r in rows:
        flagged = bool(check(Receipt(**r["pred"])))
        wrong = is_wrong(r["truth"], r["pred"])
        if wrong and flagged:
            caught += 1
        elif wrong:
            missed += 1
        elif flagged:
            false_alarm += 1
        else:
            quiet_right += 1

    n = len(rows)
    wrong = caught + missed
    print(f"{n} receipts: {wrong} read wrong, {n - wrong} right")
    print(f"  flagged for review: {caught + false_alarm} ({(caught + false_alarm) / n:.0%})")
    print(f"  wrong receipts caught: {caught} of {wrong} ({caught / max(wrong, 1):.0%})")
    print(f"  right receipts flagged needlessly: {false_alarm} of {n - wrong}")
    print(f"  not flagged and right: {quiet_right} of {quiet_right + missed} "
          f"({quiet_right / max(quiet_right + missed, 1):.0%})  <- how far an unflagged receipt can be trusted")


FIRST = "--first" in sys.argv     # score the first readings of a --second-look run

if __name__ == "__main__":
    main(sys.argv[1])
