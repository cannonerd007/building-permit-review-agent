# Zero-Cost (`₹0` / `\$0`) Live Cloud Deployment Guide

Deploy the complete **Multi-Jurisdiction Building Permit & Architect Studio SaaS Platform (`v6.0.0`)** to a public HTTPS URL for live demos to Indian COA Architects, builders, and US ADU studios at **`₹0` upfront infrastructure cost**.

---

## 1. Get a Free Multimodal Vision Key (`₹0`)

1. Visit **Google AI Studio** (`https://aistudio.google.com/apikey`) with your Google account.
2. Generate a free `GEMINI_API_KEY` (powers `gemini-2.5-flash` zoomed 300-DPI raster plan inspection; vector PDFs and AutoCAD `.dxf` drawings already parse deterministically with zero LLM cost).

---

## 2. Deploy the FastAPI Backend (`₹0` via Render Blueprint or Hugging Face Docker)

### Option A: Render One-Click Blueprint (`render.yaml`)
1. Sign in to `https://dashboard.render.com` with GitHub -> **New +** -> **Blueprint**.
2. Select `cannonerd007/building-permit-review-agent`.
3. Render automatically reads `render.yaml`, builds `Dockerfile.api`, generates cryptographically random 256-bit `PERMIT_JWT_SECRET` and `PERMIT_STAFF_API_KEY` secrets, and exposes `/api/health`.
4. Paste your free `GEMINI_API_KEY` in the Render environment prompt and copy your live backend URL (e.g. `https://building-permit-review-api.onrender.com`).

### Option B: Hugging Face Spaces Free Docker (`2 vCPU / 16 GB RAM`, Never Sleeps)
1. Create a new Space at `https://huggingface.co/new-space` -> SDK: **Docker**.
2. Push this repository (pointing Space `app_port: 8000` to `Dockerfile.api`) and add `GEMINI_API_KEY` + `PERMIT_JWT_SECRET` in Space Secrets.

---

## 3. Deploy the Next.js 16 Architect Studio & Reviewer UI (`₹0` via Vercel)

1. Sign in to `https://vercel.com/new` with GitHub and import `cannonerd007/building-permit-review-agent`.
2. Set **Root Directory** to `web`.
3. Add Environment Variable:
   - `NEXT_PUBLIC_API_BASE` = `https://building-permit-review-api.onrender.com` (your Step 2 backend URL).
4. Click **Deploy**. Once Vercel gives you `https://your-app.vercel.app`, update `PERMIT_CORS_ORIGINS` on Render to `https://your-app.vercel.app`.

---

## 4. Production Hardening Checklist (When Moving from Free Pilot to Paid Customers)

- Set `PERMIT_ENFORCE_RBAC=true` on the backend so municipal staff mutation endpoints (`/override`, `/letter`, `/sign-off`, `/compiler/install`) strictly require a signed staff Bearer JWT or `X-Permit-API-Key`.
- Attach a persistent volume (`/app/data` and `/app/uploads`) so SQLite WAL state and uploaded `.pdf`/`.dxf` plan sets persist across container redeploys.
- Send architects directly to `https://your-app.vercel.app/studio` to create isolated studio accounts and run instant India NBC 2016 / AutoDCR & US ADU compliance checks.
