# Test results

All data is invented.

## Seeded test suite (fixture extractor)

Commit `509922e`, 27 December 2026. 27/27 test cases passed and the ledger check passed: 15 rows, debits and credits AUD 20,144.69 each, accounts payable AUD 20,144.69.
Per-case results: [suite-fixture.csv](suite-fixture.csv) (run `RUN-979`).

The fixture extractor reads JSON files written by the same script that made the PDFs. This run tests the control rules, not invoice reading.

### Near-duplicate check

| Case | TC03 sent again with | Status | Flags |
|---|---|---|---|
| TC21 | a new number | PENDING_APPROVAL | NEAR_DUPLICATE |
| TC22 | a new number and date, no PO | PENDING_APPROVAL | NO_PO |
| TC23 | a new number and total, no PO | PENDING_APPROVAL | NO_PO |

TC01 to TC20 kept their expected results. In a simulation of the rule code outside n8n, removing the rule, its date condition or its total condition each made one of TC21 to TC23 fail. Approving TC21 by hand gave APPROVED_POSTED.

### Checks the earlier suite missed

| Case | What is wrong | Status | Flags |
|---|---|---|---|
| TC24 | PO number does not exist | PENDING_APPROVAL | PO_NOT_FOUND |
| TC25 | PO belongs to another vendor | PENDING_APPROVAL | PO_VENDOR_MISMATCH |
| TC26 | lines do not add up to the subtotal | PENDING_APPROVAL | LINE_SUM_MISMATCH |
| TC27 | sender domain differs from the vendor record | PENDING_APPROVAL | DOMAIN_MISMATCH |

The workflow rules were not changed for these cases. In a simulation of the rule code outside n8n, switching off any one of the four checks made at least one of TC24 to TC27 fail.

## Gemini extractor (Gemini 3.5 Flash Lite)

Commit `1d2d601`, 26 December 2026. Not rerun since.

Four invoices submitted through the form, checked by hand in the `invoices` table.

| Case | Status | Flags | Value checked |
|---|---|---|---|
| TC09 | PENDING_APPROVAL | BANK_CHANGED | BSB 000777 and account 77001234 read from the PDF |
| TC11 | PENDING_APPROVAL | LOOKALIKE_DOMAIN | contact email kept the zero in `bluegum0ffice` |
| TC13 | PENDING_APPROVAL | GST_MISMATCH | GST read as printed (AUD 110.00), not corrected |
| TC17 | PENDING_APPROVAL | UNKNOWN_VENDOR; NO_PO | vendor name Coral Coast Consulting |

Four of four as expected. This is a small spot check on layouts made by one script, not an accuracy measure.

## Failing closed on bank details

Commit `1d2d601`. With the BSB and account removed from the TC09 fixture, the invoice stayed PENDING_APPROVAL with BANK_CHANGED and nothing was posted. The fixture was restored afterwards.
