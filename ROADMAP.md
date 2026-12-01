# OpenSweep — Roadmap

Ideas for after 1.0, grouped by value. Every feature keeps the founding rules:
**free, no ads, no tracking, no bundled software, scan-before-delete.**

## Next release (1.1) — polish what exists
- **Faster Space Lens:** stream results as folders finish, cache sizes, sunburst/treemap view
- **Undo log:** "Recently cleaned" history with one-click restore for anything moved to Trash
- ~~**Scheduled clean**~~ — shipped as **Auto care**: low-space and Trash alerts, optional auto-clean when nearly full
- ~~**Other drives**~~ — shipped: Space Lens, Duplicates and Large files work on any connected drive
- **Exclusion list:** "never touch this folder/app" in Settings
- **Code-signed builds:** free signing for open-source projects via SignPath Foundation (Windows); notarization for macOS
- **Auto-update check** (opt-in, GitHub Releases only, no other network calls)
- **Translations** (Arabic, Spanish, Hindi, Urdu, French, Chinese…) and right-to-left layout

## Cleanup & privacy
- **Privacy cleaner** (opt-in, per browser): history, cookies, autofill, with big warnings, since this logs you out of sites
- **Mail attachments / downloads cleaner:** old installers (.dmg/.exe/.pkg) in Downloads
- **Similar photos** (perceptual hashing) and blurry/screenshot clutter finder
- **Old iOS/Android backups** finder
- **Language files** (unused app localizations) on macOS
- **Docker / Homebrew / pip / conda / Xcode archives** cleanup with size preview
- **Shredder:** secure-erase selected files (with SSD caveats explained)

## Health & guidance
- ~~**Health summary**~~ — shipped on Overview: one score from disk, memory, Trash, login items and junk, with recommendation cards ("Downloads holds 14 GB of installers", "3 apps unused for 6 months")
- ~~**Unused apps**~~ — shipped: Uninstaller sorts by last opened
- **Eject drives** from the drive cards

## Speed & maintenance
- ~~**Live monitor in menu bar / system tray**~~ — shipped: quick view with disk, memory, CPU, Trash, network and health
- **Heavy consumers:** apps using the most CPU/RAM/battery, with quit button
- **Maintenance scripts:** rebuild Spotlight/Windows Search index, repair disk permissions, run `fstrim`, free purgeable space, clear font caches (all with admin prompt)
- **Battery health** (cycle count, capacity) on laptops

## Network ("Wi-Fi speeder" done honestly)
- **One-click DNS switch** to the fastest resolver found by the benchmark (with revert)
- **Wi-Fi channel analyzer:** show crowded channels nearby and recommend the best one for your router
- **Bandwidth hogs:** which apps are using the network right now
- **Continuous connection monitor:** log drops and slow periods to show your ISP
- **Router-side tips:** QoS, band steering, firmware update reminders

## Security
- ~~**Adware and persistence check**~~ — shipped as **Protection** (startup items, extensions, proxy, policies, profiles, hosts file; system protection status; Defender scans on Windows)
- **Deep virus scan** using the free, open-source **ClamAV** engine (optional download)
- **Browser extension manager:** remove extensions directly (listing shipped in Protection)
- **App permission review** (camera/mic/location access) on macOS

## Platforms
- **Android TV / Google TV / Android phones** — see below
- **Linux:** apt/dnf/pacman uninstall with polkit, AppImage manager
- ~~**Native window**~~ — shipped: the apps open in their own window, with the OpenSweep icon

### Android TV
The desktop app **can't run on Android TV** (Python desktop programs don't run on Android, and TVs have no mouse/keyboard).
It needs its own native Android app (Kotlin + Jetpack Compose for TV, D-pad friendly UI), which is a separate project. What it can realistically do on a TV:

| Feature | Feasible on Android TV? |
|---|---|
| Clear app caches | Partly: Android 11+ only allows clearing caches through the system "Free up space" screen, which the app can open with one click; its own cache it can clear directly |
| Storage overview (per-app sizes) | ✅ via StorageStatsManager (user grants "Usage access" once) |
| Large files on USB drives / internal storage | ✅ with storage permission |
| Uninstall unused apps (sorted by last used) | ✅ the system uninstall dialog, one click per app |
| Network speed test, Wi-Fi signal, DNS benchmark | ✅ (very useful on TVs for streaming quality) |
| RAM "booster" | ❌ Android manages memory itself; "boosters" make things slower. We won't fake it |

Distribution: free on Google Play and F-Droid, same no-ads/no-tracking rules.
