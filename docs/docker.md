# Running with Docker Compose

Run all commands from the repository root, beside `docker-compose.yml`. The default stack starts the FastAPI API and React/Vite frontend. Python and Node dependencies are installed inside the images.

## 1. Check Docker

Start Docker Desktop with Linux containers enabled, then check the CLI, Compose, and engine:

```sh
docker --version
docker compose version
docker info
```

Ports `8000` (API) and `5173` (frontend) must be available. If `docker` is not recognized, install Docker Desktop or check its CLI is on `PATH`, then open a new terminal. If the CLI cannot connect to the engine, start Docker Desktop and wait until the engine is ready.

## 2. Configure the environment

Create the root `.env` only if it does not already exist. Preserve existing credentials when updating a checkout.

PowerShell:

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Bash:

```bash
if [ ! -f .env ]; then cp .env.example .env; fi
```

Edit these values in `.env`:

| Variable | Local setup |
| --- | --- |
| `AUTH_SECRET_KEY` | A private random value of at least 32 characters; keep it stable between restarts. |
| `AUTH_BOOTSTRAP_KEY` | A separate private random value for creating the first administrator. |
| `DATABASE_URL` | Keep `sqlite:///./data.db` to store the database in `api/data.db`. |
| `OPENAI_API_KEY` | Optional. Without it, review analysis uses the heuristic fallback. |
| `GOOGLE_PLACES_API_KEY` | Optional; required for live Google Places requests. |

For example, generate a random value with Docker, and run the command again for the second key:

```sh
docker compose run --rm --no-deps api python -c "import secrets; print(secrets.token_urlsafe(32))"
```

This can build the API image on the first run. Copy the generated values into `.env`; do not commit that file. Compose reads the root `.env` and passes the variables declared in `docker-compose.yml` to each service. A setting added only to `.env` must also be passed to the relevant service if it is not already declared there.

## 3. Build and start

```sh
docker compose up -d --build
docker compose ps
docker compose logs --tail=50 api frontend
```

The frontend starts after the API health check succeeds. Initial image builds can take several minutes while dependencies download.

| Service | URL |
| --- | --- |
| Frontend | [http://localhost:5173](http://localhost:5173) |
| API health | [http://localhost:8000/health](http://localhost:8000/health) |
| Swagger API docs | [http://localhost:8000/docs](http://localhost:8000/docs) |

The API health endpoint should return `{"status":"ok"}`. Open the frontend and create the first administrator with your bootstrap key and a password of at least 12 characters. After setup, clear `AUTH_BOOTSTRAP_KEY` in `.env` and apply the change with `docker compose up -d api`.

Use `docker compose up --build` without `-d` if you prefer attached logs. Stop following logs with Ctrl+C when using `docker compose logs -f api frontend`.

## 4. Add sample data and demo users

Seed restaurants and reviews:

```sh
docker compose run --rm seed
```

Create optional accounts for Admin, Owner, and Analyst:

```sh
docker compose exec api python seed_demo_users.py
```

Each account gets a distinct random password, printed once. Save the credentials privately. The Owner is assigned to the first restaurant by ID. The script refuses to overwrite existing demo accounts. If you seed these accounts before browser setup, the database already has an administrator; sign in with the printed Admin credentials.

For the market-comparison scenario added in the demo commit:

```sh
docker compose exec api python seed_market_demo.py --dry-run
docker compose exec api python seed_market_demo.py --skip-embeddings
```

Run `seed.py` first. The scenario adds criterion-specific reviews for Kichi Kichi Vincom Thao Dien and five rivals, plus competitor selections. Reruns replace reviews whose external IDs start with `market-demo:` and retain existing competitor selections. The Owner's restaurant assignments are unchanged; use an Admin account to assign this restaurant if needed. `--dry-run` rolls back its database changes; `--skip-embeddings` avoids the optional vector upload.

### Optional quick sign-in buttons

The demo commit supports `VITE_DEMO_QUICK_LOGIN`, a JSON array in the root `.env`:

```dotenv
VITE_DEMO_QUICK_LOGIN='[{"label":"Admin","email":"demo.admin@example.test","password":"replace-with-generated-demo-password"}]'
```

Use credentials from `seed_demo_users.py`; this setting does not create accounts. Add more entries for other roles if needed, then recreate the frontend:

```sh
docker compose up -d frontend
```

These credentials are sent to the browser. Use disposable local demo accounts only, and leave the variable empty when sharing the app or enabling public tunnels.

## Optional AI integrations

Set `OPENAI_API_KEY` and, if needed, `OPENAI_BASE_URL` for an OpenAI-compatible gateway. Set `OPENAI_MODEL` and `OPENAI_IMAGE_MODEL` to models supported by that endpoint. Review analysis falls back to heuristics if the provider is unavailable; image generation requires a working provider.

For semantic review search, configure `PINECONE_API_KEY`, `PINECONE_INDEX_NAME`, and `OPENAI_EMBEDDING_MODEL`. Without separate embedding settings, embeddings reuse the OpenAI configuration. Setting `EMBEDDING_API_KEY` switches embeddings to the default OpenAI endpoint unless `EMBEDDING_BASE_URL` also supplies an endpoint override.

Apply environment changes, create or validate the index, then backfill:

```sh
docker compose up -d api
docker compose exec api python setup_pinecone_index.py
docker compose run --rm backfill-embeddings
```

The index setup defaults to AWS `us-east-1`, cosine similarity, and the configured model's known dimensions. It contacts Pinecone and can create a remote index. Wait for the index to be ready before backfilling. See the [Pinecone architecture guide](pinecone-architecture.md) for storage details.

## Optional local text-to-speech

Set this in the root `.env` so the API uses the TTS service through the Compose network:

```dotenv
TTS_BASE_URL=http://kokoro-tts:8880
TTS_MODEL=kokoro
TTS_VOICE=af_heart
```

Then start the profile and apply the API environment:

```sh
docker compose --profile tts up -d
docker compose logs --tail=50 kokoro-tts
```

The service publishes port `8880` on the host. Allow its initial model download/startup to finish before using speech. Use `kokoro-tts`, rather than `localhost`, in the API's TTS URL because the API runs in a separate container. Leave `/v1` off this setting: the application appends `/v1/audio/speech`.

## Optional public demo tunnels

The `tunnel` profile makes the frontend and API reachable through public Cloudflare quick-tunnel URLs. Disable quick sign-in before sharing the app.

```sh
docker compose --profile tunnel up -d
docker compose logs tunnel-frontend tunnel-api
```

Find the two generated `https://*.trycloudflare.com` URLs in the logs. Set `VITE_API_BASE_URL` to the **API** tunnel URL and add the **frontend** tunnel origin to `CORS_ORIGINS`, retaining local origins if needed:

```dotenv
VITE_API_BASE_URL=https://your-api.trycloudflare.com
CORS_ORIGINS=["http://localhost:5173","https://your-frontend.trycloudflare.com"]
```

Apply these settings without restarting the tunnels:

```sh
docker compose up -d api frontend
```

Share the frontend tunnel URL. Quick-tunnel URLs can change when tunnels restart; update the environment again if that happens. The Vite configuration already allows `.trycloudflare.com` hosts.

## Tests, updates, and shutdown

```sh
# Backend tests in a temporary container
docker compose run --rm test

# Frontend type check and production build in the running container
docker compose exec frontend npm run build

# Rebuild after pulling dependency or Dockerfile changes
docker compose up -d --build

# Restart Vite if a source change is not appearing, then refresh the browser
docker compose restart frontend

# Stop and remove containers, including optional profiles
docker compose --profile tunnel --profile tts down
```

Source directories are bind-mounted for live reload. The default SQLite database persists in `api/data.db` after shutdown; it is not stored in a Docker volume. Avoid `seed.py --reset` unless you intend to reset data. Container dependencies use anonymous volumes (`/app/node_modules` and `/app/.venv`); if a rebuilt image still uses old dependencies, run `docker compose up -d --build --renew-anon-volumes` to refresh them. This does not remove the bind-mounted database.

If startup fails, check `docker compose ps` and `docker compose logs --tail=100 api frontend`. An unhealthy API blocks frontend startup. For occupied ports, stop the process using the port or adjust the published port in Compose and the corresponding browser API URL/CORS settings. A plain `docker compose restart` does not apply changed environment variables; use `docker compose up -d` to recreate the affected services.
