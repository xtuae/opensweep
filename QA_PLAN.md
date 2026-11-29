# OpenSweep — QA Test Plan & Report

**Version under test:** 1.0.0 · **Date:** 2026-11-29 · **Tested on:** macOS 27.2.1 (Apple Silicon), Python 3.14

## 1. Goals & risk ranking

A cleaner's worst possible bug is **deleting something the user wanted**. Testing is weighted by risk:

| Priority | Area | Risk |
|---|---|---|
| P0 | Deletion safety (junk clean, trash, uninstall) | Data loss |
| P0 | Local server security (token, host check) | Another website or app triggering deletions |
| P1 | Scan correctness (sizes, duplicates, large files) | Misleading results → wrong decisions |
| P1 | Cross-platform behavior (macOS / Windows / Linux) | Feature broken on one OS |
| P2 | Network tools, startup items, UI/UX, performance | Annoyance, not harm |

## 2. Automated tests (`python3 -m unittest discover -s tests -v`)

All run inside a throw-away fake home folder. **Result: 40 run · 39 passed · 1 skipped (Linux-only test on macOS) · 0 failed.**

### P0 — Deletion safety (`tests/test_core.py`)
| ID | Test | Result |
|---|---|---|
| S1 | Deletes only direct children of a cache folder, reports exact bytes freed, keeps the folder itself | ✅ |
| S2 | Refuses a path outside the category (e.g. `~/Documents/thesis.docx`) | ✅ |
| S3 | Refuses `cache/../Documents/keep.txt` traversal and nested grandchildren | ✅ |
| S4 | Refuses deleting the cache root itself | ✅ |
| S5 | Excluded items (`com.apple.*`) skipped in scan **and** refused at clean | ✅ |
| S6 | Unknown/forged category id does nothing | ✅ |
| S7 | Symlink inside cache → link removed, the target folder survives | ✅ |
| S8 | Temp files younger than 24 h are not offered | ✅ |
| S9 | No real category on this OS targets the home folder itself; ids unique | ✅ |
| T1 | Trash refuses files outside home | ✅ |
| T2 | Trash refuses home itself and protected folders (Documents…) | ✅ |
| T3 | File really moves to Trash, freed size correct | ✅ |
| T4 | Linux trash follows the freedesktop spec (`.trashinfo`, URL-encoded path) | ✅ |
| T5 | Name collisions in the Trash never overwrite (`a 2.txt`) | ✅ |
| ST1 | macOS: system LaunchDaemons can't be modified | ✅ |
| ST2 | Linux: startup ids with `../` or paths are rejected | ⏭ (runs in CI on Linux) |

### P0 — Server security (`tests/test_server.py`)
| ID | Test | Result |
|---|---|---|
| A1 | All API calls without the token → 401 | ✅ |
| A2 | Wrong token → 401 | ✅ |
| A3 | Foreign `Host:` header (DNS rebinding) → 403, including the page itself | ✅ |
| A4 | Page served with token injected + strict Content-Security-Policy | ✅ |
| A5 | `/api/trash` with `/etc/hosts` → refused, file intact | ✅ |
| A6 | `/api/clean/junk` with an arbitrary file under a real category → refused, file intact | ✅ |
| A7 | Uninstall with an app id not from a scan → 404 | ✅ |
| A8 | 50 MB request body → 413 | ✅ (was 500 — **bug found & fixed**) |
| A9 | Path traversal / unknown routes → 404 | ✅ |

### P1 — Scan correctness
| ID | Test | Result |
|---|---|---|
| C1 | `tree_size` counts nested files, handles missing paths, doesn't follow symlinks | ✅ |
| C2 | Large files: threshold respected, hidden folders + `Library`/`AppData` skipped, kind detected | ✅ (**bug found & fixed**: app-data folder was only skipped for the current OS) |
| C3 | Duplicates: identical files grouped, same-size-different-content not grouped, oldest kept first | ✅ |
| C4 | Hard links are not reported as duplicates | ✅ |
| C5 | Files identical in first+last 64 KB but different in the middle are **not** duplicates | ✅ |
| C6 | Space Lens sorts by size, totals correct | ✅ |
| C7 | Cancel stops long scans | ✅ |

## 3. Manual / exploratory tests performed

| ID | Scenario | Result |
|---|---|---|
| M1 | Smart Scan on a real Mac (read-only) | ✅ 0.6 s, found 2.5 GB safe junk across 8 categories |
| M2 | Trash category without Full Disk Access | ✅ Clear message explaining how to grant access |
| M3 | System Junk: expand category, per-item checkboxes, live "selected" total, sticky Clean bar | ✅ |
| M4 | Network: Wi-Fi signal/band/channel, local IP | ✅ (macOS hides the SSID name for privacy — shown as such) |
| M5 | Speed test | ✅ 130 Mbps ↓ / 121 Mbps ↑, 21 ms ping. **Bug found & fixed:** requests >25 MB returned 403 from the test server |
| M6 | DNS benchmark | ✅ 7 resolvers ranked, current DNS identified |
| M7 | Bar-chart layout (DNS / Space Lens) | ✅ after fix — **bug found & fixed**: CSS specificity made bar fills push content right |
| M8 | Startup items list (16 found), Uninstaller list (13 apps, 1.1 s) | ✅ |
| M9 | Dark / light / auto theme toggle, no console errors | ✅ |
| M10 | Packaged app (PyInstaller, 20 MB) launches and serves the UI | ✅ |
| M11 | Space Lens on a 200 GB home folder | ⚠️ Works but slow (>30 s) — see known issues |

**Deliberately NOT executed on the real machine:** clicking Clean / Move to Trash / Uninstall / Disable startup / Flush DNS. These are covered by the automated tests in the fake home folder.

## 4. Remaining manual test checklist (before public release)

Run on **each** of: macOS 13+ (Intel & Apple Silicon), Windows 10 & 11, Ubuntu 22.04/24.04, Fedora, one KDE distro.

- [ ] Fresh VM: Smart Scan → Clean → apps (browsers, Office, Slack, IDEs) still open and work afterwards
- [ ] Clean while browsers are running (locked files are skipped, no crash)
- [ ] Windows: Recycle Bin size shown and emptied; Windows Update category as non-admin shows a clear message
- [ ] Windows: Move to Trash puts files in the Recycle Bin (restorable)
- [ ] Windows: Uninstaller launches the vendor uninstaller for 5 different apps
- [ ] Windows: disable/enable a HKCU Run entry and a Startup-folder shortcut; reboot confirms
- [ ] macOS: uninstall a test app (e.g. a free app from a vendor site) → app + leftovers appear in Trash and can be put back
- [ ] macOS: disable/enable a user LaunchAgent; reboot confirms
- [ ] Linux: Flatpak uninstall; Snap uninstall prompts via pkexec; autostart toggle survives logout
- [ ] Flush DNS on all three OSes (macOS prompts for password)
- [ ] Non-English user names and paths with spaces, emoji, very long paths (Windows >260 chars)
- [ ] External drives / network shares in Large Files (should not hang)
- [ ] 1M+ files home folder: scans stay responsive and cancellable
- [ ] Screen reader (VoiceOver / NVDA) and keyboard-only navigation
- [ ] Window at 900 px wide and phone-width layout
- [ ] Antivirus scan of release binaries (VirusTotal) + verify SHA-256 checksums match CI

## 5. Known issues / limitations

1. **Space Lens is slow on very large home folders** — it measures every subfolder before showing anything. Fix planned: stream partial results and cache sizes.
2. macOS **Trash cleaning needs Full Disk Access** (Apple restriction).
3. Packaged builds are **not code-signed** yet: macOS Gatekeeper and Windows SmartScreen will warn on first launch. Signing costs money (Apple $99/yr; Windows certificate) — see roadmap for free options.
4. Linux uninstaller covers Flatpak and Snap only (apt/dnf need root and are listed as a command to run).
5. No malware scanning — see roadmap.
