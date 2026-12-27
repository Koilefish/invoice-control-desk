# Backlog

Improvements taken from the README limitations, one at a time. Ordered by value for a finance role against effort.
Effort: S = one session, M = two or three, L = more.

| # | Item | Value | Effort | Status |
|---|---|---|---|---|
| 1 | Hold near-duplicates: same vendor, total and invoice date, different number | High | S | Done (`f993252`) |
| 2 | Test what the suite misses: exact limits (AUD 5,000, 2% over a PO, day 7 and 8), PO matching, line sum, domain mismatch, approval after a call-back | High | S | Partly done (`509922e`): PO matching, line sum, domain mismatch. Left: exact limits, approval after a call-back |
| 3 | Reconciliation check: every posted invoice has its ledger rows, and PO totals agree with the ledger | High | S | |
| 4 | Recheck the PO balance at approval, and count pending invoices against it | High | M | |
| 5 | Show the approver the vendor, amount and flags before deciding | High | M | |
| 6 | Detect splits that stay under an approver's limit | Medium | S | |
| 7 | Small control gaps: record changed bank details on duplicates, check the vendor name, do not write a refused decision to the invoice | Medium | S | |
| 8 | Record payments, so the forecast shows only unpaid invoices | High | L | |
| 9 | GST-free and mixed-GST lines | Medium | M | |
| 10 | Signed-in users on the forms | Medium | M | |
| 11 | Measure Gemini reading on varied layouts, including hidden instructions | Medium | L | |

Not planned: simultaneous submissions, requests from a malicious web page, and false bank details drawn as a picture. These stay in the README limitations.
