# OpenSweep

**A free, open-source system cleaner for macOS, Windows and Linux, by Xtreme Technologies.**
No ads. No tracking. No upsells. No bundled software. No account. Ever.

OpenSweep is written in plain Python using only the standard library — there are
no third-party dependencies to audit, and the whole program is a few files you can
read in an afternoon.

## Features

| Module | What it does |
|---|---|
| **Smart Scan** | One click: disk, memory and system overview, plus all junk that is safe to remove |
| **System Junk** | App caches, browser caches (never history/passwords/cookies), logs, crash reports, temp files, developer caches (Xcode, npm, Gradle, Yarn), Windows Update leftovers, Trash / Recycle Bin |
| **Large & Old Files** | Finds big files in your home folder, filter by type (video, installer, archive…) |
| **Duplicates** | Byte-for-byte duplicate finder (size → partial hash → full BLAKE2 hash), keeps the oldest copy, never lets you delete every copy |
| **Space Lens** | Folder-by-folder size explorer with drill-down |
| **Uninstaller** | macOS: removes the app **and** its leftovers in `~/Library`. Windows: launches the vendor's own uninstaller. Linux: Flatpak and Snap apps |
| **Startup Items** | See and disable programs that launch at login (reversible — nothing is deleted) |
| **Network & Wi-Fi** | Real speed test, latency/jitter, Wi-Fi signal & band with tips, DNS server benchmark, DNS cache flush |
| **Auto care** | Notifies you when any drive runs low (under 10% or 10 GB free) or the Trash gets big. On by default and keeps watching with the app closed, via a tiny background process started at login (turn it off on the Auto care page). Optional and off by default: cleans safe junk automatically when the system disk is nearly full, and (separate opt-in) empties the Trash. Other drives are only ever alerted on, never cleaned |
| **About** | Version, publisher, licence and links, with **Check for updates** and **Restart now** when an update is ready. Opens from the version number next to the logo |
| **Menu bar / tray icon** | A quick view one click away: free space on every drive, memory, CPU, Trash, live network speed, your computer’s health and the top recommendation, with Smart Scan and Open buttons. Shows the free space next to the icon when a drive runs low. Runs inside the background watcher, so it adds no extra process; turn it off on the Auto care page |
| **Memory** | Memory pressure, how much has moved to disk (swap), CPU temperature (Apple Silicon and Linux) and the apps using the most memory, with helpers grouped. **Free up memory** quits the apps you tick, normally, so they can save first. A background guard warns before memory runs out, and when the disk is too full for swap, which is what freezes and restarts computers. Nothing is quit automatically |
| **Health summary** | On Overview: one plain status (good / worth doing / needs attention) and recommendation cards for low disk space on any drive, junk, a full Trash, old installers in Downloads, apps not opened in 6 months, protection that is off, low-space alerts that are off, and available updates. Each card opens the tool that fixes it |
| **Protection** | Shows whether your system protection is on (Mac: Gatekeeper, SIP, firewall, FileVault, XProtect; Windows: Defender, definitions, firewall, with one-click Defender scans). Checks everything that starts by itself, browser extensions, proxy, browser policies, configuration profiles and the hosts file for adware, spyware and hijacker warning signs, and explains every flag. Offline; only your own startup items can be removed (to the Trash) |

## Safety design

* **Scan first, nothing is removed until you review and click Clean.**
* Junk cleaning only removes *direct children* of known cache/log/temp folders. Every
  path is re-checked on the server at delete time, so even a tampered request can't
  delete anything else.
* Apple system caches (`com.apple.*`) are never touched.
* Personal files (large files, duplicates, folders, uninstalled apps) go to the
  **Trash / Recycle Bin**, never permanently deleted, and only from inside your home
  folder. Your Desktop, Documents, Downloads and similar top-level folders themselves are protected.
* Symlinks are never followed.
* The interface runs on `127.0.0.1` only, protected by a random per-launch token and
  a Host-header check (blocks DNS-rebinding). It's not reachable from your network.
* The network is only used when you press a button on the Network page, and once a day to ask
  GitHub for the latest release (automatic updates; turn it off on the Auto care page).
  Updates are checked against the release's published SHA-256 checksum before they're installed.

## Download

Get the latest app from [Releases](https://github.com/xtuae/opensweep/releases/latest) and check it against `SHA256SUMS.txt`.

**First launch on macOS:** OpenSweep isn't notarized by Apple yet, so macOS shows *"OpenSweep" Not Opened*.
Click **Done**, open **System Settings › Privacy & Security**, scroll to *"OpenSweep" was blocked* and click
**Open Anyway**. You only do this once; updates install without asking. Or, in Terminal:

```bash
xattr -dr com.apple.quarantine /Applications/OpenSweep.app
```

**Windows:** in the SmartScreen prompt choose **More info › Run anyway**.

## Run it

Requires Python 3.9+ (preinstalled on most Linux and macOS systems; on Windows get it from python.org).

```bash
python3 run.py
```

The downloadable apps open in their own window. When running from source, install
`pip install pywebview` for the same app window; without it the interface opens in your
browser instead, and OpenSweep exits by itself when you close the tab.

Options: `--port 8765`, `--no-browser`, `--keep-alive`, `--monitor` (background low-space checks, no window; this is what "Keep watching when OpenSweep is closed" runs).

> **macOS:** to clean the Trash and some protected caches, give OpenSweep (or your Terminal) *Full Disk Access* in System Settings › Privacy & Security.

## Build a standalone app

```bash
pip install pyinstaller
pyinstaller --noconfirm --windowed --name OpenSweep --add-data "opensweep/ui:ui" run.py
```

On Windows use `--add-data "opensweep/ui;ui"`. The output goes to `dist/`.
The included GitHub Actions workflow (`.github/workflows/build.yml`) builds macOS, Windows
and Linux binaries automatically on every tagged release, so anyone can check that
the published binaries were built from this exact source code.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

All tests run in a throw-away fake home folder, so nothing on your machine is touched.
See [QA_PLAN.md](QA_PLAN.md) for the full test plan and [ROADMAP.md](ROADMAP.md) for upcoming features.

## License

MIT — free for everyone, forever. © 2026 Xtreme Technologies. See [LICENSE](LICENSE).
