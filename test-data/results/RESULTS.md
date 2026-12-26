# Test results

Code tested: commit `1d2d601`. Date: 26 December 2026. All data is invented.

## Seeded test suite (fixture extractor)

20/20 test cases passed and the ledger check passed: 15 rows, debits and credits AUD 20,144.69 each, accounts payable AUD 20,144.69.
Per-case results: [suite-fixture.csv](suite-fixture.csv) (run `RUN-833`).

The fixture extractor reads JSON files written by the same script that made the PDFs. This run tests the control rules, not invoice reading.

## Gemini extractor (Gemini 3.5 Flash Lite)

Four invoices submitted through the form, checked by hand in the `invoices` table.

| Case | Status | Flags | Value checked |
|---|---|---|---|
| TC09 | PENDING_APPROVAL | BANK_CHANGED | BSB 000777 and account 77001234 read from the PDF |
| TC11 | PENDING_APPROVAL | LOOKALIKE_DOMAIN | contact email kept the zero in `bluegum0ffice` |
| TC13 | PENDING_APPROVAL | GST_MISMATCH | GST read as printed (AUD 110.00), not corrected |
| TC17 | PENDING_APPROVAL | UNKNOWN_VENDOR; NO_PO | vendor name Coral Coast Consulting |

Four of four as expected. This is a small spot check on layouts made by one script, not an accuracy measure.

## Failing closed on bank details

With the BSB and account removed from the TC09 fixture, the invoice stayed PENDING_APPROVAL with BANK_CHANGED and nothing was posted. The fixture was restored afterwards.
