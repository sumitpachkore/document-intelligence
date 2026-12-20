"""Fixed-rule checks on an invoice's fields. No AI: every check is arithmetic or a published format rule, and explains itself.

Each check is "pass", "warn" (worth a look, doesn't block approval) or "fail" (sends the document to review).
"""

from __future__ import annotations

from datetime import date, datetime

from app import gstin
from app.extract import FIELDS

GST_RATES = [0, 0.25, 3, 5, 12, 18, 28]
TOLERANCE = 1.0  # rupees: invoices round to the nearest rupee ("round off")
LABEL = {k: lbl for k, lbl, *_ in FIELDS}
# How each check reads when it fails or warns, as a short problem statement.
PROBLEM = {
    "required": "Required fields are missing", "grounded": "Some values aren't on the invoice",
    "lines": "Line amounts don't add up", "subtotal": "Lines don't add up to the sub total",
    "total": "Grand total doesn't add up", "gst_type": "Both CGST/SGST and IGST charged",
    "cgst_sgst": "CGST and SGST are different", "rate": "Tax isn't a single GST rate",
    "seller_gstin": "Seller GSTIN is invalid", "buyer_gstin": "Buyer GSTIN is invalid",
    "place": "Tax type doesn't fit the states", "date_future": "Invoice date is in the future",
    "due": "Due date is before the invoice date", "duplicate": "May be a duplicate",
}
# Which fields each check is about, so the form can point at them.
RELATED = {
    "subtotal": ["subtotal"], "total": ["subtotal", "cgst", "sgst", "igst", "total"], "gst_type": ["cgst", "sgst", "igst"],
    "cgst_sgst": ["cgst", "sgst"], "rate": ["subtotal", "cgst", "sgst", "igst"], "seller_gstin": ["seller_gstin"],
    "buyer_gstin": ["buyer_gstin"], "place": ["seller_gstin", "buyer_gstin", "cgst", "sgst", "igst"],
    "grounded": [], "required": [], "date_future": ["invoice_date"], "due": ["invoice_date", "due_date"], "duplicate": ["invoice_number"],
}


def _rs(v: float) -> str:
    s = f"{abs(v):,.2f}"
    whole, frac = s.split(".")
    digits = whole.replace(",", "")
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        whole = ",".join(([head] if head else []) + groups) + "," + tail
    return ("-" if v < 0 else "") + "₹" + whole + ("" if frac == "00" else "." + frac)


def _d(iso: str) -> str:
    return datetime.strptime(iso, "%Y-%m-%d").strftime("%d %b %Y")


def run(fields: dict[str, dict], items: list[dict], today: date | None = None, duplicate_of: str | None = None) -> list[dict]:
    today = today or date.today()
    v = {k: f.get("value") for k, f in fields.items()}
    out: list[dict] = []

    def add(cid: str, title: str, status: str, detail: str) -> None:
        out.append({"id": cid, "title": title, "problem": PROBLEM.get(cid, title) if status != "pass" else None,
                    "status": status, "detail": detail, "fields": RELATED.get(cid, [])})

    # 1. Required fields, and whether each AI/rule value was actually found in the document.
    missing = [LABEL[k] for k, _, _, req in FIELDS if req and v.get(k) in (None, "")]
    add("required", "Required fields present", "fail" if missing else "pass",
        "Missing: " + ", ".join(missing) + "." if missing else "Invoice number, date, seller and total are all filled in.")
    not_found = [LABEL[k] for k, f in fields.items() if f.get("found") is False]
    bad_items = sum(1 for it in items if it.get("found") is False)
    if not_found or bad_items:
        parts = []
        if not_found:
            parts.append(", ".join(not_found))
        if bad_items:
            parts.append(f"{bad_items} line item{'s' if bad_items > 1 else ''}")
        add("grounded", "Every value is on the document", "fail",
            f"Not found on the document: {'; '.join(parts)}. It may have been misread. Compare with the document and correct it.")
    elif any(f.get("found") for f in fields.values()):
        add("grounded", "Every value is on the document", "pass", "Every value filled in automatically was found on the document.")

    # 2. Line arithmetic.
    if items:
        wrong = []
        for i, it in enumerate(items, 1):
            q, r, a = it.get("quantity"), it.get("rate"), it.get("amount")
            if None not in (q, r, a) and abs(q * r - a) > TOLERANCE:
                wrong.append(f"line {i}: {q:g} × {_rs(r)} = {_rs(q * r)}, not {_rs(a)}")
        add("lines", "Each line: quantity × rate = amount", "fail" if wrong else "pass",
            ("; ".join(wrong) + ".") if wrong else {1: "The line adds up.", 2: "Both lines add up."}.get(len(items), f"All {len(items)} lines add up."))
        amounts = [it["amount"] for it in items if it.get("amount") is not None]
        if v.get("subtotal") is not None and amounts:
            s = round(sum(amounts), 2)
            diff = round(v["subtotal"] - s, 2)
            add("subtotal", "Line items add up to the sub total", "fail" if abs(diff) > TOLERANCE else "pass",
                f"Lines add up to {_rs(s)}; the invoice says {_rs(v['subtotal'])}" + (f" ({_rs(diff)} difference)." if abs(diff) > TOLERANCE else "."))

    # 3. Totals.
    tax = sum(v.get(k) or 0 for k in ("cgst", "sgst", "igst"))
    if v.get("subtotal") is not None and v.get("total") is not None:
        expected = round(v["subtotal"] + tax, 2)
        diff = round(v["total"] - expected, 2)
        add("total", "Sub total + tax = grand total", "fail" if abs(diff) > TOLERANCE else "pass",
            f"{_rs(v['subtotal'])} + tax {_rs(tax)} = {_rs(expected)}; the invoice says {_rs(v['total'])}"
            + (f", {_rs(abs(diff))} {'more' if diff > 0 else 'less'}." if abs(diff) > TOLERANCE else "."))

    # 4. GST structure.
    has_cs = v.get("cgst") is not None or v.get("sgst") is not None
    if has_cs and v.get("igst"):
        add("gst_type", "CGST + SGST or IGST, not both", "fail", "The invoice charges both CGST/SGST and IGST. A supply is either within a state (CGST + SGST) or between states (IGST).")
    if has_cs:
        c, s = v.get("cgst") or 0, v.get("sgst") or 0
        add("cgst_sgst", "CGST equals SGST", "pass" if abs(c - s) <= TOLERANCE else "fail",
            f"CGST {_rs(c)}, SGST {_rs(s)}." + ("" if abs(c - s) <= TOLERANCE else " They should be equal halves of the tax."))
    if v.get("subtotal") and tax:
        rate = tax / v["subtotal"] * 100
        nearest = min(GST_RATES, key=lambda r: abs(r - rate))
        ok = abs(nearest - rate) < 0.1
        add("rate", "Tax matches a GST rate", "pass" if ok else "warn",
            f"Tax is {rate:.2f}% of the taxable value" + (f", the {nearest:g}% slab." if ok else ". That isn't a single GST rate; fine if items have different rates, otherwise check the tax lines."))

    # 5. GSTINs: format and check character; state vs tax type.
    for key in ("seller_gstin", "buyer_gstin"):
        if v.get(key):
            ok, why = gstin.validate(v[key])
            add(key, f"{LABEL[key]} is valid", "pass" if ok else "fail", f"{v[key]}: {why}.")
    s_state, b_state = gstin.state_of(v.get("seller_gstin")), gstin.state_of(v.get("buyer_gstin"))
    if s_state and b_state and (has_cs or v.get("igst")):
        same = s_state == b_state
        right = (same and has_cs) or (not same and v.get("igst"))
        where = f"Seller in {gstin.STATES[s_state]}, buyer in {gstin.STATES[b_state]}"
        add("place", "Tax type fits where seller and buyer are", "pass" if right else "warn",
            where + (": " + ("same state, so CGST + SGST." if same else "different states, so IGST.") if right
                     else (": same state, so CGST + SGST was expected." if same else ": different states, so IGST was expected.")))

    # 6. Dates.
    if v.get("invoice_date"):
        d = date.fromisoformat(v["invoice_date"])
        add("date_future", "Invoice date is not in the future", "fail" if d > today else "pass", f"Invoice dated {_d(v['invoice_date'])}.")
        if v.get("due_date"):
            due = date.fromisoformat(v["due_date"])
            add("due", "Due date is on or after the invoice date", "pass" if due >= d else "fail",
                f"Due {_d(v['due_date'])}, " + (f"{(due - d).days} days after the invoice." if due >= d else f"{(d - due).days} days before the invoice date."))

    # 7. Duplicates.
    if duplicate_of:
        add("duplicate", "Not already uploaded", "warn", f"Same seller and invoice number as {duplicate_of}. It may be a duplicate.")
    return out


def needs_review(fields: dict[str, dict], checks: list[dict]) -> bool:
    return any(c["status"] == "fail" for c in checks)
