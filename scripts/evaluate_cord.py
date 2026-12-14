"""
Score an engine on CORD, a public set of labelled Indonesian receipts
(naver-clova-ix/cord-v2, CC BY 4.0).

    python scripts/evaluate_cord.py --engine ollama:qwen2.5vl:7b --split validation
    python scripts/evaluate_cord.py --engine ollama:qwen2.5vl:7b --split test --limit 100

Use the validation split to choose between models and prompts; report the test
split once, at the end, so the number isn't tuned to the photos it's quoted on.

Predictions are cached in results/<split>/<engine>.jsonl, so an interrupted
run continues where it stopped and the scoring can be redone without the AI.

What is scored
- totals: total, subtotal, tax, service charge. Exact match in whole Rupiah,
  only on receipts where the label has that field. A value the model invents
  for a field the receipt doesn't have isn't counted (CORD leaves many printed
  fields unlabelled, so it would punish correct readings).
- items: each labelled item is paired with the most similar predicted name
  (one-to-one, similarity >= 0.6). Name F1 counts pairs; strict F1 also needs
  the line price to match, and the quantity when the label has one.
- receipt fully right: every item strictly right, no extra items, and the total right.
- sub-items: CORD nests toppings, sizes and set contents ("- Sedang", "Ice",
  "PEARL (R)") inside their main item, while a reader lists them as their own
  lines. A predicted line that matches a labelled sub-item is neither a hit
  nor an extra item; it is left out of the item counts.
- Labels are read from the parquet file at scoring time, so a change here also
  rescores cached predictions (--score-only).
"""

import argparse
import json
import sys
from difflib import SequenceMatcher
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from receipt_reader.engines import make_engine, read_checked  # noqa: E402
from receipt_reader.interpret import interpret  # noqa: E402
from receipt_reader.money import parse_amount, parse_quantity  # noqa: E402
from receipt_reader.schema import ReceiptLines  # noqa: E402

TOTAL_FIELDS = {  # our field -> (CORD section, CORD key)
    "total": ("total", "total_price"),
    "subtotal": ("sub_total", "subtotal_price"),
    "tax": ("sub_total", "tax_price"),
    "service_charge": ("sub_total", "service_price"),
}
NAME_MATCH = 0.6


def truth_from_cord(gt: dict) -> dict:
    """CORD's label -> the same shape as our Receipt (amounts parsed)."""
    menu = gt.get("menu", [])
    menu = [menu] if isinstance(menu, dict) else menu
    items = [{
        "name": str(m.get("nm", "")).strip(),
        "quantity": parse_quantity(m.get("cnt")),
        "total_price": parse_amount(m.get("price")),
    } for m in menu if isinstance(m, dict) and m.get("nm")]
    subs = []
    for m in menu:
        sub = m.get("sub") if isinstance(m, dict) else None
        for s in [sub] if isinstance(sub, dict) else (sub or []):
            if isinstance(s, dict) and s.get("nm"):
                subs.append(str(s["nm"]).strip())
    out = {"items": items, "sub_items": subs}
    for field, (section, key) in TOTAL_FIELDS.items():
        value = gt.get(section, {}).get(key) if isinstance(gt.get(section), dict) else None
        out[field] = parse_amount(value) if value is not None else None
    return out


def norm(name: str) -> str:
    return " ".join(str(name).upper().split())


def pair_items(truth: list, pred: list) -> list[tuple[dict, dict]]:
    """Greedy one-to-one pairing by name similarity."""
    scored = sorted(
        ((SequenceMatcher(None, norm(t["name"]), norm(p.get("name", ""))).ratio(), i, j)
         for i, t in enumerate(truth) for j, p in enumerate(pred)),
        reverse=True,
    )
    used_t, used_p, pairs = set(), set(), []
    for score, i, j in scored:
        if score < NAME_MATCH:
            break
        if i not in used_t and j not in used_p:
            used_t.add(i)
            used_p.add(j)
            pairs.append((truth[i], pred[j]))
    return pairs


def real_predictions(truth: dict, pred_items: list) -> list:
    """Predicted items minus those that are a labelled sub-item read as its own line (see the docstring)."""
    subs = [norm(s) for s in truth.get("sub_items") or []]
    if not subs:
        return pred_items
    paired = {id(p) for _, p in pair_items(truth["items"], pred_items)}
    kept = []
    for p in pred_items:
        name = norm(p.get("name", "")).lstrip("-+ ")
        if id(p) not in paired and any(SequenceMatcher(None, s, name).ratio() >= NAME_MATCH for s in subs):
            continue
        kept.append(p)
    return kept


def item_strict_ok(t: dict, p: dict) -> bool:
    if t["total_price"] is not None and t["total_price"] != p.get("total_price"):
        return False
    if t["quantity"] is not None and p.get("quantity") is not None and abs(t["quantity"] - p["quantity"]) > 1e-6:
        return False
    if t["quantity"] is not None and t["quantity"] != 1 and p.get("quantity") is None:
        return False
    return True


def reinterpret(pred: dict) -> dict:
    """Apply the current interpret.py rules to a cached reading, so rule changes can be scored without the AI."""
    lines = ReceiptLines(**{k: pred.get(k) for k in ("merchant", "date", "invoice_number")},
                         items=pred.get("items") or [], summary_lines=pred.get("summary_lines") or [])
    return interpret(lines).model_dump()


def score(rows: list[dict]) -> dict:
    fields = {f: [0, 0] for f in TOTAL_FIELDS}   # [right, labelled]
    n_truth = n_pred = n_named = n_strict = 0
    fully_right = failed = 0
    seconds = []
    for row in rows:
        truth, pred = row["truth"], row.get("pred")
        if pred is None:
            failed += 1
            pred = {"items": []}
        else:
            seconds.append(row["seconds"])
            if pred.get("summary_lines"):      # readings from the "lines" approach
                pred = reinterpret(pred)
        for f in TOTAL_FIELDS:
            if truth[f] is not None:
                fields[f][1] += 1
                fields[f][0] += pred.get(f) == truth[f]
        pred_items = real_predictions(truth, pred.get("items") or [])
        pairs = pair_items(truth["items"], pred_items)
        strict = sum(item_strict_ok(t, p) for t, p in pairs)
        n_truth += len(truth["items"])
        n_pred += len(pred_items)
        n_named += len(pairs)
        n_strict += strict
        fully_right += (strict == len(truth["items"]) == len(pred_items)
                        and (truth["total"] is None or pred.get("total") == truth["total"]))

    def f1(hits):
        p = hits / n_pred if n_pred else 0
        r = hits / n_truth if n_truth else 0
        return 2 * p * r / (p + r) if p + r else 0

    seconds.sort()
    return {
        "receipts": len(rows),
        "failed": failed,
        "fields": {f: {"right": r, "labelled": n, "accuracy": r / n if n else None} for f, (r, n) in fields.items()},
        "items": {"labelled": n_truth, "predicted": n_pred, "name_f1": f1(n_named), "strict_f1": f1(n_strict)},
        "fully_right": fully_right / len(rows) if rows else 0,
        "median_seconds": seconds[len(seconds) // 2] if seconds else None,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--engine", default="ollama:qwen2.5vl:7b")
    ap.add_argument("--split", default="validation",
                    choices=["validation", "test", "train-0", "train-1", "train-2", "train-3"],
                    help="train-N: CORD's training files, used as fresh receipts for later rounds")
    ap.add_argument("--start", type=int, default=0, help="first receipt (train-0: 100 = the unused second half)")
    ap.add_argument("--limit", type=int, default=100)
    ap.add_argument("--score-only", action="store_true", help="don't call the AI, score the cached predictions")
    ap.add_argument("--tag", default="", help="name for this variant (prompt/approach), kept apart in results/")
    ap.add_argument("--second-look", action="store_true",
                    help="re-ask the model when the maths check fails (as the app does); keeps the first reading too")
    ap.add_argument("--first-only", action="store_true", help="score the first readings of a --second-look run")
    args = ap.parse_args()

    table = pq.read_table(ROOT / "data" / "cord" / f"{args.split}.parquet")
    stem = args.engine.replace(":", "_").replace("/", "_") + (f"__{args.tag}" if args.tag else "")
    cache = ROOT / "results" / args.split / (stem + ".jsonl")
    score_file = cache.with_suffix(f".from{args.start}.score.json" if args.start else ".score.json")
    cache.parent.mkdir(parents=True, exist_ok=True)
    done = {}
    if cache.exists():
        for line in cache.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            done[row["index"]] = row

    engine = None if args.score_only else make_engine(args.engine)
    first, n = args.start, min(args.start + args.limit, table.num_rows)
    with cache.open("a", encoding="utf-8") as out:
        for i in range(first, n):
            if i in done or engine is None:
                continue
            rec = table.slice(i, 1).to_pylist()[0]
            truth = truth_from_cord(json.loads(rec["ground_truth"])["gt_parse"])
            row = {"index": i, "truth": truth, "pred": None, "seconds": None, "error": None}
            try:
                if args.second_look:
                    reading = read_checked(engine, rec["image"]["bytes"])
                    initial = reading.first or reading.receipt
                    row["pred_first"] = initial.model_dump()
                else:
                    reading = engine.read(rec["image"]["bytes"])
                row.update(pred=reading.receipt.model_dump(), seconds=round(reading.seconds, 2))
            except Exception as e:   # a failed reading counts as all wrong, not as skipped
                row["error"] = f"{type(e).__name__}: {e}"[:300]
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            done[i] = row
            status = "error" if row["error"] else f"{row['seconds']}s"
            print(f"[{i + 1 - first}/{n - first}] receipt {i}: {status}", flush=True)

    rows = [done[i] for i in sorted(done) if first <= i < n]
    if args.first_only:
        rows = [{**r, "pred": r.get("pred_first", r["pred"])} for r in rows]
        score_file = score_file.with_name(score_file.name.replace(".score.json", ".first.score.json"))
    labels = table.column("ground_truth").to_pylist()
    for row in rows:      # current labelling rules, also for cached rows
        row["truth"] = truth_from_cord(json.loads(labels[row["index"]])["gt_parse"])
    result = score(rows)
    result.update(engine=args.engine, split=args.split, tag=args.tag, start=first)
    score_file.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
