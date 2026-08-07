# DaruBahi

DaruBahi is a comprehensive full-stack application built to simplify user interactions. It features a modern, responsive mobile app frontend and a robust, scalable backend. The application is designed to be easily deployable on cloud platforms like Railway and Expo.

## Tech Stack

### Frontend
- **Framework**: React Native with Expo
- **Language**: TypeScript
- **State Management**: React Context
- **Build System**: Expo Application Services (EAS)

### Backend
- **Framework**: FastAPI (Python)
- **Database**: MongoDB (via Motor for async support)
- **Authentication**: JWT (JSON Web Tokens)
- **External Services**: Twilio (for OTP and SMS verification)
- **Deployment**: Railway

## Features
- Complete OTP-based phone authentication via Twilio, with rate limiting and OTP expiry.
- Secure, token-based authentication system (JWT) with server-side logout/revocation.
- Catalog, sales, daily stock entry, and sale edit/cancel with automatic stock restoration.
- Expense tracking with category breakdown and net-profit (not just gross margin) reporting.
- High-performance asynchronous backend architecture using FastAPI and Motor.
- Seamless mobile application ready to be built into an Android APK or iOS App via EAS.

## Getting Started

### Prerequisites
- Node.js (v18+)
- Python (3.10+)
- MongoDB instance (local or Atlas)
- Twilio Account (for OTP features)
- Expo CLI

### 1. Backend Setup
Navigate into the backend directory and install the requirements:
```bash
cd backend
python -m venv venv
# Activate the virtual environment:
# On Windows: .\venv\Scripts\activate
# On Mac/Linux: source venv/bin/activate
pip install -r requirements_prod.txt
```

Copy `backend/.env.example` to `backend/.env` and fill in the values (see that
file for the full list of variables and what each one does). At minimum for
local development you can leave everything but `JWT_SECRET` blank — the app
falls back to an in-memory database and a dev OTP shown in the API response
when Twilio isn't configured.

Start the backend server:
```bash
uvicorn server:app --reload --host 0.0.0.0 --port 8001
```

### 2. Frontend Setup
Navigate into the frontend directory and install dependencies:
```bash
cd frontend
npm install
```

Start the Expo development server:
```bash
npx expo start
```
*Note: Make sure your `EXPO_PUBLIC_BACKEND_URL` in `eas.json` or `.env` points to your backend URL (e.g., `http://<your-local-ip>:8001` for local development).*

## Deployment

### Backend (Railway)
The backend is configured to be deployed effortlessly on [Railway](https://railway.app/).
1. Connect this repository to a new Railway project.
2. Railway will automatically detect the `Procfile` and use the Python Nixpacks builder.
3. Ensure you add all backend `.env` variables to your Railway Service Settings.

#### Production checklist
The app **refuses to start** with `ENVIRONMENT=production` unless `JWT_SECRET`
and a real `MONGO_URL` are set — this is intentional, so a misconfigured prod
deploy fails loudly instead of silently running on a throwaway signing key or
losing all data on the next restart. Before deploying to Railway as a real
production service, set on the Railway service:

| Variable | Required value in production |
|---|---|
| `ENVIRONMENT` | `production` |
| `JWT_SECRET` | a real random secret (`python -c "import secrets; print(secrets.token_urlsafe(48))"`) |
| `MONGO_URL` | your MongoDB Atlas (or other) connection string |
| `USE_MEMORY_DB` | unset, or `0` |
| `TWILIO_ACCOUNT_SID` / `TWILIO_AUTH_TOKEN` / `TWILIO_VERIFY_SERVICE_SID` | your Twilio Verify credentials — required, since production disables the OTP-in-response fallback |
| `ALLOWED_ORIGINS` | your real app/web origins, once known |
| `ENABLE_QA_BYPASS` | leave unset/`0` — this disables the `+919999999999` / `123456` test login |

Also update `frontend/eas.json`'s `production` build profile's
`EXPO_PUBLIC_BACKEND_URL` if you point the app at a different backend than
the one already configured there.

### Frontend (Expo EAS)
The frontend can be built into an APK or App Bundle using Expo Application Services (EAS).
```bash
cd frontend
npx eas build --platform android --profile preview
```
Make sure to update the `EXPO_PUBLIC_BACKEND_URL` in `frontend/eas.json` before building!

## Go-live checklist

Everything in this list requires an account, payment, or judgment call that
belongs to whoever owns this product — none of it can be done from inside
the codebase alone.

**Infrastructure**
- [ ] Provision a real MongoDB (Atlas or self-hosted) and set `MONGO_URL` on Railway
- [ ] Create/confirm a Twilio account with Verify enabled; set the three `TWILIO_*` vars
- [ ] Set `ENVIRONMENT=production`, a real `JWT_SECRET`, and leave `USE_MEMORY_DB`/`ENABLE_QA_BYPASS` off on the Railway service (see the table above — the app refuses to boot if these are missing)
- [ ] Push this branch and deploy it — nothing here is live until it's pushed and Railway redeploys
- [ ] (Optional but recommended) Set `SENTRY_DSN` and `pip install sentry-sdk[fastapi]` for real error visibility once something breaks in production
- [ ] Decide on a Mongo Atlas backup policy — nothing in this repo backs up your data for you

**App identity & stores**
- [ ] Decide on and own the bundle identifier — `com.darubahi.app` in `app.json` is a placeholder; change it if you don't control that reverse-domain
- [ ] Create an Apple Developer account (for iOS) and a Google Play Console account (for Android) if you intend to publish to the stores, and run `eas submit`
- [ ] Update `frontend/eas.json`'s `production.env.EXPO_PUBLIC_BACKEND_URL` if the production backend URL differs from what's checked in

**Testing**
- [ ] Run the full OTP login → setup shop → sell → daily entry → sale edit/cancel → expense → reports flow on a real device against the production backend, not just `pytest`
- [ ] Have someone outside this session try to break it — wrong inputs, airplane mode mid-request, two logins on one phone, etc.

**Legal**
- [ ] Have a lawyer review and finalize [`legal/privacy-policy.md`](legal/privacy-policy.md) and [`legal/terms-of-service.md`](legal/terms-of-service.md) — both are drafts matching what the app actually does, not final legal documents
- [ ] Link the finalized policies from the app (setup/login screen) and app store listings before onboarding real shop owners, since the app collects phone numbers, license numbers, and financial records
- [ ] Confirm whether your state's excise/liquor regulations impose any specific record-keeping or data-handling requirements beyond general data protection law

**Operational**
- [ ] Decide who's on call when the backend goes down, and how they'll find out (Sentry alerts, Railway alerts, or a status check)
- [ ] Document (even briefly) how a shop owner reaches you for support

## License
MIT
