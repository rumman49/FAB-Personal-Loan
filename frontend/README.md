# FAB Personal Loan Assistant: frontend

React + TypeScript + Vite + Tailwind CSS v4 + shadcn/ui-style components + Lucide icons.
Lives only in this folder. It does not touch backend, RAG, benchmark or model files.

## Run

```
npm install
npm run dev        # http://localhost:5173, proxies /api to http://127.0.0.1:8000
npm run build      # type-check + production build
npm test           # unit tests (vitest)
npm run snapshot   # re-copy real project data into public/snapshot (read-only export, stdlib Python)
```

## Data modes (`VITE_DATA_MODE`, see `.env.example`)
- `auto` (default): use the FastAPI backend; if an endpoint is missing or the backend is down, use the **snapshot** and show a "Snapshot" badge.
  Real errors (HTTP 500, timeouts) are shown, never hidden.
- `api`: backend only. `snapshot`: never call the backend.

## Where things are
- `src/api/types.ts`: the typed contract. `src/api/http.ts`: real backend. `src/api/snapshot.ts`: the only mock adapter.
- `src/api/index.ts`: picks between them. To switch a section to real data later, make the backend return the shape in `types.ts`
  (or adjust `http.ts`); no page code changes.
- `docs/API-CONTRACT.md`: the PROPOSED endpoints. The backend session owns the real contract.
- `src/pages/`: Chat, Library (upload / list / details / delete), Document Explorer (any library document), Facts, Evaluation, Settings.
- Real backend endpoints used: `/api/health`, `/api/chat`, `/api/documents*`. Facts, evaluation and settings are not built yet and use the snapshot. If the document endpoints are missing, a labelled session-only mock is used.

## Look and customization
Click **Appearance** in the top bar: 6 colour palettes, light / dark / system mode, compact / comfortable / large size, sharp / soft / round corners,
and a serif or sans heading font. Saved in the browser. Preview without saving: `?palette=desert&mode=dark&corners=round&density=compact&font=modern`.
All colours are CSS variables in `src/index.css`; add a palette by adding one block there and one entry in `src/lib/theme.tsx`.

## Honesty rules built in
- Fact rows are "Unverified draft" unless `review_status === "VERIFIED"`. Values are shown as printed; empty fields show "—".
- Evaluation shows only measured numbers (copied from `data/results/stage_*.json`) with a "preliminary, unverified labels, no winner" notice.
- Snapshot chat is a keyword lookup over the draft fact table, labelled MOCK. It is not an AI answer.
