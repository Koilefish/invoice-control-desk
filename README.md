# Invoice Control Desk

A self-hosted n8n project that reads a supplier invoice, runs accounts payable control checks in code, sends exceptions to a person, and posts accepted invoices to a simple ledger.

All companies, people, ABNs and bank details are invented. This is a portfolio project, not production software: **nobody signs in to the forms**. See [Limitations](#limitations).

## The problem

Paying a supplier invoice moves real money, and the errors are easy to miss by eye: the same invoice sent twice, changed bank details, a look-alike email domain, GST that does not add up, spending beyond a purchase order, or a large bill split into smaller ones to avoid approval.

This project turns those checks into written rules that run the same way every time, records why an invoice was stopped, and keeps a person in charge of the exceptions.

**The design rule: code calculates and decides, AI only reads text.** Gemini turns invoice text into fields. Amounts, checksums, matching and routing are done in n8n Code nodes, in integer cents.

## How it works

```mermaid
flowchart TD
  S["Submit form: PDF, submitter, sender email"] --> T["Extract PDF text"]
  R["Test runner: 27 seeded cases"] --> T
  T -->|no readable text| U["REJECTED_UNREADABLE"]
  T -->|form submission| G["Gemini: text to fields"]
  T -->|test run| F["Fixture: saved fields"]
  G --> V["Validate and normalise"]
  F --> V
  V -->|missing or invalid| X["EXTRACTION_FAILED"]
  V --> C["Control rules"]
  C -->|duplicate| D["REJECTED_DUPLICATE"]
  C -->|no flags and total up to AUD 5,000| P["Post to ledger: AUTO_POSTED"]
  C -->|any review flag| W["PENDING_APPROVAL"]
  W --> A["Approval form and decision rules"]
  A -->|approve| Q["Post to ledger: APPROVED_POSTED"]
  A -->|reject| J["REJECTED_BY_APPROVER"]
  A -->|refused| W
  P --> CF["Cash-due forecast"]
  Q --> CF
```

Invoices are saved to the `invoices` table with their status and flags. That table is the exception list. Events are written to `audit log`, and workflow crashes are logged by an error handler.

| Workflow | Job |
|---|---|
| ICD-1 Intake | Submit form, saves the PDF |
| ICD-2 Process invoice | Reading, validation, control rules, routing |
| ICD-3 Approval | Approval form and decision rules |
| ICD-4 Post to ledger | Balanced journal: expense, GST paid, accounts payable |
| ICD-5 Test runner | Resets the data and runs the 27 cases |
| ICD-6 Cash forecast | Accounts payable grouped by days until due |
| ICD-9 Error handler | Logs crashes to the audit log |

### Controls

| Check | What happens |
|---|---|
| Unreadable PDF, or missing or invalid fields | Rejected |
| Same vendor and invoice number as before | Rejected |
| Same vendor, total and invoice date as an earlier invoice, different number | Held for approval |
| Invalid ABN, unknown vendor, wrong or look-alike email domain | Held; cannot be approved, only rejected |
| Line, GST or total arithmetic wrong | Held; cannot be approved, only rejected |
| Bank details missing or different from the vendor record | Held; approval needs a call-back tick and reference |
| No PO, PO not found or another vendor's, over PO by more than 2% | Held for approval |
| Possible split invoice, or total over AUD 5,000 | Held for approval |

The approver must be allowed to approve, have a high enough limit and not be the named submitter. These rules use names picked from a dropdown, so they test the logic, not identity.

## Setup

Tested on Pop!_OS 26.04 with Docker Engine 29.10.2, Compose 5.8.1 and n8n 3.6.5. Docker does not officially support Pop!_OS. You need Git and a Gemini API key. The key is required even to run only the tests, because ICD-2 will not publish without a credential.

The commands assume your user ID is 1000 (check with `id -u`), so that n8n can write to `test-data/inbox/`.

### 1. Start n8n

```bash
git clone https://github.com/Koilefish/invoice-control-desk.git
cd invoice-control-desk
cp .env.example .env
openssl rand -hex 32
```

Open `.env` and replace the `RUNNERS_TOKEN` value with the string printed by the last command. Then:

```bash
sudo docker compose up -d
```

Open `http://127.0.0.1:5678` and create the owner account.

### 2. Create the data tables

In the **Data tables** tab, create each table by importing a CSV. Use these names exactly, with spaces: the workflows find tables by name.

| Table name | CSV to import | Columns that must not be String |
|---|---|---|
| `vendors` | `test-data/seed/vendors.csv` | `active`: Boolean |
| `purchase orders` | `test-data/seed/purchase_orders.csv` | both `_cents` columns: Number |
| `people` | `test-data/seed/people.csv` | `can_approve`: Boolean; `approval_limit_cents`: Number |
| `test cases` | `test-data/seed/test_cases.csv` | `run_order`: Number |
| `invoices` | `test-data/templates/invoices.csv` | all `_cents` columns: Number |
| `audit log` | `test-data/templates/audit_log.csv` | none |
| `ledger` | `test-data/templates/ledger.csv` | `line_no` and both `_cents` columns: Number |
| `test results` | `test-data/templates/test_results.csv` | `passed`: Boolean |

Check the guessed types before creating each table. `abn`, `account_number`, `default_gl_code` and `callback_verified` must be String.

The four files in `templates/` contain one sample row. **Delete that row** after importing.

### 3. Import the workflows

```bash
sudo docker compose cp workflows n8n:/tmp/workflows
sudo docker compose exec -u node n8n n8n import:workflow --separate --input=/tmp/workflows
```

Refresh the browser. Open **ICD-2 Process invoice**, open the **Read with Gemini** node, create a credential with your API key and select it. Save.

Publish the workflows in this order: ICD-9, ICD-4, ICD-2, ICD-3, ICD-1, ICD-5, ICD-6.

### 4. Try one invoice with Gemini

Do this first, while the tables are empty. Open `http://127.0.0.1:5678/form/icd-submit` and submit:

- File: `test-data/pdfs/TC09.pdf`
- Submitter: `P01 Sam Ito`
- Sender email: `accounts@ironbarkfm.example`

Expected: `PENDING_APPROVAL` with `BANK_CHANGED`.

Use invented invoices only. The invoice text is sent to Google's Gemini free tier, where it may be used to improve Google products and read by human reviewers.

### 5. Run the test suite

> **Warning:** this deletes every row in `invoices`, `ledger`, `audit log` and `test results`, and resets the purchase order totals. It asks for no sign-in.

Open `http://127.0.0.1:5678/form/icd-run-tests`, tick the box and submit. Expected: `27/27 test cases passed` and `Ledger check passed`.

### Other forms

- Approval: open the `approval_url` of a `PENDING_APPROVAL` row in `invoices`.
- Cash-due forecast: `http://127.0.0.1:5678/form/icd-forecast`

To stop: `sudo docker compose down`. Data stays in the `n8n_data` volume, which this project does not back up.

## Test results

Details are in [test-data/results](test-data/results/RESULTS.md).

### Seeded suite: 27/27 on fixture data

Code tested: commit `509922e`, 27 December 2026. All 27 cases and the ledger check passed: 15 ledger rows, debits, credits and accounts payable each AUD 20,144.69.

**The suite does not test AI reading.** It uses fixture files written by the same script that made the PDFs. It shows that these control rules give the expected results on these cases.

### Gemini 3.5 Flash Lite: tried on six invoices

Six invoices were tried during the project (TC01, TC03, TC09, TC11, TC13, TC17). Results were checked and recorded for four of them on commit `1d2d601`, before the near-duplicate check was added:

| Case | Status | Flags |
|---|---|---|
| TC09 | PENDING_APPROVAL | BANK_CHANGED |
| TC11 | PENDING_APPROVAL | LOOKALIKE_DOMAIN |
| TC13 | PENDING_APPROVAL | GST_MISMATCH |
| TC17 | PENDING_APPROVAL | UNKNOWN_VENDOR; NO_PO |

All six come from one layout script. This is a spot check, **not an accuracy measure**.

### Cash-due forecast: one manual check

After a suite run, the forecast as of 2026-12-26 showed AUD 20,144.69 in total: 13,049.69 due in 0 to 7 days, 7,095.00 due in 8 to 14 days and nothing in the other groups. This matches the due dates and totals of the five posted test invoices. Other dates, including overdue amounts, were not tested.

### What the suite does not cover

The suite would still pass 27/27 with any of these switched off: E1 (required fields), E2 (values found in the PDF text), the part of the line sum check for a missing quantity or price, the unknown or already-decided invoice rule, the BSB comparison, the call reference requirement and the guard against posting twice. Some were checked by hand during the build. Boundary values, such as exactly AUD 5,000 or exactly 2% over a PO, were not tested, and neither was a successful approval after a call-back. Whether the near-duplicate check ignores rejected and unreadable invoices is not tested. Approving a near-duplicate was checked by hand once (TC21).

## Screenshots

![Test suite result: 27/27 passed](docs/screenshots/test-suite.png)

![Approval form](docs/screenshots/approval-form.png)

![Cash-due forecast](docs/screenshots/cash-forecast.png)

## Limitations

Planned improvements are listed in [BACKLOG.md](BACKLOG.md).

**Identity and approval**

- Nobody is authenticated on any form. Submitter and approver are picked from dropdowns and not checked on the server, so self-approval can be bypassed by naming someone else as submitter. Only binding to `127.0.0.1` limits access. n8n offers its own user authentication for forms; this project does not use it.
- The approval form shows no vendor, amount, flags or PDF. There are no vendor phone numbers for the call-back.
- A refused decision still writes the approver and decision to the pending invoice row.
- Vendor identity rests on the ABN and a sender email typed by the submitter. The vendor name is not checked.

**Fraud and duplicates**

- An invoice is rejected as a duplicate only when the vendor and normalised number match. With a different number it is held only if the vendor, total and invoice date all match, so a copy with a new number and a changed total or date can still post automatically.
- Two genuine invoices with the same total and date are also held. The approval form does not show which invoice was matched; that is recorded in `flags_json` in the `invoices` table.
- `BOS-2026-0117` and `BOS-2026-117` are treated as different, while `INV-11-2` matches `INV-1-12`. A corrected invoice needs a new number, and a fake invoice can use up a future one.
- False bank details shown in a picture, with genuine details in hidden text, would pass. A person has to view the PDF.
- A duplicate does not record changed bank details.

**Limits and purchase orders**

- Split detection compares only invoices of AUD 5,000 or less dated within 7 days. It does not detect splits under an approver's limit, and the first invoice of a pair can post automatically.
- Purchase orders are not rechecked at approval, and pending invoices are not counted against each other, so a PO can be overspent. Approving another vendor's PO uses that vendor's budget.

**Reading invoices**

- Text PDFs only. A blank currency is treated as AUD, and every line is assumed taxable at 10% GST.
- The grounding check only looks for the invoice number, ABN and total somewhere in the text. A total printed without a thousands comma fails.
- Unit prices with more than two decimals give a line sum mismatch. Malformed AI output in the line list can crash the validation step.
- Invoice text goes straight into the prompt. Hidden instructions in an invoice were not tried.

**Reliability**

- Posting is not all-or-nothing, `AUTO_POSTED` is saved before posting, and the audit log is not enforced as append-only.
- Simultaneous copies and requests from a malicious web page to the local forms were not tried.
- The test runner does not compare the status straight after intake, and its title can read 27/27 while the ledger check fails.

**Forecast and data**

- The forecast assumes nothing has been paid.
- Generated ABNs pass the checksum but are not checked against the Australian Business Register, so one could match a real business.
