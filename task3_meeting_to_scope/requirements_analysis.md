# Requirements Analysis — Membership Directory Website (Task 3, Meeting 1)

**Source Document:** [Meeting 1 Discovery Questions and Client Responses.pdf](file:///c:/Users/harsh/OneDrive/Desktop/ai-tech-consultant/task3_meeting_to_scope/Meeting%201%20Discovery%20Questions%20and%20Client%20Responses.pdf) (152 Q&A items across 14 categories)  
**Status:** Initial Discovery Analysis — Unresolved decisions marked **`OPEN`**.

---

## 1. Project Overview

A local business association representing approximately **500 member businesses** (retail shops, plumbers, electricians, event planners, suppliers, small agencies, and local service providers across the city and surrounding neighbourhoods/commercial zones) plans to launch its **first dedicated online Membership Directory Website**.

The platform will replace manual spreadsheet lookups and phone-based office referrals with:
- A public, mobile-friendly directory where visitors can search and contact approved businesses directly without creating an account.
- Self-service business registration, login, and profile management for members.
- Two annual membership tiers (**Basic** and **Premium**) with online payments, receipts, and renewal reminders.
- An administrator dashboard for **2–3 office staff** to approve registrations, manage member lifecycles, track payments/renewals, and migrate the existing ~500 Excel member records.

---

## 2. Business Problem

Currently, all member records are stored in **Excel spreadsheets** on an office computer, and customers must **call or visit the association office** so staff can look up businesses manually.

This creates three core problems (Q6–Q9, Q146):
1. **Slow manual lookups:** Searching Excel while handling calls takes too much staff time for 500 members.
2. **Stale data:** Business phone numbers and addresses become outdated without the office knowing.
3. **Missed after-hours demand:** Customer enquiries outside office hours are lost, whereas modern users expect 24/7 online self-service search.

**Success Criteria (Q11):** Fewer routine enquiry calls to the office, most of the 500 members actively maintaining their profiles, and positive feedback from customers.

---

## 3. Stakeholders and User Roles

| Role / Stakeholder | Description | Primary Access & Responsibilities |
| :--- | :--- | :--- |
| **Public Visitors** | Local customers, homeowners, and other businesses (Q5, Q13) | Unauthenticated access to search the directory, view public business profiles, and contact businesses directly via phone, email, or address (Q14–Q15). |
| **Business Members** | ~500 existing members + new local applicants (Q2, Q17, Q22) | One login per business (confirmed for now; Q17–Q18); manage own profile, upload logo/photos, view own payment history, upgrade plan, and renew annually (Q32, Q44, Q71, Q87). |
| **Association Administrators** | 2–3 office staff members (Q13, Q19, Q89) | Approve/reject registrations, edit/suspend/deactivate profiles, monitor active/pending/rejected/expired counts, track upcoming renewals, and view/update payment records (Q90–Q93, Q96–Q97). |
| **Executive Committee (Secretary & Treasurer)** | Client + executive committee (Q142, Q149) | Final decision-makers on pricing, policies, budget sign-off, launch timing, and scope approvals. |

---

## 4. Confirmed Functional Requirements

### A. Public Directory & Search
- **FR-01 (No-Login Visitor Browsing):** Visitors can search, view profiles, and see phone/email/address without registering or logging in (Q14–Q15, Q124).
- **FR-02 (Search Bar & Multi-Filter Search):** Homepage search bar plus filters for **business name**, **area/location**, **business category**, and **services offered**, usable together (e.g., service + area) (Q48–Q53).
- **FR-03 (Misspelling Tolerance):** Searching a misspelled business name must show close matches rather than an empty page (Q54, Q140).
- **FR-04 (Search Result Card):** Result cards display business name, logo, category, area/location, key services, phone number, and a Premium badge when applicable (Q58).
- **FR-05 (Tiered Search Priority):** Premium members appear before Basic members in search results (Q57, Q68).
- **FR-06 (Visibility Control):** Pending, rejected, or suspended businesses must stay completely hidden from public search (Q62, Q135).
- **FR-07 (Direct Contact & Map Link):** Visitors can see phone/email directly on cards/profiles and follow a simple map or directions link (Q15, Q43, Q61).

### B. Member Registration, Authentication & Lifecycle
- **FR-08 (Self-Service Application):** Eligible local businesses can apply via an online registration form; fake/spam/out-of-area applicants are rejected by admins (Q20–Q22).
- **FR-09 (Required vs. Optional Fields):** Mandatory fields: business name, owner/contact person name, phone number, email, address, location, business category, and services offered. Optional fields: logo, extra photos, website link (Q23–Q24).
- **FR-10 (Pre-Publication Approval):** New registrations must wait for administrator approval before becoming publicly visible (Q25–Q26).
- **FR-11 (Password Reset & Contact Updates):** Members must have a simple forgotten-password reset flow and be able to update their email/phone and profile details anytime (Q31–Q32, Q44).

### C. Member Profiles
- **FR-12 (Public Profile Content):** Displays business name, short description, logo, photographs (shop/products/past work), category, services offered, service areas/locations, business phone, business email, address, website link (if provided), and map/directions link (Q35–Q39, Q41, Q43, Q46, Q129).
- **FR-13 (Private Member/Admin Data):** Payment history, membership expiry dates, and internal admin notes must remain private to the member and administrators (Q47, Q131).

### D. Membership Plans & Renewals
- **FR-14 (Two Annual Plans):** Support two annual plans named **Basic** and **Premium** (Q63–Q64, Q70).
- **FR-15 (Plan Comparison & Upgrades):** Display Basic vs. Premium benefits clearly during registration/upgrade, and allow Basic members to upgrade to Premium anytime (Q69, Q71).
- **FR-16 (Basic vs. Premium Differentiation):** Basic provides a standard directory listing (details, contact info, category, services, logo, basic photo count). Premium adds top search placement and featured visibility (Q65–Q68).
- **FR-17 (Expiry Reminders):** Send automatic renewal notifications before a member's annual term expires (Q74, Q115).

### E. Payments & Billing Records
- **FR-18 (Online Payments & Receipts):** Accept online payments during registration/renewal and automatically issue a receipt/invoice (Q79–Q80).
- **FR-19 (Payment Ledger & Failure Handling):** Record payment date, amount, plan, and status; on failed payment, show an error allowing retry and keep membership pending until payment succeeds (Q81, Q84).
- **FR-20 (Payment History & Renewal Reports):** Members view their own payment history; admins view all payment records plus reports of paid, pending, and overdue renewals (Q87–Q88, Q93).

### F. Admin Dashboard, Notifications & Data Migration
- **FR-21 (Admin Member Management):** Admins can approve, reject, edit, suspend, or deactivate member profiles and update payment records (including office/manual payments) (Q90–Q91, Q93).
- **FR-22 (Admin Dashboard Metrics):** Show total members at the top, counts/lists for active, pending, rejected, and expired memberships, and upcoming renewals (Q95–Q97).
- **FR-23 (Email Notifications):** Send email alerts for: registration submitted (to applicant and admins), registration approved/rejected (to applicant), payment confirmation + receipt (to member), and membership expiry reminders (to member) (Q27–Q28, Q101, Q112–Q116).
- **FR-24 (Excel Data Migration):** Import existing active records (~500 businesses) from the client's Excel sheet (business name, owner name, phone, email, address, area, category, renewal dates) after cleanup (Q102–Q107, Q143).

---

## 5. Confirmed Non-Functional Requirements

- **NFR-01 (Simplicity & Usability):** Interface must be simple enough for non-technical business owners and 2–3 office staff to use without constant support—clean menus, readable text, simple buttons, no pop-ups (Q123–Q125, Q127, Q145).
- **NFR-02 (Mobile-First Responsiveness):** Must work well on mobile phones, which most customers and many business owners will use (Q126).
- **NFR-03 (Brand Alignment):** Use the association's existing logo and brand colours from letterheads/banners (Q120).
- **NFR-04 (Low-Friction Visitor UX):** Key actions (finding a phone number or service) should take minimal clicks (e.g., two clicks) with no forced login (Q123–Q124).
- **NFR-05 (Privacy & Data Protection):** Keep personal/payment information private to the member and admins, never sell member data, and hide unverified/suspended profiles (Q47, Q131–Q132, Q135).
- **NFR-06 (Initial Language):** Launch in English (multi-language is deferred unless committee requests otherwise) (Q128).

---

## 6. Open Questions (`OPEN` — Unresolved Decisions Requiring Client Confirmation)

### Business Rules & Membership Policies
- **OQ-01 (`OPEN`):** Any written association membership eligibility rules beyond being a genuine, approved, paying local business (Q12).
- **OQ-02 (`OPEN`):** Exact **Basic vs. Premium annual pricing** (Q148) and whether any discounts/special plans apply (Q76).
- **OQ-03 (`OPEN`):** Exact **photo limits**, **service slot limits**, and whether Basic gets **one category** while Premium gets **multiple categories** (Q40, Q67, Q148).
- **OQ-04 (`OPEN`):** Exact **Premium featured placement** rules (e.g., dedicated homepage featured section vs. search-top only) (Q66, Q68).
- **OQ-05 (`OPEN`):** Downgrade rules from Premium to Basic (e.g., allowed only at annual renewal) (Q72).
- **OQ-06 (`OPEN`):** Exact **expiry enforcement**: grace period, restriction rules, and whether expired profiles are hidden completely or kept visible with limited info (Q73, Q75, Q148).
- **OQ-07 (`OPEN`):** Whether **profile edits** by approved members go live immediately or require admin approval (Q45, Q148).

### Registration, Login & Profiles
- **OQ-08 (`OPEN`):** Incomplete applications: strictly block submission in form vs. allow admin hold-back state (Q29).
- **OQ-09 (`OPEN`):** Primary login method: email/password only vs. phone-number/OTP login option (Q30).
- **OQ-10 (`OPEN`):** Member account closure: self-service deactivation request vs. contacting office staff (Q33).
- **OQ-11 (`OPEN`):** Duplicate business registration handling: automated duplicate detection vs. manual admin review (Q34).
- **OQ-12 (`OPEN`):** Multi-user business access: confirm single login per business vs. multiple employee logins for larger members (Q18).
- **OQ-13 (`OPEN`):** Additional profile fields: **opening hours** (Q42), public document uploads (tentatively not needed, Q38), per-field contact visibility toggles (Q130), and **"Verified Member" / "Premium" badges** (Q133).

### Search & Discovery
- **OQ-14 (`OPEN`):** Distance/radius search filter if simple enough to use (Q50).
- **OQ-15 (`OPEN`):** Fallback to nearby neighbourhood businesses when exact area yields no matches (Q55).
- **OQ-16 (`OPEN`):** Exact sort order below Premium listings (relevance vs. alphabetical) (Q56).

### Payments, Renewals & Accounting
- **OQ-17 (`OPEN`):** Specific **payment gateway** and required payment methods (cards, UPI, net banking) (Q78, Q144, Q148).
- **OQ-18 (`OPEN`):** Support for admins manually recording offline/office cash or cheque payments (Q77, Q93).
- **OQ-19 (`OPEN`):** Confirm manual renewal-after-reminder vs. auto-debit renewal (Q82), and exact reminder schedule (e.g., 30 and 7 days before expiry) (Q83).
- **OQ-20 (`OPEN`):** Official refund/cancellation policy (Q85) and accountant-required **tax/GST details** on receipts/invoices (Q86).
- **OQ-21 (`OPEN`):** Retention period for old payment records after a member leaves the association (Q136).

### Admin, Migration, Notifications, Compliance & Project Controls
- **OQ-22 (`OPEN`):** Whether 2–3 admin staff share one permission level or need payment-restricted roles (Q19, Q94).
- **OQ-23 (`OPEN`):** Admin dashboard/reporting details: total revenue display (Q98), category/plan breakdown reports (Q99), admin plan-price editing (Q92), and admin action audit log (Q100).
- **OQ-24 (`OPEN`):** Excel migration mechanics: who cleans outdated/duplicate/incomplete rows before import, excluding long-expired records, and sending claim/invite links to existing 500 members (Q105–Q111).
- **OQ-25 (`OPEN`):** Secondary notification/content items: SMS or WhatsApp alerts (cost-dependent, Q117), members-only notice section (Q16), formal privacy policy page (Q132), and non-English language / accessibility specifics (Q127–Q128).
- **OQ-26 (`OPEN`):** **Target launch date** (ideally 2–3 months / before annual members' meet) and **committee-approved budget** (Q137–Q139).

---

## 7. Assumptions to Avoid

Do **not** treat any of the following as confirmed requirements:
- **No assumed pricing or currency:** Do not assume Basic/Premium prices, currency (INR/USD/etc.), or tax/GST rates (Q86, Q148).
- **No assumed payment gateway:** Do not assume Stripe, Razorpay, PayPal, UPI, or auto-debit; gateway choice and manual office payment rules are `OPEN` (Q78, Q82, Q148).
- **No assumed plan quotas:** Do not invent exact photo counts, service slot counts, or category limits per plan (Q40, Q67).
- **No assumed expiry/grace-period rules:** Do not assume auto-hiding vs. partial display or a specific grace-period length when memberships expire (Q73, Q75).
- **No assumed edit-moderation rule:** Do not assume member profile edits auto-publish without approval, nor assume all edits block on admin review (Q45).
- **No assumed SMS/WhatsApp or multi-language scope in MVP:** Client explicitly flagged these as `OPEN` / likely later-phase (Q117, Q128, Q141).
- **No assumed clean Excel data:** Client confirmed the 500-row Excel file has duplicates, outdated numbers, and missing emails/services (Q105–Q106).
- **No assumed firm deadline or budget:** "2 to 3 months" and the annual meet are rough targets pending committee sign-off (Q137–Q139).
- **No assumed features rejected by client:** Visitor accounts, business comparison, save/shortlist, public enquiry forms, and public document uploads are **not** requested for MVP (Q38, Q59–Q60, Q118).

---

## 8. Risks and Dependencies

| Type | Item | Impact & Mitigation Needed |
| :--- | :--- | :--- |
| **Data Risk** | Dirty/incomplete 500-row Excel data (duplicates, missing emails, stale phones; Q105–Q106) | Cannot import cleanly or send invite/password-reset emails to records missing valid emails. Needs pre-import cleanup rules and sample columns (Q151). |
| **Scope / UX Risk** | Ambiguous expectations around "better search", "easy to use", and "like other directories" (Q48, Q54, Q59, Q122) | Misalignment on distance filtering, nearby fallback, and sorting could cause rework if not confirmed in Meeting 2. |
| **Operational Risk** | Admin bottleneck if 500 members' routine profile edits require manual approval (Q45) | With only 2–3 staff, approving every small typo/phone edit could overwhelm staff; needs clear auto-publish vs. review policy. |
| **Financial / Compliance Dependency** | Payment gateway selection, tax/GST rules, and refund policy require treasurer/accountant input (Q78, Q85–Q86, Q149) | Blocks payment integration design and receipt formatting until committee/accountant confirms. |
| **Schedule Dependency** | Executive committee approvals for pricing, budget, and annual meet launch date (Q137–Q139, Q142) | Timeline cannot be locked until committee signs off on budget and open business rules. |
| **Content Dependency** | Client must supply association logo, brand colours, and sanitized Excel column sample before Meeting 2 (Q120, Q143, Q151) | Needed to finalize data mapping and visual direction. |

---

## 9. MVP Scope (Launch Must-Haves — Q140)

Confirmed MVP items (exact rules for `OPEN` parameters to be locked in Meeting 2):
1. **Excel Migration (Initial Import):** Import active cleaned records from the ~500-business spreadsheet (mapping name, owner, phone, email, address, area, category, renewal date).
2. **Public Directory & Search:** No-login homepage search bar + combined filters (name, area/location, category, services), misspelling tolerance, Premium-first ordering, clean mobile-first cards, direct phone/email contact, and map/directions link.
3. **Member Registration & Account Access:** Online registration form with mandatory-field validation, duplicate review, admin approval before publishing, login, and password reset.
4. **Member Profiles:** Self-service editing of public business details, services, logo, and photos (within plan limits once confirmed), with private billing/expiry/admin fields hidden.
5. **Membership Plans & Payments:** Basic and Premium annual plans with public comparison, anytime Basic→Premium upgrade, online payment checkout, automatic receipt, failed-payment retry, and annual expiry reminders.
6. **Admin Dashboard & Management:** Overview counts (total, active, pending, rejected, expired), upcoming renewals list, approve/reject/edit/suspend/deactivate actions, payment tracking, and new-application email alerts.

*(Explicitly excluded from MVP per client: visitor accounts, business comparison, save/shortlist, visitor enquiry forms — Q59–Q60, Q118.)*

---

## 10. Future Enhancements (Post-MVP / Phase 2 Candidates)

- Multi-language support (beyond English; Q128, Q141).
- SMS or WhatsApp notifications (if ongoing messaging costs are approved; Q117, Q141).
- Advanced analytics / category & location reports (Q99, Q141).
- Association announcements / members-only notice board (Q16, Q119).
- Multiple employee logins per business (Q18) and granular staff permission levels (Q19, Q94).
- Distance/radius search and nearby-neighbourhood fallback (if deferred from MVP to keep launch simple; Q50, Q55).

---

## 11. Potential Knowledge Brain API Checks

Before proposing custom engineering in later stages, Task 3 can query the **Task 1 Knowledge Brain (`POST /ask`)** to check which requested Brilliant Directories features already exist out of the box:

1. **Registration & Approval Workflow:** Does Brilliant Directories support pending-approval member signups, required vs. optional registration fields, and automated approval/rejection emails?
2. **Membership Plans & Limits:** How do membership plans handle search priority (Premium above Basic), homepage featured widgets, category limits (1 vs. multiple), and photo upload limits?
3. **Profile Self-Service & Moderation:** Can members edit profiles and reset passwords directly, and can profile edits publish immediately or require admin moderation?
4. **Search & Misspelling / Location Filtering:** What built-in search capabilities exist for business name, category, location/area, service keywords, combined filters, and fuzzy/partial matching?
5. **CSV / Excel Import & Member Claiming:** How does bulk member CSV import work for migrating ~500 records, and can imported members receive claim/password-setup invitations?
6. **Payments, Receipts & Renewals:** Which payment gateways are supported natively (cards, regional gateways), how do annual non-auto-renewing plans or manual/offline payment records work, and are automatic receipts and expiry reminders built in?
7. **Admin Dashboard & Privacy:** What member status counts, renewal reports, and private admin notes/payment-history views exist natively?

---

## 12. Meeting 2 Questions (Prioritized for Scope & Decision Lock)

Grouped around unresolved items most likely to change scope, architecture, or effort:

### 1. Pricing, Plans & Membership Lifecycle (Scope-Critical)
1. What are the confirmed annual prices for **Basic** and **Premium**, and what currency/tax (e.g., GST) must appear on receipts? *(Q76, Q86, Q148)*
2. What exact limits separate Basic vs. Premium: how many **photos**, **services**, and **categories** (1 vs. multiple) does each plan get, and should Premium include a homepage featured section? *(Q40, Q66–Q68, Q148)*
3. When a membership expires and remains unpaid after reminders (and are **30 days and 7 days** before expiry confirmed?), should the profile be **hidden immediately**, downgraded, or shown with limited info after a grace period? *(Q73, Q75, Q83, Q148)*
4. Should downgrades from Premium to Basic only take effect at annual renewal, and what is your official refund/cancellation policy? *(Q72, Q85)*

### 2. Payments & Accounting
5. Which specific **payment gateway** and payment methods (cards, UPI, net banking) has the treasurer approved, and do you prefer **manual annual renewal** over auto-debit? *(Q78, Q82, Q148)*
6. Must administrators be able to **mark manual/offline payments** (cash/cheque at the office) and generate the same receipt? *(Q77, Q93)*
7. Should all 2–3 admins see revenue totals and payment records, or should finance access be restricted to specific staff? *(Q19, Q94, Q98)*

### 3. Moderation, Login & Data Migration
8. When an approved member edits their profile (e.g., phone number or photos), should changes go **live immediately** or wait for **admin approval**? *(Q45, Q148)*
9. Is **email + password** sufficient for member login, or is phone/OTP login required at launch? Also, how should we handle **Excel records missing an email address** during the 500-member import and invite flow? *(Q30, Q106, Q108–Q109)*
10. Can you share the **sample Excel column headers** and confirm which expired/inactive records should be excluded before migration? *(Q108, Q111, Q151)*

### 4. Search & Profile Details
11. For MVP search, do you want **area/dropdown filtering** only, or also **distance/radius** and **nearby-neighbourhood fallback** when exact matches are zero? How should Basic results be ordered (relevance vs. alphabetical)? *(Q50, Q55–Q56)*
12. Should we include **opening hours** and **"Verified Member" / "Premium" badges** on profiles at launch? *(Q42, Q133)*

### 5. Timeline, Budget & Sign-Off
13. What is the exact date of the **annual members' meet**, and has the executive committee signed off on the **target launch date** and **final budget**? *(Q137–Q139, Q142)*
14. Are there any written **association policies**, **privacy page text**, or **audit/retention rules** required before launch? *(Q12, Q100, Q132, Q136)*
