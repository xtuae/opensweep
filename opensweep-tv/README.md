# OpenSweep for Android TV

The Android TV / Google TV companion to the OpenSweep desktop cleaner. Free and open source (MIT).
No ads, no tracking, no analytics, no bundled software and no fake "boosters".

![Storage](docs/storage.png)

| Speed test | DNS benchmark |
|---|---|
| ![Speed](docs/speed.png) | ![DNS](docs/dns.png) |

## What it does, and what it doesn't

| Screen | What it does | Honest limits |
|---|---|---|
| **Storage** | Total/free space, and every app's app/data/cache size (`StorageStatsManager`). | Per-app sizes need **Usage Access**, granted once (see below). |
| **Clear caches** | Clears OpenSweep's own cache. One button opens the system **Free up space / Storage** screen; selecting an app opens its **App info** page with "Clear cache". | Since Android 11 no third-party app can clear other apps' caches. Apps that claim to are only clearing their own, so OpenSweep sends you to the system screens instead. |
| **Unused apps** | User-installed apps sorted by last use (`UsageStatsManager`); selecting one opens the system uninstall dialog. | Android keeps about 2 years of usage history. System apps can't be uninstalled, so they're hidden. |
| **Large files** | Files over 50 MB on internal storage **and USB drives**. Deletes only after a confirm dialog. | The Play build sees photos, videos and music only (MediaStore). The F-Droid/sideload build can also see APKs, ZIPs and downloads if you allow **All files access**. `Android/data` is off-limits to every app. |
| **Network** | Download/upload speed (Cloudflare, ≤25 MB per request), latency and jitter, Wi-Fi band and signal, DNS benchmark (1.1.1.1, 8.8.8.8, 9.9.9.9, 208.67.222.222, 94.140.14.14 plus your current DNS) with tips. | The only network traffic the app ever makes, and only when you press the button. |

There is **no RAM booster**. Android manages memory itself; killing background apps makes them
restart, which uses more CPU and power.

## Network use

OpenSweep has no analytics, crash reporting or update checks. It connects to:

- `https://speed.cloudflare.com/__down?bytes=…` and `/__up` when you press **Run speed test**.
  Single requests are capped at 25 MB (Cloudflare returns 403 above that). The test runs for
  about 8 s per direction and stops at 500 MB, so a fast connection can use a few hundred MB.
- UDP port 53 on the listed DNS servers when you press **Run DNS benchmark** (2 rounds × 8 popular
  domains per server).

## Granting Usage Access on a TV

The Storage, Clear caches and Unused apps screens have an **Open Usage Access settings** button.
On the Android TV 14 emulator it opens *Settings › Apps › Special app access › Usage access*;
scroll to OpenSweep and turn it on. Some TV makers remove that screen. In that case OpenSweep
shows a one-time adb command:

```bash
adb shell appops set org.opensweep.tv GET_USAGE_STATS allow
```

For All files access (F-Droid/sideload build only):

```bash
adb shell appops set --uid org.opensweep.tv MANAGE_EXTERNAL_STORAGE allow
```

## Building

Requires the Android SDK (platform 36). Gradle 9.3.1 can run on any JDK 17 or newer. The build
compiles with a **JDK 21 toolchain** because AGP's `jlink` step fails on very new JDKs (27). If
JDK 21 isn't installed, Gradle downloads one (foojay resolver).

```bash
./gradlew assembleDebug
```

This builds both flavors:

- `app/build/outputs/apk/full/debug/app-full-debug.apk`: F-Droid / sideload build
- `app/build/outputs/apk/play/debug/app-play-debug.apk`: Google Play build

The two flavors differ only in `MANAGE_EXTERNAL_STORAGE`, which `src/play/AndroidManifest.xml` removes.

Unit tests (speed-test math, endpoint limits, latency/jitter, DNS wire format, benchmark ranking, tips, Wi-Fi band/signal):

```bash
./gradlew testFullDebugUnitTest testPlayDebugUnitTest
```

### Run on an Android TV emulator

```bash
sdkmanager "system-images;android-34;android-tv;arm64-v8a"
```

```bash
avdmanager create avd -n OpenSweep_TV -k "system-images;android-34;android-tv;arm64-v8a" -d tv_1080p
```

```bash
emulator -avd OpenSweep_TV
```

```bash
adb install -r app/build/outputs/apk/full/debug/app-full-debug.apk
```

The app appears in the TV launcher's app row with its banner (`res/drawable-xhdpi/banner.png`, 320×180 dp).
Use the arrow keys and Enter on your keyboard as a D-pad.

## Distribution

### F-Droid

OpenSweep fits F-Droid's inclusion policy: it's FOSS (MIT), has no proprietary dependencies
(only AndroidX, Compose and kotlinx), no tracking, and no Google Play Services.

1. Publish the source in a public Git repo and tag releases (`v0.1.0`) whose `versionCode` matches.
2. App store text and images are already in `fastlane/metadata/android/en-US/` (title,
   descriptions, `tvBanner.png`, `tvScreenshots/`, changelogs). F-Droid reads them automatically.
3. Open a merge request on [fdroiddata](https://gitlab.com/fdroid/fdroiddata) adding
   `metadata/org.opensweep.tv.yml`, for example:

   ```yaml
   Categories:
     - System
     - Connectivity
   License: MIT
   SourceCode: https://github.com/<you>/opensweep-tv
   IssueTracker: https://github.com/<you>/opensweep-tv/issues
   AutoName: OpenSweep
   RepoType: git
   Repo: https://github.com/<you>/opensweep-tv
   Builds:
     - versionName: 0.1.0
       versionCode: 1
       commit: v0.1.0
       subdir: app
       gradle:
         - full
   AutoUpdateMode: Version
   UpdateCheckMode: Tags
   CurrentVersion: 0.1.0
   CurrentVersionCode: 1
   ```

4. **Anti-features**: the cleaner itself needs none. Reviewers may tag `NonFreeNet` because the
   speed test uses Cloudflare's (non-free) service. That's fine and doesn't block inclusion;
   the description already says the test uses Cloudflare. To avoid the tag, make the
   speed-test server configurable (for example a LibreSpeed instance).
5. Builds are reproducible-friendly: `dependenciesInfo` is turned off so no Google-signed
   dependency blob is embedded. To publish with your own signature (reproducible builds), add
   `Binaries:` and `AllowedAPKSigningKeys:` to the metadata.

### Google Play

1. Build a signed bundle of the **play** flavor: `./gradlew bundlePlayRelease` (set up a signing
   config or use Play App Signing with an upload key).
2. **Android TV distribution**: in Play Console, go to *Advanced settings › Form factors* and add
   Android TV. Google reviews TV apps separately. This app already meets the main
   [TV quality](https://developer.android.com/docs/quality-guidelines/tv-app-quality) requirements:
   `LEANBACK_LAUNCHER` intent, 320×180 banner, `touchscreen` not required, full D-pad
   navigation, landscape layout. Upload 1920×1080 TV screenshots (see `fastlane/.../tvScreenshots`).
3. **Permissions declarations**:
   - `PACKAGE_USAGE_STATS`: describe the use in the *App content › Sensitive permissions* form
     (showing per-app storage and last-used dates, on-device only). It's a special permission
     the user grants in Settings, so no runtime dialog.
   - `REQUEST_DELETE_PACKAGES`: allowed for apps that help users remove apps; uninstalls always
     go through the system dialog.
   - `MANAGE_EXTERNAL_STORAGE` is **not** in the play flavor. Play only allows it for file
     managers, backup and antivirus apps.
   - No `QUERY_ALL_PACKAGES`: package visibility uses `<queries>` for launcher intents.
4. **Data safety form**: "No data collected, no data shared". The speed test sends requests to
   Cloudflare but no user data; say so in the privacy policy.
5. **Privacy policy URL** is required for apps using Usage Access. A short page stating
   "OpenSweep collects no data; network requests happen only when you run a speed or DNS test"
   is enough.
6. Store listing: avoid words like "boost", "speed up your TV" or "RAM cleaner". Play
   rejects misleading cleaner claims, and the app doesn't make any.

## Project layout

```
app/src/main/java/org/opensweep/tv/
  net/      Pure Kotlin, unit-tested: SpeedMath, Dns (wire format, benchmark, tips), WifiMath,
            NetworkRunners (HttpURLConnection speed test, UDP DNS)
  data/     Android access: apps & sizes, usage stats, large-file scanner, connection info,
            permission checks and system-screen shortcuts
  ui/       Compose for TV: theme (matches the desktop dark theme: warm neutrals, blue accent #3347f5 / #8394ff), components, ViewModel, screens
app/src/test/   JUnit tests for net/
app/src/play/   Play-flavor manifest override
fastlane/       F-Droid / store metadata
```

## License

MIT, see [LICENSE](LICENSE).
