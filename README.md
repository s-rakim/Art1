# The Bazaar

A multi-vendor marketplace. Independent stores rent a stall on the site, list their products and sell to shoppers. Riders pick parcels up from the stalls and carry them to the buyer, and the shopper, the stall and the admin can all follow the rider on a live map. The site owner runs everything from an admin console: approving stores, hiring riders, setting rent, fees and commission, reading payments into the books and paying the stores.

This file explains what each part of the repo is, how to set it up on your own machine, and how to get it online. When something goes wrong, look in [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

## What's in here

| Path | What it is | Stack |
| --- | --- | --- |
| `frontend/` | The storefront and the main web app for shoppers, vendors, riders and admins | Next.js 16, React 19, Tailwind 4, TypeScript |
| `backend/api/` | The API every client talks to, the background worker and the migration runner | Python 3.13, FastAPI, asyncpg |
| `backend/search/` | Product search: keeps the catalogue in memory, typo tolerant, answers in a millisecond or two | Go |
| `backend/supabase/migrations/` | The database: schema, money logic, live event triggers, row level security | SQL, PL/pgSQL |
| `clients/portal/` | The Django portal at `/portal`: plain server-rendered pages for every role, handy for trying a screen quickly | Django 6 |
| `clients/hub/` | The integrations hub at `/hub`: stock spreadsheets, order exports, the M-Pesa and bank message reader, the dispatch board | C#, ASP.NET Core 10, Blazor |
| `clients/brand/` | Builds the portal's and hub's styles from the web app's own tokens, logo and wallpaper | Python |
| `mobile/` | One app for Android and iOS covering all four roles, with background location for riders on shift | Expo, React Native |
| `compose.yml`, `Caddyfile`, `.env.example` | The whole site on one server, behind one domain | Docker Compose, Caddy |
| `DEPLOY.md` | Step by step guide to running it on an Oracle Cloud server with your own domain | |

Supabase provides Postgres, sign-in and file storage. Everything else runs in Docker on your server. Caddy is the only thing that listens on the internet: `/api/*` goes to the API (including the live updates socket at `/api/v1/ws/live`), `/portal` to the portal, `/hub` to the hub, and everything else to the web app.

`backend/openapi.json` is the contract between the backend and every client. The web app, the portal, the hub and the mobile app each generate their API types from it, so a change on the server shows up as a type error in the clients instead of a broken page.

Each folder has its own README with more detail on working on that part.

## How the site works

**Accounts.** Everyone signs in on the same page with their email and password, in the web app or the phone app, and `GET /api/v1/me` tells the client which kind of account it is and where to send it. Shoppers sign up (on the site or in the app) and land straight on the shop. Vendors and riders apply on the website only, from the Apply section at the bottom of every page; the phone app sends them there. Applicants give a phone number and a national ID or passport number with the form, and the account email goes with it; only the admins see them. Each application goes to the admins, who book an interview (Admin > Stores or Admin > Riders), agree a commission rate with the applicant, and then approve the stall or hire the rider. Until then a rider applicant has no access and a vendor's stall stays in review. The agreed rate replaces the plan's commission for that store, or the default rider commission for that rider; leave it empty to keep the default. Admins can't sign up at all: the first one is made from the server.

**Prices.** Nothing in the code or in `.env` fixes a price. Shipping, tax, the rider's fee and commission, stall rent, placements and the payout interval are all set by an admin in the console. Would-be vendors see the admin's contact details instead of a rent figure.

**Payments.** Every buyer pays the market, never the stall. The admin sets one M-Pesa till or bank account in the console. Shoppers who pay on arrival pay the till while the rider is at the door, and the rider types the transaction code (or the payer's name) to find the payment, then confirms it. Only then can the parcel be handed over. A code works once, ever. Payment messages get into the system by pasting them in the admin console, from an SMS forwarder on the till phone, or straight from Safaricom's Daraja.

When one order has parcels from several stalls, each parcel is a separate stop. The rider sees what is still to collect for the parcel in front of them, what has already been paid towards it, and what the whole order still owes, so one payment for the lot covers every stop.

**Paying the stores.** The admin sees what each store is owed once takings have been held for the payout interval, minus rent, commission and delivery, pays the store from the till or bank, and records the reference. Vendors see their own books and nothing else.

**Rider pay comes out of the stall's share.** A rider earns the admin's flat fee plus the commission rate times the parcel's shipping, and that whole amount is charged to the stall, not taken from the shipping the buyer paid. With a high commission and a cheap item, the stall can keep very little. On a test run with a KES 12.00 item, KES 4.99 shipping, a KES 3.00 rider fee and 80% commission, the rider earned KES 6.99, which is KES 2.00 more than the buyer paid for shipping, and the stall kept KES 7.21 of the KES 16.99 sale after commission and fees. Keep an eye on this when you set the fee and the commission in Admin > Pricing.

## Before you start

For working on everything locally you need:

- Docker with the compose plugin (Docker Desktop on a Mac or Windows)
- Node.js 22 and npm
- Python 3.13
- Go 1.24 or newer, for the search service
- The .NET 10 SDK, only if you're working on the hub
- A free Supabase project, for sign-in and uploads (see [DEPLOY.md](DEPLOY.md) step 1), or the local sign-in server described further down

For the server you only need Docker and git. Everything builds inside containers.

## Environment variables

There are four env files, one per thing that gets built. None of them are committed; each has an `.env.example` to copy.

| File | Used by | What goes in it |
| --- | --- | --- |
| `.env` (root) | The whole stack in Docker: API, worker, migrate, search, web, portal, hub, Caddy | Everything. `.env.example` explains every line |
| `frontend/.env.local` | `npm run dev` in `frontend/` | Public values only: `NEXT_PUBLIC_API_URL`, `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`, store name, currency, map centre |
| `mobile/.env` | The Expo app | Public values only: `EXPO_PUBLIC_API_URL` (the site's domain, no `/api/v1`), the Supabase URL and anon key, map tiles |
| Your shell | The API, worker and portal when you run them outside Docker | See the commands below |

The settings you will touch most in the root `.env`:

| Setting | What it does |
| --- | --- |
| `SITE_DOMAIN` | The domain shoppers type, without `https://`. `localhost` for a trial on your own machine |
| `ACME_EMAIL` | Where Let's Encrypt writes about expiring certificates |
| `CURRENCY` | The one currency the site runs in. `KES` for M-Pesa. Set it before the first start (see below) |
| `DATABASE_URL` | Supabase's session pooler string, port 5432, ending in `?sslmode=require` |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY` | Your Supabase project. The anon key is public and ends up in the web app, which is fine |
| `SUPABASE_SERVICE_ROLE_KEY` | Server only. Stores uploads and mirrors roles into sign-in tokens |
| `SUPABASE_JWT_SECRET` | The legacy JWT secret, or empty if the project uses the newer signing keys |
| `PORTAL_SECRET_KEY` | Signs the portal's cookies. `openssl rand -hex 32` |
| `PAYMENT_WEBHOOK_TOKEN` | The secret in the SMS forwarder and Daraja addresses. `openssl rand -hex 24` |
| `MAP_CENTER` | Where maps open, as `lat,lng` |
| `SEED_DEMO` | `true` loads three demo stores and a dozen products on the next migrate |

Prices, the till number and the bank account are not in `.env`. They live in the database and an admin sets them in the console.

`CURRENCY` matters more than it looks. Stall plans, placement slots and every product carry a currency, and an M-Pesa payment can only settle an order in the same currency. Each migrate run puts the plans and slots in `CURRENCY`, and new products follow their store's plan, so set it before vendors start listing. Changing it on a live site leaves the products already listed in the old currency.

## Running it on your own machine

There are two ways. The quick one runs the whole stack in Docker, exactly as it runs on the server. The other runs each piece on its own so you can change code and see it straight away.

### The whole stack in Docker

```bash
cp .env.example .env
```

In `.env`, set `SITE_DOMAIN=localhost`, put anything in `ACME_EMAIL`, fill in the Supabase values and a `PORTAL_SECRET_KEY`. In Supabase, add `https://localhost/**` to Authentication > URL Configuration > Redirect URLs. Then:

```bash
docker compose up -d --build
docker compose logs -f migrate api web
```

The first build takes a while. When `migrate` has exited and the API is up, open https://localhost. Caddy signs `localhost` with its own certificate authority, so the browser warns you once. The portal is at https://localhost/portal/ and the hub at https://localhost/hub/.

To use a Postgres container instead of Supabase's database, uncomment the two `localdb` lines at the bottom of `.env` and start with `docker compose --profile localdb up -d --build`. Sign-in and uploads still go to Supabase.

### Each piece on its own

You need a database and a sign-in server for any of this. The simplest is a Postgres container plus your Supabase project for sign-in:

```bash
docker run -d --name bazaar-db -e POSTGRES_PASSWORD=pg -p 5433:5432 postgres:17-alpine
```

**Migrations and demo data.** From `backend/`:

```bash
DATABASE_URL=postgres://postgres:pg@localhost:5433/postgres CURRENCY=KES SEED_DEMO=true ./scripts/migrate.sh
```

It's safe to run again: each migration is applied once, and the lockdown and the currency step re-run every time.

**API and worker.** From `backend/api/`:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt

export ENVIRONMENT=development
export DATABASE_URL=postgres://postgres:pg@localhost:5433/postgres
export SUPABASE_URL=https://<project-ref>.supabase.co
export SUPABASE_JWT_SECRET=<legacy secret, or leave unset for the new signing keys>
export SUPABASE_SERVICE_ROLE_KEY=<service role key>
export CURRENCY=KES
export SEARCH_URL=http://localhost:8090   # or empty to search in Postgres

uvicorn app.main:app --reload --port 8000
python -m app.worker                      # in a second terminal, same exports
```

Outside production the interactive API docs are at http://localhost:8000/api/v1/docs. The API allows browser calls from `http://localhost:3000` by default; set `CORS_ORIGINS` if your web app runs somewhere else.

**Search.** From `backend/search/`:

```bash
DATABASE_URL="postgres://postgres:pg@localhost:5433/postgres?sslmode=disable" LISTEN_ADDR=:8090 go run .
```

The API carries on without it and searches in Postgres instead, so you can skip this until you need it.

**Web app.** From `frontend/`:

```bash
cp .env.example .env.local
```

Set `NEXT_PUBLIC_API_URL=http://localhost:8000/api/v1`, your Supabase URL and anon key, and `NEXT_PUBLIC_CURRENCY=KES`, then:

```bash
npm install
npm run dev
```

Open http://localhost:3000, and add `http://localhost:3000/**` to the Supabase redirect URLs. With no Supabase keys at all the web app runs on bundled sample data with a yellow DEMO banner, which is fine for working on the look but not for anything that signs in.

**Portal.** From `clients/portal/`:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -I ../brand/build_brand.py ../../frontend brand    # styles, once

PORTAL_DEBUG=true PORTAL_PREFIX=/ \
API_URL_INTERNAL=http://localhost:8000/api/v1 \
SUPABASE_URL=https://<project-ref>.supabase.co SUPABASE_ANON_KEY=<anon key> \
python manage.py runserver 8001
```

It's at http://localhost:8001, and the sign-in page is http://localhost:8001/account/login. `PORTAL_PREFIX=/` is what makes it answer at the root; on the server Caddy mounts it at `/portal`. Without `PORTAL_DEBUG` it insists on a real `PORTAL_SECRET_KEY` and a Redis URL.

**Hub.** From `clients/hub/`:

```bash
python3 -I ../brand/build_brand.py ../../frontend src/Bazaar.Hub/wwwroot/brand    # styles, once

ASPNETCORE_ENVIRONMENT=Development ASPNETCORE_URLS=http://localhost:5159 \
Hub__ApiUrl=http://localhost:8000/ \
Hub__SupabaseUrl=https://<project-ref>.supabase.co Hub__SupabaseAnonKey=<anon key> \
dotnet run --project src/Bazaar.Hub --no-launch-profile
```

It's at http://localhost:5159 (on the server it lives under `/hub`). Only vendors and admins can sign in. `dotnet test tests/Bazaar.Hub.Tests` runs its tests.

**Mobile app.** From `mobile/`:

```bash
npm install
cp .env.example .env     # the site's domain, Supabase URL and anon key
npm run web              # a browser preview of every screen
npm run android          # a dev build on a phone or emulator
npm run ios              # the same on a Mac with Xcode
```

Maps and background location are native modules, so the app runs in a development build, not Expo Go. The app's release builds only talk to an `https://` address, and Android blocks plain http, so to try it on a real phone point `EXPO_PUBLIC_API_URL` at your deployed site or an https tunnel to your machine. Store builds go through EAS; see `mobile/README.md`.

### The first admin

Sign up on the site with your own email and confirm it, then promote yourself:

```bash
docker compose exec api python -m app.cli make-admin you@example.com    # the Docker stack
python -m app.cli make-admin you@example.com                            # from backend/api with the exports above
```

Sign out and back in to land in the admin console. Set the till or bank account, the fees and the commission in the console before taking real orders.

### Signing in without a Supabase account

For work offline, Supabase's own sign-in server runs fine in a container against your local Postgres. These are the commands this setup was tested with. Pick a secret of at least 32 characters, use it in both places, and make an anon and a service role key by signing `{"role": "anon"}` and `{"role": "service_role"}` with it (HS256, with an `exp` far in the future).

```bash
psql postgres://postgres:pg@localhost:5433/postgres -c "create schema if not exists auth"

docker run -d --name bazaar-auth -p 9999:9999 --add-host=host.docker.internal:host-gateway \
  -e GOTRUE_API_HOST=0.0.0.0 -e PORT=9999 \
  -e GOTRUE_DB_DRIVER=postgres \
  -e "GOTRUE_DB_DATABASE_URL=postgres://postgres:pg@host.docker.internal:5433/postgres?search_path=auth" \
  -e API_EXTERNAL_URL=http://localhost:8080/auth/v1 \
  -e GOTRUE_JWT_ISSUER=http://localhost:8080/auth/v1 \
  -e GOTRUE_SITE_URL=http://localhost:8080 \
  -e GOTRUE_JWT_SECRET=<your secret> -e GOTRUE_JWT_EXP=3600 -e GOTRUE_JWT_AUD=authenticated \
  -e GOTRUE_JWT_DEFAULT_GROUP_NAME=authenticated -e GOTRUE_JWT_ADMIN_ROLES=service_role \
  -e GOTRUE_MAILER_AUTOCONFIRM=true -e GOTRUE_EXTERNAL_EMAIL_ENABLED=true \
  supabase/gotrue:v2.180.0
```

Supabase's clients call sign-in at `<SUPABASE_URL>/auth/v1/...`, so put a small proxy on port 8080 that strips `/auth/v1` on its way to port 9999 and sends `/api/*` to the API and everything else to the web app. A three-route Caddyfile does it. Then use `http://localhost:8080` as `SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_URL`, `http://localhost:8080/api/v1` as `NEXT_PUBLIC_API_URL`, the secret as `SUPABASE_JWT_SECRET`, and add `CORS_ORIGINS=http://localhost:8080`. Emails are confirmed automatically, and photo and video uploads won't work, since there's no storage server.

## Installing the phone app

The Android app is on the [Releases page](https://github.com/s-rakim/Art1/releases). Each release has a file called `the-bazaar-<version>.apk`.

1. On the phone, open the latest release and download the `.apk`.
2. Open it. Android asks you to allow installs from your browser or file manager the first time; allow it, go back and tap Install.
3. Open The Bazaar and sign in with the same email and password as on the website. Riders allow location "all the time" when asked, so the map keeps working while the phone is in a pocket.

To update, install the newer `.apk` over the old one. You keep your sign-in.

The release builds itself. Push a tag that starts with `mobile-v` and the `mobile release` workflow builds the APK and attaches it to a new release:

```bash
git tag mobile-v1.0.1 && git push origin mobile-v1.0.1
```

You can also run it from the Actions tab and type the tag there. Bump `version` in `mobile/app.json` first so the release name matches.

Before the first release, tell the build which site to talk to. In the repo's Settings > Secrets and variables > Actions, under Variables, add:

| Variable | Value |
| --- | --- |
| `EXPO_PUBLIC_API_URL` | Your site, e.g. `https://shop.example.com` (https, no `/api/v1`) |
| `EXPO_PUBLIC_SUPABASE_URL` | Your Supabase project URL |
| `EXPO_PUBLIC_SUPABASE_ANON_KEY` | Its public anon key |

The map, routing and pinning settings from `mobile/.env.example` can go there too. These values are built into the app and anyone can read them, so they're variables, not secrets. A build made without `EXPO_PUBLIC_API_URL` is marked as a pre-release, because the app has nowhere to sign in.

Every release should be signed with the same key, or phones refuse the update and the app has to be uninstalled first. Make a key once and keep a copy somewhere safe:

```bash
keytool -genkeypair -v -keystore bazaar-release.jks -alias bazaar -keyalg RSA -keysize 2048 -validity 10000
base64 -w0 bazaar-release.jks     # on a Mac: base64 -i bazaar-release.jks
```

Then add four Actions secrets: `ANDROID_KEYSTORE_BASE64` (the base64 output), `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS` (`bazaar` above) and `ANDROID_KEY_PASSWORD`. Without them the APK is signed with Android's stock debug key, which is fine for trying it out.

The iPhone app can't be handed out as a file. It goes through TestFlight and the App Store with EAS; see `mobile/README.md`.

## Tests and checks

Run these before pushing. CI runs the backend ones on every push.

| Part | Command |
| --- | --- |
| Backend | `cd backend/api && TEST_DATABASE_URL=postgres://postgres:pg@localhost:5433/postgres python -m pytest -q` (makes and drops its own database) |
| Backend lint | `cd backend && ruff check api/app --select F,E9,B --ignore B008` |
| API contract | `cd backend/api && python -m app.cli export-openapi > ../openapi.json` after changing an endpoint, then regenerate the clients below |
| Search | `cd backend/search && go test ./...` |
| Web app | `cd frontend && npm run lint && npm run typecheck`, and `npm run gen:api` after a contract change |
| Portal | `cd clients/portal && pip install pytest pytest-django && python -m pytest`, and `python scripts/gen_api_types.py` after a contract change |
| Hub | `cd clients/hub && dotnet test tests/Bazaar.Hub.Tests`. After a contract change: `python3 scripts/prepare_contract.py && dotnet tool restore && (cd src/Bazaar.Api && dotnet nswag run nswag.json)` |
| Mobile | `cd mobile && npm run lint && npm run typecheck`, and `npm run gen:api` after a contract change |

Use `python -m pytest`, not plain `pytest`: the tests import the `app` package from the current folder, and only `python -m` puts it on the path.

## Going live on your own PC with one script

`scripts/golive.py` walks through the setup guide (your PC as the server, Tailscale Funnel for the https address) and does every part it can by itself. It needs Python 3.9 or newer and nothing else from pip. On Windows, `winget install Python.Python.3.13` gets you one.

```bash
python scripts/golive.py --dry-run   # see what it would do first; changes nothing
python scripts/golive.py             # do it
```

It goes in this order, and checks each step before doing it, so running it again only picks up what's left:

| Step | What the script does | What you do |
| --- | --- | --- |
| `tools` | Checks Git, Docker (Compose 2.24 or newer) and Tailscale, and offers to install what's missing with winget or Homebrew. The GitHub CLI is optional but lets it do the phone app steps too | Restart after Docker Desktop installs |
| `docker` | Starts Docker Desktop if it isn't running and waits for the engine | |
| `tailscale` | Signs in if needed and reads your `.ts.net` address | Turn on MagicDNS and HTTPS Certificates in the Tailscale admin page |
| `env` | Copies `.env.example` to `.env`, generates the portal key and payment token, fills in the domain, currency, time zone and map, and checks the Supabase values you paste (wrong port, leftover brackets, direct connection, mismatched project) | Create the Supabase project and paste five values |
| `supabase-auth` | Sets the Site URL and redirect URL through Supabase's API if you give it an access token | Or set them by hand |
| `override` | Writes `compose.override.yml` so Caddy serves on port 8080 behind Tailscale | |
| `config` | `docker compose config -q` | |
| `start` | `docker compose up -d --build`, then waits until every service is up and shows the migrate log if not | |
| `funnel` | `tailscale funnel --bg 8080` | Enable Funnel from the link the first time |
| `check` | Opens `/api/v1/status` on the PC and through your public address | Try it on your phone with Wi-Fi off |
| `admin` | Checks your account exists and is confirmed, then runs `make-admin` | Sign up on the site and click the email link |
| `console` | Lists what to set | Set the till, shipping, tax, rider pay, rent and payouts |
| `app-settings` | Sets the three `EXPO_PUBLIC_*` Actions variables with the GitHub CLI | Or add them on github.com |
| `signing-key` | Makes `bazaar-release.jks` in Documents with keytool and puts the four signing secrets on GitHub | Pick the key password and keep the file safe |
| `release` | Runs the mobile release workflow, waits for the build (20 to 40 minutes), downloads the APK to your Downloads folder and checks its checksum. If a release already exists for a different address it builds under a new tag, like `mobile-v1.0.0-2`, so you don't need to bump the version. `--no-wait` starts the build and leaves it; `--only release` later picks it up | Install the APK on the phones |
| `keep-awake` | Stops the PC sleeping when plugged in and checks Docker Desktop starts at sign-in | |
| `backup` | One `pg_dump` into `bazaar-backups` in your home folder | Copy that folder off the PC now and then |
| `schedule-backup` | A weekly backup, Sundays at 3 AM (Task Scheduler on Windows, cron elsewhere) | |

Useful options: `--only start,funnel` or `--from admin` to run part of it, `--skip signing-key`, `--yes` to run without stopping to ask (anything that needs you is listed at the end), `--port 8081` if something else has 8080, `--rebuild` after changing `.env`, `--no-wait` to start the APK build without waiting for it, and `python scripts/golive.py backup` for a single backup.

To change someone's role from the bazaar folder, once they've signed up:

```bash
python scripts/golive.py role someone@example.com seller   # or customer, or admin
```

It runs `python -m app.cli set-role` in the API container and they get the new screens after signing out and back in. Riders are still hired from Admin > Riders, because hiring sets up their rider record as well.

Your answers that aren't secret (the address, your email, what you've ticked off) are kept in `.golive.json` next to `compose.yml`. Secrets only ever go in `.env`, and the Supabase access token isn't saved at all. Both files stay out of git.

Moving from Tailscale to your own domain later (section 16 of the guide) isn't in the script, because it needs router changes only you can make.

## Putting it online

[DEPLOY.md](DEPLOY.md) is the full guide, about an hour the first time. The short version, on an Oracle Cloud Ampere (ARM) server with Ubuntu 24.04:

1. Create a Supabase project. Use the session pooler connection string (port 5432), and set the site and redirect URLs to your domain.
2. Open TCP 80, TCP 443 and UDP 443 in the subnet's security list and in the server's own iptables, then install Docker and git.
3. Point your domain's A record at the server and wait for it to resolve.
4. Clone the repo, `cp .env.example .env`, `chmod 600 .env`, and fill it in.
5. `docker compose up -d --build`. Migrations run first, then the API, worker and search, then the web app, portal and hub, then Caddy fetches the certificate.
6. Check it with `curl https://yourdomain.com/api/v1/status`, sign up, and make yourself the admin with `docker compose exec api python -m app.cli make-admin you@yourdomain.com`.
7. Set up how payment messages arrive: paste them, forward them from the till phone, or register Daraja (DEPLOY.md step 7).

To update later: `git pull && docker compose up -d --build`. The web app, portal and hub are always built on the server because your domain and Supabase project are baked into them. The API and search images can come prebuilt from GitHub's registry instead (DEPLOY.md, "Prebuilt backend images").
