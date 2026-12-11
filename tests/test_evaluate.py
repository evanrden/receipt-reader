"""The CORD scorer: if it is wrong, every accuracy number in the README is wrong."""

import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "evaluate_cord", Path(__file__).resolve().parent.parent / "scripts" / "evaluate_cord.py")
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)


def cord(menu, total=None, sub_total=None):
    gt = {"menu": menu}
    if total is not None:
        gt["total"] = total
    if sub_total is not None:
        gt["sub_total"] = sub_total
    return ev.truth_from_cord(gt)


TRUTH = cord([{"nm": "REAL GANACHE", "cnt": "1", "price": "16,500"},
              {"nm": "EGG TART", "cnt": "2", "price": "26.000"}],
             total={"total_price": "Rp 42.500"}, sub_total={"tax_price": "0"})


def row(pred):
    return {"truth": TRUTH, "pred": pred, "seconds": 1.0}


PERFECT = {"items": [{"name": "Real Ganache", "quantity": 1, "total_price": 16500},
                     {"name": "EGG TART", "quantity": 2, "total_price": 26000}],
           "total": 42500, "tax": 0}


def test_cord_labels_are_parsed():
    assert TRUTH["items"][1] == {"name": "EGG TART", "quantity": 2.0, "total_price": 26000}
    assert TRUTH["total"] == 42500 and TRUTH["tax"] == 0 and TRUTH["subtotal"] is None


def test_a_perfect_reading_scores_full_marks():
    s = ev.score([row(PERFECT)])
    assert s["items"]["name_f1"] == 1 and s["items"]["strict_f1"] == 1
    assert s["fields"]["total"]["accuracy"] == 1 and s["fields"]["tax"]["accuracy"] == 1
    assert s["fields"]["subtotal"]["labelled"] == 0   # not labelled: not scored
    assert s["fully_right"] == 1


def test_a_wrong_price_counts_for_name_but_not_strict():
    pred = {**PERFECT, "items": [PERFECT["items"][0], {**PERFECT["items"][1], "total_price": 2600}]}
    s = ev.score([row(pred)])
    assert s["items"]["name_f1"] == 1
    assert s["items"]["strict_f1"] == 0.5
    assert s["fully_right"] == 0


def test_a_wrong_quantity_is_wrong_and_a_missing_quantity_of_two_too():
    wrong = {**PERFECT, "items": [PERFECT["items"][0], {**PERFECT["items"][1], "quantity": 3}]}
    missing = {**PERFECT, "items": [PERFECT["items"][0], {**PERFECT["items"][1], "quantity": None}]}
    assert ev.score([row(wrong)])["items"]["strict_f1"] == 0.5
    assert ev.score([row(missing)])["items"]["strict_f1"] == 0.5


def test_a_missing_quantity_of_one_is_fine():
    pred = {**PERFECT, "items": [{**PERFECT["items"][0], "quantity": None}, PERFECT["items"][1]]}
    assert ev.score([row(pred)])["items"]["strict_f1"] == 1


def test_an_extra_item_lowers_precision_and_breaks_fully_right():
    pred = {**PERFECT, "items": PERFECT["items"] + [{"name": "THANK YOU", "total_price": None}]}
    s = ev.score([row(pred)])
    assert s["items"]["predicted"] == 3
    assert round(s["items"]["strict_f1"], 3) == round(2 * (2 / 3) * 1 / (2 / 3 + 1), 3)
    assert s["fully_right"] == 0


def test_each_predicted_item_is_used_once():
    truth = cord([{"nm": "TEA", "price": "5,000"}, {"nm": "TEA", "price": "5,000"}])
    s = ev.score([{"truth": truth, "pred": {"items": [{"name": "TEA", "total_price": 5000}]}, "seconds": 1}])
    assert s["items"]["name_f1"] == 2 * 1 * 0.5 / 1.5


def test_a_failed_reading_counts_as_all_wrong():
    s = ev.score([row(PERFECT), {"truth": TRUTH, "pred": None, "seconds": None}])
    assert s["failed"] == 1
    assert s["fields"]["total"]["accuracy"] == 0.5
    assert s["fully_right"] == 0.5


def test_dissimilar_names_are_not_paired():
    pred = {**PERFECT, "items": [{"name": "CHICKEN WINGS", "total_price": 16500}]}
    assert ev.score([row(pred)])["items"]["name_f1"] == 0


def test_sub_items_read_as_their_own_lines_are_not_extras():
    gt = {"menu": [{"nm": "Dum Dum Thai Tea", "cnt": "1", "price": "19,000", "sub": {"nm": "Ice", "price": "1,000"}},
                   {"nm": "Seaweed Chicken", "cnt": "1", "price": "42,000",
                    "sub": [{"nm": "- Sedang"}, {"nm": "Extra Rice"}]}],
          "total": {"total_price": "62,000"}}
    truth = ev.truth_from_cord(gt)
    assert truth["sub_items"] == ["Ice", "- Sedang", "Extra Rice"]
    pred = [{"name": "Dum Dum Thai Tea", "total_price": 19000}, {"name": "Ice", "total_price": 1000},
            {"name": "Seaweed Chicken", "total_price": 42000}, {"name": "Sedang", "total_price": 0},
            {"name": "Mystery Cake", "total_price": 5000}]
    kept = [p["name"] for p in ev.real_predictions(truth, pred)]
    assert kept == ["Dum Dum Thai Tea", "Seaweed Chicken", "Mystery Cake"]   # a real extra stays an extra
