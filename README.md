# StreetSplat AI

## Hosted frontend

[Open StreetSplat AI on Vercel](https://streetsplat-ai-acme-fdd1.vercel.app)

The hosted frontend requires a separately configured GPU backend (`VITE_API_URL`). Vercel authentication may be required.

MVP: Google Maps location metadata + authorized perspective photos or MP4 -> Nerfstudio COLMAP processing -> Splatfacto training -> Gaussian PLY -> browser viewer. No Google imagery is fetched. Coordinates are metadata only, not georeferencing. Panorama projection, automatic imagery acquisition and SPLAT conversion are not implemented.

Install Nerfstudio with CUDA, COLMAP and FFmpeg following https://docs.nerf.studio/quickstart/installation.html in a dedicated GPU environment. Ensure ns-process-data, ns-train and ns-export are on PATH.

```sh
cd backend
pip install -r requirements.txt
uvicorn app:app --host 127.0.0.1 --port 8000
```
In another terminal:
```sh
cd frontend
npm install
npm run dev
```
Open http://localhost:5173. Upload overlapping perspective photographs or an MP4 of the selected street. Three photos is only the minimum accepted input; use many overlapping views. The default URL selects the requested location. Jobs are serialized and stored in memory; restart loses status. This is a trusted local single-user prototype, not an authenticated public API. Do not expose it publicly without authentication, quotas, persistent queue and HTTPS. Vercel can build the frontend from frontend/; set VITE_API_URL to a secured HTTPS worker gateway and ORIGINS to the frontend origin. No public gateway is provided.

Tests: `cd backend && pytest -q`. GPU training and browser integration require external dependencies and real imagery.

## Worker access key

Training costs GPU time and uploads can reach 1 GiB, so `POST /jobs` is protected. On a worker reachable from other machines (for example the GPU backend used by the hosted frontend) set `WORKER_ACCESS_KEY` to a random value of at least 16 characters, e.g. `openssl rand -hex 24`, and enter it in the form's **Worker access key** field. Without a key the worker accepts jobs only from the same machine; set `ALLOW_UNAUTHENTICATED=true` only when the port is not reachable from other machines.

At most `MAX_QUEUED_JOBS` (default 3) jobs may be queued or running; more get HTTP 429. Job state is stored in `jobs/<id>/job.json`, so status survives a restart (jobs interrupted by a restart are marked failed). Uploads and intermediate training data are deleted when a job ends; `scene.ply` and `training.log` are kept.

## Tests

```sh
cd backend && pytest -q
```
