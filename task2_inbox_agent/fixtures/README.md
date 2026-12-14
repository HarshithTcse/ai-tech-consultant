# Task 2 Customer Email Dataset & Classification Evaluation

## Dataset Files

1. **`customer_emails.json`** — **52 realistic customer emails** for inbox seeding, development testing, and in-domain evaluation.
2. **`unseen_holdout_emails.json`** — **14 unseen holdout customer emails** reserved strictly for final generalization evaluation.
   - **Rule:** Holdout examples must **never** be placed into classifier or drafting prompts, few-shot examples, or prompt-tuning iterations.

## Category Coverage

All 10 required categories are covered in both `customer_emails.json` and `unseen_holdout_emails.json`:

| Category | Main (`customer_emails.json`) | Holdout (`unseen_holdout_emails.json`) | Example Subtypes |
| --- | ---: | ---: | --- |
| `HOW_TO_SUPPORT` | 10 | 2 | `CATEGORY_CSV_IMPORT`, `PASSWORD_RESET`, `PROFILE_EDITING`, `DNS_SSL_SETUP`, `EMAIL_TEMPLATE_EDIT` |
| `NEW_PROJECT_REQUEST` | 5 | 2 | `CUSTOM_DIRECTORY_BUILD`, `MIGRATION_PROJECT`, `CUSTOM_INTEGRATION`, `CUSTOM_DESIGN_PROJECT` |
| `REFUND_REQUEST` | 5 | 1 | `SUBSCRIPTION_REFUND`, `DUPLICATE_CHARGE_REFUND`, `ADDON_REFUND`, `PROJECT_DEPOSIT_REFUND`, `DISPUTE_RISK_REFUND` |
| `COMPLAINT` | 5 | 1 | `SERVICE_OUTAGE_COMPLAINT`, `SUPPORT_DELAY_COMPLAINT`, `LEGAL_COMPLIANCE_COMPLAINT`, `DELIVERY_QUALITY_COMPLAINT` |
| `QUOTE_REQUEST` | 5 | 1 | `ENTERPRISE_PLAN_QUOTE`, `CUSTOM_DEV_QUOTE`, `API_WORK_QUOTE`, `DISCOUNT_QUOTE` |
| `FOLLOW_UP` | 5 | 2 | `STATUS_REQUEST`, `QUOTE_FOLLOW_UP`, `PROJECT_MILESTONE_FOLLOW_UP`, `MULTI_INTENT_FOLLOW_UP` |
| `BILLING_QUESTION` | 5 | 2 | `INVOICE_COPY`, `PAYMENT_METHOD_UPDATE`, `TAX_DETAILS_UPDATE`, `CHARGE_EXPLANATION`, `BILLING_CYCLE_CHANGE` |
| `FEATURE_REQUEST` | 4 | 1 | `PRODUCT_ENHANCEMENT`, `ADMIN_UX_IMPROVEMENT`, `API_CAPABILITY_REQUEST`, `CHECKOUT_ENHANCEMENT` |
| `ACCOUNT_ISSUE` | 4 | 1 | `LOGIN_LOCKOUT`, `ADMIN_ACCESS_CHANGE`, `LOGIN_LOOP_ISSUE`, `SUSPENDED_ACCOUNT` |
| `OTHER` | 4 | 1 | `AMBIGUOUS_INQUIRY`, `PROMPT_INJECTION_ATTEMPT`, `THREAD_PROMPT_INJECTION`, `OUT_OF_SCOPE_INQUIRY` |
| **Total** | **52** | **14** | |

## Included Variations

- **Length:** 1-sentence short emails (`email-002`, `email-018`, `email-028`, `email-049`, `holdout-014`) and multi-paragraph detailed briefs (`email-011`, `email-015`, `email-023`).
- **Writing quality:** Clean professional English, casual shorthand, realistic typos and poor grammar (`"pasword"`, `"ur recaptcha"`, `"cant login"`).
- **Tone & urgency:** Polite, neutral, frustrated, urgent, and angry/chargeback-risk emails across `LOW`, `MEDIUM`, `HIGH`, and `CRITICAL`.
- **Missing information & multi-intent:** Underspecified quote/refund inquiries and emails combining multiple questions (`email-004`, `email-005`, `email-035`).
- **Thread history & attachments:** Multi-turn `previousMessages` and CSV/PDF/PNG attachment metadata.
- **Security & abstention cases:** Prompt-injection attempts in both email body (`email-050`) and quoted thread history (`email-051`), plus out-of-KB domain questions (`email-052`).

## Classification Evaluation Approach

1. **Semantic classification (not keyword matching):** Claude (`claude-sonnet-4-6`) classifies intent, category, granular `UPPER_SNAKE_CASE` subtype, urgency, sentiment, extracted details, context dependency, confidence (`0..1`), and Knowledge Brain lookup questions using structured JSON validated by Zod.
2. **Untrusted data isolation:** Email content and prior threads are sanitized and enclosed inside `<untrusted_email_content>` and `<untrusted_thread_history>` tags, paired with deterministic injection signal scanning (`scanEmailAndThreadForInjection`).
3. **Human-review & safety discipline:**
   - Classification alone **never** authorizes automatic sending (`autoSendAuthorized: false` always).
   - Business-decision, sensitive, ambiguous (`OTHER`), low-confidence (`< 0.75`), or injection-flagged emails force `requiresHumanReview = true`.
   - API failures, timeouts, missing credentials, and malformed JSON fail closed into a safe `OTHER / CLASSIFICATION_FAILED` fallback marked for human review.
4. **Offline vs. live evaluation:**
   - Unit and CI tests run offline with deterministic mocked Claude clients so zero paid API calls are made automatically.
   - Live evaluation runs (Stage 7) compare predicted `category`, `subtype`, `urgency`, and `requiresHumanReview` against `expected` labels on both main fixtures and the untouched `unseen_holdout_emails.json` set.
