#!/usr/bin/env python3
"""
Windows Diagnostics Tool
Runs a comprehensive check of system health and outputs a report.
"""

import subprocess
import os
import sys
import datetime

# Shared metrics dict — filled during checks, used by recommendations
METRICS = {}


# ─── Helpers ───────────────────────────────────────────────────────────────────

def run_ps(cmd: str, timeout: int = 20) -> str:
    """Run a PowerShell command and return output."""
    # Force UTF-8 output so Cyrillic system names are not garbled
    utf8_prefix = (
        "$OutputEncoding = [System.Text.Encoding]::UTF8; "
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", utf8_prefix + cmd],
            capture_output=True, timeout=timeout
        )
        return result.stdout.decode("utf-8", errors="replace").strip() or \
               result.stderr.decode("utf-8", errors="replace").strip()
    except subprocess.TimeoutExpired:
        return "[timeout]"
    except Exception as e:
        return f"[error: {e}]"


def run_cmd(cmd: str, timeout: int = 15) -> str:
    """Run a cmd.exe command and return output."""
    try:
        result = subprocess.run(
            cmd, shell=True, capture_output=True,
            timeout=timeout
        )
        return result.stdout.decode("utf-8", errors="replace").strip() or \
               result.stderr.decode("utf-8", errors="replace").strip()
    except subprocess.TimeoutExpired:
        return "[timeout]"
    except Exception as e:
        return f"[error: {e}]"


def header(title: str) -> str:
    line = "─" * 62
    return f"\n{line}\n  {title}\n{line}"


def section(title: str, content: str) -> str:
    return f"{header(title)}\n{content}\n"


# ─── System ────────────────────────────────────────────────────────────────────

def check_os():
    out = run_ps(
        "(Get-ComputerInfo | Select-Object WindowsProductName, WindowsVersion, "
        "OsArchitecture, CsName, TimeZone | Format-List | Out-String).Trim()"
    )
    METRICS["hostname"] = run_ps("$env:COMPUTERNAME")
    return out


def check_uptime():
    out = run_ps(
        "$boot = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime; "
        "$up = (Get-Date) - $boot; "
        "\"Last boot : $boot\"; "
        "\"Uptime    : $($up.Days)d $($up.Hours)h $($up.Minutes)m\""
    )
    try:
        days = int([l for l in out.splitlines() if "Uptime" in l][0].split(":")[1].strip().split("d")[0])
        METRICS["uptime_days"] = days
    except Exception:
        pass
    return out


def check_installed_ram():
    return run_ps(
        "Get-CimInstance Win32_PhysicalMemory | "
        "Measure-Object -Property Capacity -Sum | "
        "ForEach-Object { \"Total installed RAM: $([math]::Round($_.Sum/1GB,1)) GB\" }"
    )


# ─── CPU ───────────────────────────────────────────────────────────────────────

def check_cpu_info():
    return run_ps(
        "Get-CimInstance Win32_Processor | "
        "Select-Object Name, NumberOfCores, NumberOfLogicalProcessors, MaxClockSpeed | "
        "Format-List | Out-String | ForEach-Object { $_.Trim() }"
    )


def check_cpu_usage():
    """Average CPU load % from WMI (sampled once)."""
    out = run_ps(
        "$load = (Get-CimInstance Win32_Processor | "
        "Measure-Object -Property LoadPercentage -Average).Average; "
        "\"CPU Load: $load%\"; "
        "if ($load -ge 90) { \"Status: CRITICAL\" } "
        "elseif ($load -ge 70) { \"Status: WARN\" } "
        "else { \"Status: OK\" }"
    )
    try:
        for line in out.splitlines():
            if "CPU Load" in line:
                pct = float(line.split(":")[1].replace("%", "").strip())
                METRICS["cpu_pct"] = pct
                if pct >= 90:
                    METRICS["cpu_status"] = "CRITICAL"
                elif pct >= 70:
                    METRICS["cpu_status"] = "WARN"
                else:
                    METRICS["cpu_status"] = "OK"
    except Exception:
        METRICS["cpu_status"] = "unknown"
    return out


def check_top_processes_cpu():
    """Top 15 processes by CPU time."""
    return run_ps(
        "Get-Process | Sort-Object CPU -Descending | Select-Object -First 15 "
        "Name, Id, @{N='CPU(s)';E={[math]::Round($_.CPU,1)}}, "
        "@{N='RAM(MB)';E={[math]::Round($_.WorkingSet64/1MB,1)}} | "
        "Format-Table -AutoSize | Out-String | ForEach-Object { $_.Trim() }"
    )


# ─── Memory ────────────────────────────────────────────────────────────────────

def check_memory():
    out = run_ps(
        "$os = Get-CimInstance Win32_OperatingSystem; "
        "$total = [math]::Round($os.TotalVisibleMemorySize/1MB, 2); "
        "$free  = [math]::Round($os.FreePhysicalMemory/1MB, 2); "
        "$used  = [math]::Round($total - $free, 2); "
        "$pct   = [math]::Round(($used/$total)*100, 1); "
        "\"Total : $total GB\"; "
        "\"Used  : $used GB ($pct%)\"; "
        "\"Free  : $free GB\""
    )
    try:
        for line in out.splitlines():
            if "Used" in line and "%" in line:
                pct = float(line.split("(")[1].replace("%)", "").strip())
                METRICS["ram_used_pct"] = pct
    except Exception:
        pass
    return out


def check_pagefile():
    """Page file (virtual memory) configuration and usage."""
    return run_ps(
        "Get-CimInstance Win32_PageFileUsage | "
        "Select-Object Name, "
        "@{N='AllocatedMB';E={$_.AllocatedBaseSize}}, "
        "@{N='CurrentUsageMB';E={$_.CurrentUsage}}, "
        "@{N='PeakUsageMB';E={$_.PeakUsage}} | "
        "Format-Table -AutoSize | Out-String | ForEach-Object { $_.Trim() }"
    )


def check_top_processes_ram():
    """Top 15 processes by RAM usage."""
    return run_ps(
        "Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 15 "
        "Name, Id, @{N='RAM(MB)';E={[math]::Round($_.WorkingSet64/1MB,1)}}, "
        "@{N='CPU(s)';E={[math]::Round($_.CPU,1)}} | "
        "Format-Table -AutoSize | Out-String | ForEach-Object { $_.Trim() }"
    )


# ─── Disk ──────────────────────────────────────────────────────────────────────

def check_disk_usage():
    """Disk usage per logical drive."""
    out = run_ps(
        "Get-PSDrive -PSProvider FileSystem | "
        "Where-Object { $_.Used -ne $null } | "
        "Select-Object Name, "
        "@{N='Total(GB)';E={[math]::Round(($_.Used+$_.Free)/1GB,1)}}, "
        "@{N='Used(GB)';E={[math]::Round($_.Used/1GB,1)}}, "
        "@{N='Free(GB)';E={[math]::Round($_.Free/1GB,1)}}, "
        "@{N='Used%';E={[math]::Round($_.Used/($_.Used+$_.Free)*100,1)}} | "
        "Format-Table -AutoSize | Out-String | ForEach-Object { $_.Trim() }"
    )
    # Parse for critical/warn drives
    critical = []
    warn = []
    try:
        lines = run_ps(
            "Get-PSDrive -PSProvider FileSystem | "
            "Where-Object { $_.Used -ne $null } | "
            "ForEach-Object { $pct = [math]::Round($_.Used/($_.Used+$_.Free)*100,1); "
            "\"$($_.Name) $pct\" }"
        )
        for line in lines.splitlines():
            parts = line.strip().split()
            if len(parts) == 2:
                drive, pct_str = parts
                pct = float(pct_str)
                if pct >= 95:
                    critical.append((drive + ":\\", pct))
                elif pct >= 85:
                    warn.append((drive + ":\\", pct))
        METRICS["disk_critical"] = critical
        METRICS["disk_warn"] = warn
    except Exception:
        pass
    return out


def check_temp_size():
    """Size of Windows Temp folders."""
    return run_ps(
        "$dirs = @($env:TEMP, 'C:\\Windows\\Temp'); "
        "foreach ($d in $dirs) { "
        "  if (Test-Path $d) { "
        "    $size = (Get-ChildItem $d -Recurse -ErrorAction SilentlyContinue | "
        "             Measure-Object -Property Length -Sum).Sum; "
        "    \"$d : $([math]::Round($size/1MB,1)) MB\" "
        "  } "
        "}"
    )


def check_recycle_bin():
    """Recycle Bin size (all drives)."""
    return run_ps(
        "try { "
        "  $shell = New-Object -ComObject Shell.Application; "
        "  $rb = $shell.Namespace(0xA); "
        "  $items = $rb.Items(); "
        "  $size = ($items | ForEach-Object { $_.Size } | Measure-Object -Sum).Sum; "
        "  \"Recycle Bin: $([math]::Round($size/1MB,1)) MB ($($items.Count) items)\" "
        "} catch { 'Could not measure Recycle Bin' }"
    )


# ─── Network ───────────────────────────────────────────────────────────────────

def check_network_adapters():
    return run_ps(
        "Get-NetAdapter | Where-Object Status -eq 'Up' | "
        "Select-Object Name, InterfaceDescription, "
        "@{N='Speed';E={if($_.LinkSpeed){''+$_.LinkSpeed}else{'N/A'}}}, "
        "MacAddress | Format-Table -AutoSize | Out-String | ForEach-Object { $_.Trim() }"
    )


def check_ip_addresses():
    return run_ps(
        "Get-NetIPAddress | Where-Object { $_.AddressFamily -ne 'IPv6' -or $_.PrefixLength -lt 128 } | "
        "Select-Object InterfaceAlias, AddressFamily, IPAddress, PrefixLength | "
        "Format-Table -AutoSize | Out-String | ForEach-Object { $_.Trim() }"
    )


def check_listening_ports():
    """Open TCP/UDP listening ports with owning process."""
    return run_ps(
        "Get-NetTCPConnection -State Listen | "
        "Select-Object LocalAddress, LocalPort, "
        "@{N='Process';E={(Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue).Name}} | "
        "Sort-Object LocalPort | "
        "Format-Table -AutoSize | Out-String | ForEach-Object { $_.Trim() }"
    )


def check_active_connections():
    """Active established TCP connections."""
    return run_ps(
        "Get-NetTCPConnection -State Established | "
        "Select-Object LocalAddress, LocalPort, RemoteAddress, RemotePort, "
        "@{N='Process';E={(Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue).Name}} | "
        "Sort-Object RemoteAddress | "
        "Format-Table -AutoSize | Out-String | ForEach-Object { $_.Trim() }"
    )


# ─── Services ──────────────────────────────────────────────────────────────────

def check_running_services():
    """Running services (auto-start only, top 30)."""
    return run_ps(
        "Get-Service | Where-Object { $_.Status -eq 'Running' -and $_.StartType -eq 'Automatic' } | "
        "Select-Object Name, DisplayName, StartType | "
        "Sort-Object Name | Select-Object -First 30 | "
        "Format-Table -AutoSize | Out-String | ForEach-Object { $_.Trim() }"
    )


def check_stopped_auto_services():
    """Auto-start services that are currently stopped — may indicate failures."""
    out = run_ps(
        "Get-Service | Where-Object { $_.StartType -eq 'Automatic' -and $_.Status -ne 'Running' } | "
        "Select-Object Name, DisplayName, Status | "
        "Format-Table -AutoSize | Out-String | ForEach-Object { $_.Trim() }"
    )
    METRICS["stopped_auto_services"] = bool(out and "Name" in out and len(out.splitlines()) > 2)
    return out or "All automatic services are running."


# ─── Security ──────────────────────────────────────────────────────────────────

def check_firewall():
    return run_ps(
        "Get-NetFirewallProfile | "
        "Select-Object Name, Enabled, DefaultInboundAction, DefaultOutboundAction | "
        "Format-Table -AutoSize | Out-String | ForEach-Object { $_.Trim() }"
    )


def check_defender():
    """Windows Defender status."""
    out = run_ps(
        "try { "
        "  $s = Get-MpComputerStatus; "
        "  $fullAge = if ($s.FullScanAge -ge 4294967295) { 'Never' } else { $s.FullScanAge }; "
        "  \"AntivirusEnabled     : $($s.AntivirusEnabled)\"; "
        "  \"RealTimeProtection   : $($s.RealTimeProtectionEnabled)\"; "
        "  \"AntivirusSignature   : $($s.AntivirusSignatureLastUpdated)\"; "
        "  \"QuickScanAge (days)  : $($s.QuickScanAge)\"; "
        "  \"FullScanAge (days)   : $fullAge\" "
        "} catch { 'Windows Defender info not available' }"
    )
    try:
        for line in out.splitlines():
            if "RealTimeProtection" in line:
                enabled = "True" in line
                METRICS["defender_realtime"] = enabled
            if "QuickScanAge" in line:
                age = int(line.split(":")[1].strip())
                METRICS["defender_scan_age"] = age
    except Exception:
        pass
    return out


def check_recent_logins():
    """Last 10 successful login events from Security log."""
    out = run_ps(
        "try { "
        "  Get-EventLog -LogName Security -InstanceId 4624 -Newest 10 "
        "  -ErrorAction Stop | "
        "  Select-Object TimeGenerated, "
        "  @{N='User';E={$_.ReplacementStrings[5]}}, "
        "  @{N='LogonType';E={$_.ReplacementStrings[8]}}, "
        "  @{N='Source';E={$_.ReplacementStrings[18]}} | "
        "  Format-Table -AutoSize | Out-String | ForEach-Object { $_.Trim() } "
        "} catch { 'Run as Administrator to access Security event log' }"
    )
    return out


def check_local_admins():
    """Members of local Administrators group (by SID to work on any locale)."""
    return run_ps(
        "Get-LocalGroupMember -SID 'S-1-5-32-544' | "
        "Select-Object Name, ObjectClass, PrincipalSource | "
        "Format-Table -AutoSize | Out-String | ForEach-Object { $_.Trim() }"
    )


# ─── Windows Update ────────────────────────────────────────────────────────────

def check_pending_updates():
    """Check for pending Windows Updates (requires PSWindowsUpdate or COM)."""
    out = run_ps(
        "try { "
        "  $sess = New-Object -ComObject Microsoft.Update.Session; "
        "  $searcher = $sess.CreateUpdateSearcher(); "
        "  $result = $searcher.Search('IsInstalled=0 and IsHidden=0'); "
        "  $count = $result.Updates.Count; "
        "  \"Pending updates: $count\"; "
        "  if ($count -gt 0) { "
        "    $result.Updates | Select-Object -First 10 Title | "
        "    ForEach-Object { '  - ' + $_.Title } "
        "  } "
        "} catch { 'Could not check Windows Update (try as Administrator)' }"
    )
    try:
        for line in out.splitlines():
            if "Pending updates:" in line:
                count = int(line.split(":")[1].strip())
                METRICS["pending_updates"] = count
    except Exception:
        pass
    return out


def check_last_update_install():
    """Date of last installed Windows Update."""
    return run_ps(
        "Get-HotFix | Sort-Object InstalledOn -Descending | Select-Object -First 5 "
        "HotFixID, InstalledOn, Description | "
        "Format-Table -AutoSize | Out-String | ForEach-Object { $_.Trim() }"
    )


# ─── Event Log ─────────────────────────────────────────────────────────────────

def check_system_errors():
    """Recent System event log errors (last 20)."""
    out = run_ps(
        "try { "
        "  Get-EventLog -LogName System -EntryType Error -Newest 20 | "
        "  Select-Object TimeGenerated, Source, EventID, "
        "  @{N='Message';E={$_.Message.Substring(0,[Math]::Min(80,$_.Message.Length))}} | "
        "  Format-Table -AutoSize -Wrap | Out-String | ForEach-Object { $_.Trim() } "
        "} catch { 'Could not read System event log' }"
    )
    try:
        METRICS["system_errors_count"] = max(0, len(out.splitlines()) - 3)
    except Exception:
        pass
    return out


def check_app_errors():
    """Recent Application event log errors (last 10)."""
    return run_ps(
        "try { "
        "  Get-EventLog -LogName Application -EntryType Error -Newest 10 | "
        "  Select-Object TimeGenerated, Source, EventID, "
        "  @{N='Message';E={$_.Message.Substring(0,[Math]::Min(80,$_.Message.Length))}} | "
        "  Format-Table -AutoSize -Wrap | Out-String | ForEach-Object { $_.Trim() } "
        "} catch { 'Could not read Application event log' }"
    )


# ─── Startup Programs ──────────────────────────────────────────────────────────

def check_startup_programs():
    """Programs configured to run at startup."""
    return run_ps(
        "Get-CimInstance Win32_StartupCommand | "
        "Select-Object Name, User, "
        "@{N='Command';E={if($_.Command.Length -gt 80){$_.Command.Substring(0,80)+'...'}else{$_.Command}}} | "
        "Format-List | Out-String | ForEach-Object { $_.Trim() }"
    )


# ─── Report ────────────────────────────────────────────────────────────────────

def build_report() -> str:
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    hostname = run_ps("$env:COMPUTERNAME")

    lines = [
        "=" * 64,
        "  WINDOWS DIAGNOSTICS REPORT",
        f"  Host : {hostname}",
        f"  Date : {now}",
        "=" * 64,
    ]

    checks = [
        # System
        ("OS / System Info",                  check_os),
        ("Uptime",                            check_uptime),
        ("Installed RAM",                     check_installed_ram),

        # CPU
        ("CPU Info",                          check_cpu_info),
        ("CPU Load (current)",                check_cpu_usage),
        ("Top Processes by CPU",              check_top_processes_cpu),

        # Memory
        ("Memory Usage",                      check_memory),
        ("Page File (Virtual Memory)",        check_pagefile),
        ("Top Processes by RAM",              check_top_processes_ram),

        # Disk
        ("Disk Usage per Drive",              check_disk_usage),
        ("Temp Folder Sizes",                 check_temp_size),
        ("Recycle Bin",                       check_recycle_bin),

        # Network
        ("Network Adapters (Up)",             check_network_adapters),
        ("IP Addresses",                      check_ip_addresses),
        ("Listening Ports",                   check_listening_ports),
        ("Active Connections",                check_active_connections),

        # Services
        ("Running Auto Services (top 30)",    check_running_services),
        ("Stopped Auto Services",             check_stopped_auto_services),

        # Security
        ("Windows Firewall",                  check_firewall),
        ("Windows Defender",                  check_defender),
        ("Recent Logins",                     check_recent_logins),
        ("Local Administrators",              check_local_admins),

        # Updates
        ("Pending Windows Updates",           check_pending_updates),
        ("Last Installed Updates",            check_last_update_install),

        # Event Logs
        ("System Event Log — Errors",         check_system_errors),
        ("Application Event Log — Errors",    check_app_errors),

        # Startup
        ("Startup Programs",                  check_startup_programs),
    ]

    for title, func in checks:
        print(f"  Checking: {title}...", flush=True)
        lines.append(section(title, func()))

    return "\n".join(lines)


def check_admin() -> bool:
    """Return True if running with Administrator privileges."""
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def main():
    if not sys.platform.startswith("win"):
        print("[!] This script is designed for Windows. Exiting.")
        sys.exit(1)

    if not check_admin():
        print("[!] WARNING: Not running as Administrator.")
        print("    Some checks will be limited:")
        print("    - Security event log (recent logins)")
        print("    - Windows Update search")
        print("    - Some service details")
        print("    Re-run as Administrator for full results.\n")

    print("\n[*] Starting Windows diagnostics...\n")
    report = build_report()

    # Generate recommendations based on collected metrics
    try:
        from recommendations import generate_recommendations
        recs = generate_recommendations(METRICS)
        if recs:
            rec_lines = ["\n" + "=" * 64, "  RECOMMENDATIONS", "=" * 64]
            for rec in recs:
                rec_lines.append(f"\n[{rec['level']}] {rec['title']}")
                rec_lines.append(f"  Problem : {rec['problem']}")
                rec_lines.append(f"  Commands:")
                for cmd in rec["commands"]:
                    rec_lines.append(f"    {cmd}")
            report += "\n" + "\n".join(rec_lines)
    except ImportError:
        pass

    print("\n" + report)

    results_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Results")
    os.makedirs(results_dir, exist_ok=True)
    filename = os.path.join(results_dir, f"report_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.txt")
    with open(filename, "w", encoding="utf-8") as f:
        f.write(report)

    print(f"\n[✓] Report saved to: {filename}\n")


if __name__ == "__main__":
    main()
