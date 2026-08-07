# Privacy Policy — DaruBahi

> **DRAFT — NOT LEGAL ADVICE.** This is a starting point written to match what
> the app actually collects and does today, based on reading the codebase. It
> has not been reviewed by a lawyer. Before publishing this or linking it from
> the app / app store listings, have it reviewed by counsel familiar with
> Indian data protection law (the Digital Personal Data Protection Act, 2023)
> and any state-level requirements relevant to liquor retail record-keeping.
> Replace every `[bracketed]` placeholder before use.

**Effective date:** [DATE]
**Last updated:** [DATE]

## 1. Who this applies to

This Privacy Policy describes how [COMPANY / OWNER NAME] ("**we**", "**us**")
collects, uses, and protects information through the DaruBahi mobile app and
its backend API (together, the "**Service**"). The Service is built for
liquor shop owners to manage their own inventory, sales, and basic expense
records.

## 2. What we collect

| Data | Why we collect it | Where it's stored |
|---|---|---|
| Mobile phone number | Account identity and OTP login | Your database (MongoDB) |
| Shop name, owner name, address, license number | Shown on your dashboard/reports; identifies your shop | Your database |
| Product catalog (brand, category, size, cost/selling price, stock) | Core inventory feature | Your database |
| Sales records (quantity, price, profit, timestamps) | Core sales-tracking feature | Your database |
| Expense records (category, amount, note) | Net profit calculation | Your database |
| One-time passcodes (OTP) | Login verification, expire after 10 minutes | Your database, transiently |

We do **not** currently collect: payment card details, precise location,
contacts, photos, or any data beyond what a shop owner enters directly to run
their own inventory. There is no in-app analytics or ad tracking wired up as
of this writing — if that changes, this section needs to change with it.

## 3. How we use it

- To authenticate you (send and verify OTP codes)
- To operate the core features you use directly: catalog, sales, stock,
  expenses, dashboard, and reports
- To keep your session logged in (JWT, valid for [N] days) and let you log
  out (which revokes that session server-side)

We do not sell personal data, and we do not share it with third parties
except the processors below, who act on our instructions to run the Service.

## 4. Third parties who process data on our behalf

- **Twilio** — sends and verifies OTP codes via SMS. Twilio receives your
  phone number and the OTP code for that purpose. See
  [Twilio's Privacy Policy](https://www.twilio.com/legal/privacy).
- **[MongoDB Atlas / your hosting provider]** — stores the database.
- **[Railway]** — hosts the backend API.
- **[Sentry, if enabled via `SENTRY_DSN`]** — receives error reports if error
  monitoring is turned on. Configure Sentry's data scrubbing before enabling
  this in production, since stack traces can incidentally include request
  data.

Update this list to match what's actually configured in your deployment —
don't leave a processor listed here that you removed, or omit one you added.

## 5. Data retention

- Shop, product, sales, and expense records are kept for as long as your
  account exists, since they're your own business records.
- OTP codes expire after 10 minutes and are deleted after successful login.
- Revoked-session records are automatically purged [N] days after the
  session they revoke would have expired anyway.
- Deleting your account: [DESCRIBE THE ACTUAL PROCESS — there is currently
  no self-service account deletion endpoint in the API; add one, or document
  the manual process, before publishing this policy].

## 6. Your rights

Depending on your jurisdiction, you may have rights to access, correct, or
delete your personal data, and to withdraw consent. To exercise these
rights, contact us at [CONTACT EMAIL].

## 7. Security

We use industry-standard practices including encrypted transport (HTTPS),
rate-limited authentication, and access tokens scoped to your account. No
system is perfectly secure; see our [Terms of Service](./terms-of-service.md)
for the limits of what we can guarantee.

## 8. Children

The Service is intended for adult business owners operating a licensed
liquor retail business and is not directed at children.

## 9. Changes to this policy

We'll update the "Last updated" date above when this policy changes.
[DESCRIBE HOW YOU'LL NOTIFY USERS OF MATERIAL CHANGES.]

## 10. Contact

[COMPANY / OWNER NAME]
[EMAIL]
[ADDRESS, IF APPLICABLE]
