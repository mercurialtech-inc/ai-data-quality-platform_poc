# Laundry reconciliation V3 — business policy and data catalog

Version V3 | Authority: demonstration policy, not actual WASH policy.
Evaluation snapshot: end of November 20, 2026. All monetary values are in a single demo currency; use exact decimal arithmetic. Source and reporting dates: Oct 31–Nov 19, 2026. The bank statement is complete for the fixture through the snapshot. Do not use today's date to evaluate this snapshot.

## Business definitions

### Gross Revenue
sum completed customer payments, grouped by the payment's location and payment date. Cancelled payments are excluded.
### Net Revenue
Gross Revenue less processed refunds recognized on the refund date at the original payment's location. Pending refunds are excluded. A refund-only day can have negative Net Revenue. Multiple refunds can reference one payment; avoid duplicating payments. The combined event dates must be preserved before aggregation. Daily reporting grain is location/date. Reports exist for all observed source event dates, including dates with no eligible activity; there is no requirement for an entirely inactive date outside that coverage.
### Expected settlement
eligible payments less processed refunds less the processor fee, at payout grain. The fixture uses a flat $2 fee per payout. Payouts batch two consecutive calendar days of events by location and vendor, with the payout initiated on the second day. A refund belongs to the batch containing its refund date. Each eligible event is assigned exactly once; cancelled payments and pending refunds are never included. Compare source values to components and component totals to the processor's stated payout.
### Bank amount
sum all positively valued, confirmed linked bank entries posted on or before the investigation date. No confirmed deposit means zero received; do not invent a match.
### Settlement deadline
payout date plus two calendar days for both vendors. A deposit on the due date counts as timely. This is distinct from the two-day batching interval.
### Amount status
PASS if cumulative actual equals expected; FAIL if overpaid, or underpaid at/after the end of the deadline; PENDING if underpaid before the deadline.
### Timeliness status
PASS when cumulative deposits on or before the deadline (and as of the investigation date) reach the expected amount; FAIL if that amount is not reached by end of deadline; otherwise PENDING. An excess payment is an amount failure even if timing passes. MAX(posting_date) is descriptive, not a sufficient timeliness test. No bank entries means NULL last deposit date. Overall FAIL if either check fails; otherwise PENDING if either is pending; otherwise PASS. Zero tolerance for discrepancies.
