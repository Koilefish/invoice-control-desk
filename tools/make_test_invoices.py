#!/usr/bin/env python3
"""Make the Invoice Control Desk test data from test-data/spec/test_invoices.json.

Writes:
  test-data/pdfs/TCxx.pdf       27 test invoices (text PDFs, one scanned image, one corrupt file)
  test-data/fixtures/TCxx.json  what the extractor should return for each readable invoice
  test-data/seed/*.csv          vendors, purchase_orders, people, test_cases (for n8n Data Tables)

Before writing anything it re-computes every control rule and approval rule on the spec
and stops if a case's expected flags or statuses do not match. That tests the test data
before n8n ever sees it.

Usage (from the repo root):
  python tools/make_test_invoices.py              # self-check, then write all files
  python tools/make_test_invoices.py --check-only # self-check only

All names, ABNs, addresses and bank details are invented. ABNs only satisfy the public
checksum; they are NOT checked against the ABR and could coincide with a real business.
"""
import csv
import json
import re
import sys
from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
except ImportError as exc:  # pragma: no cover
    sys.exit(f"Missing package ({exc.name}). Run: pip install -r tools/requirements.txt")

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "test-data"
SPEC_PATH = OUT / "spec" / "test_invoices.json"
PAGE_W, PAGE_H = 595.0, 842.0  # A4 in points
CENT = Decimal("0.01")
ABN_WEIGHTS = [10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# Flags an approver may NOT accept (bad data or unverified identity). See DESIGN.md section 4.
NOT_APPROVABLE = {
    "ABN_INVALID", "UNKNOWN_VENDOR", "LOOKALIKE_DOMAIN", "DOMAIN_MISMATCH",
    "LINE_SUM_MISMATCH", "GST_MISMATCH", "TOTAL_MISMATCH",
}


# ---------------------------------------------------------------- small helpers
def D(x):
    return Decimal(str(x))


def q2(x):
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def cents(x):
    return int(q2(x) * 100)


def fmt_money(x):
    return f"{q2(x):,.2f}"


def fmt_cents(c):
    return f"{c / 100:,.2f}"


def fmt_date(d):
    return f"{d.day:02d} {MONTHS[d.month - 1]} {d.year}"


def fmt_qty(q):
    return f"{q.normalize():f}"


def num(x):
    """Decimal -> int when whole, else float (for JSON fixtures)."""
    return int(x) if x == x.to_integral_value() else float(x)


def digits(s):
    return re.sub(r"\D", "", s or "")


# ---------------------------------------------------------------- ABN
def abn_valid(abn):
    """ABR check: subtract 1 from the first digit, weight, sum, must be divisible by 89."""
    if not re.fullmatch(r"\d{11}", abn or ""):
        return False
    d = [int(c) for c in abn]
    d[0] -= 1
    return sum(w * x for w, x in zip(ABN_WEIGHTS, d)) % 89 == 0


def make_abn(body):
    """Try the two leading digits 10..99 until the checksum passes."""
    for prefix in range(10, 100):
        cand = f"{prefix}{body}"
        if abn_valid(cand):
            return cand
    raise ValueError(f"no valid ABN for body {body}")


def break_abn(abn):
    """Change the last digit so the checksum fails (one digit typo)."""
    bad = abn[:-1] + str((int(abn[-1]) + 1) % 10)
    if abn_valid(bad):
        raise ValueError("typo ABN still valid")
    return bad


def fmt_abn(a):
    return f"{a[:2]} {a[2:5]} {a[5:8]} {a[8:]}"


# ---------------------------------------------------------------- rule helpers
def lev(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def norm_invoice_number(s):
    """Upper-case, drop non-alphanumerics, drop leading zeros in each digit run."""
    s = re.sub(r"[^A-Z0-9]", "", s.upper())
    return re.sub(r"\d+", lambda m: m.group().lstrip("0") or "0", s)


# ---------------------------------------------------------------- build invoices from spec
def load_spec():
    return json.loads(SPEC_PATH.read_text(encoding="utf-8"))


def build(spec):
    vendors = []
    suppliers = {}
    for v in spec["vendors"]:
        v = deepcopy(v)
        v["abn"] = make_abn(v["abn_body"])
        vendors.append(v)
        suppliers[v["vendor_id"]] = v
    for s in spec["external_suppliers"]:
        s = deepcopy(s)
        s["abn"] = make_abn(s["abn_body"])
        suppliers[s["supplier_id"]] = s

    merged = {}
    invs = []
    for raw in spec["cases"]:
        m = {}
        if "same_as" in raw:
            m = deepcopy(merged[raw["same_as"]])
            for k in ("id", "title", "run_order", "approval", "expected", "submitter_id"):
                m.pop(k, None)
        m.update(deepcopy(raw))
        merged[raw["id"]] = m

        inv = {
            "id": m["id"], "title": m["title"], "run_order": m["run_order"],
            "file_name": f"{m['id']}.pdf", "render": m.get("render", "text"),
            "submitter_id": m["submitter_id"], "approval": m.get("approval"),
            "expected": m["expected"], "raw": m,
        }
        if inv["render"] == "corrupt":
            inv["sender_email"] = m["sender_email"]
            invs.append(inv)
            continue

        sup = suppliers[m["supplier"]]
        ov = m.get("overrides", {})
        lines, subtotal = [], Decimal("0")
        for ln in m["lines"]:
            qty, price = D(ln["quantity"]), D(ln["unit_price"])
            lt = q2(qty * price)
            if len(ln["description"]) > 52:
                raise ValueError(f"{m['id']}: description too long for the layout")
            lines.append({"description": ln["description"], "quantity": qty,
                          "unit_price": price, "line_total": lt})
            subtotal += lt
        if "subtotal" in ov:  # printed subtotal that does not match the lines
            subtotal = D(ov["subtotal"])
        gst = q2(subtotal * D(spec["meta"]["gst_rate"]))
        if "gst" in ov:
            gst = D(ov["gst"])
        total = subtotal + gst
        if "total" in ov:
            total = D(ov["total"])

        chk = m["amounts_check"]
        got = {"subtotal": subtotal, "gst": gst, "total": total}
        for k, v in chk.items():
            if got[k] != D(v):
                raise ValueError(f"{m['id']}: {k} is {got[k]} but amounts_check says {v}")

        abn = sup["abn"]
        if ov.get("abn_typo"):
            abn = break_abn(abn)
        local = sup.get("contact_local", "accounts")
        contact = ov.get("contact_email", f"{local}@{sup['email_domain']}")
        inv_date = date.fromisoformat(m["invoice_date"])
        inv.update({
            "supplier_id": m["supplier"], "vendor_name": sup["legal_name"], "address": sup["address"],
            "abn": abn, "invoice_number": m["invoice_number"], "invoice_date": inv_date,
            "due_date": inv_date + timedelta(days=m["terms_days"]), "po_number": m.get("po_number"),
            "currency": spec["meta"]["currency"], "contact_email": contact,
            "sender_email": m.get("sender_email", contact),
            "bank_bsb": ov.get("bank_bsb", sup["bsb"]),
            "bank_account": ov.get("bank_account", sup["account_number"]),
            "terms_days": m["terms_days"], "lines": lines,
            "subtotal": subtotal, "gst": gst, "total": total,
        })
        invs.append(inv)
    return vendors, invs


# ---------------------------------------------------------------- self-check (simulates the whole run)
def simulate(spec, vendors, invs):
    meta = spec["meta"]
    limit = meta["approval_limit_cents"]
    tol = meta["po_tolerance_pct"]
    window = meta["split_window_days"]
    max_d = meta["lookalike_max_distance"]
    gst_rate = D(meta["gst_rate"])
    people = {p["person_id"]: p for p in spec["people"]}
    pos = {p["po_number"]: dict(p, invoiced=0) for p in spec["purchase_orders"]}
    master = {v["vendor_id"]: v for v in vendors}
    rows, ledger, results = [], [], {}

    def post(row):
        v = master[row["vendor_id"]]
        entries = [("EXPENSE", v["default_gl_code"], row["sub"], 0),
                   ("GST_PAID", "1300", row["gst"], 0),
                   ("AP", "2100", 0, row["tot"])]
        if sum(e[2] for e in entries) != sum(e[3] for e in entries):
            raise ValueError(f"{row['id']}: unbalanced journal")
        ledger.extend(entries)
        if row["po"] in pos:
            pos[row["po"]]["invoiced"] += row["sub"]

    for inv in sorted(invs, key=lambda i: i["run_order"]):
        row = {"id": inv["id"], "submitter": inv["submitter_id"], "vendor_id": None, "norm": None,
               "flags": [], "po": None, "sub": 0, "gst": 0, "tot": 0, "date": None}
        if inv["render"] != "text":
            row.update(flags=["UNREADABLE"], status="REJECTED_UNREADABLE")
            rows.append(row)
        else:
            sub, gst, tot = cents(inv["subtotal"]), cents(inv["gst"]), cents(inv["total"])
            row.update(sub=sub, gst=gst, tot=tot, po=inv["po_number"], date=inv["invoice_date"])
            flags = []
            vendor = None
            if not abn_valid(inv["abn"]):
                flags.append("ABN_INVALID")
            else:
                vendor = next((v for v in vendors if v["abn"] == inv["abn"] and v["active"]), None)
                if vendor is None:
                    flags.append("UNKNOWN_VENDOR")
            if vendor:
                row["vendor_id"] = vendor["vendor_id"]
                row["norm"] = norm_invoice_number(inv["invoice_number"])
                if any(p["vendor_id"] == row["vendor_id"] and p["norm"] == row["norm"]
                       and p["status"] not in ("REJECTED_UNREADABLE", "EXTRACTION_FAILED") for p in rows):
                    row.update(flags=["DUPLICATE"], status="REJECTED_DUPLICATE",
                               after_intake="REJECTED_DUPLICATE", decision="")
                    rows.append(row)
                    results[inv["id"]] = row
                    continue
                # D2: same vendor, total and invoice date as an earlier invoice, but a different number.
                if any(p["vendor_id"] == row["vendor_id"] and p["norm"] != row["norm"]
                       and p["date"] == inv["invoice_date"] and p["tot"] == tot
                       and p["status"] not in ("REJECTED_UNREADABLE", "EXTRACTION_FAILED",
                                               "REJECTED_DUPLICATE") for p in rows):
                    flags.append("NEAR_DUPLICATE")
                if (digits(inv["bank_bsb"]), digits(inv["bank_account"])) != \
                        (digits(vendor["bsb"]), digits(vendor["account_number"])):
                    flags.append("BANK_CHANGED")
                dom = vendor["email_domain"]
                diffs = {e.split("@")[-1].lower() for e in (inv["sender_email"], inv["contact_email"])} - {dom}
                dists = [lev(d, dom) for d in diffs]
                if any(1 <= x <= max_d for x in dists):
                    flags.append("LOOKALIKE_DOMAIN")
                if any(x > max_d for x in dists):
                    flags.append("DOMAIN_MISMATCH")
            line_sum = sum(cents(l["quantity"] * l["unit_price"]) for l in inv["lines"])
            if abs(line_sum - sub) > len(inv["lines"]):
                flags.append("LINE_SUM_MISMATCH")
            exp_gst = int((Decimal(sub) * gst_rate).quantize(Decimal(1), rounding=ROUND_HALF_UP))
            if abs(gst - exp_gst) > 1:
                flags.append("GST_MISMATCH")
            if sub + gst != tot:
                flags.append("TOTAL_MISMATCH")
            po = inv["po_number"]
            if not po:
                flags.append("NO_PO")
            elif vendor:
                prow = pos.get(po)
                if prow is None:
                    flags.append("PO_NOT_FOUND")
                elif prow["vendor_id"] != vendor["vendor_id"]:
                    flags.append("PO_VENDOR_MISMATCH")
                elif sub * 100 > (prow["amount_ex_gst_cents"] - prow["invoiced"]) * (100 + tol):
                    flags.append("PO_OVER_TOLERANCE")
            if vendor and tot <= limit:
                near = [p for p in rows if p["vendor_id"] == vendor["vendor_id"]
                        and not p["status"].startswith("REJECTED") and p["tot"] <= limit
                        and abs((p["date"] - inv["invoice_date"]).days) <= window]
                if near and tot + sum(p["tot"] for p in near) > limit:
                    flags.append("SPLIT_SUSPECTED")
            if tot > limit:
                flags.append("OVER_APPROVAL_LIMIT")
            row["flags"] = flags
            row["status"] = "PENDING_APPROVAL" if flags else "AUTO_POSTED"
            rows.append(row)
            if row["status"] == "AUTO_POSTED":
                post(row)

        row["after_intake"] = row["status"]
        row["decision"] = ""
        appr = inv["approval"]
        if appr:
            person = people.get(appr["by"])
            if row["status"] != "PENDING_APPROVAL":
                res = "STALE_OR_UNKNOWN"
            elif not person or not person["can_approve"]:
                res = "NOT_AN_APPROVER"
            elif person["person_id"] == row["submitter"]:
                res = "SELF_APPROVAL"
            elif appr["action"] == "Approve" and any(f in NOT_APPROVABLE for f in row["flags"]):
                res = "NOT_APPROVABLE"
            elif appr["action"] == "Approve" and row["tot"] > person["approval_limit_cents"]:
                res = "ABOVE_AUTHORITY"
            elif (appr["action"] == "Approve" and "BANK_CHANGED" in row["flags"]
                  and not (appr["callback_verified"] and appr["call_reference"].strip())):
                res = "CALLBACK_REQUIRED"
            else:
                res = "ACCEPTED"
            row["decision"] = res
            if res == "ACCEPTED":
                if appr["action"] == "Approve":
                    post(row)
                    row["status"] = "APPROVED_POSTED"
                else:
                    row["status"] = "REJECTED_BY_APPROVER"
        results[inv["id"]] = row
    return results, ledger


def self_check(spec, vendors, invs):
    results, ledger = simulate(spec, vendors, invs)
    bad = []
    print(f"{'TC':5}{'flags (computed)':36}{'intake':22}{'decision':18}{'final':22}ok")
    for inv in sorted(invs, key=lambda i: i["run_order"]):
        r, e = results[inv["id"]], inv["expected"]
        ok = (set(r["flags"]) == set(e["flags"]) and r["after_intake"] == e["status_after_intake"]
              and r["decision"] == e["decision_result"] and r["status"] == e["final_status"])
        print(f"{inv['id']:5}{';'.join(r['flags']) or '-':36}{r['after_intake']:22}"
              f"{r['decision'] or '-':18}{r['status']:22}{'yes' if ok else 'NO'}")
        if not ok:
            bad.append(inv["id"])
    counts = {}
    for r in results.values():
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    exp = spec["expected_totals"]
    tot = {
        "status_counts": counts,
        "ledger_rows": len(ledger),
        "expense_cents": sum(e[2] for e in ledger if e[0] == "EXPENSE"),
        "gst_cents": sum(e[2] for e in ledger if e[0] == "GST_PAID"),
        "ap_cents": sum(e[3] for e in ledger if e[0] == "AP"),
    }
    print("\nTotals:", json.dumps(tot, sort_keys=True))
    if tot != exp:
        print("Expected:", json.dumps(exp, sort_keys=True))
        bad.append("TOTALS")
    if bad:
        sys.exit(f"SELF-CHECK FAILED: {', '.join(bad)}")
    print(f"\nSelf-check OK: {len(invs)} cases, ledger balanced "
          f"(expense {fmt_cents(tot['expense_cents'])} + GST {fmt_cents(tot['gst_cents'])} "
          f"= AP {fmt_cents(tot['ap_cents'])}).")


# ---------------------------------------------------------------- drawing
def layout(inv, buyer):
    """Return drawing commands in points, origin top-left."""
    cmds = []

    def text(x, y, s, size=10, bold=False, align="l", grey=0.0):
        cmds.append(("text", x, y, s, size, bold, align, grey))

    def line(x1, y1, x2, y2, w=0.8):
        cmds.append(("line", x1, y1, x2, y2, w))

    L, R = 50, 545
    text(L, 62, inv["vendor_name"], 15, True)
    text(R, 62, "TAX INVOICE", 20, True, "r")
    text(L, 80, inv["address"], 9)
    text(L, 93, f"ABN {fmt_abn(inv['abn'])}", 9)
    text(L, 106, f"Email: {inv['contact_email']}", 9)
    line(L, 122, R, 122, 1.2)

    text(L, 148, "Bill to", 9, True)
    text(L, 162, buyer["name"], 10)
    text(L, 175, buyer["address"], 9)

    meta_rows = [("Invoice number", inv["invoice_number"]),
                 ("Invoice date", fmt_date(inv["invoice_date"])),
                 ("Due date", fmt_date(inv["due_date"]))]
    if inv["po_number"]:
        meta_rows.append(("PO number", inv["po_number"]))
    meta_rows.append(("Currency", inv["currency"]))
    y = 148
    for label, val in meta_rows:
        text(340, y, label, 9, True)
        text(R, y, val, 10, False, "r")
        y += 14

    ty = 245
    text(L, ty, "Description", 9, True)
    text(390, ty, "Qty", 9, True, "r")
    text(470, ty, "Unit price", 9, True, "r")
    text(R, ty, "Amount", 9, True, "r")
    line(L, ty + 6, R, ty + 6)
    y = ty + 23
    for ln in inv["lines"]:
        text(L, y, ln["description"], 10)
        text(390, y, fmt_qty(ln["quantity"]), 10, False, "r")
        text(470, y, fmt_money(ln["unit_price"]), 10, False, "r")
        text(R, y, fmt_money(ln["line_total"]), 10, False, "r")
        y += 17
    line(L, y - 8, R, y - 8)

    y += 10
    text(400, y, "Subtotal (ex GST)", 10)
    text(R, y, fmt_money(inv["subtotal"]), 10, False, "r")
    y += 16
    text(400, y, "GST (10%)", 10)
    text(R, y, fmt_money(inv["gst"]), 10, False, "r")
    y += 18
    line(400, y - 12, R, y - 12)
    text(400, y, f"Total {inv['currency']} (incl. GST)", 10, True)
    text(R, y, fmt_money(inv["total"]), 10, True, "r")

    y += 50
    text(L, y, "Payment details", 9, True)
    text(L, y + 14, f"BSB: {inv['bank_bsb']}", 10)
    text(L, y + 28, f"Account number: {inv['bank_account']}", 10)
    text(L, y + 46, f"Payment terms: {inv['terms_days']} days from invoice date.", 9)
    text(L, 800, "Sample invoice with invented data, made for software testing only.", 8, False, "l", 0.45)
    return cmds


def render_text_pdf(cmds, path):
    c = canvas.Canvas(str(path), pagesize=(PAGE_W, PAGE_H), invariant=1)
    c.setAuthor("Invoice Control Desk test data")
    for cmd in cmds:
        if cmd[0] == "text":
            _, x, y, s, size, bold, align, grey = cmd
            c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
            c.setFillGray(grey)
            draw = {"l": c.drawString, "r": c.drawRightString, "c": c.drawCentredString}[align]
            draw(x, PAGE_H - y, s)
        else:
            _, x1, y1, x2, y2, w = cmd
            c.setLineWidth(w)
            c.setStrokeGray(0)
            c.line(x1, PAGE_H - y1, x2, PAGE_H - y2)
    c.showPage()
    c.save()


def render_image_pdf(cmds, path, dpi=150):
    """Draw the invoice onto a bitmap and put only the bitmap in the PDF: no text layer."""
    scale = dpi / 72
    img = Image.new("L", (round(PAGE_W * scale), round(PAGE_H * scale)), 255)
    draw = ImageDraw.Draw(img)
    fonts = {}
    for cmd in cmds:
        if cmd[0] == "text":
            _, x, y, s, size, bold, align, grey = cmd
            px = max(1, round(size * scale))
            font = fonts.setdefault(px, ImageFont.load_default(size=px))
            anchor = {"l": "ls", "r": "rs", "c": "ms"}[align]
            fill = round(grey * 255)
            draw.text((x * scale, y * scale), s, font=font, fill=fill, anchor=anchor)
            if bold:
                draw.text((x * scale + 1, y * scale), s, font=font, fill=fill, anchor=anchor)
        else:
            _, x1, y1, x2, y2, w = cmd
            draw.line([(x1 * scale, y1 * scale), (x2 * scale, y2 * scale)],
                      fill=0, width=max(1, round(w * scale)))
    img = img.rotate(0.6, resample=Image.BICUBIC, fillcolor=255)  # slightly crooked, like a scan
    img = img.filter(ImageFilter.GaussianBlur(0.7))
    c = canvas.Canvas(str(path), pagesize=(PAGE_W, PAGE_H), invariant=1)
    c.drawImage(ImageReader(img), 0, 0, width=PAGE_W, height=PAGE_H)
    c.showPage()
    c.save()


# ---------------------------------------------------------------- outputs
def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def bool_s(b):
    return "true" if b else "false"


def write_all(spec, vendors, invs):
    pdfs, fixtures, seed = OUT / "pdfs", OUT / "fixtures", OUT / "seed"
    for d in (pdfs, fixtures, seed, OUT / "inbox"):
        d.mkdir(parents=True, exist_ok=True)

    for inv in invs:
        path = pdfs / inv["file_name"]
        if inv["render"] == "text":
            render_text_pdf(layout(inv, spec["buyer"]), path)
        elif inv["render"] == "image":
            render_image_pdf(layout(inv, spec["buyer"]), path)
    for inv in invs:  # corrupt files last: they copy the start of another PDF
        if inv["render"] == "corrupt":
            src = pdfs / f"{inv['raw']['corrupt_source']}.pdf"
            (pdfs / inv["file_name"]).write_bytes(src.read_bytes()[: inv["raw"]["corrupt_bytes"]])

    for inv in invs:
        if inv["render"] != "text":
            continue  # unreadable cases stop before extraction, so they have no fixture
        fx = {
            "vendor_name": inv["vendor_name"], "vendor_abn": fmt_abn(inv["abn"]),
            "invoice_number": inv["invoice_number"], "invoice_date": inv["invoice_date"].isoformat(),
            "due_date": inv["due_date"].isoformat(), "po_number": inv["po_number"],
            "currency": inv["currency"], "contact_email": inv["contact_email"],
            "bank_bsb": inv["bank_bsb"], "bank_account": inv["bank_account"],
            "lines": [{"description": l["description"], "quantity": num(l["quantity"]),
                       "unit_price": num(l["unit_price"]), "line_total": num(l["line_total"])}
                      for l in inv["lines"]],
            "subtotal": num(inv["subtotal"]), "gst": num(inv["gst"]), "total": num(inv["total"]),
        }
        (fixtures / f"{inv['id']}.json").write_text(
            json.dumps(fx, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    write_csv(seed / "vendors.csv",
              ["vendor_id", "legal_name", "abn", "email_domain", "bsb", "account_number", "default_gl_code", "active"],
              [[v["vendor_id"], v["legal_name"], v["abn"], v["email_domain"], v["bsb"],
                v["account_number"], v["default_gl_code"], bool_s(v["active"])] for v in vendors])
    write_csv(seed / "purchase_orders.csv",
              ["po_number", "vendor_id", "amount_ex_gst_cents", "invoiced_ex_gst_cents"],
              [[p["po_number"], p["vendor_id"], p["amount_ex_gst_cents"], 0] for p in spec["purchase_orders"]])
    write_csv(seed / "people.csv",
              ["person_id", "name", "role", "can_approve", "approval_limit_cents"],
              [[p["person_id"], p["name"], p["role"], bool_s(p["can_approve"]), p["approval_limit_cents"]]
               for p in spec["people"]])
    tc_rows = []
    for inv in sorted(invs, key=lambda i: i["run_order"]):
        a, e = inv["approval"], inv["expected"]
        tc_rows.append([
            inv["id"], inv["run_order"], inv["file_name"], inv["submitter_id"], inv["sender_email"],
            a["action"] if a else "", a["by"] if a else "",
            bool_s(a["callback_verified"]) if a else "", a["call_reference"] if a else "",
            ";".join(e["flags"]), e["status_after_intake"], e["decision_result"], e["final_status"],
        ])
    write_csv(seed / "test_cases.csv",
              ["test_case_id", "run_order", "file_name", "submitter_id", "sender_email", "approval_action",
               "approval_by", "callback_verified", "call_reference", "expected_flags",
               "expected_status_after_intake", "expected_decision_result", "expected_final_status"],
              tc_rows)
    print(f"Wrote {len(invs)} PDFs, {sum(1 for i in invs if i['render'] == 'text')} fixtures and 4 seed CSVs under {OUT}")


def main():
    spec = load_spec()
    vendors, invs = build(spec)
    self_check(spec, vendors, invs)
    if "--check-only" in sys.argv:
        return
    write_all(spec, vendors, invs)


if __name__ == "__main__":
    main()
