# Intelligent Document Processing

Upload an invoice (PDF, scan or phone photo). The app reads it, pulls out the fields, checks them with fixed rules, and sends
anything doubtful to a person before it can be exported.

```
invoice_wrong_total.pdf
  → Invoice KPW-1043 from Konkan Packaging Works to Nandi Foods Pvt Ltd, dated 03 Mar 2025, for ₹50,604.80 including ₹5,314.80 GST
  ✕ Sub total + tax = grand total: ₹44,290 + tax ₹5,314.80 = ₹49,604.80; the invoice says ₹50,604.80, ₹1,000 more.
  → Needs review
```

## How it works

1. **Read.** PDFs with a text layer are read directly with `pdfplumber`: exact text, no AI. Scans, photos and image-only PDFs are
   transcribed by the model (Gemini reads images and PDFs directly), and the page says the text was read by AI.
2. **Classify and extract.** The model sorts the document (invoice, purchase order, receipt, credit note, other) and returns the
   invoice fields as JSON, each with the line it came from: invoice number, invoice and due date, seller, buyer, both GSTINs,
   taxable value, CGST, SGST, IGST, grand total, and line items. Without a key, or if the model fails, fixed rules (regular
   expressions in `app/extract.py`) do the same job for text PDFs.
3. **Ground.** Every value is looked for in the document's text (numbers as numbers, dates in any common format). A value that
   isn't there is marked **Not in document**: the model may have misread or invented it.
4. **Check** (`app/checks.py`, no AI). Each check passes, warns or fails, and says why in plain words:
   - required fields present; every value found in the document;
   - each line: quantity × rate = amount; lines add up to the sub total; sub total + tax = grand total (₹1 rounding allowed);
   - CGST + SGST or IGST, not both; CGST equals SGST; tax is a GST slab (0, 0.25, 3, 5, 12, 18, 28%);
   - both GSTINs valid: format, state code, and the mod-36 check character (`app/gstin.py`);
   - tax type fits where seller and buyer are (same state → CGST + SGST, different states → IGST);
   - invoice date not in the future; due date on or after the invoice date;
   - same seller and invoice number not already uploaded.
5. **Review.** Documents with a failed check go to **Needs review**. The reviewer sees the document beside the fields; failed
   fields are highlighted, and each field shows where it came from (AI, rules, or "You"). Saving runs every check again. A
   document with failed checks can still be approved after a confirmation, and the export records that it was.
6. **Export.** Approved invoices download as a CSV (cells that would run as spreadsheet formulas are neutralised).

The model only proposes values. It never approves anything, and nothing it proposes is used without the checks.

## Run it

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env      # then add GEMINI_API_KEY=... (optional)
.venv\Scripts\python -m app.llm     # tests the key without printing it
.venv\Scripts\uvicorn app.main:app --reload --port 8020
```

Open http://localhost:8020. API docs are at `/api/docs`.

Without a key everything works for text PDFs; scans and photos then need the fields typed in. The default model is
`gemini-3.5-flash-lite`; set `LLM_MODEL` to change it, or use `OPENAI_API_KEY` (and `OPENAI_BASE_URL`) for an OpenAI-compatible
API, which can read images but not PDFs.

## Try it

The **Or try a made-up sample** list loads five documents from `samples/` (all invented; regenerate with
`python samples/make_samples.py`):

| File | What it shows |
|---|---|
| `invoice_clean.pdf` | Everything adds up: ready to approve |
| `invoice_wrong_total.pdf` | Grand total is ₹1,000 more than sub total + IGST |
| `invoice_bad_gstin.pdf` | Buyer GSTIN has a wrong check character; due date is before the invoice date |
| `invoice_scanned.png` | Tilted, blurred image with no text layer: needs the AI to read it |
| `purchase_order.pdf` | Classified as a purchase order, not read as an invoice |

## Privacy and limits

- Each browser gets a random workspace id; documents are only listed, shown and exported within it.
- Files and their data are deleted after 24 hours (`DOC_TTL_HOURS`), or when the user deletes them.
- With a key, the document's text (and for scans, the image) is sent to the model. On a free Gemini key Google may use it to
  improve its models, so use a paid key for real invoices. The page says this before upload.
- PDF, PNG, JPG or WEBP; up to 10 MB and 5 pages; up to 6 uploads a minute per address (`UPLOADS_PER_MINUTE`).
- Only invoices are read field by field. Other types are classified and kept for a person to look at.

## Layout

```
app/
  reader.py    file type check, PDF text, AI transcription of scans
  extract.py   classification, AI and rule-based extraction, grounding
  checks.py    arithmetic, GST and date checks
  gstin.py     GSTIN format and check character
  store.py     SQLite storage, review status, edits, approval, CSV export, expiry
  llm.py       Gemini / OpenAI-compatible calls; keys only from the environment
  main.py      FastAPI routes
static/        the web page (plain HTML, CSS, JS)
samples/       made-up documents and the script that makes them
tests/         49 tests; the model is never called (no key, or a fake model)
```

```powershell
.venv\Scripts\python -m pytest -q
```
