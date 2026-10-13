# Fitch
An app created to help you make outfits based on what you have readily available in your closet.

## Backend Database Configuration

### 1) Install backend dependencies

From the repository root:

```bash
pip install -r requirements.txt
```

### 2) Create your local environment file

Copy the example file and edit it as needed:

```bash
cp .env.example .env
```

On PowerShell, you can use:

```powershell
Copy-Item .env.example .env
```

The backend loads `.env` from the repository root automatically. If `DATABASE_URL` is already set by your OS or hosting platform, that value takes precedence over `.env`.

### 3) Local development database (SQLite)

If `DATABASE_URL` is not set, the backend defaults to SQLite:

```env
DATABASE_URL=sqlite:///./Fitch.db
```

This keeps local development simple and compatible with the existing app behavior.

### 4) PostgreSQL configuration

To use PostgreSQL, set `DATABASE_URL` to a Psycopg 3 SQLAlchemy URL, for example:

```env
DATABASE_URL=postgresql+psycopg://wardrobe_user:YOUR_PASSWORD@localhost:5432/digital_wardrobe
```

Before starting the backend, PostgreSQL must already be running, and both the target database and application user must already exist.

### 5) Start the FastAPI backend locally

From the repository root:

```bash
uvicorn backend.main:app --reload
```

### 6) Useful endpoints

- API docs: `http://127.0.0.1:8000/docs`
- Health check: `http://127.0.0.1:8000/health`
