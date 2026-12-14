# Receipt Reader

Turns photos and PDFs of Indonesian receipts and invoices into a checked Excel sheet. A vision AI
reads each receipt; the code then checks the reading against the receipt's own arithmetic and
marks anything that doesn't add up for a person to look at.

![The list of receipts](docs/list.png)

**On receipts it had never seen** ([CORD](https://huggingface.co/datasets/naver-clova-ix/cord-v2)):
85% read fully right on the test set, then 89%, 86% and 81% on three later batches of 100 fresh
receipts; totals right on 95–97%. The maths check sends about 15–20% of receipts for review, and
91–98% of the ones it passes are fully right. Details below.

The AI runs **on your own computer** by default (Qwen2.5-VL through Ollama), so receipts never
leave it. Google Gemini can be switched on instead.

## Why the maths check

A vision model can misread one digit and still sound sure of itself. Every receipt already
contains the arithmetic to catch that, so every reading is checked:

| Check | Example of what it catches |
|---|---|
| quantity × unit price = line total | `2 × Rp 18.000`, but the line says `Rp 38.000` |
| items add up to the subtotal | an item missed, or read twice |
| subtotal − discount + service + tax = total | a digit misread in the tax or the total |
| paid − total = change | |
| every item has a price | an item read without its amount |

Indonesian receipts have habits the check has to know: prices that already include tax, item
discounts printed above the subtotal, change printed as `-4,500`, totals rounded to Rp 100
("Pembulatan"), and labels like **PB1** or **P.Resto 10%** (restaurant tax), **Tunai** (cash)
and **Kembali** (change). The AI only copies each line with its label; small rules in
[`interpret.py`](receipt_reader/interpret.py) decide what a label means. Asked to fill in "tax"
itself, the model left it empty on half the receipts, because it didn't know PB1 is a tax.

![Reviewing a receipt: a wrong line total is caught while typing](docs/review.png)

## How well it reads

Measured on [CORD](https://huggingface.co/datasets/naver-clova-ix/cord-v2), 1,000 labelled
receipts from Indonesian shops and restaurants (CC BY 4.0). Model choices and rules were tuned
on its **validation** set; the **test** set is kept apart for one final measurement.

Qwen2.5-VL 7B on 100 validation receipts, three versions of the approach:

| | 1. AI fills in the totals | 2. AI copies lines, rules interpret them | 3. + asked for the quantity |
|---|---|---|---|
| Total read correctly | 83% | 98% | 98% |
| Tax read correctly | 45% | 98% | 98% |
| Service charge | 85% | 92% | 100% |
| Item names found (F1) | 0.97 | 0.98 | 0.98 |
| Item lines right, name, quantity and price (F1) | 0.91 | 0.90 | 0.95 |
| Whole receipt right (every item and the total) | 72% | 80% | 88% |

Version 2 fixed the totals but first cost some item accuracy: most lost lines had the right price
but no quantity, because the model wrote it into the name ("2 KOL GORENG"). A rule that takes a
count off the front of a name helped, and one line in the prompt asking for the quantity in its
own field helped more.

And how much the maths check helps (version 3, same receipts):

- it flags **15%** of receipts for review;
- it catches **9 of the 10** receipts that were read wrong;
- **99%** of the receipts it doesn't flag (84 of 85) are fully right.

These numbers are flattering, because the rules and the prompt were written while looking at
these receipts.

### Which local model

Newer isn't better here. On the same 100 receipts, with the rules and prompt of version 2:

| | Qwen2.5-VL 7B | Qwen3-VL 8B |
|---|---|---|
| Total / tax read correctly | 98% / 98% | 97% / 96% |
| Item lines right (F1) | 0.90 | 0.84 |
| Whole receipt right | 80% | 72% |
| Correct receipts flagged needlessly | 5 | 11 |
| Median seconds per receipt (RTX 4090 laptop) | 3.5 | 5.4 |

Qwen3-VL reads the prices as well but usually leaves out the quantity. Qwen2.5-VL is the
default; both can be picked in the app.

### The final score, on receipts never looked at

Version 3 with Qwen2.5-VL, run once on the 100 receipts of CORD's test set, which no rule or prompt
was written against:

| | Validation (tuned on) | **Test (untouched)** |
|---|---|---|
| Total read correctly | 98% | **90%** (85 of 95) |
| Subtotal / tax / service | 87% / 98% / 100% | **85% / 88% / 83%** |
| Item names found (F1) | 0.98 | **0.99** |
| Item lines right (F1) | 0.95 | **0.91** |
| Whole receipt right | 88% | **85%** |
| Flagged for review | 15% | **21%** |
| Wrong receipts caught by the check | 9 of 10 | **10 of 15** |
| Unflagged receipts that are right | 99% | **94%** |
| Median seconds per receipt | 3.6 | 3.7 |

Items held up; the totals dropped. Of the 10 wrong totals, 7 were read correctly by the model but
missed by the label rules, which had never met these spellings: "TL", "Totals", "DU" (amount due),
"TOTAL (2 item)" taken for an item count, and a category line "Ttl Minuman" after the real total.
The other 3 were the model's own misreads: one digit (caught by the check), and two totals with
an extra zero or "365000.00" read as 36,500,000 (consistent with the other lines, so the check
can't see it).

The rules are not changed to fit these receipts: that would turn the test set into another
validation set.

### Second round, on fresh receipts

The label rules were then extended (TL, Totals, DU; category totals such as "Ttl Minuman"; notes in
brackets, as in "TOTAL (2 item)"), and the prompt now says that ".00" at the end is cents. This was
scored on 100 receipts from CORD's training set that nothing had been tuned on (`--split train-0`):

| | Test set, version 3 | **Fresh receipts, version 4** |
|---|---|---|
| Total read correctly | 90% | **97%** (95 of 98) |
| Subtotal / tax / service | 85% / 88% / 83% | **82% / 89% / 93%** |
| Item lines right (F1) | 0.91 | **0.96** |
| Whole receipt right | 85% | **89%** |
| Flagged for review | 21% | **15%** |
| Wrong receipts caught by the check | 10 of 15 | **7 of 9** |
| Unflagged receipts that are right | 94% | **98%** |

These are different receipts, so the two columns aren't an exact before and after; with 100
receipts each number can move several points by chance. Subtotal is now the weakest field.

### Third round: the subtotal

Most missed subtotals had been read correctly by the model, but were printed under another name:
"NET SALES", "DPP" (the tax base), "HARGA JUAL", a "TOTAL" followed by tax and a "GRAND TOTAL", or
the amount on an "ITEMS" line. Rules for these were written from the receipts already used, then
scored once on the other 100 receipts of the same file (`--split train-0 --start 100`):

| | Fresh receipts, version 4 | **Next 100 fresh, version 5** (`v4.from100` readings, rescored) |
|---|---|---|
| Subtotal | 82% | **93%** (65 of 70) |
| Total / tax | 97% / 89% | **96% / 95%** |
| Service charge | 93% (of 14) | **67%** (6 of 9) |
| Item lines right (F1) | 0.96 | **0.92** |
| Whole receipt right | 89% | **86%** |
| Flagged for review | 15% | **20%** |
| Wrong receipts caught by the check | 7 of 9 | **8 of 12** |
| Unflagged receipts that are right | 98% | **95%** |

The subtotal fix held up on new receipts. The whole-receipt score went down 3 points; with a
different 100 receipts, that is within chance, and the drop is in items and service charge, which
this round didn't touch.

### Fourth round: asking the model to look again (didn't work)

When the maths check fails, the app can show the model its own reading and the exact problem
("Items add up to Rp 115.453, but the subtotal implies Rp 216.361") and ask it to read the receipt
again; the new reading is kept only if it has fewer problems. Tried on 100 receipts from CORD's
second training file (`--split train-1 --second-look`), none used before:

| | **100 new receipts, version 5** |
|---|---|
| Total / subtotal / tax | 95% / 92% / 96% |
| Item lines right (F1) | 0.87 |
| Whole receipt right | 81% |
| Flagged for review | 18% |
| Wrong receipts caught by the check | 11 of 18 |
| Unflagged receipts that are right | 91% |
| Second readings that were better | **0 of 18** |

Qwen2.5-VL 7B gave back the same reading every time it was asked to look again, so the second
look only doubled the time of a flagged receipt. It is off by default and can be switched on with
`RECEIPT_SECOND_LOOK=1`, for a model that does correct itself.

This batch was also harder: 81% fully right against 86–89% before. The 18 wrong receipts have
mixed causes: an item's quantity or price wrong (10), an item missed, usually one (7), a wrong
total (5), and an extra line read as an item (5); some receipts have several. No single fix
covers most of them.

`scripts/evaluate_cord.py` produces the scores and `scripts/check_flags.py` the review numbers.
Each table shows the scores as they were at that round. Scoring the saved readings again
(`--score-only`) always uses the current rules, so the `.score.json` files in `results/` show the
later, higher numbers for receipts that were already used to write those rules.
Readings are cached in `results/`, so rule changes can be re-scored without running the AI.

## Use it

You need Python 3.10+ and [Ollama](https://ollama.com) with a vision model:

```bash
ollama pull qwen2.5vl:7b
```

Then double-click **`run.bat`** (it installs what it needs the first time), or:

```bash
pip install -r requirements.txt
python -m receipt_reader          # opens http://127.0.0.1:8000
```

1. Drop photos (JPG, PNG, WebP, iPhone HEIC) or PDFs on the page. Each is read in the background.
2. Open a receipt marked **Check**: the photo is next to the reading, the problem is highlighted,
   and the check reruns as you correct it.
3. **Download Excel**: a sheet of receipts (with a total row and the check result) and a sheet
   of items. Amounts are real numbers, so SUM and pivot tables work.

For Gemini instead of the local model, put a free key from
[aistudio.google.com/apikey](https://aistudio.google.com/apikey) in `.env` (see `.env.example`)
and choose it at the top of the page. The receipt image is then sent to Google.

## How it's built

```
receipt_reader/
  engines.py     the AI: Ollama or Gemini, forced to answer in a JSON schema
  interpret.py   what a copied label means (PB1 = tax, Kembali = change, ...)
  checks.py      the maths check
  money.py       "45.500", "45,500", "Rp. 35.000", "(2,000)" -> whole Rupiah
  files.py       uploads: type from the first bytes, HEIC, PDF pages, size limits
  store.py       SQLite
  worker.py      reads one receipt at a time in the background
  web.py         FastAPI app; pages in templates/ and static/
  export.py      Excel
scripts/         CORD scoring
tests/           pytest (177 tests)
```

Things handled on purpose:

- **Text printed on a receipt is untrusted.** It reaches the page only through `textContent`,
  and the Excel export stores it as text, so a line like `=HYPERLINK(...)` can't become a
  formula.
- Files are recognised by their contents, not their name; over 20 MB or 50 megapixels is
  refused; the same file twice is refused by the database itself, so two uploads at once can't
  both get in. A different photo with the same date and total is flagged as a possible duplicate.
- A PDF's first 5 pages are read together as one document; longer files say so.
- The app listens on 127.0.0.1 only.

```bash
pip install -r requirements-dev.txt
pytest
ruff check .
```

## Data

Accuracy is measured on CORD: Seunghyun Park, Seung Shin, Bado Lee, Junyeop Lee, Jaeheung Surh,
Minjoon Seo and Hwalsuk Lee, ["CORD: A Consolidated Receipt Dataset for Post-OCR
Parsing"](https://openreview.net/forum?id=SJl3z659UH), Document Intelligence Workshop at NeurIPS
2019. Version 2 from [naver-clova-ix/cord-v2](https://huggingface.co/datasets/naver-clova-ix/cord-v2),
licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The receipt in the screenshots
is from CORD.

`results/` holds this project's readings of CORD receipts next to CORD's labels for them (the
`truth` field), so the scores can be checked without running the AI. To score them yourself,
download the parquet files into `data/cord/` as `validation.parquet`, `test.parquet` and
`train-0.parquet` ... `train-3.parquet`, then run
`python scripts/evaluate_cord.py --split validation --tag v3-qty --score-only`.
