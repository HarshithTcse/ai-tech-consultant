# Final Validated Requirements Baseline — Membership Directory Website

**Project:** Membership Directory Website — Business Association (~500 Members)  
**Authoritative Baseline Sources (Newest Precedence: Meeting 3):**
1. [Meeting 1 Discovery Questions and Client Responses.pdf](file:///c:/Users/harsh/OneDrive/Desktop/ai-tech-consultant/task3_meeting_to_scope/Meeting%201%20Discovery%20Questions%20and%20Client%20Responses.pdf) (152 Q&A items)
2. [Meeting 2 Follow-up Questions and Client Responses.pdf](file:///c:/Users/harsh/OneDrive/Desktop/ai-tech-consultant/task3_meeting_to_scope/Meeting%202%20Follow-up%20Questions%20and%20Client%20Responses.pdf) (42 Q&A items)
3. [Meeting 3 Scope Validation and Final Approval.pdf](file:///c:/Users/harsh/OneDrive/Desktop/ai-tech-consultant/task3_meeting_to_scope/Meeting%203%20Scope%20Validation%20and%20Final%20Approval.pdf) (24 Validation Q&A items + Summary Table)
4. [requirements_analysis.md](file:///c:/Users/harsh/OneDrive/Desktop/ai-tech-consultant/task3_meeting_to_scope/requirements_analysis.md) & [scope_change_analysis.md](file:///c:/Users/harsh/OneDrive/Desktop/ai-tech-consultant/task3_meeting_to_scope/scope_change_analysis.md)

**Tagging Legend:**
- **`CONFIRMED`** — Explicitly agreed by the client/executive committee (highest authority: Meeting 3).
- **`OPEN`** — Explicitly unresolved / pending committee or treasurer confirmation; must **not** be invented.
- **`PHASE 1`** — Locked for initial 2–3 month launch release.
- **`PHASE 2`** — Deferred to post-launch release (`CHG-05` WhatsApp & deferred enhancements).

---

## 1. Project Overview and Business Problem

### Project Overview
A local business association (~500 businesses across retail, trades, suppliers, agencies, and local service providers within the city and surrounding neighbourhoods) is building its first online **Membership Directory Website**. The solution replaces manual office lookups with a mobile-friendly public search directory, self-service member registration and profile management, two annual membership tiers (**Basic** and **Premium**), online and offline office payments, and a role-restricted administrator console.

### Business Problem
- Member data is currently maintained in **Excel spreadsheets** on an office computer (M1 Q7, Q102).
- Customers must call or visit the office to locate businesses, creating three operational failures (M1 Q6–Q9, Q146):
  1. **Manual lookup overhead:** Staff spend excessive time searching spreadsheets for 500 members.
  2. **Stale contact information:** Phone numbers and addresses become outdated without staff awareness.
  3. **Missed after-hours enquiries:** Visitors cannot find businesses outside office hours.
- **Confirmed Success Criteria (M1 Q11):** Reduced routine phone enquiries to the office, active self-service profile usage across the ~500 members, and positive visitor feedback.

---

## 2. Final Stakeholder Roles and Permissions

Confirmed in M1 Q13–Q19, M2 Q33, and M3 Q9–Q10, Q24:

| Role | Users | Confirmed Access & Permissions | Status & Phase |
| :--- | :--- | :--- | :--- |
| **Public Visitor** | General public, homeowners, B2B buyers | Unauthenticated browsing: search directory, view homepage Featured Businesses, open approved/grace-period profiles, view map link, and contact businesses directly via phone/email. No login required. | `CONFIRMED` \| `PHASE 1` |
| **Business Member** | ~500 existing businesses + new applicants | One login per business (for Phase 1); view/edit own profile, upload logo/photos (within plan limits), set opening hours, view own payment history/receipts, upgrade Basic→Premium, and renew online. | `CONFIRMED` \| `PHASE 1` |
| **Regular Office Staff** | Office staff subset of 2–3 admins | Review and approve/reject new registrations and sensitive profile edits; edit/suspend/deactivate profiles; monitor member statuses. **Cannot** view revenue totals, record offline payments, or issue manual receipts. | `CONFIRMED` \| `PHASE 1` |
| **Owner & Treasurer (Full Admin)** | Association owner + treasurer | All Regular Staff permissions **plus** exclusive financial access: view all payment records and revenue totals, record offline cash/cheque payments, issue manual receipts, and view financial/overdue renewal reports. | `CONFIRMED` \| `PHASE 1` |
| **Executive Committee** | Owner, secretary, treasurer | Final governance sign-off on written proposal, budget, Basic/Premium pricing, tier limits, and payment gateway choice. | `CONFIRMED` \| `GOVERNANCE` |

---

## 3. Confirmed Phase 1 Functional Requirements

All **34** confirmed Phase 1 functional requirements below carry **`CONFIRMED` | `PHASE 1`** status:

| ID | Module | Requirement Summary | Priority | Source |
| :--- | :--- | :--- | :--- | :--- |
| **FR-01** | Public Directory | Visitors search, browse, and view full business contact details without creating an account or logging in. | Must Have (P0) | M1 Q14–Q15, Q124 |
| **FR-02** | Public Directory | Homepage search bar plus combined filters for **business name**, **area/neighbourhood**, **business category**, and **services offered** (no GPS distance tracking). | Must Have (P0) | M1 Q48–Q53; M3 Q12 |
| **FR-03** | Search | Misspelling-tolerant / fuzzy search returns close business matches instead of an empty page. | Must Have (P0) | M1 Q54, Q140 |
| **FR-04** | Search | When an exact area/neighbourhood search returns zero matches, suggest businesses from **nearby neighbourhoods**. | Must Have (P0) | M1 Q55; M3 Q13 |
| **FR-05** | Search | Search results order **Premium** members first, and search cards show name, logo, category, area, key services, phone, and a **"Premium"** badge only (no separate Verified Member badge). | Must Have (P0) | M1 Q57–Q58; M3 Q14 |
| **FR-06** | Homepage Featured | Dedicated **"Featured Businesses"** section on the homepage showcasing Premium members immediately on load. | Must Have (P0) | M2 Q6, Q34; M3 Q2–Q3 |
| **FR-07** | Public Visibility | Pending, rejected, suspended, and post-grace expired businesses (day 16+) must be hidden from all public search and homepage views. | Must Have (P0) | M1 Q62, Q135; M3 Q5 |
| **FR-08** | Registration | Online self-service business registration form with mandatory fields (business name, owner/contact name, phone, email, address, location, category, services) and optional fields (logo, photos, website). | Must Have (P0) | M1 Q21–Q24 |
| **FR-09** | Registration | New registrations remain hidden in `Pending Approval` until reviewed and approved by an administrator. | Must Have (P0) | M1 Q25–Q26 |
| **FR-10** | Registration | Send email confirmation to applicants upon form submission, and email alerts to staff when a new application arrives; send approval/rejection emails to applicants. | Must Have (P0) | M1 Q27–Q28, Q101, Q113, Q116 |
| **FR-11** | Auth & Account | Provide member login and a simple self-service forgotten-password reset flow. | Must Have (P0) | M1 Q17, Q31 |
| **FR-12** | Member Profile | Public profiles display business name, short description, logo, photos, category/categories, services, address/service areas, opening hours, business phone, business email, website (optional), and simple map/directions link. | Must Have (P0) | M1 Q35–Q43, Q46; M2 Q29 |
| **FR-13** | Profile Editing | Members can edit their own profiles anytime via split moderation: **major edits** (business name, phone number, physical address) require admin approval before publishing; **minor edits** (description text, opening hours, photos) publish immediately. | Must Have (P0) | M2 Q10–Q12, Q34; M3 Q2–Q3 |
| **FR-14** | Profile Notifications | Notify administrators **only** when a member submits a major edit requiring approval (do not email admins for minor edits). | Should Have (P1) | M2 Q13 |
| **FR-15** | Privacy Isolation | Payment history, membership expiry dates, and internal admin notes stay private to the owning member and authorized admins. | Must Have (P0) | M1 Q47, Q131 |
| **FR-16** | Plans & Tiers | Support two annual membership plans named **Basic** and **Premium**, with public plan comparison during signup/upgrade. | Must Have (P0) | M1 Q63–Q64, Q69–Q70 |
| **FR-17** | Plans & Limits | Support **admin-configurable** plan limits (photo count, category count, service slots) and pricing so committee-approved values can be entered without code changes. | Must Have (P0) | M2 Q8–Q9; M3 Q7–Q8 + Summary |
| **FR-18** | Plan Upgrade | Allow Basic members to upgrade to Premium at any time through self-service checkout. | Must Have (P0) | M1 Q71 |
| **FR-19** | Lifecycle & Grace | Expired memberships enter a **15-day grace period** during which the profile remains **fully visible** and searchable normally. | Must Have (P0) | M2 Q14–Q16; M3 Q4–Q5 |
| **FR-20** | Auto-Hide | On **day 16** after expiry, if renewal payment has not been received, automatically hide the business profile from public search and homepage featured listings. | Must Have (P0) | M3 Q5 |
| **FR-21** | Renewal Reminders | Send automated renewal reminder **emails** at exactly **30 days before expiry**, **7 days before expiry**, and **once during the 15-day grace period**. | Must Have (P0) | M3 Q6, Q16 |
| **FR-22** | Online Payments | Support online membership payments (signup, renewal, upgrade) and record payment date, amount, plan, method, and status. | Must Have (P0) | M1 Q79, Q81; M3 Q15 |
| **FR-23** | Payment Retry | When an online payment fails, show a clear error and let the member retry payment directly without re-entering registration details; keep status pending until paid. | Must Have (P0) | M1 Q84; M2 Q22 |
| **FR-24** | Offline Payments | Allow **Owner and Treasurer** to manually record offline cash/cheque payments (amount, date, cash/cheque method) in the admin console. | Must Have (P0) | M2 Q18–Q19; M3 Q9–Q10 |
| **FR-25** | Receipts | Automatically generate and email the **same formatted receipt** for both successful online payments and manually recorded offline cash/cheque payments. | Must Have (P0) | M1 Q80, Q114; M2 Q20; M3 Q17 |
| **FR-26** | Payment Views | Members can view their own payment history; Owner & Treasurer can view all payment records and overdue/upcoming renewal reports. | Must Have (P0) | M1 Q87–Q88; M3 Q9 |
| **FR-27** | Admin Dashboard | Admin dashboard displays total members at the top, counts/lists of active, pending, grace-period, expired, and rejected memberships, and upcoming renewals. | Must Have (P0) | M1 Q95–Q97; M3 Q4–Q5 |
| **FR-28** | Admin Actions | Admins can approve, reject, edit, suspend, or deactivate member profiles; Regular Staff handle profile approvals/edits, while financial actions are restricted to Owner & Treasurer. | Must Have (P0) | M1 Q90–Q91; M3 Q9–Q10 |
| **FR-29** | RBAC Enforcement | Enforce two distinct admin roles in UI and backend: **Regular Staff** (profile approvals/management only) vs. **Owner/Treasurer** (full access including revenue & manual payments). | Must Have (P0) | M3 Q9–Q10 |
| **FR-30** | Audit Logging | Record an immutable audit log for key admin actions—specifically manual payment entries, membership approvals/rejections, sensitive edit approvals, and profile suspensions. | Must Have (P0) | M3 Q11 |
| **FR-31** | Excel Migration | Import active cleaned records (~500 members) from the association's Excel file (name, owner, phone, email, address, area, category, renewal date). | Must Have (P0) | M1 Q102–Q107; M2 Q30–Q31 |
| **FR-32** | Member Invites | Send invitation/claim links or temporary logins to migrated members so they can claim accounts and add logos, photos, and opening hours. | Must Have (P0) | M2 Q32 |
| **FR-33** | Notifications | Phase 1 uses **email notifications** for all automated alerts (registration received/approved/rejected, sensitive profile-edit alerts, payment receipts, 3-step renewal reminders). | Must Have (P0) | M1 Q112–Q116; M3 Q16 |
| **FR-34** | Issue Reporting | Members can correct profile data directly or contact office staff if they encounter account/listing issues. | Should Have (P1) | M1 Q134 |

---

## 4. Confirmed Non-Functional Requirements

All **7** non-functional requirements below carry **`CONFIRMED` | `PHASE 1`** status:

| ID | Category | Requirement | Priority | Source |
| :--- | :--- | :--- | :--- | :--- |
| **NFR-01** | Usability | Simple, uncluttered UI with large readable text and clear buttons so non-technical business owners and 2–3 office staff need minimal support; no pop-ups. | Must Have (P0) | M1 Q123–Q127, Q145; M2 Q40 |
| **NFR-02** | Mobile-First | Responsive mobile experience optimized for customers and shop owners on smartphones. | Must Have (P0) | M1 Q126; M2 Q40 |
| **NFR-03** | Low Friction | Visitors can reach a business phone number or service details within ~2 clicks from search without account walls. | Must Have (P0) | M1 Q123–Q124 |
| **NFR-04** | Branding | Apply the association's official logo and brand colours from letterheads/banners. | Must Have (P0) | M1 Q120, Q143 |
| **NFR-05** | Security & Privacy | Keep personal/payment details private, enforce RBAC on financial actions, never expose member data for sale, and hide unapproved/suspended/post-grace listings. | Must Have (P0) | M1 Q47, Q131–Q132, Q135; M3 Q9–Q11 |
| **NFR-06** | Localization | Launch in **English** for Phase 1. | Must Have (P0) | M1 Q128 |
| **NFR-07** | Timeline Target | Target initial Phase 1 delivery within a **2–3 month** window once final proposal/budget is signed off. | Target Goal (P1) | M3 Q19 |

---

## 5. Final Membership Plans and Configurable Limits

Confirmed structure (`FR-16`, `FR-17`) with **`OPEN`** numeric parameters (`OPEN-01`, `OPEN-02`):

| Attribute | Basic Plan | Premium Plan | Status |
| :--- | :--- | :--- | :--- |
| **Plan Name** | Basic | Premium | `CONFIRMED` \| `PHASE 1` |
| **Billing Cycle** | Annual (once per year) | Annual (once per year) | `CONFIRMED` \| `PHASE 1` |
| **Search Priority** | Standard (below Premium) | Top of search results | `CONFIRMED` \| `PHASE 1` |
| **Homepage Featured Section** | Not included | Included (`"Featured Businesses"` section) | `CONFIRMED` \| `PHASE 1` |
| **Directory Card Badge** | None | `"Premium"` badge only (no Verified badge) | `CONFIRMED` \| `PHASE 1` |
| **Upgrade Path** | Upgrade to Premium anytime | — | `CONFIRMED` \| `PHASE 1` |
| **Annual Fee** | *Pending committee vote* | *Pending committee vote* | `OPEN` \| `PHASE 1` (`OPEN-01`) |
| **Photo / Category / Service Limits** | *Admin-configurable (unapproved secretary example: 3 photos, 1 category — NOT approved)* | *Admin-configurable (unapproved secretary example: 10 photos, up to 3 categories — NOT approved)* | `OPEN` \| `PHASE 1` (`OPEN-02`) |

> **Rule:** Plan limits (photos, categories, services) and annual fees **must be configurable in Admin Settings** rather than hardcoded so the committee's final voted numbers can be entered before go-live without code changes (M3 Summary Table).

---

## 6. Registration, Approval, and Profile-Management Workflows

### New Business Registration (`FR-08`–`FR-10`)
1. Applicant submits online registration form (`business name`, `owner/contact name`, `phone`, `email`, `address`, `location/area`, `category`, `services` mandatory; `logo`, `photos`, `website`, `opening hours` optional).
2. System creates account in `Pending Approval` (hidden from public directory) and triggers:
   - Applicant confirmation email (*received and under review*).
   - Administrator email alert (*new application awaiting review*).
3. **Regular Office Staff** or **Owner/Treasurer** reviews applicant eligibility (verifying real local business, non-duplicate, within association area) and **Approves** or **Rejects** (logged in audit trail, `FR-30`).
4. Applicant receives approval or rejection email; upon approval (and payment completion per `FR-22`/`FR-24`), profile becomes `Active` and publicly visible.

### Split Profile-Edit Moderation (`FR-13`–`FR-14`, `CHG-02`)
1. Logged-in `Active` or `Grace Period` member edits their profile:
   - **Minor Edits (Publish Immediately, No Admin Email):** Description text/spelling fixes, simple opening hours (e.g., `"9 AM – 8 PM"`), and adding/updating photos (within plan limits).
   - **Major/Sensitive Edits (Held for Admin Approval + Admin Alert):** Changes to **business name**, **phone number**, or **physical address**.
2. Sensitive changes enter a `Pending Edit Review` queue; **Regular Office Staff** or **Owner/Treasurer** approves or rejects the edit (recorded in audit log). *(Exact public display behavior during pending sensitive edits—keep old approved values vs. hold—is tracked in `OPEN-07`.)*

---

## 7. Public Directory and Search Requirements

Covered by `FR-01`–`FR-05`, `FR-07`, `NFR-01`–`NFR-03`:
1. **No-Login Access:** Visitors browse and view phone numbers, emails, addresses, opening hours, photos, and map/directions links without signing in.
2. **Search & Multi-Filter Controls:** Big homepage search bar + combined filters for:
   - Business name (with misspelling/fuzzy matching so typos return close matches).
   - Area / neighbourhood (dropdown/list filtering; **no GPS distance tracking**).
   - Business category.
   - Services offered.
3. **Nearby-Neighbourhood Fallback (`FR-04`):** When filtering an exact area/neighbourhood returns zero results, display suggested businesses from nearby neighbourhoods instead of a blank "no results" screen (M3 Q13).
4. **Result Cards & Ordering:** Order **Premium** members first; display business name, logo, category, area/neighbourhood, key services, phone number, and `"Premium"` badge (when Premium). No separate `"Verified Member"` badge.

---

## 8. Premium Homepage Featured Section

Covered by `FR-06` (`CHG-01`, `M2 Q6–Q7, Q27, Q34`, `M3 Q2–Q3`):
- Homepage renders a dedicated **"Featured Businesses"** section immediately visible on load.
- Displays active (and 15-day grace-period) **Premium** members only, showing business name, logo, category, area, `"Premium"` badge, and direct link to profile.
- Suspended, rejected, pending, and day-16+ expired businesses are excluded automatically.

---

## 9. Membership Expiry and 15-Day Grace-Period Workflow

Confirmed in M3 Q4–Q5 (`FR-19`–`FR-20`, `CHG-03`):

```text
[Active] --(Annual Expiry Date Reached)--> [Grace Period: Days 1–15]
                                                |
       +---(Online or Offline Renewal Paid)-----+----(No Payment by End of Day 15)---+
       v                                                                             v
   [Active]                                                            [Expired / Hidden (Day 16+)]
```

- **Days 1–15 (`Grace Period`):** Profile remains **fully visible** to public visitors in search, category browsing, and Featured Businesses (if Premium), while owner receives renewal reminder.
- **Day 16 (`Expired / Hidden`):** Automated daily job hides unpaid profiles from all public search, directory listings, and homepage featured blocks. Profile remains accessible privately to the member (to pay/renew) and to administrators.

---

## 10. Renewal Notification Schedule

Confirmed in M3 Q6, Q16 (`FR-21`, `FR-33`):
1. **Reminder 1 — 30 Days Before Expiry:** Automated **email** to member business email with renewal instructions/link.
2. **Reminder 2 — 7 Days Before Expiry:** Automated **email** warning of upcoming expiry.
3. **Reminder 3 — Once During 15-Day Grace Period:** Automated **email** notifying the member that their membership has expired, is currently in the 15-day grace window, and will be hidden on day 16 if unpaid.

*(WhatsApp delivery of these reminders is deferred to Phase 2 per `P2-01`.)*

---

## 11. Online and Offline Payment Workflows

Confirmed in `FR-22`–`FR-26` (M1 Q79–Q88, M2 Q18–Q22, M3 Q9–Q10, Q15, Q17):
1. **Online Payment Workflow:**
   - Member initiates registration payment, annual renewal, or Basic→Premium upgrade via selected payment gateway (`OPEN-03`).
   - On success: payment ledger records `date`, `amount`, `plan`, `method=ONLINE`, `status=PAID`; membership activates/renews; system automatically generates and emails formatted receipt.
   - On failure (e.g., bank timeout): display clear error message, retain pending registration/renewal state, and allow **direct retry** without re-entering business details (`FR-23`).
2. **Offline Office Payment Workflow (`CHG-04`):**
   - Exclusively **Owner** or **Treasurer** opens member billing record and enters offline payment (`amount`, `date`, `method=CASH | CHEQUE`) (`FR-24`, `FR-29`).
   - System marks payment `PAID`, updates membership expiry/active status, writes an **audit log entry** (`FR-30`), and automatically generates and emails the **exact same formatted receipt** as online payments (`FR-25`).

---

## 12. Role-Based Administrator Permissions

Confirmed in M3 Q9–Q10 (`FR-28`–`FR-29`):

| Capability | Regular Office Staff | Owner & Treasurer (Full Admin) |
| :--- | :---: | :---: |
| View non-financial dashboard counts (active, pending, grace, expired, rejected) | Yes | Yes |
| Approve / reject new business registrations | Yes | Yes |
| Approve / reject sensitive profile edits (`CHG-02`) | Yes | Yes |
| Edit, suspend, or deactivate member profiles | Yes | Yes |
| View payment history, revenue totals & overdue financial reports | **No** | **Yes** |
| Record offline cash / cheque payments & trigger manual receipts | **No** | **Yes** |
| View full audit log & manage configurable plan fees/limits | **No** *(or read-only non-financial)* | **Yes** |

---

## 13. Required Audit Logging

Confirmed in M3 Q11 (`FR-30`):
Every sensitive administrative action must append an immutable record (`timestamp`, `actorUserId`, `actorRole`, `actionType`, `targetMemberId`, `summaryDetails`):
- **Manual offline payment entries** (amount, cash/cheque, date, receipt issued).
- **Membership registration approvals & rejections**.
- **Sensitive profile edit approvals & rejections** (name, phone, address).
- **Profile suspensions, reactivations, and deactivations**.
- **Plan changes / manual status overrides** (including grace-period/expiry transitions).

---

## 14. Excel Migration and Member Invitation Workflow

Confirmed in M1 Q102–Q110, M2 Q30–Q32 (`FR-31`–`FR-32`):
1. **Pre-Import Cleanup (Client Responsibility):** Office staff clean duplicates, outdated phone numbers, and the ~40–50 entries missing emails in the ~500-business Excel sheet before handing over the clean CSV/Excel file (`M2 Q30–Q31`).
2. **Bulk Import:** System imports active records (`business name`, `owner name`, `phone`, `email`, `address`, `area/neighbourhood`, `category`, `plan`, `membership renewal/expiry date`).
3. **Member Claim & Onboarding:** System sends invitation/claim links or temporary login credentials to imported members so business owners can log in, set their password, and add logos, photos, and opening hours (`FR-32`).

---

## 15. Confirmed Phase 2 Requirements

All **6** items below are confirmed as **Phase 2 (`CONFIRMED` | `PHASE 2`)** and excluded from Phase 1 launch:

| ID | Feature | Scope & Rationale | Priority | Source |
| :--- | :--- | :--- | :--- | :--- |
| **P2-01** | **WhatsApp Renewal Notifications** | Send membership renewal reminders (and optionally payment confirmations) via WhatsApp; presented as a separate optional Phase 2 proposal line item to protect Phase 1 cost and 2–3 month timeline. | Phase 2 (P2) | M2 Q23–Q25, Q35, Q38; M3 Q16, Q20 |
| **P2-02** | **Multi-Language Support** | Additional local languages beyond English if requested by committee later. | Phase 2 (P2) | M1 Q128, Q141 |
| **P2-03** | **Advanced Analytics Reports** | Detailed category, area, and growth analytics beyond core Phase 1 dashboard counts. | Phase 2 (P2) | M1 Q99, Q141 |
| **P2-04** | **Association Announcements / Members-Only Notices** | Internal announcements or members-only notice board. | Phase 2 (P2) | M1 Q16, Q119 |
| **P2-05** | **Multiple Employee Logins per Business** | Allow larger member businesses to have multiple user logins for one profile. | Phase 2 (P2) | M1 Q18 |
| **P2-06** | **GPS Distance / Radius Search** | Real-time GPS/radius proximity search (Phase 1 uses area/neighbourhood filtering + nearby suggestions). | Phase 2 (P2) | M1 Q50; M2 Q28; M3 Q12 |

---

## 16. Remaining `OPEN` Decisions

All **12** unresolved items below retain **`OPEN`** status and must **not** be hardcoded or invented:

| ID | Open Item | Current Client Status | Needed For | Source |
| :--- | :--- | :--- | :--- | :--- |
| **OPEN-01** | **Basic & Premium Annual Pricing** | Executive committee voting at monthly meeting next week. | Checkout, plan UI, receipts | M3 Q7 |
| **OPEN-02** | **Exact Photo, Service & Category Limits** | Unapproved secretary example (`3 photos / 1 category` Basic; `10 photos / 3 categories` Premium); awaiting formal vote. Must stay admin-configurable. | Plan validation rules | M3 Q8 + Summary |
| **OPEN-03** | **Online Payment Gateway Selection** | Treasurer comparing two gateways for fees and settlement time; will confirm before payment setup stage. | Payment integration | M3 Q15 |
| **OPEN-04** | **Formal Project Budget Sign-Off** | Budget range approved in principle; formal sign-off tied to reviewing the final written proposal. | Project kickoff | M3 Q18 |
| **OPEN-05** | **Tax / GST Receipt Details** | Pending accountant confirmation on tax/GST lines on receipts. | Receipt template | M1 Q86 |
| **OPEN-06** | **Refund, Cancellation & Downgrade Rules** | Unresolved association policy on annual fee refunds and Premium→Basic downgrade timing. | Billing policy & terms | M1 Q72, Q85 |
| **OPEN-07** | **Public Display During Pending Sensitive Edit (`CHG-02`)** | Unspecified whether old approved name/phone/address stays visible while edit awaits review, and whether email/category/service edits count as sensitive. | Profile moderation logic | M2 Q11–Q12 |
| **OPEN-08** | **Grace-Period Reminder Day & Renewal Anchor (`CHG-03`)** | Unspecified exact day within the 15-day grace period for the 3rd reminder, and whether late payment renews from old expiry date or payment date. | Scheduler & billing cycle | M2 Q17; M3 Q6 |
| **OPEN-09** | **Manual vs. Auto-Renewal Confirmation** | Client leaned toward manual renewal after reminders (avoiding auto-debit); needs final confirmation with chosen gateway. | Gateway setup | M1 Q82 |
| **OPEN-10** | **Login Method Confirmation (Email vs. Phone)** | Email + password fine, though some owners prefer phone numbers (not revisited in M3). | Auth module | M1 Q30 |
| **OPEN-11** | **Clean Excel Handling for Missing Emails** | Staff cleaning 40–50 missing-email entries; policy needed if any member still lacks an email at import time. | Migration script | M2 Q30–Q31 |
| **OPEN-12** | **Privacy Page Text & Payment Retention Period** | Pending team confirmation on formal privacy policy page and how long payment records are kept after member exit. | Legal pages & retention | M1 Q132, Q136 |

---

## 17. External Dependencies and Client-Provided Inputs

1. **Committee Votes & Sign-Offs (`OPEN-01`–`OPEN-04`):** Final written proposal approval by owner/secretary/treasurer; Basic & Premium annual pricing vote; voted plan limits; chosen online payment gateway; formal budget sign-off.
2. **Accountant & Policy Inputs (`OPEN-05`, `OPEN-06`, `OPEN-12`):** Tax/GST invoice requirements, refund/downgrade policy, privacy policy wording.
3. **Client Brand & Content Assets (M1 Q120, Q143, Q151):** Association logo, official brand colours, nearby-neighbourhood mapping list (which neighbourhoods count as adjacent for `FR-04`), and category taxonomy.
4. **Cleaned ~500-Member Excel File (M2 Q30–Q31):** Office staff must resolve duplicates, stale phones, and missing emails before migration.
5. **Email Delivery Service (SMTP / Transactional Email):** Required for Phase 1 notifications and receipts (`FR-10`, `FR-21`, `FR-25`, `FR-33`).
6. **Phase 2 External Dependency (`P2-01`):** WhatsApp Business API account verification and template approvals (deferred to Phase 2).

---

## 18. Acceptance Criteria by Major Feature

1. **Public Directory, Search & Homepage (`FR-01`–`FR-07`):**
   - Unauthenticated visitors can open the site, search by name/category/area/service, and view a business phone/email within ~2 clicks.
   - Misspelled business names return relevant close matches rather than an empty state.
   - Zero-match area searches automatically suggest listings from adjacent/nearby neighbourhoods.
   - Homepage displays the `"Featured Businesses"` section showing only `Active` or `Grace Period` Premium members; search orders Premium first with `"Premium"` badges only.
   - Pending, rejected, suspended, and day-16+ expired businesses never appear publicly.
2. **Registration, Split Edit Approval & Profiles (`FR-08`–`FR-15`):**
   - New signups validate mandatory fields, stay hidden as `Pending Approval`, email applicant & admins, and publish only after admin approval.
   - Approved members can update description, opening hours, and photos immediately without alerting admins; edits to business name, phone, or physical address are queued for admin approval and trigger an admin email alert.
   - Private fields (payment history, expiry date, admin notes) are inaccessible to visitors and other members.
3. **Membership Lifecycle, 15-Day Grace Period & Reminders (`FR-16`–`FR-21`):**
   - Expired members transition to `Grace Period` for days 1–15 while remaining 100% visible and searchable; unpaid members automatically hide on day 16.
   - Automated emails fire at 30 days pre-expiry, 7 days pre-expiry, and once during the 15-day grace period.
   - Basic→Premium upgrades work anytime; plan limits and prices are editable by authorized admins without code changes.
4. **Payments, Offline Entry & Receipts (`FR-22`–`FR-26`):**
   - Failed online checkouts allow direct retry without losing registration data.
   - Owner/Treasurer can record cash/cheque payments (`amount`, `date`, `method`), updating membership status and emailing the exact same receipt format as online payments.
5. **Admin RBAC & Audit Logging (`FR-27`–`FR-30`):**
   - Regular Staff see approval/profile tools and **cannot** access payment history, revenue totals, or offline payment entry.
   - Owner/Treasurer can access all financial screens and manual payment entry.
   - Every manual payment, registration approval/rejection, sensitive edit approval/rejection, and suspension creates an immutable audit log entry (`who`, `what`, `when`).
6. **Excel Migration & Invites (`FR-31`–`FR-32`):**
   - Validated ~500-member Excel/CSV file imports cleanly without creating duplicates, and imported members receive claim/login invites to complete logos, photos, and opening hours.

---

## 19. Knowledge Brain API Verification Opportunities

Before finalizing technical architecture and build effort, query **Task 1 (`POST /ask`)** to verify which Phase 1 requirements are natively supported by Brilliant Directories vs. requiring custom extensions:

1. **Homepage Featured Premium Widget (`FR-06`):** How to restrict the homepage Featured Members section strictly to `Premium` tier members.
2. **Field-Level Split Profile Edit Moderation (`FR-13`):** Whether Brilliant Directories supports holding only `business name`, `phone`, and `address` edits for admin approval while publishing description, opening hours, and photos immediately.
3. **15-Day Grace Period & Auto-Hide on Day 16 (`FR-19`–`FR-20`):** How built-in billing/subscription status transitions handle a 15-day visible grace window followed by automatic hiding on day 16.
4. **3-Step Expiry Reminders (`FR-21`):** Whether native email automation supports scheduled triggers at `-30 days`, `-7 days`, and `+N days` during grace period.
5. **Offline Cash/Cheque Recording & Unified Receipts (`FR-24`–`FR-25`):** How admins manually mark cash/cheque invoices as paid and emit the same emailed receipt template.
6. **2-Tier Admin RBAC & Audit Log (`FR-29`–`FR-30`):** How admin sub-accounts restrict billing/revenue/manual-payment permissions away from Regular Staff, and what admin action logs exist natively.
7. **Nearby-Neighbourhood Fallback & Fuzzy Search (`FR-03`–`FR-04`):** How Brilliant Directories location/area filters handle misspellings and nearby-area fallback without GPS distance tracking.
8. **CSV Migration & Member Claim Invites (`FR-31`–`FR-32`):** Standard CSV import format and automated account-claim email triggers.

---

## 20. Final Approval Status and Assumptions That Must Not Be Made

### Final Approval Status
- **Scope Status:** **Validated & Approved for Final Proposal Preparation (`M3 Q23–Q24`)** — Phase 1 scope, Phase 2 separation (`CHG-05` WhatsApp as optional Phase 2 line item), 15-day grace period, 3-step reminders, 2-tier admin RBAC, audit logging, area + nearby-neighbourhood search, and Premium-only badge are all confirmed.
- **Next Gate:** Submit final written proposal (with Phase 1 base cost + optional Phase 2 WhatsApp line item) to the owner, secretary, and treasurer for formal executive committee sign-off (`M3 Q18, Q23–Q24`) and collect the remaining `OPEN` inputs (`OPEN-01`–`OPEN-04`).

### Assumptions That Must Not Be Made
- **Do NOT invent Basic or Premium annual prices** (`OPEN-01`).
- **Do NOT treat the secretary's informal example (`3 photos / 1 category` Basic; `10 photos / 3 categories` Premium) as approved values** (`OPEN-02`); keep limits admin-configurable.
- **Do NOT choose or assume an online payment gateway** before the treasurer confirms (`OPEN-03`).
- **Do NOT treat the budget range as formally signed off** (`OPEN-04`).
- **Do NOT include WhatsApp notifications in Phase 1** (`P2-01` is Phase 2).
- **Do NOT build GPS distance tracking** (`M3 Q12`), **Verified Member badges** (`M3 Q14`), visitor accounts, comparison, shortlists, or visitor enquiry forms.
- **Do NOT grant Regular Staff access to revenue or manual payment entry** (`FR-29`).
