# MediLink Hospital Dashboard (Next.js)

Hospital web dashboard connecting to the Phase 2 FastAPI + PostGIS + Redis backend.

## Pages
- `/login` — Placeholder hospital staff sign-in & node selector (Keycloak OIDC/PKCE will replace this in a later phase)
- `/dashboard` — Live WebSocket request feed, urgency badges, geodesic distance, critical audio/visual alerts, and optimistic Accept/Decline with ETA
- `/requests/new` — Form to broadcast an anonymized emergency request (`resource_type`, `resource_name`, `quantity`, `urgency`)
- `/requests/[id]` — Visual audit timeline (`raised`, `notified`, `radius_expanded`, `accepted`, `declined`, `expired`, `closed`) paired with an interactive Leaflet + OpenStreetMap expanding-radius map
- `/history` — Filterable history of past and active requests

## Prerequisites
Ensure the Phase 2 backend, PostgreSQL + PostGIS, Redis, and Celery worker are running:

```bash
# From repo root
docker compose up -d postgres redis

cd backend
venv/bin/alembic upgrade head
venv/bin/python -m app.services.seed
venv/bin/uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

## Running the Dashboard
```bash
cd frontend
cp .env.example .env.local   # or add NEXT_PUBLIC_API_URL / NEXT_PUBLIC_WS_URL
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000) (redirects to `/dashboard`, or visit `/login` to choose your active Delhi-NCR hospital).

## Regenerating the Typed OpenAPI Client
```bash
cd backend && venv/bin/python -c "import json; from main import app; print(json.dumps(app.openapi(), indent=2))" > ../frontend/openapi.json
cd ../frontend && npm run generate:api
```

## Tests, Lint & Build
```bash
cd frontend
npm run lint
npm test
npm run build
```
