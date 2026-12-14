# IES (`iGlobal_edu`) Integration Contract

## 1. Shared Student Identity (ICA SSO)
Both **IES JUPEB Keypoints (`iGlobal_edu`)** and **iTEST** authenticate students through **iGlobals Central Auth (ICA)** using OAuth 2.0 + PKCE (`S256`). Students use a single account (`ica_sub` + verified `email`) across both applications.

---

## 2. Exam & Bundle Entitlement Webhook

**Endpoint:** `POST /api/webhooks/igs/exam-access`  
**Authentication Headers:**
- `X-IGS-Timestamp`: Unix epoch seconds (must be within ±300 seconds of server time).
- `X-IGS-Signature`: Hexadecimal `HMAC-SHA256(IGS_WEBHOOK_SECRET, f"{timestamp}." + raw_request_body)`.

### Request Payload (v1 Backward-Compatible + v2 Session/Package Fields)
```json
{
  "event_id": "evt_2026_000123",
  "action": "grant",
  "email": "student@example.com",
  "full_name": "Ada Lovelace",
  "exam_keys": ["jupeb-chemistry"],
  "package_code": "ies-jupeb-single",
  "academic_session": "2026/2027",
  "expires_at": "2027-08-31T23:59:59Z",
  "reference": "paystack_ref_xyz",
  "book_id": "book_123",
  "book_title": "JUPEB Chemistry Keypoints"
}
```

### Entitlement Resolution Rules
1. **Idempotency:** Deduplicated on `webhook_events.event_key = "igs:<event_id>"`. Replays return `200` with `"duplicate": true`.
2. **Single-Subject Bundle (`ies-jupeb-single`):** Unlocks every subject whose `subjects.catalog_key` is listed in `exam_keys`, with `includes_keypoints = True`.
3. **Combined Subjects Bundle (`ies-jupeb-combined`):** Unlocks all active subjects in the package's category (`scope_type = "category_all"`), plus any keys in `exam_keys`.
4. **Expiry Synchronization:** Uses `expires_at` from IES when supplied; otherwise resolves `end_date` from the matching `academic_sessions` row (or 365 days fallback).
5. **Pre-Registration Buyers:** If the student has not signed into iTEST yet, the entitlement is stored against lowercased `email` and automatically linked (`user_id`) on their first ICA sign-in.

### Required Update on `iGlobal_edu` (External Repo Coordination)
- Existing v1 payloads (`event_id`, `action`, `email`, `exam_keys`, `reference`) already work with zero downtime.
- To enable full synchronized expiry and combined-bundle detection, update `iGlobal_edu`'s webhook sender to include `package_code`, `academic_session`, and `expires_at` when firing after Paystack confirmation.
