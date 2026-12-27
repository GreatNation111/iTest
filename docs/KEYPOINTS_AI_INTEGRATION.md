# Private IES Keypoints retrieval for iTEST

This is a read-only server-to-server integration, **disabled by default**.
It does not move books to iTEST or another database, modify billing, change
payment webhooks, or provide a student-facing endpoint to download books.

## Data and trust boundary

- IES owns the existing PostgreSQL book/purchase records and private MongoDB
  `book_pages` content. The existing `Book.exam_keys` mapping is the subject
  contract. Only eligible books with matching mapped keys can supply excerpts.
- The signed iTEST backend assertion identifies the authenticated student's
  existing ICA subject (`User.ica_sub`), not a mutable client email or supplied
  book ID. IES rechecks its own live successful purchases on *every* call.
  Free books require a library item. Existing StudyNeat Pro subscription
  eligibility and iTEST billing rules are unchanged; an iTEST subscription
  alone cannot grant access to an IES book.
- Users whose old IES accounts are not linked to their ICA identity need to
  sign into IES with the same ICA account first. There is no email fallback,
  admin impersonation, or cross-student lookup exposed to clients.
- IES searches only books within the authorized scope on Mongo's private text
  index, reads at most twelve candidate pages, and selects up to three related
  excerpts with a combined 2,100-character cap. It returns actual book,
  chapter and page references. No entire books/chapters are passed to iTEST.
- iTEST sends study keywords (not names, emails, analytics, chat history or
  user auth tokens) and its verified subject scope. The relevant short excerpts
  reach the configured academic assistant provider as transient model context.
  They do not enter app logs, conversation storage, or a client API as source
  text. iTEST directs the model to explain in its own words and blocks extended
  verbatim copying; this is a guard, not a guarantee of model output. Users
  read source books through IES's authenticated reader.
- Both server-to-server messages are HMAC-SHA256 authenticated with separate
  request/response contexts and the same dedicated shared service secret.
  The request is a TLS POST with a 120-second timestamp window and unique
  nonce; replay tracking uses a Mongo TTL collection (five minutes). A
  pseudonymized daily counter (two-day TTL) permits at most 50 searches per
  entitled student per day. Existing iTEST AI scope/quota/exam guards apply.
  Missing access, invalid signatures, expired requests and unavailable sources
  fail closed; no alternative account or generic unverified book content.

## Rollout

1. Merge and deploy this IES endpoint to the **company-owned IES deployment**
   with feature flag off. Separately merge/deploy iTEST's base grounded tutor
   PR #2 then its Keypoints client PR, also disabled. Do not use retired/legacy
   deployment projects. The two feature flags allow rollout and rollback without
   changing book storage or payment flows.
2. Provision the indexes in the existing IES Mongo database using the existing
   securely configured `MONGODB_URI`:

       python scripts/setup_keypoints_ai_indexes.py

   The script creates a text index on the existing `book_pages.content_html`
   field and a TTL index on `itest_keypoints_ai_security.expires_at`. It does
   not copy pages or need schema migrations. If there is already a Mongo text
   index covering `content_html`, it reuses it. An incompatible text index
   must be reviewed by the database owner; do not drop it automatically.
   IES startup also retries index setup when enabled, but pre-provisioning
   avoids a long first cold start. A failure disables retrieval without
   disabling the library.

3. Generate a new dedicated 32-byte cryptographically random secret (e.g.
   `openssl rand -hex 32`). Enter the identical value only in the secret
   environment settings of the two correct company deployment projects (not
   a commit, chat, client variable, or legacy project). Never reuse any
   payment webhook, OAuth or database secret.

   **IES**:
   - `ITEST_KEYPOINTS_AI_SECRET` = new shared value.
   - `ITEST_KEYPOINTS_AI_ENABLED=true` after index readiness.

   **iTEST**:
   - `IES_KEYPOINTS_AI_SECRET` = same shared value.
   - `IES_KEYPOINTS_AI_BASE_URL=https://iglobalseducationalservices.org`
   - `IES_KEYPOINTS_AI_ENABLED=true` only after IES is ready.
   - Existing working Gemini (or configured academic provider) credentials.
     Ensure the provider's data-use protections and IES content rights permit
     sending these small owned-book excerpts before enabling.

4. Redeploy IES first, then enable and redeploy iTEST. Check an unsigned
   POST to `/api/internal/itest/keypoints/search` on IES returns 401 when
   configured (503 if disabled/unavailable). Do not put actual credentials
   into diagnostic commands or copy private book responses to chat.
5. Sign into iTEST as an authorized student who owns the relevant IES book
   on the same ICA account. Ask a conceptual question covered by the
   book (not an exact question-bank item). Expect an explanation and real
   Keypoints book/chapter/page citation. Use a separate authorized test
   student without the book to verify it gets no private excerpts; verify
   a timed/mock active attempt is blocked. Confirm valid responses are not
   labelled as content from unavailable chapters. The exact Keypoints
   chapter remains readable only from that student's IES library.

For rollback, turn off iTEST's feature flag, deploy, then disable IES. To rotate
a secret, disable both, replace both values securely and activate IES then
iTEST. No new database credentials or external book copies are needed.

## Local verification

From IES, `python -m unittest discover -s tests -v` exercises the real Flask
route with isolated SQLite ownership and mock Mongo pages/security. iTEST's
suite exercises the authenticated student endpoint and mocked signed IES
response/provider. Live production Mongo index creation, credential setup,
actual book access and real provider output still need post-deployment
checks.
