# Android companion

Package ID: `com.local.ticketmonitor`

The single `MainActivity` handles `ticketmonitor://open?...` URIs from ntfy. It
tries the direct BMS/District link, then the supplied movie/theatre fallback, and
finally lets Android/browser handling take over. Provider applications decide
whether a direct seat-layout URI is supported; the companion cannot force an
unsupported private screen.

## Build a debug APK

From this directory:

```bash
./gradlew assembleDebug
```

The APK is written to:

```text
app/build/outputs/apk/debug/app-debug.apk
```

Install on a connected device with:

```bash
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

