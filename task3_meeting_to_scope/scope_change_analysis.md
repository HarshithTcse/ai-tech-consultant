# Requirements Comparison & Scope Change Analysis (Meeting 1 vs. Meeting 2)

**Project:** Membership Directory Website — Business Association (~500 Members)  
**Baseline Documents:**
- [Meeting 1 Discovery Questions and Client Responses.pdf](file:///c:/Users/harsh/OneDrive/Desktop/ai-tech-consultant/task3_meeting_to_scope/Meeting%201%20Discovery%20Questions%20and%20Client%20Responses.pdf) (152 Q&A items)
- [Meeting 2 Follow-up Questions and Client Responses.pdf](file:///c:/Users/harsh/OneDrive/Desktop/ai-tech-consultant/task3_meeting_to_scope/Meeting%202%20Follow-up%20Questions%20and%20Client%20Responses.pdf) (42 Q&A items + Summary Table of 5 Changes)
- [requirements_analysis.md](file:///c:/Users/harsh/OneDrive/Desktop/ai-tech-consultant/task3_meeting_to_scope/requirements_analysis.md)

---

## 1. Executive Overview

Following Meeting 1, the client reviewed [requirements_analysis.md](file:///c:/Users/harsh/OneDrive/Desktop/ai-tech-consultant/task3_meeting_to_scope/requirements_analysis.md) with the association's **secretary** and **treasurer** (M2 Q1–Q2). Meeting 2 confirmed that the Meeting 1 baseline was captured accurately and introduced **five tracked scope updates (`CHG-01` to `CHG-05`)**, plus explicit confirmations on **opening hours**, **migrated member claim invitations**, **staff Excel cleanup**, and **failed-payment retry without re-registration**.

- **Four changes are confirmed mandatory for Phase 1 launch (M2 Q34):** `CHG-01` (Premium Homepage Section), `CHG-02` (Split Profile Edit Approval), `CHG-03` (Membership Grace Period), and `CHG-04` (Offline Office Payments with auto-receipts).
- **One change is recommended for Phase 2 (`OPEN`):** `CHG-05` (WhatsApp Notifications for renewal reminders and optional payment confirmations). The client agreed in principle to defer WhatsApp to Phase 2 if doing so protects the initial launch timeline and cost, and requested a separated Phase 1 vs. Phase 2 estimate for committee sign-off (M2 Q25, Q35, Q38).
- **Several critical business parameters remain `OPEN / To Confirm`:** Basic vs. Premium pricing, plan photo/category/service limits, exact grace-period duration (e.g., 15 vs. 30 days), reminder schedule, online payment gateway selection, admin role separation (`regular staff` vs. `full admin/treasurer`), exact launch date, and approved budget.

---

## 2. Meeting 1 Baseline

Meeting 1 established the core MVP baseline for replacing the association's manual ~500-row Excel lookups and phone referrals:
- **Public Directory:** Unauthenticated visitor browsing/search by business name, area/location, category, and services with combined filters, misspelling tolerance, Premium-first search ordering, clean mobile-friendly cards, direct phone/email contact, and map/directions link.
- **Member Accounts & Profiles:** Online registration with admin approval before publication, password reset, self-service profile editing (edit moderation left `OPEN`), and private payment/expiry/admin fields.
- **Plans & Payments:** Two annual plans (**Basic** and **Premium**) with anytime upgrades, online payments, automatic receipts, failed-payment retry, and expiry reminders (gateway, pricing, limits, offline office payments, and expiry hiding rules left `OPEN`).
- **Admin & Migration:** Dashboard showing total, active, pending, rejected, and expired counts plus upcoming renewals; approval/rejection/suspension/deactivation controls; email notifications; and migrating ~500 existing Excel records.
- **Non-Goals Confirmed in Meeting 1:** Visitor accounts, business comparison, save/shortlist, visitor enquiry forms, and public document uploads.

---

## 3. Meeting 2 Findings

Across 42 follow-up questions in Meeting 2:
1. **Plan Visibility (`CHG-01`):** Secretary noted that higher search placement alone does not feel sufficient for Premium members; client mandated a dedicated **"Featured Businesses" homepage section** alongside top search ranking and a **"Premium" card badge** (M2 Q5–Q7, Q27, Q34).
2. **Profile Governance (`CHG-02`):** Secretary raised listing-hijack and fake-contact concerns; client modified self-service editing into a **two-tier approval model**—sensitive edits (business name, phone number, physical address) require admin approval and trigger admin alerts, whereas minor edits (description typos, opening hours, photos) publish immediately without alerting staff (M2 Q10–Q13).
3. **Expiry Buffer (`CHG-03`):** Client determined immediate hiding on expiry day is too harsh and introduced a **short grace period** during which listings remain searchable and contactable normally before hiding if unpaid (M2 Q14–Q16).
4. **Offline Payments (`CHG-04`):** Treasurer noted older members pay in person by cash or cheque; client added an **admin manual payment entry** workflow generating and emailing the same automatic receipt (M2 Q18–Q20).
5. **WhatsApp Reminders (`CHG-05`):** Client wants WhatsApp considered because most members check it more than email, primarily for renewal reminders, and asked whether to include it in Phase 1 or Phase 2 (M2 Q23–Q25, Q35, Q38).
6. **Additional Clarifications:**
   - **Confirmed NEW for Phase 1:** Simple **opening hours** on profiles (M2 Q29, Q32), **direct retry** on failed online payments without re-typing registration details (M2 Q22), and **member claim/invite links** for the ~500 migrated members (M2 Q32).
   - **Excel Cleanup Update:** Staff already audited the sheet and found **40–50 entries** with missing emails or outdated phone numbers; office staff will clean duplicates and missing fields within a week before handoff (M2 Q30–Q31).
   - **Search Clarification & Proposal:** Client confirmed existing search requirements are accurate and stated **area/neighbourhood filtering is enough for now without GPS distance tracking** (`[OPEN / To Confirm]`, M2 Q26, Q28).
   - **Two-Level Admin Proposal:** Treasurer proposed **regular staff** (profile approvals) vs. **full admin** (client + treasurer for revenue and offline payment entry), tagged `[OPEN / To Confirm]` (M2 Q33).

---

## 4. Unchanged Requirements

| Area | Requirement (Meeting 1 & Meeting 2) | Status |
| :--- | :--- | :--- |
| **Visitor Access** | Visitors browse, search, view profiles, and contact businesses directly without an account (M1 Q14–Q15; M2 Q26). | **UNCHANGED** |
| **Core Search** | Homepage search bar + combined filters for business name, category, area/location, and services, plus misspelling tolerance (M1 Q48–Q54; M2 Q26). | **UNCHANGED** |
| **Premium Search Priority & Card Badge** | Premium members appear first in search results and display a "Premium" badge on cards (M1 Q57–Q58; M2 Q7, Q27). | **UNCHANGED** |
| **Plan Structure & Upgrades** | Two annual plans (**Basic** and **Premium**), public comparison, and anytime Basic→Premium upgrade (M1 Q63–Q64, Q69–Q71; M2 Q5–Q9). | **UNCHANGED** |
| **Registration & Approval** | Online registration with mandatory fields, password reset, and mandatory admin approval before new listings go live (M1 Q21–Q31; M2 baseline confirmed Q1). | **UNCHANGED** |
| **Public vs. Private Data** | Public profile fields vs. private payment history, expiry dates, and internal admin notes; hidden pending/rejected/suspended profiles (M1 Q46–Q47, Q62, Q129, Q135). | **UNCHANGED** |
| **Email Notifications** | Emails for registration received, approved/rejected, payment confirmation + receipt, expiry reminders, and new application alerts to admins (M1 Q112–Q116; M2 Q20, Q25). | **UNCHANGED** |
| **Non-Functional & Brand** | Clean, mobile-first, large readable text, simple UI for non-technical users, existing logo & brand colours, English launch (M1 Q120–Q128, Q145; M2 Q40). | **UNCHANGED** |
| **MVP Exclusions** | No visitor accounts, business comparison, shortlist/save, visitor enquiry forms, or public document uploads (M1 Q38, Q59–Q60, Q118). | **UNCHANGED** |

---

## 5. New Requirements

| ID / Source | Requirement | Phase Placement | Open Aspects |
| :--- | :--- | :--- | :--- |
| **CHG-01** (M2 Q5–Q7, Q27, Q34) | Dedicated **"Featured Businesses"** section on the homepage for Premium members (beyond search ranking). | **Phase 1 Mandatory** | Number of featured slots / rotation order if many Premium members; plan pricing (M2 Q9). |
| **CHG-04** (M2 Q18–Q20, Q34) | Admin capability to **manually record offline cash or cheque payments** (amount, date, method) and trigger the same automatic emailed receipt. | **Phase 1 Mandatory** | Who has permission to record offline payments (conflict between M2 Q19 and Q33); online gateway selection (M2 Q21). |
| **NEW-01** (M2 Q29, Q32) | **Simple opening hours** field on business profiles (e.g., `"9 AM – 8 PM"`), editable immediately by members without admin approval (M2 Q12). *(Promoted from M1 Q42 `OPEN`.)* | **Phase 1 Confirmed** | Exact format (free text vs. structured day/time picker). |
| **NEW-02** (M2 Q22) | **Direct retry flow** when an online payment fails (e.g., bank timeout) without forcing the member to re-enter registration details. *(Clarifies M1 Q84.)* | **Phase 1 Confirmed** | Gateway-specific retry handling once gateway is chosen (M2 Q21). |
| **NEW-03** (M2 Q32) | **Claim/invite link or temporary login** sent to the ~500 migrated members so they can add logos, photos, and opening hours. *(Promoted from M1 Q109 `OPEN`.)* | **Phase 1 Confirmed** | Handling the ~40–50 Excel entries currently missing valid emails if any remain uncollected (M2 Q30–Q31). |
| **CHG-05** (M2 Q23–Q25, Q35, Q38) | **WhatsApp notifications** for membership renewal reminders (and optionally payment confirmations). | **Proposed Phase 2 (`OPEN`)** | Final Phase 1 vs. Phase 2 decision by committee after reviewing separate cost/timeline estimate. |

---

## 6. Modified Requirements

| ID / Source | Meeting 1 Baseline | Meeting 2 Modification | Phase & Open Aspects |
| :--- | :--- | :--- | :--- |
| **CHG-02** (M2 Q10–Q13, Q34) | Members can edit profiles anytime (M1 Q44); whether edits require admin approval was `OPEN` (M1 Q45). | **Split approval model:** Major edits (**business name, phone number, physical address**) require admin approval + send admin alert; minor edits (**description typos, opening hours, photos**) publish immediately with no admin email. | **Phase 1 Mandatory.** Open: visibility of live listing while major edit is pending, and classification of email/category/service edits. |
| **CHG-03** (M2 Q14–Q17, Q34) | Expiry behavior and profile visibility after expiry were `OPEN` (M1 Q73, Q75). | **Grace period model:** Expired profiles remain **visible and searchable normally** during a short grace period while reminders are sent, then hide if unpaid after grace period ends. | **Phase 1 Mandatory.** Open: exact grace duration (**15 vs. 30 days**, M2 Q15) and exact reminder timing (M2 Q17). |
| **MOD-01: Two-Level Admin Access** (M2 Q33) | 2–3 admins handle everything; separate permissions `OPEN` (M1 Q19, Q94). | Proposed split into **Regular Staff** (profile approvals) and **Full Admin** (client + treasurer for revenue and offline payment recording). | **`OPEN / To Confirm`** (conflicts with M2 Q19 wording; see Section 11). |
| **MOD-02: Location Search Scope** (M2 Q28) | Filter by area/location confirmed; distance filter `OPEN` (M1 Q50) and nearby fallback `OPEN` (M1 Q55). | Client prefers **area/neighbourhood filtering only** for now and declines complicated GPS distance tracking, though still tagged `[OPEN / To Confirm]`. | **`OPEN / To Confirm`** (see Section 11 conflict check). |
| **MOD-03: Excel Cleanup Ownership** (M2 Q30–Q31) | Staff cleanup + member verification `OPEN` (M1 Q108). | Staff audited sheet (found 40–50 missing emails / stale phones) and committed to cleaning duplicates/missing data within a week before handoff. | **Confirmed Process** (dependency on timely clean file delivery). |

---

## 7. Removed Requirements

Per M2 Q4 (*"Nothing to remove completely, just modifying how profile edits and expired listings behave, plus adding those couple of extra touches"*), **no confirmed Meeting 1 MVP feature was removed**. However, the following items were **declined, deferred, or superseded**:
- **Complicated GPS Distance Tracking (M2 Q28):** Explicitly declined for now in favor of area/neighbourhood filtering (`[OPEN / To Confirm]`), removing the Meeting 1 Q50 distance-filter candidate from Phase 1 expectations.
- **Immediate Hard-Hiding on Expiry Day (M1 Q73 option):** Superseded by `CHG-03` (profiles stay visible during a grace period before hiding).
- **Blanket Auto-Publish vs. Blanket Moderation for All Profile Edits (M1 Q45 alternatives):** Superseded by `CHG-02` (major vs. minor edit split).
- *(Previously excluded in Meeting 1 and still excluded: visitor accounts, business comparison, shortlist/save, public enquiry forms, public document uploads.)*

---

## 8. Change Impact Analysis (`CHG-01` to `CHG-05`)

### `CHG-01`: Premium Homepage Section
- **Meeting 1 Requirement:** Search ranking priority for Premium members confirmed (M1 Q57); homepage featured section was tentative (*"maybe a featured section on the homepage"*, M1 Q68, `OPEN`).
- **Meeting 2 Response:** Client and secretary confirmed a dedicated **"Featured Businesses"** section right on the homepage so Premium members are visible immediately on arrival, alongside top search placement and a "Premium" card badge (M2 Q5–Q7, Q27).
- **Final Agreed Direction:** Required on homepage for Premium tier.
- **Phase Placement:** **Mandatory for Phase 1** (M2 Q34).
- **Open Decisions:** Exact Basic vs. Premium annual pricing (M2 Q9); exact photo, service, and category limits per plan (M2 Q8); display rules if many businesses buy Premium (e.g., max cards shown, rotation/randomization vs. fixed grid).
- **Affected Modules & Workflows:** Homepage UI, Membership Plan configuration/tier flags, Public Directory query/sorting, Admin plan/featured override controls.
- **Preliminary Effort & Timeline Impact:** *Preliminary estimate (not client-approved):* **~4–8 hours** if using a native Brilliant Directories featured-members homepage widget + CSS styling, or **~12–20 hours** if custom layout/rotation logic is needed. Minimal timeline impact if configured natively.

### `CHG-02`: Profile Edit Approval (Sensitive vs. Minor Split)
- **Meeting 1 Requirement:** Members can log in and edit profiles anytime (M1 Q44); whether edits require admin approval was `OPEN` due to staff workload concerns (M1 Q45).
- **Meeting 2 Response:** To prevent listing hijacking and fake contact details without overwhelming staff on typos, **major edits** (business name, phone number, physical address) require admin approval and notify admins; **minor edits** (description spelling, opening hours, photos) publish immediately with no admin email (M2 Q10–Q13).
- **Final Agreed Direction:** Field-level split moderation workflow.
- **Phase Placement:** **Mandatory for Phase 1** (M2 Q34).
- **Open Decisions:**
  1. While a sensitive edit is pending review, does the public profile keep showing the **previously approved** name/phone/address or hide the profile?
  2. Are edits to **business email**, **business category**, and **services offered** treated as major (moderated) or minor (immediate)?
  3. How are pending vs. live field diffs presented to admins in the Admin Dashboard?
- **Affected Modules & Workflows:** Member Profile Editor, Pending-Changes / Revision Storage, Admin Approval Queue, Admin Email Notifications, Public Profile Renderer.
- **Preliminary Effort & Timeline Impact:** *Preliminary estimate (not client-approved):* **~16–32 hours** if custom field-level pending-revision staging and dual-state rendering are required (depends heavily on whether Brilliant Directories natively supports pending-edit revisions per field or only whole-profile moderation). Moderate timeline risk.

### `CHG-03`: Membership Grace Period
- **Meeting 1 Requirement:** Annual billing confirmed (M1 Q70) with expiry reminders (M1 Q74), but post-expiry behavior (hide immediately vs. restrict vs. limited view) was `OPEN` (M1 Q73, Q75).
- **Meeting 2 Response:** Immediate hiding is too harsh; expired members enter a **short grace period** during which their profile stays publicly searchable and contactable normally while receiving renewal reminders. Once the grace period ends without payment, the profile is hidden (M2 Q14–Q17).
- **Final Agreed Direction:** Automated grace-period state between `Active` and `Hidden/Expired`.
- **Phase Placement:** **Mandatory for Phase 1** (M2 Q34).
- **Open Decisions:**
  1. Exact grace period length (**15 days vs. 30 days**, or another duration—client asked for consultant recommendation; M2 Q15).
  2. Exact renewal reminder schedule (**30 days before, 7 days before, and once during grace period** proposed, pending treasurer confirmation; M2 Q17).
  3. Whether a grace-period member who pays late renews from the **original expiry date** or the **payment date**.
- **Affected Modules & Workflows:** Membership Lifecycle State Machine (`Active` → `Grace Period` → `Expired/Hidden`), Scheduled Reminder Jobs, Public Search Visibility Filter, Admin Dashboard Status Counts & Overdue Lists, Email Notifications.
- **Preliminary Effort & Timeline Impact:** *Preliminary estimate (not client-approved):* **~8–16 hours** for lifecycle state transitions, grace-period visibility filtering, scheduled reminder rules, and testing. Low-to-moderate timeline impact.

### `CHG-04`: Offline Office Payments
- **Meeting 1 Requirement:** Online payments confirmed as main goal (M1 Q79); manual admin payment recording for office walk-ins was `OPEN` (M1 Q77, Q93).
- **Meeting 2 Response:** Treasurer confirmed older shop owners pay via cash or cheque at the office. Admins need a simple form to mark a member as paid (amount, date, cash/cheque), and the system must generate and email the **same receipt** as online payments (M2 Q18–Q20).
- **Final Agreed Direction:** Admin offline payment entry integrated into the unified payment ledger and receipt generator.
- **Phase Placement:** **Mandatory for Phase 1** (M2 Q34).
- **Open Decisions:**
  1. Online **payment gateway** selection and supported online methods (M2 Q21).
  2. **Permission conflict:** M2 Q19 says *"our staff can mark a member as paid"*, whereas M2 Q33 says *"regular staff who can approve profiles, and full admin access (for him and me) to view revenue and record offline payments"* (`OPEN`).
  3. Tax/GST receipt formatting (carried from M1 Q86) and optional cheque reference/receipt numbering.
- **Affected Modules & Workflows:** Admin Payment Management UI, Admin RBAC (if 2-tier permissions approved), Unified Payment Ledger, PDF/Email Receipt Generator, Membership Renewal/Activation Trigger.
- **Preliminary Effort & Timeline Impact:** *Preliminary estimate (not client-approved):* **~10–18 hours** for manual payment entry, unified receipt generation/emailing, lifecycle renewal trigger, and permission gating.

### `CHG-05`: WhatsApp Notifications
- **Meeting 1 Requirement:** Email notifications confirmed; SMS/WhatsApp flagged as `OPEN` only if it does not add big ongoing costs (M1 Q117) and listed as a possible later-phase item (M1 Q141).
- **Meeting 2 Response:** Client noted nearly all 500 business owners check WhatsApp more regularly than email and want it mainly for **membership renewal reminders** (and possibly payment confirmations if simple). Client asked whether to fit it into Phase 1 or defer to **Phase 2** to save launch time and cost (M2 Q23–Q25, Q35, Q38).
- **Final Agreed Direction:** **Not approved for Phase 1**; retained as **`OPEN / Proposed Phase 2`** pending separate cost/timeline comparison for committee review.
- **Phase Placement:** **Proposed Phase 2 (`OPEN`)**.
- **Open Decisions:** Phase 1 vs. Phase 2 approval; WhatsApp Business API provider (e.g., Meta Cloud API / Twilio), per-message cost tolerance, template approval lead times, and member WhatsApp opt-in consent.
- **Affected Modules & Workflows:** Notification Dispatcher, Member Phone Number Validation & Opt-in Storage, Third-Party WhatsApp API Integration, Renewal Reminder Scheduler, Billing Receipt Hook.
- **Preliminary Effort & Timeline Impact:** *Preliminary estimate (not client-approved):* **~16–28 hours** plus external WhatsApp Business account verification and message-template approval delays (which risk slipping a 2–3 month launch if squeezed into Phase 1). Deferring to Phase 2 protects Phase 1 schedule and avoids recurring API costs until approved.

---

## 9. Confirmed Phase 1 Scope

Subject to locking the `OPEN` parameters in Meeting 3, Phase 1 includes:
1. **Excel Cleanup & Migration (~500 Members):** Staff cleans duplicates/missing emails first; system imports active records and sends claim/invite links so members can log in and add logos, photos, and opening hours (M2 Q30–Q32).
2. **Public Directory & Homepage:** No-login browsing, homepage **"Featured Businesses"** section for Premium members (`CHG-01`), search bar + combined filters (business name, category, area/neighbourhood, services), misspelling tolerance, Premium-first ordering, "Premium" card badges, opening hours (`NEW-01`), map/directions links, and hidden pending/rejected/suspended/post-grace expired listings.
3. **Member Registration, Login & Profiles (`CHG-02`):** Registration with mandatory fields, admin approval before first publish, password reset, self-service profile editing with **split approval** (major changes: name, phone, address require admin approval + alert; minor changes: description, opening hours, photos publish immediately).
4. **Membership Plans & Grace Period (`CHG-03`):** Annual **Basic** and **Premium** plans with comparison UI, anytime upgrades, automated expiry reminders, and a **short grace period** before hiding expired listings.
5. **Online & Offline Payments (`CHG-04`, `NEW-02`):** Online checkout with direct retry on failure (without re-typing registration info), plus admin manual entry for office cash/cheque payments, unified payment history, and automatic emailed receipts.
6. **Admin Dashboard & Email Notifications:** Counts/lists for total, active, pending, grace-period/expired, and rejected members; upcoming renewals; pending major profile-edit approvals; payment/renewal reports; and email notifications.

---

## 10. Proposed Phase 2 Scope

1. **`CHG-05` — WhatsApp Notifications:** Renewal reminders (and optional payment confirmations) via WhatsApp Business API, presented with a separate Phase 2 cost/effort estimate (M2 Q25, Q35, Q38).
2. **Deferred Meeting 1 Enhancements (Reconfirmed as Non-Launch / Later):**
   - Multi-language support beyond English (M1 Q128, Q141).
   - Advanced category/location analytics reports (M1 Q99, Q141).
   - Association announcements / members-only notice board (M1 Q16, Q119).
   - Multiple employee logins per business (M1 Q18).
   - GPS distance/radius search and nearby-neighbourhood fallback if not covered out of the box without added complexity (M1 Q50, Q55; M2 Q28).

---

## 11. Open Decisions and Inconsistencies

### Document Conflicts & Inconsistencies (Flagged for Meeting 3)
1. **Area / Neighbourhood / Nearby / Distance Search Conflict (M1 Q50, Q55 vs. M2 Q26, Q28):**
   - M2 Q26 states search requirements from Meeting 1 did not change, yet M2 Q28 shifts away from distance/nearby search (*"Filtering by area or neighbourhood is plenty for now; we don't need complicated GPS distance tracking"*), while still being marked `[OPEN / To Confirm]`.
   - Meanwhile, **M1 Q55** (*showing nearby neighbourhood businesses when an exact neighbourhood has no matches*) was neither confirmed nor explicitly dropped in Meeting 2.
   - **Action Needed:** Confirm explicitly whether Phase 1 uses **strict area/neighbourhood dropdown filtering only** (moving nearby-neighbourhood fallback and distance radius to Phase 2).
2. **Offline Payment Staff Permission Conflict (M2 Q19 vs. M2 Q33):**
   - M2 Q19 says *"our staff can mark a member as paid"* (implying general office staff), whereas M2 Q33 says the treasurer asked for **two admin levels** where *regular staff* only approve profiles and *only the client and treasurer* (`full admin`) can view revenue and record offline payments (`[OPEN / To Confirm]`).
   - **Action Needed:** Confirm whether regular office staff who handle walk-ins can record cash/cheque payments, or if only full admins/treasurer can do so.
3. **Profile Badge Naming Consistency (M1 Q133 vs. M2 Q27):**
   - M2 Q27 confirms a **"Premium" badge** on Premium cards, while M1 Q133's broader **"Verified Member" badge** for all approved members was not revisited and remains `OPEN`.
4. **Scope Expansion vs. Fixed Rough Timeline (M2 Q34 vs. M2 Q36–Q37):**
   - Four mandatory changes (`CHG-01` to `CHG-04`), opening hours, claim links, and potentially 2-level RBAC were added to Phase 1, while the client still hopes for **2–3 months** without locked budget, pricing, limits, or payment gateway.

### All Remaining `OPEN` Decisions Requiring Committee Confirmation
- **Plans & Pricing (`OPEN`):** Basic vs. Premium annual rates (M2 Q9), photo/service/category limits per plan (M2 Q8), homepage featured slot/rotation rules, downgrade timing (M1 Q72), and refund policy (M1 Q85).
- **Grace Period & Reminders (`OPEN`):** Exact duration (**15 vs. 30 days**, M2 Q15), reminder cadence (e.g., 30d before, 7d before, grace-period reminder, M2 Q17), and renewal start date after late payment.
- **Profile Moderation Edge Cases (`OPEN`):** Visibility of old vs. edited fields during pending `CHG-02` review; whether email/category/service edits require approval.
- **Payments & Accounting (`OPEN`):** Selected online payment gateway (M2 Q21), auto-renewal vs. manual renewal confirmation (M1 Q82), tax/GST invoice fields (M1 Q86), and payment retention duration (M1 Q136).
- **Auth, RBAC & Migration (`OPEN`):** Email/password vs. phone login (M1 Q30), duplicate detection rules (M1 Q34), 1 vs. 2 admin permission tiers (M2 Q33), audit log need (M1 Q100), and missing-email handling in Excel cleanup (M2 Q30–Q31).
- **Schedule & Budget (`OPEN`):** Exact target launch date / annual members' meet date (M1 Q138; M2 Q36) and committee budget sign-off (M2 Q37).

---

## 12. Module and Architecture Impact

| System Module | Impact from Meeting 2 Changes |
| :--- | :--- |
| **Public Directory (`CHG-01`, `CHG-03`, `NEW-01`)** | Adds homepage **"Featured Businesses"** query/section for active/grace-period Premium listings; displays `"Premium"` badge and **opening hours**; filters out `Pending`, `Rejected`, `Suspended`, and **post-grace** `Expired` listings while keeping `Grace Period` listings visible. |
| **Member Dashboard (`CHG-02`, `NEW-01`, `NEW-02`, `NEW-03`)** | Supports claim-invite onboarding for 500 migrated members; adds opening hours field; flags sensitive field edits (`name`, `phone`, `address`) as `Pending Approval` while applying minor edits immediately; adds one-click retry on failed online checkout. |
| **Admin Dashboard (`CHG-02`, `CHG-04`, `MOD-01`)** | Adds **Pending Profile Edits** review queue (showing old vs. proposed contact fields); adds **Record Offline Payment** workflow (cash/cheque + amount + date); distinguishes `Grace Period` vs. `Expired` counts; potentially enforces **2-tier RBAC** (Regular Staff vs. Full Admin/Treasurer). |
| **Membership Lifecycle (`CHG-03`)** | Expands state machine: `Pending Approval` → `Active` → `Grace Period` (publicly visible, reminders sent) → `Expired/Hidden` (grace elapsed without payment), plus `Suspended` / `Rejected` / `Deactivated`. |
| **Payment Management (`CHG-04`, `NEW-02`)** | Unifies online gateway transactions and offline cash/cheque entries into one payment ledger, triggers automatic emailed receipts for both, and persists incomplete payment attempts for retry without re-registration. |
| **Notifications (`CHG-03`, `CHG-04`, `CHG-05`)** | Phase 1 email triggers expand to include **major profile-edit alerts** to admins (excluding minor edits) and **grace-period reminders** + **manual-payment receipts** to members; architecture should keep a clean notification interface so **WhatsApp (`CHG-05`)** can plug in cleanly in Phase 2. |

---

## 13. Preliminary Effort and Timeline Impact

> **Important Notice:** All effort figures below are **preliminary consultant estimates only**—not client-approved quotes or measured engineering commitments. Actual hours depend on verifying which capabilities are native configuration vs. custom development in the chosen platform (see Section 14) and resolving `OPEN` decisions.

| Item | Phase | Preliminary Effort Impact (Unapproved) | Primary Complexity Driver |
| :--- | :--- | :--- | :--- |
| **`CHG-01` Premium Homepage Section** | Phase 1 | ~4–8 hrs (native widget) to ~12–20 hrs (custom rotation/UI) | Rotation rules if Premium count exceeds homepage grid |
| **`CHG-02` Split Profile Edit Approval** | Phase 1 | ~16–32 hrs | Field-level diff staging without hiding approved listing |
| **`CHG-03` Membership Grace Period** | Phase 1 | ~8–16 hrs | State transitions + scheduled grace-period reminders & auto-hide |
| **`CHG-04` Offline Office Payments** | Phase 1 | ~10–18 hrs (+ ~4–8 hrs if 2-tier admin RBAC added) | Unified ledger, receipt generation, and permission rules |
| **`NEW-01/02/03` Hours, Retry, Invites** | Phase 1 | ~10–18 hrs | Handling clean CSV import + invite tokens + retry state |
| **`CHG-05` WhatsApp Notifications** | **Phase 2 (Recommended)** | **~16–28 hrs** + provider template approval lead time | External WhatsApp Business API setup, opt-in, recurring fees |

- **Timeline Impact Assessment:** Adding `CHG-01`–`CHG-04` + opening hours + invite/retry flows adds roughly **~48–92 preliminary hours** of scope refinement/configuration/custom work beyond a barebones directory. Keeping **`CHG-05` (WhatsApp)** in **Phase 2** avoids external Meta/WhatsApp approval bottlenecks and keeps a **2–3 month** Phase 1 launch realistic—provided the committee locks `OPEN` items in Meeting 3 and delivers the cleaned Excel file promptly.

---

## 14. Knowledge Brain API Verification Opportunities

Before estimating custom coding effort, query **Task 1 (`POST /ask`)** against the Brilliant Directories Solution Center to check native support for the Meeting 2 updates:

1. **`CHG-01` (Homepage Featured Members):** *"How do I display a Featured Members section on the homepage limited to a specific membership plan like Premium?"*
2. **`CHG-02` (Split Profile Edit Moderation):** *"Can Brilliant Directories require admin approval only for specific member profile edits like business name, phone, or address while publishing description and photo edits immediately?"*
3. **`CHG-03` (Expiry Grace Period):** *"How does Brilliant Directories handle membership expiry grace periods, keeping expired profiles visible temporarily before hiding them, and sending renewal reminders?"*
4. **`CHG-04` (Offline / Manual Payments & Receipts):** *"How can an administrator manually record an offline cash or cheque membership payment and send an automatic invoice or receipt?"*
5. **`MOD-01` (Admin Role Permissions):** *"Can Brilliant Directories restrict admin roles so some staff can approve member profiles while only full admins can view revenue and billing records?"*
6. **`NEW-03` (CSV Import & Claim Links):** *"How do I import existing members via CSV and send them an invitation or password reset link to claim and update their profile?"*
7. **Search & Misspelling (`M2 Q26, Q28`):** *"How does Brilliant Directories handle location/area filtering versus radius search, and does built-in search support partial matches or misspellings?"*

---

## 15. Questions for Meeting 3

Focused strictly on unresolved decisions needed to lock the Phase 1 specification and estimate:

1. **Plan Pricing & Limits (`CHG-01`, M2 Q8–Q9):** What exact annual prices, photo limits, service limits, and category limits (1 vs. multiple) has the committee set for Basic vs. Premium, and how many businesses should display at once in the homepage Featured section?
2. **Profile Edit Edge Cases (`CHG-02`, M2 Q11–Q12):** While a sensitive edit (name, phone, address) awaits admin approval, should the old approved info stay live on the directory? Also, should **email**, **category**, and **services** edits require approval or publish immediately?
3. **Grace Period & Reminder Timing (`CHG-03`, M2 Q15, Q17):** Do you want a **15-day** or **30-day** grace period after expiry, and do you confirm renewal reminders at **30 days before, 7 days before, and once during the grace period**? When a late member pays during grace, does their next year start from the old expiry date or the payment date?
4. **Admin Billing Permissions (`CHG-04` vs. M2 Q33):** In M2 Q19 staff record cash/cheque walk-in payments, whereas M2 Q33 restricts offline payments and revenue to full admins (client + treasurer). Should regular staff be allowed to record walk-in payments, or only the client and treasurer?
5. **Payment Gateway, Taxes & Refunds (M2 Q21; M1 Q82, Q85–Q86):** Which online payment gateway has the treasurer selected, do you confirm manual renewal-after-reminder (no auto-debit), what tax/GST lines are required on receipts, and what is your refund policy?
6. **Area Search & Badges Conflict (M1 Q55, Q133; M2 Q27–Q28):** Should Phase 1 include **area/neighbourhood dropdown filtering only** (deferring nearby-area fallback and GPS radius to Phase 2), and do you want a `"Verified Member"` badge in addition to the `"Premium"` badge?
7. **WhatsApp Phase 2 Sign-Off (`CHG-05`, M2 Q25, Q35, Q38):** Does the committee approve launching Phase 1 with email notifications only and scheduling WhatsApp renewal reminders for Phase 2?
8. **Excel Handoff, Login, Timeline & Budget (M1 Q30, Q138; M2 Q30–Q31, Q36–Q37):** Can you share the cleaned Excel column headers (and confirm how records still missing emails should be handled), confirm email + password login is sufficient for Phase 1, and provide the committee's target launch date and approved budget?

---

## 16. Final Scope Recommendation

Recommend presenting a **two-phase delivery proposal** to the executive committee:
- **Approve Phase 1 (MVP + `CHG-01` through `CHG-04` + `NEW-01`–`NEW-03`)** with **area/neighbourhood filtering** (no GPS tracking), **email notifications only**, and clearly defined `OPEN` business rules locked in Meeting 3. This satisfies every operational priority raised by the client, secretary, and treasurer while keeping scope bounded for the **2–3 month** window.
- **Schedule `CHG-05` (WhatsApp Notifications)**—along with multi-language support, advanced analytics, distance/nearby search, and multi-user business logins—for **Phase 2**, accompanied by a separate cost/timeline line item so the committee can approve Phase 1 immediately without risking launch delays or unexpected messaging fees.
