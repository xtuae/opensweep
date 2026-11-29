"""
Network tools: connection info, latency, speed test, DNS benchmark, DNS cache flush.

Honest note: no software can make Wi-Fi radio faster. What *does* help, and what
these tools do, is measure your real speed, find a faster DNS resolver, flush a
stale DNS cache and show signal information so you can move closer / change band.

Network is only used when you press a button on the Network page.
"""

from __future__ import annotations

import os
import random
import re
import shutil
import socket
import ssl
import statistics
import struct
import subprocess
import time
import urllib.error
import urllib.request

from .core import OS, run

SPEED_HOST = "speed.cloudflare.com"
DNS_SERVERS = {
    "Cloudflare": "1.1.1.1",
    "Google": "8.8.8.8",
    "Quad9": "9.9.9.9",
    "OpenDNS": "208.67.222.222",
    "AdGuard (blocks ads)": "94.140.14.14",
}


def _ssl_ctx():
    ctx = ssl.create_default_context()
    if not ctx.get_ca_certs():
        # python.org builds on macOS may ship without CA certs; fall back to the system bundle.
        for cafile in ["/etc/ssl/cert.pem", "/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt"]:
            if os.path.exists(cafile):
                ctx.load_verify_locations(cafile)
                break
    return ctx


def local_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("1.1.1.1", 80))  # UDP connect sends no packets
        return s.getsockname()[0]
    except OSError:
        return ""
    finally:
        s.close()


def wifi_info() -> dict:
    info: dict = {"ssid": "", "signal": None, "rate": None, "band": "", "interface": ""}
    try:
        if OS == "mac":
            out = run(["system_profiler", "SPAirPortDataType"], timeout=15)
            m = re.search(r"Current Network Information:\s*\n\s*(.+?):\s*\n(.*?)(?:\n\s*\n|Other Local)", out, re.S)
            if m:
                info["ssid"] = m.group(1).strip()
                block = m.group(2)
                sig = re.search(r"Signal / Noise:\s*(-?\d+) dBm / (-?\d+)", block)
                if sig:
                    info["signal"] = int(sig.group(1))
                    info["noise"] = int(sig.group(2))
                rate = re.search(r"Transmit Rate:\s*(\d+)", block)
                if rate:
                    info["rate"] = int(rate.group(1))
                ch = re.search(r"Channel:\s*(\d+)\s*\((\d+GHz)", block)
                if ch:
                    info["channel"], info["band"] = int(ch.group(1)), ch.group(2)
                if info["ssid"] in ("<redacted>",):
                    info["ssid"] = "(hidden by macOS privacy)"
        elif OS == "windows":
            out = run(["netsh", "wlan", "show", "interfaces"])
            def g(k):
                m = re.search(rf"^\s*{k}\s*:\s*(.+)$", out, re.M)
                return m.group(1).strip() if m else ""
            info["ssid"] = g("SSID")
            pct = g("Signal").rstrip("%")
            if pct.isdigit():
                info["signal"] = int(int(pct) / 2 - 100)  # % to approx dBm
            r = g(r"Receive rate \(Mbps\)")
            info["rate"] = int(float(r)) if r else None
            info["band"] = g("Band") or g("Radio type")
            ch = g("Channel")
            info["channel"] = int(ch) if ch.isdigit() else None
        else:
            if shutil.which("nmcli"):
                out = run(["nmcli", "-t", "-f", "ACTIVE,SSID,SIGNAL,RATE,CHAN,FREQ", "dev", "wifi"])
                for line in out.splitlines():
                    p = line.split(":")
                    if p and p[0] == "yes" and len(p) >= 6:
                        info["ssid"] = p[1]
                        info["signal"] = int(int(p[2]) / 2 - 100) if p[2].isdigit() else None
                        m = re.match(r"(\d+)", p[3])
                        info["rate"] = int(m.group(1)) if m else None
                        info["channel"] = int(p[4]) if p[4].isdigit() else None
                        info["band"] = "5GHz" if p[5].startswith("5") else "6GHz" if p[5].startswith("6") else "2.4GHz"
    except Exception:
        pass
    return info


def connection_info() -> dict:
    w = wifi_info()
    tips = []
    if w.get("signal") is not None:
        s = w["signal"]
        if s < -75:
            tips.append("Weak Wi-Fi signal. Move closer to the router or remove obstacles; a mesh/extender helps large homes.")
        elif s < -67:
            tips.append("Fair signal. Streaming works, but moving closer will raise speeds.")
    if w.get("band", "").startswith("2.4"):
        tips.append("You're on 2.4 GHz. If your router supports 5 GHz, switching usually gives much higher speed.")
    return {"local_ip": local_ip(), "hostname": socket.gethostname(), "wifi": w, "tips": tips}


def _tcp_rtt(host: str, port: int = 443, timeout=2.0) -> float | None:
    t = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return (time.perf_counter() - t) * 1000
    except OSError:
        return None


def latency(host: str = "1.1.1.1", samples: int = 8) -> dict:
    vals = [v for v in (_tcp_rtt(host) for _ in range(samples)) if v is not None]
    if not vals:
        return {"host": host, "ping": None, "jitter": None, "loss": 100}
    return {"host": host, "ping": round(statistics.median(vals), 1),
            "jitter": round(statistics.pstdev(vals), 1) if len(vals) > 1 else 0.0,
            "loss": round(100 * (samples - len(vals)) / samples)}


def _dns_query(server: str, name: str, timeout=2.0) -> float | None:
    qid = random.randint(0, 0xFFFF)
    header = struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0)
    qname = b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0"
    packet = header + qname + struct.pack(">HH", 1, 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        t = time.perf_counter()
        s.sendto(packet, (server, 53))
        data, _ = s.recvfrom(512)
        if len(data) >= 2 and struct.unpack(">H", data[:2])[0] == qid:
            return (time.perf_counter() - t) * 1000
    except OSError:
        return None
    finally:
        s.close()
    return None


def system_dns() -> list[str]:
    servers = []
    try:
        if OS == "mac":
            servers = re.findall(r"nameserver\[\d+\]\s*:\s*([\d.]+)", run(["scutil", "--dns"]))
        elif OS == "windows":
            out = run(["powershell", "-NoProfile", "-Command",
                       "(Get-DnsClientServerAddress -AddressFamily IPv4).ServerAddresses"])
            servers = [l.strip() for l in out.splitlines() if re.match(r"^\d+\.\d+\.\d+\.\d+$", l.strip())]
        else:
            for line in open("/etc/resolv.conf"):
                if line.startswith("nameserver"):
                    servers.append(line.split()[1])
    except Exception:
        pass
    seen, out = set(), []
    for s in servers:
        if s not in seen and ":" not in s:
            seen.add(s)
            out.append(s)
    return out[:2]


def dns_benchmark(progress=None, cancel=None) -> dict:
    targets = {f"Your current DNS ({ip})": ip for ip in system_dns()}
    targets.update(DNS_SERVERS)
    names = ["google.com", "youtube.com", "netflix.com", "wikipedia.org", "amazon.com", "github.com"]
    results = []
    for i, (label, ip) in enumerate(targets.items()):
        if progress:
            progress(i / len(targets), f"Testing {label}…")
        times = []
        for n in names:
            if cancel and cancel():
                from .core import Cancelled
                raise Cancelled()
            v = _dns_query(ip, f"{n}")
            if v is not None:
                times.append(v)
        results.append({"name": label, "ip": ip, "ms": round(statistics.median(times), 1) if times else None,
                        "ok": len(times), "current": label.startswith("Your current")})
    results.sort(key=lambda r: (r["ms"] is None, r["ms"] or 0))
    return {"results": results}


def speed_test(progress=None, cancel=None, seconds: float = 8.0) -> dict:
    ctx = _ssl_ctx()
    from .core import Cancelled

    if progress:
        progress(0.02, "Measuring latency…")
    lat = latency(SPEED_HOST, samples=6)

    # Download: one long stream (fewer requests = no rate limiting), stop at the deadline.
    total = 0
    t0 = time.perf_counter()
    deadline = t0 + seconds
    try:
        while time.perf_counter() < deadline:
            req = urllib.request.Request(f"https://{SPEED_HOST}/__down?bytes=25000000",
                                         headers={"User-Agent": "OpenSweep"})
            with urllib.request.urlopen(req, context=ctx, timeout=15) as r:
                while chunk := r.read(65536):
                    if cancel and cancel():
                        raise Cancelled()
                    total += len(chunk)
                    el = time.perf_counter() - t0
                    if progress:
                        progress(0.05 + 0.55 * min(1, el / seconds), f"Download {total * 8 / el / 1e6:.1f} Mbps")
                    if time.perf_counter() > deadline:
                        break
    except urllib.error.URLError:
        if total < 500_000:
            raise
    down = total * 8 / (time.perf_counter() - t0) / 1e6

    # Upload: a few large POSTs.
    sent = 0
    t0 = time.perf_counter()
    deadline = t0 + seconds * 0.6
    payload = os.urandom(8_000_000)
    try:
        while time.perf_counter() < deadline:
            if cancel and cancel():
                raise Cancelled()
            req = urllib.request.Request(f"https://{SPEED_HOST}/__up", data=payload, method="POST",
                                         headers={"User-Agent": "OpenSweep", "Content-Type": "application/octet-stream"})
            with urllib.request.urlopen(req, context=ctx, timeout=30) as r:
                r.read()
            sent += len(payload)
            el = time.perf_counter() - t0
            if progress:
                progress(0.6 + 0.4 * min(1, el / (seconds * 0.6)), f"Upload {sent * 8 / el / 1e6:.1f} Mbps")
    except urllib.error.URLError:
        if not sent:
            raise
    up = sent * 8 / (time.perf_counter() - t0) / 1e6 if sent else 0.0

    verdict = ("Great for 4K streaming, gaming and video calls" if down >= 50 else
               "Good for HD streaming and video calls" if down >= 15 else
               "OK for browsing and SD video" if down >= 5 else "Slow — try moving closer to the router")
    if lat["ping"] and (lat["ping"] > 100 or (lat["jitter"] or 0) > 40):
        verdict += ", but latency is unsteady right now, so video calls and online games may lag"
    return {"download": round(down, 1), "upload": round(up, 1), "ping": lat["ping"], "jitter": lat["jitter"],
            "verdict": verdict, "server": SPEED_HOST}


def flush_dns() -> dict:
    try:
        if OS == "windows":
            r = subprocess.run(["ipconfig", "/flushdns"], capture_output=True, text=True, timeout=20)
            return {"ok": r.returncode == 0, "message": r.stdout.strip()[-200:] or r.stderr.strip()}
        if OS == "mac":
            # Asks for your password through the standard macOS dialog.
            r = subprocess.run(["osascript", "-e",
                                'do shell script "dscacheutil -flushcache; killall -HUP mDNSResponder" '
                                'with administrator privileges'], capture_output=True, text=True, timeout=120)
            return {"ok": r.returncode == 0, "message": "DNS cache flushed" if r.returncode == 0 else r.stderr.strip()}
        for cmd in (["resolvectl", "flush-caches"], ["systemd-resolve", "--flush-caches"]):
            if shutil.which(cmd[0]):
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
                if r.returncode == 0:
                    return {"ok": True, "message": "DNS cache flushed"}
                if shutil.which("pkexec"):
                    r = subprocess.run(["pkexec"] + cmd, capture_output=True, text=True, timeout=120)
                    return {"ok": r.returncode == 0, "message": "DNS cache flushed" if r.returncode == 0 else r.stderr.strip()}
        return {"ok": True, "message": "No system DNS cache found (nothing to flush)"}
    except Exception as e:
        return {"ok": False, "message": str(e)}
