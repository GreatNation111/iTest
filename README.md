# iTEST 2.0

Web-based A-Level (JUPEB & IJMB) examination preparation and assessment platform by **IGLOBALS Educational Services (IES)** / **IGLOBALS Technology Inc.**

## Architecture
- **Backend:** Python 3.12 + Flask 3.0 (`app/__init__.py`)
- **Database:** Neon PostgreSQL (`app/models.py`, `scripts/run_migrations.py`)
- **Authentication:** iGlobals Central Auth (ICA) OAuth 2.0 + PKCE (`iglobals-auth`)
- **Hosting:** Vercel Serverless (`vercel.json` -> `run.py`)
- **Payments & Bundles:** IES Keypoints Webhook (`/api/webhooks/igs/exam-access`) + Paystack via ICA Webhook Relay (`/billing/webhook`)

## Local Development Setup
1. Activate the Python 3.12 virtual environment and install dependencies:
   ```cmd
   .venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
2. Configure `.env` (copy from `.env.example`) with `POSTGRES_URI`, `ICA_*`, `FLASK_SECRET_KEY`, and `IGS_WEBHOOK_SECRET`.
3. Run schema migrations and seed reference data:
   ```cmd
   .venv\Scripts\python.exe scripts\run_migrations.py
   ```
4. Start the server:
   ```cmd
   .venv\Scripts\python.exe run.py
   ```
5. Run automated tests:
   ```cmd
   .venv\Scripts\python.exe -m unittest discover -s tests -v
   ```

## Documentation
- [Architecture & Database Schema](docs/ARCHITECTURE.md)
- [IES Integration Contract](docs/IES_INTEGRATION_CONTRACT.md)
- [API Reference](docs/API_REFERENCE.md)
