#!/usr/bin/env python3
"""
Движок рекомендаций для diagnostics.py (Windows).

Как используется:
    Этот файл НЕ нужно запускать вручную для реальной диагностики.
    diagnostics.py автоматически вызывает generate_recommendations()
    в конце своей работы, передавая собранные метрики из памяти.

    Запуск напрямую (python recommendations.py) — тестовый режим:
    функция запустится на синтетических данных, чтобы можно было
    посмотреть как выглядят рекомендации.
"""

from typing import Any


def generate_recommendations(metrics: dict[str, Any]) -> list[dict]:
    """
    Accepts the METRICS dict filled by diagnostics.py.
    Returns a list of recommendations sorted by severity: CRITICAL → WARN → INFO.
    Each item: {level, title, problem, commands: [...]}
    """
    recs = []

    # ── CPU: high load ────────────────────────────────────────────────────────
    cpu_status = metrics.get("cpu_status", "unknown")
    cpu_pct = metrics.get("cpu_pct", 0)

    if cpu_status == "CRITICAL":
        recs.append({
            "level": "CRITICAL",
            "title": f"CPU Overload — {cpu_pct}% load",
            "problem": (
                f"CPU usage is at {cpu_pct}%. System is heavily loaded. "
                "Applications may be slow or unresponsive."
            ),
            "commands": [
                "# Open Task Manager to see top CPU consumers:",
                "taskmgr",
                "# Or via PowerShell — top 10 by CPU:",
                "Get-Process | Sort-Object CPU -Descending | Select-Object -First 10 Name,Id,CPU | Format-Table",
                "# Kill a specific process by name (careful!):",
                "Stop-Process -Name <ProcessName> -Force",
                "# Or by PID:",
                "Stop-Process -Id <PID> -Force",
            ],
        })
    elif cpu_status == "WARN":
        recs.append({
            "level": "WARN",
            "title": f"CPU Load Elevated — {cpu_pct}%",
            "problem": f"CPU usage is at {cpu_pct}%. Monitor closely.",
            "commands": [
                "Get-Process | Sort-Object CPU -Descending | Select-Object -First 10 Name,Id,CPU | Format-Table",
            ],
        })

    # ── RAM: high usage ───────────────────────────────────────────────────────
    ram_pct = metrics.get("ram_used_pct", 0)
    if ram_pct >= 95:
        recs.append({
            "level": "CRITICAL",
            "title": f"RAM Usage Critical — {ram_pct}% used",
            "problem": (
                f"RAM is {ram_pct}% full. System is likely using the page file heavily, "
                "causing slowdowns."
            ),
            "commands": [
                "# Top RAM consumers:",
                "Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 15 Name,Id,@{N='RAM(MB)';E={[math]::Round($_.WorkingSet64/1MB,1)}} | Format-Table",
                "# Check page file usage:",
                "Get-CimInstance Win32_PageFileUsage | Select-Object Name,CurrentUsage,PeakUsage | Format-Table",
                "# Close unused applications or restart memory-leaking services.",
            ],
        })
    elif ram_pct >= 85:
        recs.append({
            "level": "WARN",
            "title": f"RAM Usage High — {ram_pct}% used",
            "problem": f"RAM is {ram_pct}% full. System may be using the page file.",
            "commands": [
                "Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 10 Name,Id,@{N='RAM(MB)';E={[math]::Round($_.WorkingSet64/1MB,1)}} | Format-Table",
            ],
        })

    # ── Disk: critical drives ─────────────────────────────────────────────────
    for drive, pct in metrics.get("disk_critical", []):
        recs.append({
            "level": "CRITICAL",
            "title": f"Disk Full — {drive} at {pct}%",
            "problem": (
                f"Drive {drive} is {pct}% full. "
                "System may become unstable. Free up space immediately."
            ),
            "commands": _disk_cleanup_commands(drive),
        })

    for drive, pct in metrics.get("disk_warn", []):
        recs.append({
            "level": "WARN",
            "title": f"Disk High — {drive} at {pct}%",
            "problem": f"Drive {drive} is approaching full ({pct}%).",
            "commands": [
                f"# Find large folders on {drive}:",
                f"Get-ChildItem {drive} -Recurse -ErrorAction SilentlyContinue | Sort-Object Length -Descending | Select-Object -First 20 FullName,@{{N='Size(MB)';E={{[math]::Round($_.Length/1MB,1)}}}} | Format-Table",
                "# Run Disk Cleanup:",
                "cleanmgr /d C",
            ],
        })

    # ── Pending updates ───────────────────────────────────────────────────────
    pending = metrics.get("pending_updates", 0)
    if pending >= 10:
        recs.append({
            "level": "WARN",
            "title": f"Many Pending Windows Updates — {pending} updates",
            "problem": f"{pending} Windows updates are waiting to be installed, including possible security patches.",
            "commands": [
                "# Open Windows Update:",
                "Start-Process ms-settings:windowsupdate",
                "# Or install via PowerShell (requires PSWindowsUpdate module):",
                "Install-Module PSWindowsUpdate -Force",
                "Install-WindowsUpdate -AcceptAll -AutoReboot",
            ],
        })
    elif pending > 0:
        recs.append({
            "level": "INFO",
            "title": f"Pending Windows Updates — {pending} updates",
            "problem": f"{pending} Windows updates available.",
            "commands": [
                "Start-Process ms-settings:windowsupdate",
            ],
        })

    # ── Windows Defender ──────────────────────────────────────────────────────
    if metrics.get("defender_realtime") is False:
        recs.append({
            "level": "CRITICAL",
            "title": "Windows Defender Real-Time Protection is OFF",
            "problem": "Real-time antivirus protection is disabled. System is at risk.",
            "commands": [
                "# Enable real-time protection:",
                "Set-MpPreference -DisableRealtimeMonitoring $false",
                "# Or via Settings:",
                "Start-Process ms-settings:windowsdefender",
            ],
        })

    scan_age = metrics.get("defender_scan_age", 0)
    if scan_age and scan_age > 7:
        recs.append({
            "level": "WARN",
            "title": f"Windows Defender — No scan in {scan_age} days",
            "problem": f"Last quick scan was {scan_age} days ago. Run a scan.",
            "commands": [
                "# Start a quick scan:",
                "Start-MpScan -ScanType QuickScan",
                "# Start a full scan:",
                "Start-MpScan -ScanType FullScan",
            ],
        })

    # ── Stopped auto services ─────────────────────────────────────────────────
    if metrics.get("stopped_auto_services"):
        recs.append({
            "level": "WARN",
            "title": "Automatic Services are Stopped",
            "problem": "Some services configured to start automatically are not running.",
            "commands": [
                "# List stopped auto services:",
                "Get-Service | Where-Object { $_.StartType -eq 'Automatic' -and $_.Status -ne 'Running' } | Select-Object Name,DisplayName,Status | Format-Table",
                "# Start a specific service:",
                "Start-Service -Name <ServiceName>",
                "# Or via Services console:",
                "services.msc",
            ],
        })

    # ── Sort: CRITICAL first, then WARN, then INFO ────────────────────────────
    order = {"CRITICAL": 0, "WARN": 1, "INFO": 2}
    recs.sort(key=lambda r: order.get(r["level"], 9))

    return recs


def _disk_cleanup_commands(drive: str) -> list[str]:
    return [
        f"# Find largest folders on {drive}:",
        f"Get-ChildItem '{drive}' -Recurse -ErrorAction SilentlyContinue | Sort-Object Length -Descending | Select-Object -First 20 FullName,@{{N='Size(MB)';E={{[math]::Round($_.Length/1MB,1)}}}} | Format-Table",
        "# Run built-in Disk Cleanup (choose drive in dialog):",
        "cleanmgr",
        "# Clean Windows Update cache (run as Administrator):",
        "Stop-Service wuauserv -Force; Remove-Item 'C:\\Windows\\SoftwareDistribution\\Download\\*' -Recurse -Force; Start-Service wuauserv",
        "# Clear Temp folders:",
        "Remove-Item $env:TEMP\\* -Recurse -Force -ErrorAction SilentlyContinue",
        "Remove-Item 'C:\\Windows\\Temp\\*' -Recurse -Force -ErrorAction SilentlyContinue",
        "# Empty Recycle Bin:",
        "Clear-RecycleBin -Force",
    ]


# ─── Standalone test ──────────────────────────────────────────────────────────

if __name__ == "__main__":
    test_metrics = {
        "cpu_pct": 92.0,
        "cpu_status": "CRITICAL",
        "ram_used_pct": 91.0,
        "disk_critical": [("C:\\", 97)],
        "disk_warn": [("D:\\", 87)],
        "pending_updates": 15,
        "defender_realtime": False,
        "defender_scan_age": 14,
        "stopped_auto_services": True,
    }

    recs = generate_recommendations(test_metrics)
    print(f"\nGenerated {len(recs)} recommendations:\n")
    for r in recs:
        print(f"[{r['level']}] {r['title']}")
        print(f"  Problem: {r['problem']}")
        print(f"  Commands:")
        for cmd in r["commands"]:
            print(f"    {cmd}")
        print()
