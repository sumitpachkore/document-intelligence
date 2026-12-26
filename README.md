# Intelligent Document Processing

[![tests](https://github.com/sumitpachkore/document-intelligence/actions/workflows/tests.yml/badge.svg)](https://github.com/sumitpachkore/document-intelligence/actions/workflows/tests.yml)

[![Watch the 40-second demo](docs/demo.jpg)](https://black-signal-portfolio.vercel.app/work/document-intelligence-demo.mp4)

**[Watch the 40-second demo](https://black-signal-portfolio.vercel.app/work/document-intelligence-demo.mp4)** (no sound, captions on screen). It reads five sample files, catches an invoice total that is ₹1,000 too high, and a person approves the one that passes. Waiting for the AI is sped up. [Case study](https://black-signal-portfolio.vercel.app/work/document-intelligence)

Invoice checking for small-business accountants. Upload GST invoices as PDFs, scans or phone photos. The app fills in the
fields, checks them with fixed rules, and sets aside anything that doesn't add up. Everything else can be approved in one click
and exported to a CSV for the accounts software.

```
invoice_wrong_total.pdf
  → Invoice KPW-1043 from Konkan Packaging Works to Nandi Foods Pvt Ltd, dated 3 Mar 2025, for ₹50,604.80 including ₹5,314.80 GST
  ✕ Grand total doesn't add up: ₹44,290 + tax ₹5,314.80 = ₹49,604.80; the invoice says ₹50,604.80, ₹1,000 more.
  → Needs review
```

## How it works

1. **Read.** PDFs with a text layer are read directly with `pdfplumber`: exact text, no AI. Scans, photos and image-only PDFs are
   transcribed by the model (Gemini reads images and PDFs directly).
2. **Fill in.** The model sorts the document (invoice, purchase order, receipt, credit note, other) and returns the invoice fields
   as JSON, each with the line it came from: invoice number, invoice and due date, seller, buyer, both GSTINs, taxable value,
   CGST, SGST, IGST, grand total, and line items. Without a key, or if the model fails, fixed rules (regular expressions in
   `app/extract.py`) do the same job for text PDFs.
3. **Check it's on the page.** Every value is looked for in the document's text (numbers as numbers, dates in any common format).
   A value that isn't there is marked **Not on document**: the model may have misread or invented it.
4. **Check the rules** (`app/checks.py`, no AI). Each check passes, warns or fails, says why in plain words, and points at the
   fields involved:
   - required fields present; every value found on the document;
   - each line: quantity × rate = amount; lines add up to the sub total; sub total + tax = grand total (₹1 rounding allowed);
   - CGST + SGST or IGST, not both; CGST equals SGST; tax is a GST slab (0, 0.25, 3, 5, 12, 18, 28%);
   - both GSTINs valid: format, state code, and the mod-36 check character (`app/gstin.py`);
   - tax type fits where seller and buyer are (same state → CGST + SGST, different states → IGST);
   - invoice date not in the future; due date on or after the invoice date;
   - same seller and invoice number not already uploaded.
5. **Review.** Invoices with a failed check go to **Needs review**. The reviewer sees the invoice beside its fields, with the
   problems listed first; clicking a problem jumps to the field. Saving runs every check again. An invoice with problems can
   still be approved after a confirmation, and the export records that it was.
6. **Approve and export.** **Approve all ready** approves every invoice whose checks all pass. Approved invoices download as a
   CSV (cells that would run as spreadsheet formulas are neutralised).

The model only proposes values. It never approves anything, and nothing it proposes is used without the checks.

## Run it on your computer

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
copy .env.example .env      # then add GEMINI_API_KEY=... (optional)
.venv\Scripts\python -m app.llm     # tests the key without printing it
.venv\Scripts\uvicorn app.main:app --reload --port 8020
```

Open http://localhost:8020 and press **Try with sample invoices**. API docs are at `/api/docs`.

Without a key everything works for text PDFs; scans and photos then need the fields typed in. The default model is
`gemini-3.5-flash-lite`; set `LLM_MODEL` to change it, or use `OPENAI_API_KEY` (and `OPENAI_BASE_URL`) for an OpenAI-compatible
API, which can read images but not PDFs.

## Deploy it

The repository has a `Dockerfile`, so it runs on any host that runs containers (Render, Railway, Fly.io, Google Cloud Run, or
your own server with Docker).

```bash
docker build -t document-intelligence .
docker run -p 8000:8000 -v invoices:/data -e GEMINI_API_KEY=your-key document-intelligence
```

Before putting it in front of real customers:

- **Use a paid AI key.** On Google's free Gemini tier, Google may use what it receives to improve its products. Invoices contain
  business and tax details, so use a paid key (or your own OpenAI-compatible server) for real data.
- **Give it a persistent disk** mounted at `/data` (`DATA_DIR`). Without one, invoices disappear when the container restarts.
- **Serve it over HTTPS.** Hosting providers do this for you; on your own server, put it behind a reverse proxy such as Caddy
  or nginx. The container trusts the proxy's `X-Forwarded-For` header, so rate limits apply per visitor.
- **Run one instance.** Storage is SQLite on the mounted disk, and rate limits are kept in memory.
- Set the key as a secret in the host's dashboard, never in the image or the repository.

| Setting | Default | What it does |
|---|---|---|
| `GEMINI_API_KEY` / `OPENAI_API_KEY` | none | Turns on AI reading. Without it, text PDFs are read with fixed rules. |
| `LLM_MODEL` | `gemini-3.5-flash-lite` | Model name. |
| `DATA_DIR` | `./data` (`/data` in Docker) | Where invoices and the database are stored. |
| `DOC_TTL_HOURS` | `24` | Invoices are deleted this long after upload. |
| `MAX_DOCS_PER_WORKSPACE` | `200` | Most invoices one browser can keep at once. |
| `UPLOADS_PER_MINUTE` | `6` | Uploads allowed per minute from one address. |
| `SHOW_API_DOCS` | `1` (`0` in Docker) | Show the developer API pages at `/api/docs`. |
| `PORT` | `8000` | Port inside the container. |

Health check: `GET /api/health` returns `{"ok": true}`.

## Privacy and limits

- Each browser gets a random workspace id; invoices are only listed, shown and exported within it. There are no accounts, so
  clearing the browser's data means starting with an empty list.
- Invoices and their data are deleted after 24 hours (`DOC_TTL_HOURS`), or when the user deletes them.
- With a key, the invoice's text (and for scans, the image) is sent to the model. The **Privacy** link in the app says so.
- Pages are served with a strict Content-Security-Policy, `nosniff`, `no-referrer`, and HSTS over HTTPS.
- PDF, PNG, JPG or WEBP; up to 10 MB and 5 pages.
- Only invoices are read field by field. Other types are recognised and kept for a person to look at.

## Try it

**Try with sample invoices** loads five documents from `samples/`. All of them are invented; regenerate with
`python samples/make_samples.py`.

| File | What it shows |
|---|---|
| `invoice_clean.pdf` | Everything adds up: ready to approve |
| `invoice_wrong_total.pdf` | Grand total is ₹1,000 more than sub total + IGST |
| `invoice_bad_gstin.pdf` | Buyer GSTIN has a wrong check character; due date is before the invoice date |
| `invoice_scanned.png` | Tilted, blurred image with no text layer: needs the AI to read it |
| `purchase_order.pdf` | Recognised as a purchase order, not read as an invoice |

## Layout

```
app/
  reader.py    file type check, PDF text, AI transcription of scans
  extract.py   classification, AI and rule-based extraction, checking values are on the page
  checks.py    arithmetic, GST and date checks, with plain-language problems
  gstin.py     GSTIN format and check character
  store.py     SQLite storage, review status, edits, approval, CSV export, expiry
  llm.py       Gemini / OpenAI-compatible calls; keys only from the environment
  main.py      FastAPI routes, security headers, rate limit
static/        the web app (plain HTML, CSS, JS; no build step)
samples/       made-up documents and the script that makes them
tests/         54 tests; the model is never called (no key, or a fake model)
Dockerfile     production image: non-root user, /data volume, health check
```

```powershell
.venv\Scripts\python -m pytest -q
```
