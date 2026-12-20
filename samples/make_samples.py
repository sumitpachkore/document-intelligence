"""Writes made-up sample invoices for trying the app. Every company, GSTIN and amount here is invented.

    python samples/make_samples.py

1. invoice_clean.pdf         Pune → Pune, CGST + SGST 18%, everything adds up.
2. invoice_wrong_total.pdf   Pune → Bengaluru, IGST, but the grand total is off by ₹1,000.
3. invoice_bad_gstin.pdf     buyer GSTIN has a wrong check character, and the due date is before the invoice date.
4. invoice_scanned.png       a photo-like image of an invoice (no text layer), so it needs the AI to read it.
5. purchase_order.pdf        not an invoice, to show classification.
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

from fpdf import FPDF
from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.gstin import check_char  # noqa: E402

OUT = Path(__file__).resolve().parent


def fake_gstin(state: str, pan: str, valid: bool = True) -> str:
    first14 = f"{state}{pan}1Z"
    c = check_char(first14)
    if not valid:
        c = "0" if c != "0" else "1"
    return first14 + c


def money(v: float) -> str:
    s = f"{v:,.2f}"
    whole, frac = s.split(".")
    digits = whole.replace(",", "")
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        whole = ",".join(([head] if head else []) + parts) + "," + tail
    return f"{whole}.{frac}"


INVOICES = {
    "invoice_clean": dict(
        seller="Deccan Office Supplies Pvt Ltd", seller_addr="Shop 4, Karve Road, Pune 411004",
        seller_gstin=fake_gstin("27", "AADCD4821K"), buyer="Shivneri Retail LLP", buyer_addr="Baner Road, Pune 411045",
        buyer_gstin=fake_gstin("27", "ACKFS7734P"), number="DOS/24-25/0187", date="14/02/2025", due="16/03/2025",
        items=[("A4 copier paper, 75 gsm (ream)", 40, 245.00), ("Ball pens, blue (box of 50)", 12, 310.00),
               ("Box files, foolscap", 25, 95.00), ("Stapler, heavy duty", 4, 640.00)],
        tax="intra", rate=18, total_shift=0,
    ),
    "invoice_wrong_total": dict(
        seller="Konkan Packaging Works", seller_addr="MIDC Bhosari, Pune 411026",
        seller_gstin=fake_gstin("27", "AAKFK2290M"), buyer="Nandi Foods Pvt Ltd", buyer_addr="Peenya Industrial Area, Bengaluru 560058",
        buyer_gstin=fake_gstin("29", "AAECN5512Q"), number="KPW-1043", date="03/03/2025", due="02/04/2025",
        items=[("Corrugated boxes 12x10x8 in", 1500, 18.50), ("Packing tape 48 mm", 120, 42.00), ("Bubble wrap roll 1 m x 100 m", 10, 1150.00)],
        tax="inter", rate=12, total_shift=1000,
    ),
    "invoice_bad_gstin": dict(
        seller="Vidarbha Tech Traders", seller_addr="Sitabuldi, Nagpur 440012",
        seller_gstin=fake_gstin("27", "ABHFV6403R"), buyer="Godavari Clinics", buyer_addr="College Road, Nashik 422005",
        buyer_gstin=fake_gstin("27", "AAJFG8817C", valid=False), number="VTT/2025/0058", date="21/01/2025", due="10/01/2025",
        items=[("Wireless keyboard and mouse set", 6, 1499.00), ("24-inch LED monitor", 3, 8950.00)],
        tax="intra", rate=18, total_shift=0,
    ),
    "invoice_scanned": dict(
        seller="Malwa Electricals", seller_addr="Station Road, Kolhapur 416001",
        seller_gstin=fake_gstin("27", "ACMPM3306H"), buyer="Panchganga Hostels", buyer_addr="Rajarampuri, Kolhapur 416008",
        buyer_gstin=fake_gstin("27", "AAPFP9021D"), number="ME-2291", date="07/03/2025", due="21/03/2025",
        items=[("LED tube light 20 W", 30, 285.00), ("Ceiling fan 1200 mm", 8, 2190.00), ("Modular switch 6 A", 60, 38.00)],
        tax="intra", rate=18, total_shift=0,
    ),
}


def totals(inv: dict) -> dict:
    lines = [(d, q, r, round(q * r, 2)) for d, q, r in inv["items"]]
    sub = round(sum(a for *_, a in lines), 2)
    tax = round(sub * inv["rate"] / 100, 2)
    out = {"lines": lines, "sub": sub}
    if inv["tax"] == "intra":
        out["cgst"] = out["sgst"] = round(tax / 2, 2)
    else:
        out["igst"] = tax
    out["total"] = round(sub + tax + inv["total_shift"], 2)
    return out


def invoice_pdf(name: str, inv: dict) -> None:
    t = totals(inv)
    pdf = FPDF(format="A4")
    pdf.add_page()
    pdf.set_auto_page_break(False)
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 9, inv["seller"], new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(0, 5, inv["seller_addr"], new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 5, f"GSTIN: {inv['seller_gstin']}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(0, 8, "TAX INVOICE", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(95, 5, f"Invoice No: {inv['number']}")
    pdf.cell(0, 5, f"Invoice Date: {inv['date']}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(95, 5, "Place of Supply: " + ("Maharashtra" if inv["buyer_gstin"].startswith("27") else "Karnataka"))
    pdf.cell(0, 5, f"Due Date: {inv['due']}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    pdf.set_font("Helvetica", "B", 9)
    pdf.cell(0, 5, "Bill To:", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(0, 5, inv["buyer"], new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 5, inv["buyer_addr"], new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 5, f"GSTIN: {inv['buyer_gstin']}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    widths = (10, 95, 20, 30, 35)
    pdf.set_font("Helvetica", "B", 9)
    for w, h in zip(widths, ("#", "Description", "Qty", "Rate", "Amount")):
        pdf.cell(w, 7, h, border=1, align="R" if h in ("Qty", "Rate", "Amount") else "L")
    pdf.ln()
    pdf.set_font("Helvetica", "", 9)
    for i, (d, q, r, a) in enumerate(t["lines"], 1):
        for w, v, al in zip(widths, (str(i), d, str(q), money(r), money(a)), "LLRRR"):
            pdf.cell(w, 7, v, border=1, align=al)
        pdf.ln()
    pdf.ln(2)

    def row(label: str, value: float, bold: bool = False) -> None:
        pdf.set_font("Helvetica", "B" if bold else "", 9)
        pdf.cell(155, 6, label, align="R")
        pdf.cell(35, 6, money(value), align="R", new_x="LMARGIN", new_y="NEXT")

    row("Sub Total", t["sub"])
    if "cgst" in t:
        row(f"CGST @ {inv['rate'] / 2:g}%", t["cgst"])
        row(f"SGST @ {inv['rate'] / 2:g}%", t["sgst"])
    else:
        row(f"IGST @ {inv['rate']:g}%", t["igst"])
    row("Grand Total (Rs.)", t["total"], bold=True)
    pdf.ln(6)
    pdf.set_font("Helvetica", "I", 8)
    pdf.cell(0, 5, "Made-up sample invoice for testing. Not a real business or transaction.", new_x="LMARGIN", new_y="NEXT")
    pdf.output(str(OUT / f"{name}.pdf"))


def purchase_order_pdf() -> None:
    pdf = FPDF(format="A4")
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(0, 9, "PURCHASE ORDER", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    for line in ["PO No: SR/PO/2025/044", "PO Date: 05/03/2025", "From: Shivneri Retail LLP, Baner Road, Pune",
                 "To: Deccan Office Supplies Pvt Ltd, Karve Road, Pune", "", "Please supply the following items:",
                 "1. A4 copier paper, 75 gsm (ream) - 60", "2. Whiteboard markers (box of 10) - 15", "",
                 "Delivery by 15/03/2025. Payment within 30 days of invoice.", "",
                 "Made-up sample document for testing."]:
        pdf.cell(0, 6, line, new_x="LMARGIN", new_y="NEXT")
    pdf.output(str(OUT / "purchase_order.pdf"))


def scanned_png(inv: dict) -> None:
    """Draw the invoice as an image with a slight tilt and blur, like a phone photo. No text layer."""
    t = totals(inv)
    img = Image.new("RGB", (1240, 1500), "white")
    d = ImageDraw.Draw(img)
    big, mid, small = (ImageFont.load_default(size=s) for s in (40, 26, 22))
    y = 60
    d.text((70, y), inv["seller"], fill="black", font=big); y += 55
    for line in (inv["seller_addr"], f"GSTIN: {inv['seller_gstin']}"):
        d.text((70, y), line, fill="black", font=small); y += 32
    y += 20
    d.text((480, y), "TAX INVOICE", fill="black", font=big); y += 70
    d.text((70, y), f"Invoice No: {inv['number']}", fill="black", font=mid)
    d.text((700, y), f"Date: {inv['date']}", fill="black", font=mid); y += 40
    d.text((700, y), f"Due Date: {inv['due']}", fill="black", font=mid); y += 50
    for line in ("Bill To:", inv["buyer"], inv["buyer_addr"], f"GSTIN: {inv['buyer_gstin']}"):
        d.text((70, y), line, fill="black", font=mid); y += 36
    y += 25
    cols = (70, 130, 760, 880, 1050)
    d.line((60, y - 8, 1180, y - 8), fill="black", width=2)
    for x, h in zip(cols, ("#", "Description", "Qty", "Rate", "Amount")):
        d.text((x, y), h, fill="black", font=mid)
    y += 42
    d.line((60, y - 8, 1180, y - 8), fill="black", width=1)
    for i, (desc, q, r, a) in enumerate(t["lines"], 1):
        for x, v in zip(cols, (str(i), desc, str(q), money(r), money(a))):
            d.text((x, y), v, fill="black", font=small)
        y += 40
    d.line((60, y, 1180, y), fill="black", width=1)
    y += 25
    rows = [("Sub Total", t["sub"])]
    rows += [(f"CGST @ {inv['rate'] / 2:g}%", t["cgst"]), (f"SGST @ {inv['rate'] / 2:g}%", t["sgst"])] if "cgst" in t else [(f"IGST @ {inv['rate']}%", t["igst"])]
    rows += [("Grand Total (Rs.)", t["total"])]
    for label, v in rows:
        d.text((700, y), label, fill="black", font=mid)
        d.text((1050, y), money(v), fill="black", font=mid); y += 40
    y += 40
    d.text((70, y), "Made-up sample invoice for testing. Not a real business or transaction.", fill="gray", font=small)
    rng = random.Random(3)
    for _ in range(4000):  # paper speckle
        x, yy = rng.randrange(1240), rng.randrange(1500)
        d.point((x, yy), fill=(rng.randrange(150, 230),) * 3)
    img = img.rotate(-1.2, expand=True, fillcolor=(238, 236, 230)).filter(ImageFilter.GaussianBlur(0.6))
    img.save(OUT / "invoice_scanned.png", optimize=True)


if __name__ == "__main__":
    for name, inv in INVOICES.items():
        if name == "invoice_scanned":
            scanned_png(inv)
        else:
            invoice_pdf(name, inv)
    purchase_order_pdf()
    print("Wrote", ", ".join(sorted(p.name for p in OUT.iterdir() if p.suffix in (".pdf", ".png"))))
