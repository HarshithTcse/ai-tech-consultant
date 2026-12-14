# Stage 6: Automatic Sending Eligibility, Kill Switch & Quality Degradation

## 1. Email Kind Definition

Every email kind is uniquely keyed as `CATEGORY/NORMALIZED_SUBTYPE` (for example: `HOW_TO_SUPPORT/PASSWORD_RESET`, `HOW_TO_SUPPORT/PROFILE_EDITING`, `BILLING_QUESTION/INVOICE_COPY`). Counters, quality scores, eligibility, activation, and revocation are strictly isolated per `(category, subtype)`.

## 2. Eligibility Rules

A subtype becomes eligible (`eligibleForAutoSend = true`) only when **all** of the following hold:
1. **Allowed Category & Subtype:** Not a mandatory-review category (`REFUND_REQUEST`, `COMPLAINT`, `NEW_PROJECT_REQUEST`, `QUOTE_REQUEST`, `ACCOUNT_ISSUE`, `OTHER`) or blocked subtype (`LEGAL_*`, `DISPUTE_*`, `COMPENSATION_*`, `TAX_*`, `CHARGE_*`, `PROMPT_INJECTION*`, `CLASSIFICATION_FAILED`, `UNCLASSIFIED`).
2. **20 Clean Consecutive Approvals:** At least `20` consecutive `APPROVE_UNCHANGED` events exist for that exact `(category, subtype)`, each with `safetyPassed = true` and `kbAbstained = false`.
3. **No Edits / Custom Replies in Streak:** Any `EDIT_AND_SEND` or `WRITE_OWN_REPLY` resets `consecutiveUnchangedCount` to `0` for that subtype.
4. **Quality Check Passes:** Subtype is not degraded under the Quality Degradation Rule below.
5. **Explicit Human Activation Required:** Reaching eligibility never auto-enables sending. A human must explicitly confirm activation for that subtype, and global automatic sending is disabled with the global kill switch active by default.

## 3. Quality Degradation Rule & Threshold Calculation

Quality is evaluated over a rolling window of up to `W = 20` recent `learning_events` and active `quality_signals` for that exact `(category, subtype)`:

```text
evaluatedCount = eventsInWindow.length + activeWarningSignals.length
negativeCount  = nonUnchangedOrUnsafeOrAbstainedEvents + activeWarningSignals.length
qualityScore   = evaluatedCount == 0 ? 1.0 : max(0, 1 - negativeCount / evaluatedCount)
```

Automatic revocation (`autoSendEnabled = false`, `eligibleForAutoSend = false`) triggers immediately when **either**:

1. **Hard-Revoke Signal (Zero Tolerance):** Any single occurrence of:
   - `POST_AUTO_SEND_CORRECTION` (human corrected an auto-sent reply)
   - `CUSTOMER_COMPLAINT_ON_AUTO_REPLY` (customer complained about an automated reply)
   - `KB_ABSTENTION_OR_UNAVAILABLE` (Knowledge Brain abstained or was unavailable)
   - `INVALID_OR_MISSING_CITATIONS` (factual reply lacked verified Task 1 citations)
   - `SAFETY_VIOLATION` (draft failed `evaluateDraftSafety`)
   Hard-revoke signals also reset `consecutiveUnchangedCount = 0`.
2. **Rolling Quality Score Breach:** When `evaluatedCount >= 5` and `qualityScore < 0.90` (`90%`).
