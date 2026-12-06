# Troubleshooting

Problems people actually run into with The Bazaar, roughly in the order you'd meet them: getting it running, signing in, payments, and the mobile app. Each one says what you see, why it happens and what to do about it.

For setup and launch commands, see the [README](../README.md). For the server itself, [DEPLOY.md](../DEPLOY.md) has a shorter table of deploy problems at the end; the ones there aren't repeated here unless there's more to say.

A good first step for almost anything on the server:

```bash
docker compose ps                         # is everything up, and healthy?
docker compose logs --tail=100 migrate    # did the migrations finish?
docker compose logs -f api worker         # what is the API saying right now?
curl -s https://yourdomain.com/api/v1/status
```

## Starting the stack

### `docker compose` stops with "required variable ... is missing a value"

```
error while interpolating services.portal.environment.PORTAL_SECRET_KEY: required variable PORTAL_SECRET_KEY is missing a value: set PORTAL_SECRET_KEY in .env
```

Compose refuses to start until every required setting is filled in: `SITE_DOMAIN`, `ACME_EMAIL`, `SUPABASE_URL`, `SUPABASE_ANON_KEY` and `PORTAL_SECRET_KEY`. The message names the one that's missing. `docker compose config -q` checks the whole file without starting anything, and prints nothing when it's happy.

### Only some services start, and the rest wait forever

The API, worker and search only start once `migrate` has exited cleanly. If a migration failed, nothing after it starts. Read `docker compose logs migrate`. The usual causes are a wrong password or user in `DATABASE_URL`, or the direct (IPv6) connection string instead of the session pooler; DEPLOY.md's table covers both. Fix `.env` and run `docker compose up -d` again. Migrations that already went through are skipped.

### `migrate` exits with "CURRENCY must be a three letter code"

`CURRENCY` in `.env` has to be an upper-case ISO code: `KES`, `USD`, `GHS`. Lower case and anything else are refused so nothing odd reaches the database.

### Port 80 or 443 is already in use

```
Error starting userland proxy: listen tcp4 0.0.0.0:443: bind: address already in use
```

Something else on the machine owns the port, usually another web server or an old Caddy. Find it with:

```bash
sudo ss -ltnp | grep -E ':(80|443)\b'
```

Stop that service (`sudo systemctl disable --now nginx`, for example) or stop the old container. On your own laptop you can also just use the "each piece on its own" setup from the README, which needs neither port.

When running pieces by hand, the usual ports are 8000 (API), 8090 (search), 3000 (web), 8001 (portal) and 5159 (hub). "address already in use" or `EADDRINUSE` means an earlier copy is still running: `lsof -i :8000` shows which process. If you already have Postgres installed on 5432, run the throwaway database on 5433 as the README does.

### The web app build runs out of memory on the server

Building the Next.js app takes about 2 GB on top of what the running stack uses. On a small instance the build dies with `JavaScript heap out of memory` or the container is just killed. Use a 12 GB Ampere shape as DEPLOY.md suggests, or add swap before building:

```bash
sudo fallocate -l 4G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
```

### Docker Hub answers "429 Too Many Requests"

```
failed to resolve reference "docker.io/library/postgres:17-alpine": ... 429 Too Many Requests
```

Docker Hub limits anonymous pulls per IP address, and cloud servers often share addresses. Sign in with a free Docker account (`docker login`) and pull again, or wait an hour. The backend images can come from GitHub's registry instead (DEPLOY.md, "Prebuilt backend images").

### The disk fills up after a few updates

Each `docker compose up -d --build` leaves old images and build cache behind.

```bash
docker image prune -f && docker builder prune -f
docker system df     # what's left
```

### A change in `.env` doesn't show up in the web app

Anything the browser uses (the domain, the Supabase URL and anon key, the store name, the currency, the map) is built into the web app's JavaScript. Changing `.env` and restarting isn't enough; rebuild it:

```bash
docker compose up -d --build web portal hub
```

The same is true in development: after editing `frontend/.env.local`, stop and restart `npm run dev`.

## The database

### The live map and order updates never arrive

`DATABASE_URL` is pointing at Supabase's transaction pooler (port 6543). The API and search keep a listening connection open for live events, which only the session pooler (port 5432) allows. Change the port and the host to the session pooler's and restart.

### A test run fails with "ModuleNotFoundError: No module named 'app'"

Run the tests as `python -m pytest`, not `pytest`. The tests import the `app` package from `backend/api/`, and only `python -m` puts the current folder on the import path.

The tests also need a Postgres they can create databases on. Point `TEST_DATABASE_URL` at it, for example `postgres://postgres:pg@localhost:5433/postgres` for the container in the README. Each run makes its own database and drops it afterwards.

### The portal's tests fail with "api_types.py is out of date"

The API contract changed and the portal's copy of the types didn't. From `clients/portal/`, run `python scripts/gen_api_types.py` and commit the result. Do the same for the other clients whenever `backend/openapi.json` changes: `npm run gen:api` in `frontend/` and `mobile/`, and the NSwag step for the hub (see the README's table of checks).

## Signing in and roles

### Everyone gets 401 "Invalid token" right after signing in

The API checks three things on every token: the signature, the audience, and the issuer. The issuer has to be exactly `SUPABASE_URL` followed by `/auth/v1`.

- `SUPABASE_URL` must be the project URL with no trailing path, like `https://abcd1234.supabase.co`. A custom domain in front of Supabase only works if it's the same address the tokens are issued from.
- If the project uses the legacy shared secret, `SUPABASE_JWT_SECRET` must be that secret. If it uses the newer signing keys, leave `SUPABASE_JWT_SECRET` empty and the API fetches the public keys itself.
- With the self-hosted sign-in server from the README, set `GOTRUE_JWT_ISSUER` to `<your SUPABASE_URL>/auth/v1`, and set `GOTRUE_JWT_DEFAULT_GROUP_NAME=authenticated`. Without the second one, tokens carry an empty role and the API turns them away. Accounts made before you fixed it keep the empty role until you run:

  ```sql
  update auth.users set role = 'authenticated' where coalesce(role, '') = '';
  ```

To see what's inside a token, copy it from the browser's network tab and decode the middle part: it's base64 JSON. Look at `iss`, `aud` (should be `authenticated`) and `role` (also `authenticated`).

### A hired rider or approved vendor still lands on the shop

Every page that needs a role asks `GET /api/v1/me` before turning someone away, so access itself is never wrong for long. What can lag is the copy of the role inside the sign-in token (`app_metadata.roles`), which the API writes to Supabase when an admin hires or approves someone. If that write failed, the person may be sent to the wrong home page until they sign out and back in.

Check `docker compose logs api` for `could not sync roles`. That means the API couldn't reach `SUPABASE_URL` or the service role key is wrong. DEPLOY.md's table has a one-line check for whether the API can reach Supabase. Once it's fixed, the person signs out and back in.

A rider who signed up with the rider link and hasn't been hired yet is a `rider_applicant`. They can fill in the hiring form and see its status, and every other page answers `rider_not_hired`. That's on purpose. Hire them in Admin > Riders.

### `make-admin` says "No account for ..."

The address hasn't signed up on this site, or it signed up on a different Supabase project from the one `.env` points at. Sign up on the site with exactly that address, confirm the email, then run the command again.

### Sign-in emails never arrive, or the link opens the wrong site

Supabase's built-in mailer sends only a few emails an hour. Plug in an SMTP provider before launch (DEPLOY.md step 1.4, or `python scripts/golive.py --only smtp` for Gmail). If the sign-up page says a link was emailed but the address already has an account, Supabase sends nothing on purpose; the page now sends those people to the login page instead. A confirmation link that goes to the wrong place means the Site URL or redirect URLs in Supabase's Authentication settings don't include your domain: `https://yourdomain.com/**`, plus `https://localhost/**` or `http://localhost:3000/**` for local work.

### The portal shows 404 for `/portal/login` when run by hand

On the server Caddy strips `/portal` before the request reaches Django. Running it yourself there's no Caddy, so start it with `PORTAL_PREFIX=/` and use `http://localhost:8001/account/login`. If it answers 400 Bad Request instead, `SITE_DOMAIN` doesn't match the host in the address bar; `localhost` and `127.0.0.1` are always allowed.

## Calls between the web app and the API

### The browser console shows a CORS error

On the server this shouldn't happen: the web app and the API share one domain, so the browser never makes a cross-site call. If it does, `SITE_DOMAIN` is different from the address you're visiting (`www.` versus the bare domain, for instance). Use the bare domain; the Caddyfile already redirects `www.` to it.

In development, the web app on `http://localhost:3000` calls the API on `http://localhost:8000`, which is a different origin. The API allows `http://localhost:3000` by default. If you run the web app anywhere else, set `CORS_ORIGINS` for the API to that exact origin, scheme and port included, with no trailing slash.

### Product photos don't show, with a Content Security Policy error

The web app only loads images from its own domain and the Supabase project. The demo data points at an outside photo site, so on a site where that host isn't allowed the demo products show without pictures; that's harmless. For a real outside image host, put it in `IMAGE_HOST` in `.env` (and `IMAGE_URL_HOSTS` if vendors may link photos from it), then rebuild the web app.

### Uploads fail with `uploads_disabled` or `upload_failed`

See the table at the end of DEPLOY.md: either the service role key is missing or wrong, or the storage buckets weren't created. With the self-hosted sign-in server there's no storage at all, so uploads can't work there.

## Payments and the door check

### The rider gets "This payment is in KES but the order is in USD"

The order and the payment are in different currencies. Products take their currency from their store's plan, and the plans the first migration creates start out in USD. Every migrate run now moves the plans and placement slots to `CURRENCY`, so:

1. Make sure `.env` has `CURRENCY=KES`.
2. Run `docker compose run --rm migrate` (it also runs on every `up`).

Products listed before that keep their old currency. On a site that isn't live yet, you can move them too, in Supabase's SQL editor:

```sql
update products set currency = 'KES' where currency <> 'KES';
```

Don't do that on a live site without thinking it through: prices are stored as plain numbers, so 12.00 USD becomes 12.00 KES.

### The rider can't find the customer's payment

Work through these in order:

1. **Is the message in the system?** Admin > Payments lists every payment the till received. If it isn't there, it hasn't arrived: paste it in Payments > Add from messages, or check the SMS forwarder (below).
2. **Typed right?** M-Pesa codes are ten characters, letters and digits. A name search needs at least three letters and shows at most three recent unused payments, with the codes partly hidden.
3. **Already used?** A code works once, ever. If it shows as used, it paid for another order. That's what stops one payment being shown at two doors.
4. **Expired or void?** Payments no order claims expire after the admin's code lifetime, and an admin can void one. Both show in Admin > Payments.
5. **Is the rider at the door?** The payment check only opens once the rider has tapped "I'm at the door". Before that the API answers 409, on purpose.

### The payment is found but the parcel still says "to go"

The payment was smaller than what's due on that parcel, so it counts as a part payment and the rest is still to collect. The rider asks for the difference and finds the second payment the same way.

When one order has parcels from several stalls, money is counted towards the parcels in full, one at a time. If the shopper pays for the whole order at the first door, that parcel is marked paid and the rest is already credited to the next one. At the next stop the rider sees "KES 1.00 paid, KES 15.99 to go", or simply "Paid" if the first payment covered everything.

### The SMS forwarder posts but nothing shows up

The forwarder's address is `https://yourdomain.com/api/v1/payments/sms/<PAYMENT_WEBHOOK_TOKEN>`.

- A wrong or empty token answers 404, exactly like a page that doesn't exist, so nobody can probe for it. Compare the token in the app with `.env` character by character. If you changed it in `.env`, run `docker compose up -d` so the API picks it up.
- The body must be JSON, `{"text": "<the message>"}`, with `Content-Type: application/json`. A 200 reply with `{"ok":true}` means the API took it; a message it can't read as an M-Pesa or bank alert is accepted and ignored.
- Caddy's logs hide the token, so you'll see `.../sms/REDACTED` there. That's expected.

### Settlements won't let you pay a store

The books have to balance first: no vendor sheet entries waiting for you, no delivered order still unpaid, no rider waiting at a door. The settlements page says which. You can settle anyway with a note, and the note is kept in the audit log.

### A vendor's payout looks too small

Rider pay is charged to the stall, not taken out of the shipping the buyer paid. The rider earns the admin's flat fee plus the commission rate times the parcel's shipping. With a high commission that can be more than the shipping itself. On a test run with a KES 12.00 item, KES 4.99 shipping, a KES 3.00 rider fee and 80% commission, the rider earned KES 6.99 and the stall kept KES 7.21 of the KES 16.99 sale after commission and per-item fees. The vendor's ledger shows each line (sale, commission, fees, delivery). If it's not what you intended, lower the rider fee or commission in Admin > Pricing; it applies to new deliveries.

## The mobile app

### A setting in `mobile/.env` has no effect

Expo only builds a variable into the app when the code reads it as `process.env.EXPO_PUBLIC_NAME`, written out in full. Reading it any other way (destructuring `process.env`, or building the name from a string) silently gives `undefined`. After changing `.env`, restart the bundler with a clean cache: `npx expo start -c`.

### "EXPO_PUBLIC_API_URL must use https in release builds"

Release builds only talk to an `https://` address, so a phone never sends a sign-in token in the clear. `EXPO_PUBLIC_API_URL` is the site's domain, like `https://yourdomain.com`, without `/api/v1`.

### The app on a phone can't reach the API on my laptop

Two separate things get in the way. `localhost` on a phone is the phone itself, not your laptop. And Android builds of this app block plain http entirely (`usesCleartextTraffic` is off in `app.json`). Point `EXPO_PUBLIC_API_URL` at your deployed site, or at an https tunnel to your laptop's port, rather than at `http://192.168...`.

### It won't open in Expo Go

The app uses native modules for maps, background location and secure storage, which Expo Go doesn't include. Build a development client once with `npm run android` or `npm run ios` (or an EAS development build) and use that.

### The map is blank or grey

The tiles didn't load. `EXPO_PUBLIC_MAP_TILES` defaults to OpenStreetMap's own servers, which are fine for testing but rate-limit a fleet of riders and may block an app outright. Use a tile provider or your own tile server before launch. In the web preview, the map also needs its worker script: `npm install` copies it into `public/maplibre/`, and whatever serves the preview has to send `.mjs` files as JavaScript.

### Riders' positions stop updating when the phone is locked

Background location only runs while the rider is on shift, and the phone has to allow it.

- **Android:** the location permission must be "Allow all the time", not "Only while using the app". A permanent notification shows while it runs; that's required by Android. Some phones (Xiaomi, Oppo, Samsung and others) also kill background apps to save battery: set the app to "Unrestricted" in its battery settings.
- **iOS:** the permission must be "Always". If the rider picked "While using", they change it in Settings > The Bazaar > Location.
- The rider page says when permission is off. Going off shift stops the tracking, on purpose.

Google Play asks for a short video and a reason before approving background location. The reason is already in `app.json`.

## Testing in a browser robot

If you drive the web app with Playwright or similar, create every browser context with `reducedMotion: "reduce"`. The animated background uses WebGL, and headless browsers render that in software; with motion on, pages can get slow enough for sign-ins to time out. Clicks made the instant a page loads can also land before the page is ready, so wait for something on the page to change before the next step.
