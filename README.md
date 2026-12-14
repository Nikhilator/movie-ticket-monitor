# Local Movie Ticket Monitor

Self-hosted BookMyShow and District availability monitoring with a FastAPI
dashboard, SQLite persistence, row/seat state diffing, ntfy notifications, and a
small Android deep-link companion.

## What is implemented

- Watch items survive restarts in SQLite.
- BMS and District URL validation, normalization, configurable browser headers,
  and cookies.
- Movie/cinema/seat-layout source support through modular provider adapters.
- Date ranges, theatre names/IDs, screen names/formats, time windows, exact
  times, row ranges, seat ranges, and minimum consecutive-seat filters.
- Transactional snapshots and alert deduplication. A first `B-F` state alerts
  once; the same state is silent; a later `A` opening produces a row-specific
  alert with verified seats.
- New showtime, reopened showtime, newly opened row, and newly opened seat
  events.
- High-priority ntfy delivery with a `ticketmonitor://` Android action URI.
- Dashboard status/error indicators, IST timestamps, showtime inspection, test
  notification, and manual check.
- Seven-day raw snapshot pruning with indefinite alert history.
- Offline simulator with a local fake ntfy server.

## Provider response maintenance

Provider code is intentionally isolated in `backend/app/providers/`. The
tolerant HTML/embedded-JSON extraction is in `providers/base.py`; URL and link
rules are in `bookmyshow.py` and `district.py`. If a provider changes its
payload, update those modules and add a fixture test. The monitor reports
`BLOCKED` for Cloudflare/CAPTCHA/rate-limit signals and does not bypass them.

Live provider payloads can differ by location, login, experiment, or rollout.
The adapter only reports exact seats when a seat map was actually exposed by the
response. A showtime without a verifiable seat map can still be reported as
available, but its notification says that seat numbers were not verified.

## Local setup

From the repository root:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

Set at least an unpredictable private topic in `.env`:

```dotenv
NTFY_SERVER_URL=https://ntfy.sh
NTFY_TOPIC=replace-with-a-long-random-topic
NTFY_ACCESS_TOKEN=
```

The default server binding is deliberately LAN-accessible:

```dotenv
HOST=0.0.0.0
PORT=8000
POLL_INTERVAL_SECONDS=120
POLL_JITTER_SECONDS=15
```

Start the server:

```bash
python -m backend.app.main
```

Open `http://127.0.0.1:8000` on the computer, or `http://COMPUTER_LAN_IP:8000`
from a phone on the same Wi-Fi network. The app stores its database at
`data/ticket-monitor.db` by default.

For optional provider session headers, use complete values in `.env`:

```dotenv
BMS_USER_AGENT=
BMS_COOKIE=
DISTRICT_USER_AGENT=
DISTRICT_COOKIE=
```

Cookies and tokens are read only from the process environment and are never
stored in SQLite or emitted in logs.

## ntfy and Android setup

1. Install the free ntfy Android app and subscribe to the same topic.
2. If using `ntfy.sh`, use a long random topic and preferably an access token;
   anyone who knows a public topic can otherwise read/publish to it.
3. Build and install the companion APK using the commands below.
4. Use the dashboard's **Send test notification** button. Tapping **Open in
   app** invokes the companion's `ticketmonitor://open` route.

The companion tries the direct provider URL first, then the movie/theatre
fallback. BMS and District control whether a private seat-layout deep link is
accepted by their installed apps; the companion cannot force an unsupported
internal screen. Seat selection and payment remain manual.

## Run verification

Unit tests:

```bash
pytest
```

Offline end-to-end simulation with local mock ntfy:

```bash
python verification/simulate_availability.py
```

The simulator asserts initial B-F opening, repeated-state deduplication, row A
unblocking with exact seats, sold-out reopening, ntfy delivery, and both BMS and
District companion route construction. It does not contact either provider or
the public ntfy service.

## Android build and installation

The Android project uses package ID `com.local.ticketmonitor`, a single Kotlin
activity, manifest intent filters, and KTS build files. With Gradle 8.9+ and the
Android SDK installed:

```bash
cd android
./gradlew assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

The APK path is `android/app/build/outputs/apk/debug/app-debug.apk`. Android
Studio can import `android/` and download the configured Gradle/plugin
dependencies. No Play Store account or paid signing certificate is required for
personal sideloading; a user-owned release keystore is optional.

## Costs and privacy

The application, local APK, Python stack, SQLite, and basic ntfy use can be free
for one personal phone. Mobile-data charges and any optional hosting/domain or
private ntfy infrastructure are separate. Do not expose the dashboard to the
internet without authentication/TLS, and do not put provider cookies or ntfy
tokens in the Android APK.

## Useful API routes

```text
GET    /api/health
GET    /api/watch-items
POST   /api/watch-items
PATCH  /api/watch-items/{id}
DELETE /api/watch-items/{id}
POST   /api/watch-items/{id}/check
POST   /api/watch-items/{id}/test-notification
GET    /api/watch-items/{id}/showtimes
GET    /api/alerts
GET    /api/check-runs
```
