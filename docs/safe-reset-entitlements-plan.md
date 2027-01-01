# Safe personal-data reset and paid-entitlement lifecycle

## Scope

This document defines the implementation boundary for `/reset_me`. It does not change the live database, production service, payment records, or the `main` branch.

## User confirmation flow

1. `/reset_me` displays a clear summary of the personal data categories that will be erased.
2. The user must choose **🗑 Да, удалить мои данные** or **↩️ Нет, я передумала**.
3. The confirmation callback is bound to the requesting Telegram user and a short-lived server-side challenge.
4. A challenge is single-use and expires. Replayed, expired, or foreign-user callbacks do not delete anything.
5. Cancellation only clears the challenge.
6. The bot reports success only after every required deletion step has completed. Partial failure is reported as incomplete, never as successful deletion.

## Data classes and reset treatment

### Personal data to erase

- Family profile and child rows (the existing foreign key cascades children from `mom_profiles`).
- Saved display name and pending name in SQLite.
- Saved radiance palette.
- Care questionnaire answers, generated care result, and photo-consent timestamp, subject to the agreed retention and legal requirements.
- User-level care and stylist access pointers, so reset does not leave personal service access attached to the old account.
- Personal analytics linkage and user profile rows. Event analytics should be deleted or irreversibly aggregated; do not retain a Telegram-linked event trail after reset.

### Payment evidence to retain

Keep only the minimum transaction evidence required for accounting, dispute handling, and statutory retention. Separate it from personal profile data and remove direct Telegram linkage when the payment is terminal and no longer needs account-owner verification.

Do not anonymize pending orders before payment processing reaches a terminal state. The current YooKassa validation checks the Telegram ID in payment metadata against the order row; removing it too early can break delayed webhook/status verification. Payment order lifecycle must be updated before any such migration.

### Future Premium entitlement

Premium is not implemented in the current codebase. It must be introduced as a separate entitlement ledger, not as a profile field and not by reusing the one-time stylist/care access tables.

A personal-data reset must not silently cancel an active paid term. However, an entitlement cannot keep a hidden Telegram ID after the user requests erasure. Before launch, implement an explicit user-controlled recovery/claim mechanism based on a high-entropy, one-time claim token (stored hashed, with expiry and revocation), and document how the user can recover an active term after reset. Do not use a deterministic hash of Telegram ID as anonymization.

## Database and security prerequisites

- Confirm the actual PostgreSQL role used by the Render application's `SUPABASE_DB_URL` connection without exposing the DSN or credentials. A role observed through a separate Supabase SQL console is not proof of the Render connection role.
- Only after that confirmation, design least-privilege grants and RLS policies for each app table. Do not enable RLS blindly: direct psycopg access may use a backend role that needs explicit policies or a deliberate bypass arrangement.
- Review and restrict the five currently RLS-disabled application tables: `care_access`, `care_orders`, `stylist_access`, `stylist_payment_orders`, and `user_radiance_palettes`.
- Keep migrations transactional, repeatable, and reversible where feasible. Do not apply them to production as part of a code PR.

## Implementation and test order

1. Add the confirmation challenge and callback handlers, including ownership, expiry, and single-use checks.
2. Implement a reset service with explicit per-store deletion steps and idempotent retries. Avoid claiming atomicity across PostgreSQL and SQLite; use a durable reset state or retryable workflow if cross-store cleanup is required.
3. Preserve payment validation while pending; add terminal-state handling and minimal retained payment evidence.
4. Add Premium entitlement and recovery only as a separately reviewed feature before Premium is sold.
5. Add tests for cancel, expiry, foreign-user callback, replay, database failure, partial cleanup/retry, paid pending orders, terminal payment retention, and active Premium recovery.
6. Prepare a separate migration proposal for RLS/grants after the Render connection role is verified.

## Production boundary

All work must remain on a feature branch and be reviewed through a pull request. Do not merge to `main`, apply database migrations, change Render settings, or trigger a production deploy without explicit approval.
