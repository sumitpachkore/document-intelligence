"""Documents, their extracted fields, checks and review status, kept in SQLite.

Each browser gets a random workspace id; documents are only listed, shown or exported within their own workspace.
Uploaded files and their data are deleted after DOC_TTL_HOURS (default 24).
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime
from pathlib import Path

from app import checks
from app.extract import DOC_TYPES, FIELD_KIND, FIELDS, extract, ground, normalise
from app.reader import read

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("DATA_DIR") or ROOT / "data")
FILES = DATA / "files"
DB = DATA / "docs.db"
TTL_HOURS = float(os.getenv("DOC_TTL_HOURS", "24"))
MAX_PER_WORKSPACE = int(os.getenv("MAX_DOCS_PER_WORKSPACE", "200"))
WORKSPACE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
DOC_ID = re.compile(r"^[A-Za-z0-9_-]{16}$")
EXT = {"application/pdf": ".pdf", "image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}
JSON_COLS = ("fields", "items", "checks", "notes", "history")


class NotFound(LookupError):
    pass


class LimitReached(ValueError):
    pass


def _con() -> sqlite3.Connection:
    DATA.mkdir(exist_ok=True)
    con = sqlite3.connect(DB, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute(
        """CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY, workspace TEXT NOT NULL, filename TEXT NOT NULL, mime TEXT NOT NULL, size INTEGER NOT NULL,
            uploaded REAL NOT NULL, status TEXT NOT NULL, doc_type TEXT NOT NULL, classified_by TEXT NOT NULL,
            text TEXT NOT NULL, text_source TEXT NOT NULL, read_note TEXT,
            fields TEXT NOT NULL, items TEXT NOT NULL, checks TEXT NOT NULL, notes TEXT NOT NULL, history TEXT NOT NULL,
            approved_at REAL, approved_with_failures INTEGER NOT NULL DEFAULT 0)"""
    )
    con.execute("CREATE INDEX IF NOT EXISTS idx_ws ON documents(workspace, uploaded)")
    return con


def _row(r: sqlite3.Row) -> dict:
    d = dict(r)
    for c in JSON_COLS:
        d[c] = json.loads(d[c])
    return d


def check_workspace(ws: str | None) -> str:
    if not ws or not WORKSPACE.match(ws):
        raise NotFound("Missing or invalid workspace.")
    return ws


def cleanup(now: float | None = None) -> None:
    now = now or time.time()
    cutoff = now - TTL_HOURS * 3600
    with _con() as con:
        old = con.execute("SELECT id, mime FROM documents WHERE uploaded < ?", (cutoff,)).fetchall()
        con.execute("DELETE FROM documents WHERE uploaded < ?", (cutoff,))
    for r in old:
        (FILES / (r["id"] + EXT.get(r["mime"], ""))).unlink(missing_ok=True)


# ---- status and summary ----
def _status(doc_type: str, check_list: list[dict]) -> str:
    if doc_type != "invoice":
        return "not_invoice"
    return "needs_review" if any(c["status"] == "fail" for c in check_list) else "ready"


def _duplicate(con, ws: str, doc_id: str, fields: dict) -> str | None:
    num = fields["invoice_number"]["value"]
    seller = fields["seller_gstin"]["value"] or fields["seller_name"]["value"]
    if not num or not seller:
        return None
    for r in con.execute("SELECT id, filename, fields FROM documents WHERE workspace = ? AND id != ?", (ws, doc_id)):
        f = json.loads(r["fields"])
        other = f["seller_gstin"]["value"] or f["seller_name"]["value"]
        if f["invoice_number"]["value"] == num and other == seller:
            return f"“{r['filename']}”"
    return None


def summary(doc: dict) -> str | None:
    """One plain sentence, built from the fields (no AI)."""
    if doc["doc_type"] != "invoice":
        return None
    v = {k: f["value"] for k, f in doc["fields"].items()}
    if not v.get("total"):
        return None
    tax = sum(v.get(k) or 0 for k in ("cgst", "sgst", "igst"))
    parts = [f"Invoice {v['invoice_number']}" if v.get("invoice_number") else "Invoice"]
    if v.get("seller_name"):
        parts.append(f"from {v['seller_name']}")
    if v.get("buyer_name"):
        parts.append(f"to {v['buyer_name']}")
    s = " ".join(parts)
    if v.get("invoice_date"):
        s += f", dated {datetime.strptime(v['invoice_date'], '%Y-%m-%d').strftime('%d %b %Y')}"
    s += f", for {checks._rs(v['total'])}"
    if tax:
        s += f" including {checks._rs(tax)} GST"
    if v.get("due_date"):
        s += f", due {datetime.strptime(v['due_date'], '%Y-%m-%d').strftime('%d %b %Y')}"
    n = len(doc["items"])
    return s + (f". {n} line item{'s' if n != 1 else ''}." if n else ".")


def _public(doc: dict, full: bool = True) -> dict:
    d = {k: doc[k] for k in ("id", "filename", "mime", "size", "status", "doc_type", "classified_by", "text_source", "approved_with_failures")}
    d["uploaded"] = datetime.fromtimestamp(doc["uploaded"]).isoformat(timespec="seconds")
    d["expires"] = datetime.fromtimestamp(doc["uploaded"] + TTL_HOURS * 3600).isoformat(timespec="minutes")
    d["approved_at"] = datetime.fromtimestamp(doc["approved_at"]).isoformat(timespec="seconds") if doc["approved_at"] else None
    d["seller"] = doc["fields"]["seller_name"]["value"]
    d["total"] = doc["fields"]["total"]["value"]
    d["invoice_number"] = doc["fields"]["invoice_number"]["value"]
    d["invoice_date"] = doc["fields"]["invoice_date"]["value"]
    d["buyer"] = doc["fields"]["buyer_name"]["value"]
    d["failed"] = sum(1 for c in doc["checks"] if c["status"] == "fail")
    d["issues"] = [c.get("problem") or c["title"] for c in doc["checks"] if c["status"] == "fail"]
    d["gstins"] = " ".join(filter(None, (doc["fields"]["seller_gstin"]["value"], doc["fields"]["buyer_gstin"]["value"])))
    if full:
        d.update({k: doc[k] for k in ("text", "read_note", "fields", "items", "checks", "notes", "history")})
        d["summary"] = summary(doc)
        d["field_defs"] = [{"key": k, "label": lbl, "kind": kind, "required": req} for k, lbl, kind, req in FIELDS]
        d["doc_types"] = DOC_TYPES
    return d


# ---- operations ----
def create(ws: str, raw: bytes, filename: str) -> dict:
    check_workspace(ws)
    cleanup()
    with _con() as con:
        count = con.execute("SELECT COUNT(*) FROM documents WHERE workspace = ?", (ws,)).fetchone()[0]
    if count >= MAX_PER_WORKSPACE:
        raise LimitReached(f"You have {count} documents, the most this workspace keeps. Export and delete some first.")
    result = read(raw)  # raises ReadProblem for bad files
    ex = extract(result.text)
    doc_id = secrets.token_urlsafe(12)
    FILES.mkdir(parents=True, exist_ok=True)
    (FILES / (doc_id + EXT[result.mime])).write_bytes(raw)
    name = re.sub(r"[^\w .()-]+", "_", Path(filename or "document").name)[:100] or "document"
    with _con() as con:
        dup = _duplicate(con, ws, doc_id, ex.fields) if ex.doc_type == "invoice" else None
        check_list = checks.run(ex.fields, ex.items, duplicate_of=dup) if ex.doc_type == "invoice" else []
        doc = {
            "id": doc_id, "workspace": ws, "filename": name, "mime": result.mime, "size": len(raw), "uploaded": time.time(),
            "status": _status(ex.doc_type, check_list), "doc_type": ex.doc_type, "classified_by": ex.classified_by,
            "text": result.text, "text_source": result.source, "read_note": result.note,
            "fields": ex.fields, "items": ex.items, "checks": check_list, "notes": ex.notes,
            "history": [{"at": time.time(), "what": "Uploaded and read."}],
            "approved_at": None, "approved_with_failures": 0,
        }
        cols = ", ".join(doc)
        con.execute(f"INSERT INTO documents ({cols}) VALUES ({', '.join('?' for _ in doc)})",
                    [json.dumps(v) if k in JSON_COLS else v for k, v in doc.items()])
    return _public(doc)


def _get(con, ws: str, doc_id: str) -> dict:
    check_workspace(ws)
    if not DOC_ID.match(doc_id or ""):
        raise NotFound("Document not found.")
    r = con.execute("SELECT * FROM documents WHERE id = ? AND workspace = ?", (doc_id, ws)).fetchone()
    if not r:
        raise NotFound("Document not found. It may have expired or been deleted.")
    return _row(r)


def _save(con, doc: dict) -> None:
    con.execute(
        "UPDATE documents SET status=?, doc_type=?, fields=?, items=?, checks=?, notes=?, history=?, approved_at=?, approved_with_failures=? WHERE id=?",
        (doc["status"], doc["doc_type"], json.dumps(doc["fields"]), json.dumps(doc["items"]), json.dumps(doc["checks"]),
         json.dumps(doc["notes"]), json.dumps(doc["history"]), doc["approved_at"], doc["approved_with_failures"], doc["id"]),
    )


def get(ws: str, doc_id: str) -> dict:
    with _con() as con:
        return _public(_get(con, ws, doc_id))


def file_of(ws: str, doc_id: str) -> tuple[Path, str]:
    with _con() as con:
        doc = _get(con, ws, doc_id)
    return FILES / (doc["id"] + EXT[doc["mime"]]), doc["mime"]


def list_docs(ws: str) -> list[dict]:
    check_workspace(ws)
    with _con() as con:
        rows = con.execute("SELECT * FROM documents WHERE workspace = ? ORDER BY uploaded DESC", (ws,)).fetchall()
    return [_public(_row(r), full=False) for r in rows]


def update(ws: str, doc_id: str, doc_type: str | None, fields: dict[str, object] | None, items: list[dict] | None) -> dict:
    """Save a reviewer's corrections. Changed values are marked "edited" (confirmed by a person); checks run again."""
    with _con() as con:
        doc = _get(con, ws, doc_id)
        changed = []
        if doc_type and doc_type != doc["doc_type"]:
            if doc_type not in DOC_TYPES:
                raise ValueError("Unknown document type.")
            changed.append(f"type → {DOC_TYPES[doc_type]}")
            doc["doc_type"] = doc_type
        for key, raw in (fields or {}).items():
            if key not in FIELD_KIND:
                raise ValueError(f"Unknown field {key!r}.")
            value = normalise(FIELD_KIND[key], raw)
            if raw not in (None, "") and value is None:
                kind = {"date": "a date (for example 14/02/2025)", "money": "an amount (for example 21776.90)"}.get(FIELD_KIND[key], "a value")
                raise ValueError(f"{dict((k, l) for k, l, *_ in FIELDS)[key]}: “{raw}” isn't {kind}.")
            f = doc["fields"][key]
            if value != f["value"]:
                changed.append(dict((k, l) for k, l, *_ in FIELDS)[key])
                doc["fields"][key] = {"value": value, "source": "edited" if value is not None else "none", "found": None, "evidence": None}
        if items is not None:
            clean = []
            for it in items[:200]:
                row = {"description": normalise("text", it.get("description")), "quantity": normalise("money", it.get("quantity")),
                       "rate": normalise("money", it.get("rate")), "amount": normalise("money", it.get("amount"))}
                if any(row[k] is not None for k in row):
                    clean.append(row)
            old = [{k: it.get(k) for k in ("description", "quantity", "rate", "amount")} for it in doc["items"]]
            if clean != old:
                changed.append("line items")
                for row in clean:
                    match = next((it for it in doc["items"] if {k: it.get(k) for k in row} == row), None)
                    row.update({"source": match["source"], "found": match.get("found")} if match else {"source": "edited", "found": None})
                doc["items"] = clean
        if not changed:
            return _public(doc)
        ground(doc["fields"], doc["items"], doc["text"])
        dup = _duplicate(con, ws, doc_id, doc["fields"]) if doc["doc_type"] == "invoice" else None
        doc["checks"] = checks.run(doc["fields"], doc["items"], duplicate_of=dup) if doc["doc_type"] == "invoice" else []
        doc["status"] = _status(doc["doc_type"], doc["checks"])
        doc["approved_at"], doc["approved_with_failures"] = None, 0
        doc["history"].append({"at": time.time(), "what": "Edited: " + ", ".join(changed) + "."})
        _save(con, doc)
        return _public(doc)


def approve(ws: str, doc_id: str, override: bool = False) -> dict:
    with _con() as con:
        doc = _get(con, ws, doc_id)
        if doc["doc_type"] != "invoice":
            raise ValueError("Only invoices can be approved. Change the document type first if it is an invoice.")
        failed = [c.get("problem") or c["title"] for c in doc["checks"] if c["status"] == "fail"]
        if failed and not override:
            raise ValueError("Some checks failed: " + "; ".join(failed) + ". Fix the fields, or approve anyway.")
        doc["status"], doc["approved_at"], doc["approved_with_failures"] = "approved", time.time(), int(bool(failed))
        doc["history"].append({"at": time.time(), "what": "Approved" + (f" despite {len(failed)} failed check{'s' if len(failed) > 1 else ''}." if failed else ".")})
        _save(con, doc)
        return _public(doc)


def approve_ready(ws: str) -> int:
    """Approve every invoice in the workspace whose checks all pass. Returns how many."""
    check_workspace(ws)
    now = time.time()
    n = 0
    with _con() as con:
        for r in con.execute("SELECT * FROM documents WHERE workspace = ? AND status = 'ready'", (ws,)).fetchall():
            doc = _row(r)
            doc["status"], doc["approved_at"], doc["approved_with_failures"] = "approved", now, 0
            doc["history"].append({"at": now, "what": "Approved (with all ready invoices)."})
            _save(con, doc)
            n += 1
    return n


def delete(ws: str, doc_id: str) -> None:
    with _con() as con:
        doc = _get(con, ws, doc_id)
        con.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
    (FILES / (doc["id"] + EXT[doc["mime"]])).unlink(missing_ok=True)


def _safe_cell(v) -> object:
    # Spreadsheet formula injection: a cell starting with = + - @ would run as a formula in Excel.
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def _cell(key: str, v) -> object:
    if v is not None and FIELD_KIND[key] == "money":
        return f"{v:.2f}"
    return _safe_cell(v)


def export_csv(ws: str) -> str:
    check_workspace(ws)
    with _con() as con:
        rows = [_row(r) for r in con.execute("SELECT * FROM documents WHERE workspace = ? AND status = 'approved' ORDER BY uploaded", (ws,))]
    out = io.StringIO()
    w = csv.writer(out)
    keys = [k for k, *_ in FIELDS]
    w.writerow(["file"] + keys + ["line_items", "approved_at", "approved_despite_failed_checks"])
    for d in rows:
        w.writerow([_safe_cell(d["filename"])] + [_cell(k, d["fields"][k]["value"]) for k in keys]
                   + [len(d["items"]), datetime.fromtimestamp(d["approved_at"]).isoformat(timespec="seconds"), "yes" if d["approved_with_failures"] else "no"])
    return out.getvalue()
