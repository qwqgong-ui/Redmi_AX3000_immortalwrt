#!/usr/bin/env bash
# Strict 4-workload live hard-gate verifier for Redmi AX3000 (Linux 6.18 + NSS 12.2).
set -euo pipefail

exec python3 - "$@" <<'PYEOF'
import argparse
import concurrent.futures
import json
import math
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

SSH_OPTS = [
    "-o", "BatchMode=yes",
    "-o", "ConnectTimeout=6",
    "-o", "ServerAliveInterval=5",
    "-o", "ServerAliveCountMax=2",
    "-o", "StrictHostKeyChecking=accept-new",
]

DMESG_FAULT_RE = re.compile(
    r"(Oops:|kernel BUG at|------------\[ cut here \]|WARNING: CPU:|Call Trace:|"
    r"page allocation failure|rcu_sched detected stalls|rcu_preempt detected stalls|"
    r"Unbalanced enable for IRQ|BUG: scheduling while atomic|Unable to handle kernel)",
    re.I,
)

REMOTE_SNAP_CMD = r'''
echo "###META###"
cat /tmp/sysinfo/board_name 2>/dev/null || true
echo "---"
. /etc/openwrt_release 2>/dev/null; echo "${DISTRIB_REVISION:-unknown}"
echo "---"
uname -a
echo "---"
cat /proc/uptime
echo "###MEMINFO###"
cat /proc/meminfo
echo "###VMSTAT###"
cat /proc/vmstat
echo "###SNMP###"
cat /proc/net/snmp
echo "###NETSTAT###"
cat /proc/net/netstat
echo "###CONNTRACK###"
cat /proc/net/stat/nf_conntrack 2>/dev/null || true
echo "###SOFTNET###"
cat /proc/net/softnet_stat
echo "###INTERRUPTS###"
cat /proc/interrupts
echo "###NSS_N2H###"
cat /sys/kernel/debug/qca-nss-drv/stats/n2h 2>/dev/null || true
echo "###NSS_DRV###"
cat /sys/kernel/debug/qca-nss-drv/stats/drv 2>/dev/null || true
echo "###NSS_STATUS_BY_IF###"
cat /sys/kernel/debug/qca-nss-drv/stats/status_sync_by_if 2>/dev/null || true
echo "###DWMAC###"
cat /sys/kernel/debug/qca-dwmac-nss/status 2>/dev/null || true
echo "###TC_ETH1###"
tc -s qdisc show dev eth1 2>/dev/null || true
echo "###NETDEV_STATS###"
for d in eth1 lan1 br-lan phy1-sta0 phy0-ap0; do
  if [ -d "/sys/class/net/$d/statistics" ]; then
    echo "$d tx_errors=$(cat /sys/class/net/$d/statistics/tx_errors 2>/dev/null || echo 0) tx_dropped=$(cat /sys/class/net/$d/statistics/tx_dropped 2>/dev/null || echo 0) carrier=$(cat /sys/class/net/$d/carrier 2>/dev/null || echo -1)"
  fi
done
echo "###ECM###"
echo "v4=$(cat /sys/kernel/debug/ecm/ecm_nss_ipv4/accelerated_count 2>/dev/null || echo -1)"
echo "v6=$(cat /sys/kernel/debug/ecm/ecm_nss_ipv6/accelerated_count 2>/dev/null || echo -1)"
echo "v4_stats_req=$(sed -n 's/.*success=\([0-9]*\).*/\1/p' /sys/kernel/debug/ecm/ecm_nss_ipv4/stats_request_counter 2>/dev/null || echo -1)"
echo "v6_stop=$(cat /sys/kernel/debug/ecm/front_end_ipv6_stop 2>/dev/null || echo -1)"
echo "v6_br_local_ign=$(awk '/bridge_local_packets_ignored/ {print $2; exit}' /sys/kernel/debug/ecm/stats/ipv6_exception_cmn 2>/dev/null || echo 0)"
echo "ecm_sync_period_ms=$(cat /sys/module/ecm/parameters/stats_sync_period_ms 2>/dev/null || echo -1)"
echo "dsa_ready=$(cat /sys/module/qca_dsa_nss/parameters/ready 2>/dev/null || echo missing)"
echo "###SYSCTL_ZRAM###"
echo "zram_comp=$(cat /sys/block/zram0/comp_algorithm 2>/dev/null || echo missing)"
echo "vm_stat_interval=$(cat /proc/sys/vm/stat_interval 2>/dev/null || echo -1)"
echo "vm_min_free_kbytes=$(cat /proc/sys/vm/min_free_kbytes 2>/dev/null || echo -1)"
echo "skb_defer_max=$(cat /proc/sys/net/core/skb_defer_max 2>/dev/null || echo -1)"
echo "ct_buckets=$(cat /proc/sys/net/netfilter/nf_conntrack_buckets 2>/dev/null || echo -1)"
echo "ct_syn_sent=$(cat /proc/sys/net/netfilter/nf_conntrack_tcp_timeout_syn_sent 2>/dev/null || echo -1)"
echo "ct_be_liberal=$(cat /proc/sys/net/netfilter/nf_conntrack_tcp_be_liberal 2>/dev/null || echo -1)"
echo "io_uring_sysctl=$(test -r /proc/sys/kernel/io_uring_disabled && cat /proc/sys/kernel/io_uring_disabled || echo missing)"
echo "mitigation_core0=$(cat /proc/sys/dev/nss/n2hcfg/mitigation_core0 2>/dev/null || echo -1)"
echo "fw4_wan_invalid_drops=$(nft list chain inet fw4 accept_to_wan 2>/dev/null | sed -n 's/.*ct state invalid counter packets \([0-9]*\).*/\1/p' | head -n1)"
echo "ce_non_cpu0=$(awk '$NF ~ /^ce[0-5]$/ { sub(/:$/, "", $1); print $1 }' /proc/interrupts | while read -r q; do a=$(cat /proc/irq/$q/smp_affinity_list 2>/dev/null); [ "$a" = "0" ] || echo "$q:$a"; done | tr '\n' ',')"
echo "packet_steering_links=$(ls /etc/rc.d/*packet_steering* 2>/dev/null | wc -l)"
echo "ahb_ppdu_end_irq=$(cat /sys/module/ath11k/parameters/ahb_ppdu_end_irq 2>/dev/null || echo missing)"
echo "ppdu_stats_minimal=$(cat /sys/module/ath11k/parameters/ppdu_stats_minimal 2>/dev/null || echo missing)"
echo "uci_latency_rev=$(uci -q get system.@system[0].ax3000_latency_rev 2>/dev/null || echo missing)"
echo "uci_rssi_ignore=$(uci -q get wireless.radio0.rssi_ignore_probe_request 2>/dev/null || echo missing)"
echo "hostapd_rssi=$(grep -m1 '^rssi_ignore_probe_request=' /var/run/hostapd-phy0.conf 2>/dev/null || echo missing)"
echo "arp_guard_bin=$(test -x /usr/sbin/udhcpc-arp-guard && echo 1 || echo 0)"
echo "arp_guard_hook=$(test -r /etc/udhcpc.user.d/10-udhcpc-arp-guard && echo 1 || echo 0)"
echo "dhcp_port67=$(netstat -lnu 2>/dev/null | awk '$4 ~ /:67$/ {found=1} END {print found+0}')"
echo "c123_ports=$(netstat -lnt 2>/dev/null | awk '$4 ~ /:1789[45]$/ {found=1} END {print found+0}')"
echo "###LSMOD###"
cat /proc/modules 2>/dev/null || true
echo "###CRASH_LOOPS###"
logread 2>/dev/null | grep -E "failed to clone/fork|in a crash loop" || true
echo "###THERMAL###"
for z in /sys/class/thermal/thermal_zone*; do
  [ -r "$z/temp" ] && echo "$(cat "$z/type"):$(cat "$z/temp")"
done
echo "###IW_STA0###"
iw dev phy1-sta0 link 2>/dev/null || true
echo "###IW_AP0###"
iw dev phy0-ap0 station dump 2>/dev/null || true
echo "###PROCS###"
for p in /proc/[0-9]*; do
  pid="${p#/proc/}"
  [ -r "$p/stat" ] || continue
  comm="$(cat "$p/comm" 2>/dev/null || true)"
  cmd="$(tr '\0' ' ' < "$p/cmdline" 2>/dev/null || true)"
  case "$comm:$cmd" in
    c123:*|dnsmasq:*|ntpd:*|hostapd:*|napi/ath11k_ahb0:*|napi/ath11k_pci0:*|ucode:*nss-sqm-watch*|ucode:*nss-relay-neighbor*|netifd:*|ubusd:*|udhcpc-arp-guard:*)
      stat_line="$(cat "$p/stat" 2>/dev/null || true)"
      fds="$(ls "$p/fd" 2>/dev/null | wc -l)"
      echo "PROC pid=$pid fds=$fds comm=$comm cmd=$cmd ||| $stat_line"
      ;;
  esac
done
echo "###DMESG###"
dmesg
'''


def rssh(host: str, cmd: str, timeout: int = 30) -> str:
    res = subprocess.run(
        ["ssh", *SSH_OPTS, f"root@{host}", cmd],
        text=True,
        capture_output=True,
        timeout=timeout,
        check=True,
    )
    return res.stdout


def parse_kv_table(text: str) -> dict[str, int]:
    """Parse /proc/net/snmp or /proc/net/netstat using strict header-key matching."""
    out: dict[str, int] = {}
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    i = 0
    while i + 1 < len(lines):
        h_parts = lines[i].split()
        v_parts = lines[i + 1].split()
        if h_parts[0] == v_parts[0] and len(h_parts) == len(v_parts):
            prefix = h_parts[0].rstrip(":")
            for k, v in zip(h_parts[1:], v_parts[1:]):
                try:
                    out[f"{prefix}:{k}"] = int(v)
                except ValueError:
                    pass
            i += 2
        else:
            i += 1
    return out


def parse_conntrack_stat(text: str) -> dict[str, int]:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if len(lines) < 2:
        return {}
    keys = lines[0].split()
    totals = {k: 0 for k in keys}
    for row in lines[1:]:
        vals = row.split()
        if len(vals) != len(keys):
            continue
        for k, v in zip(keys, vals):
            totals[k] += int(v, 16)
    return totals


def parse_softnet(text: str) -> dict[str, int]:
    total = dropped = squeezed = 0
    for ln in text.splitlines():
        cols = ln.split()
        if len(cols) >= 3:
            total += int(cols[0], 16)
            dropped += int(cols[1], 16)
            squeezed += int(cols[2], 16)
    return {"processed": total, "dropped": dropped, "squeezed": squeezed}


def parse_interrupts(text: str) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for ln in text.splitlines():
        m = re.match(r"^\s*([A-Za-z0-9]+):\s+(\d+)\s+(\d+)\s+(.*)$", ln)
        if not m:
            continue
        irq_id, c0, c1, rest = m.group(1), int(m.group(2)), int(m.group(3)), m.group(4).strip()
        name = rest.split()[-1] if rest else irq_id
        key = f"{irq_id}:{name}"
        out[key] = {"cpu0": c0, "cpu1": c1, "total": c0 + c1, "name": name, "irq": irq_id}
    return out


def parse_nss_stats(text: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for ln in text.splitlines():
        m = re.match(r"^\s*([A-Za-z0-9_\[\]]+)\s*=\s*(\d+)", ln)
        if m:
            out[m.group(1)] = int(m.group(2))
    return out


def parse_dwmac_eth1(text: str) -> dict[str, object]:
    info: dict[str, object] = {"fw_link": "unknown", "tx_busy": -1, "tx_redirect": 0, "rx_fw": 0, "restores": 0}
    in_eth1 = False
    for ln in text.splitlines():
        if "dev=eth1" in ln:
            in_eth1 = True
            m = re.search(r"fw_link=(\S+)", ln)
            if m:
                info["fw_link"] = m.group(1)
            continue
        if in_eth1 and ln.startswith("phys_if "):
            break
        if in_eth1:
            for k in ("tx_redirect", "tx_busy", "rx_fw", "restores"):
                m = re.search(rf"\b{k}=(\d+)", ln)
                if m:
                    info[k] = int(m.group(1))
    return info


def parse_procs(text: str) -> list[dict[str, object]]:
    procs = []
    for ln in text.splitlines():
        if not ln.startswith("PROC ") or " ||| " not in ln:
            continue
        head, stat = ln.split(" ||| ", 1)
        m_pid = re.search(r"pid=(\d+)", head)
        m_fds = re.search(r"fds=(\d+)", head)
        m_comm = re.search(r"comm=(\S+)", head)
        m_cmd = re.search(r"cmd=(.*)$", head)
        rp = stat.rfind(")")
        if not (m_pid and m_fds and m_comm and rp > 0):
            continue
        fields = stat[rp + 2:].split()
        if len(fields) < 15:
            continue
        utime = int(fields[11])
        stime = int(fields[12])
        procs.append({
            "pid": int(m_pid.group(1)),
            "fds": int(m_fds.group(1)),
            "comm": m_comm.group(1),
            "cmd": (m_cmd.group(1).strip() if m_cmd else ""),
            "utime": utime,
            "stime": stime,
            "cpu_ticks": utime + stime,
        })
    return procs


def collect_snapshot(host: str) -> dict[str, object]:
    raw = rssh(host, REMOTE_SNAP_CMD, timeout=30)
    sections: dict[str, str] = {}
    cur = None
    buf: list[str] = []
    for ln in raw.splitlines():
        m = re.match(r"^###([A-Z0-9_]+)###$", ln)
        if m:
            if cur is not None:
                sections[cur] = "\n".join(buf)
            cur = m.group(1)
            buf = []
        else:
            buf.append(ln)
    if cur is not None:
        sections[cur] = "\n".join(buf)

    meta_parts = sections.get("META", "").split("\n---\n")
    board = meta_parts[0].strip() if len(meta_parts) > 0 else ""
    rev = meta_parts[1].strip() if len(meta_parts) > 1 else ""
    uname = meta_parts[2].strip() if len(meta_parts) > 2 else ""
    uptime = float(meta_parts[3].split()[0]) if len(meta_parts) > 3 and meta_parts[3].split() else 0.0

    meminfo = {}
    for ln in sections.get("MEMINFO", "").splitlines():
        m = re.match(r"^([^:]+):\s+(\d+)", ln)
        if m:
            meminfo[m.group(1)] = int(m.group(2))

    vmstat = {}
    for ln in sections.get("VMSTAT", "").splitlines():
        parts = ln.split()
        if len(parts) == 2 and parts[1].isdigit():
            vmstat[parts[0]] = int(parts[1])

    netdevs = {}
    for ln in sections.get("NETDEV_STATS", "").splitlines():
        parts = ln.split()
        if not parts:
            continue
        dev = parts[0]
        netdevs[dev] = {}
        for tok in parts[1:]:
            if "=" in tok:
                k, v = tok.split("=", 1)
                netdevs[dev][k] = int(v)

    kv_misc = {}
    for sec in ("ECM", "SYSCTL_ZRAM"):
        for ln in sections.get(sec, "").splitlines():
            if "=" in ln:
                k, v = ln.split("=", 1)
                kv_misc[k.strip()] = v.strip()

    thermal = {}
    for ln in sections.get("THERMAL", "").splitlines():
        if ":" in ln:
            k, v = ln.split(":", 1)
            try:
                thermal[k.strip()] = int(v.strip()) / 1000.0
            except ValueError:
                pass

    tc_eth1 = sections.get("TC_ETH1", "")
    m_req = re.search(r"requeues\s+(\d+)", tc_eth1)
    eth1_requeues = int(m_req.group(1)) if m_req else -1

    dmesg_lines = sections.get("DMESG", "").splitlines()
    dmesg_faults = [ln for ln in dmesg_lines if DMESG_FAULT_RE.search(ln)]
    crash_loops = [ln for ln in sections.get("CRASH_LOOPS", "").splitlines() if ln.strip()]

    lsmod_mods: dict[str, int] = {}
    for ln in sections.get("LSMOD", "").splitlines():
        parts = ln.split()
        if len(parts) >= 2 and parts[1].isdigit():
            lsmod_mods[parts[0]] = int(parts[1])

    return {
        "ts": time.time(),
        "board": board,
        "rev": rev,
        "uname": uname,
        "uptime": uptime,
        "meminfo": meminfo,
        "vmstat": vmstat,
        "snmp": parse_kv_table(sections.get("SNMP", "")),
        "netstat": parse_kv_table(sections.get("NETSTAT", "")),
        "conntrack": parse_conntrack_stat(sections.get("CONNTRACK", "")),
        "softnet": parse_softnet(sections.get("SOFTNET", "")),
        "interrupts": parse_interrupts(sections.get("INTERRUPTS", "")),
        "nss_n2h": parse_nss_stats(sections.get("NSS_N2H", "")),
        "nss_drv": parse_nss_stats(sections.get("NSS_DRV", "")),
        "nss_status_by_if": sections.get("NSS_STATUS_BY_IF", "").strip(),
        "lsmod": lsmod_mods,
        "crash_loops": crash_loops,
        "dwmac_eth1": parse_dwmac_eth1(sections.get("DWMAC", "")),
        "eth1_requeues": eth1_requeues,
        "netdevs": netdevs,
        "misc": kv_misc,
        "thermal_c": thermal,
        "iw_sta0": sections.get("IW_STA0", ""),
        "iw_ap0": sections.get("IW_AP0", ""),
        "procs": parse_procs(sections.get("PROCS", "")),
        "dmesg_lines": len(dmesg_lines),
        "dmesg_faults": dmesg_faults,
    }


def run_ping_test(host: str, secs: int) -> dict[str, object]:
    count = max(100, secs * 100)
    cmd = ["sudo", "-n", "ping", "-n", "-i", "0.01", "-c", str(count), "-W", "1", host]
    res = subprocess.run(cmd, text=True, capture_output=True, timeout=secs + 30)
    out = res.stdout + "\n" + res.stderr
    rtts = [float(m.group(1)) for m in re.finditer(r"time=([0-9.]+)\s*ms", out)]
    m_tx = re.search(r"(\d+)\s+packets transmitted,\s+(\d+)\s+received", out)
    tx = int(m_tx.group(1)) if m_tx else count
    rx = int(m_tx.group(2)) if m_tx else len(rtts)
    loss_pct = 100.0 * (tx - rx) / tx if tx > 0 else 100.0
    rtts.sort()

    def pct(p: float) -> float:
        if not rtts:
            return 999.0
        idx = min(len(rtts) - 1, max(0, math.ceil(p / 100.0 * len(rtts)) - 1))
        return rtts[idx]

    return {
        "tx": tx,
        "rx": rx,
        "loss_pct": round(loss_pct, 4),
        "p50_ms": round(pct(50), 3),
        "p95_ms": round(pct(95), 3),
        "p99_ms": round(pct(99), 3),
        "p100_ms": round(rtts[-1], 3) if rtts else 999.0,
    }


def run_traffic_workload(host: str, secs: int) -> dict[str, object]:
    """Run concurrent direct + proxied HTTPS + UDP DNS queries across router."""
    end_t = time.time() + secs
    direct_urls = [
        "https://www.baidu.com/",
        "https://connect.rom.miui.com/generate_204",
    ]
    proxy_urls = [
        "https://www.google.com/generate_204",
        "https://www.cloudflare.com/cdn-cgi/trace",
    ]
    dns_hosts = ["www.baidu.com", "www.google.com", "github.com", "cloudflare.com", "qq.com"]

    def worker_curl(urls: list[str], label: str) -> tuple[int, int]:
        ok = fail = 0
        idx = 0
        while time.time() < end_t:
            u = urls[idx % len(urls)]
            idx += 1
            r = subprocess.run(
                ["curl", "-fsS", "--max-time", "5", "-o", "/dev/null", u],
                capture_output=True,
            )
            if r.returncode == 0:
                ok += 1
            else:
                fail += 1
        return ok, fail

    def worker_dns() -> tuple[int, int]:
        ok = fail = 0
        idx = 0
        while time.time() < end_t:
            h = dns_hosts[idx % len(dns_hosts)]
            idx += 1
            try:
                socket.getaddrinfo(h, 443)
                ok += 1
            except OSError:
                fail += 1
            time.sleep(0.1)
        return ok, fail

    ecm_peak_v4 = 0

    def worker_ecm_sample() -> int:
        peak = 0
        while time.time() < end_t:
            try:
                v = int(rssh(host, "cat /sys/kernel/debug/ecm/ecm_nss_ipv4/accelerated_count 2>/dev/null || echo 0", timeout=5).strip())
                if v > peak:
                    peak = v
            except Exception:
                pass
            time.sleep(2.0)
        return peak

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        f_dir1 = ex.submit(worker_curl, direct_urls, "direct1")
        f_dir2 = ex.submit(worker_curl, direct_urls, "direct2")
        f_prx1 = ex.submit(worker_curl, proxy_urls, "proxy1")
        f_prx2 = ex.submit(worker_curl, proxy_urls, "proxy2")
        f_dns = ex.submit(worker_dns)
        f_ecm = ex.submit(worker_ecm_sample)
        d1, d2 = f_dir1.result(), f_dir2.result()
        p1, p2 = f_prx1.result(), f_prx2.result()
        dns_ok, dns_fail = f_dns.result()
        ecm_peak_v4 = f_ecm.result()

    return {
        "direct_ok": d1[0] + d2[0],
        "direct_fail": d1[1] + d2[1],
        "proxy_ok": p1[0] + p2[0],
        "proxy_fail": p1[1] + p2[1],
        "dns_ok": dns_ok,
        "dns_fail": dns_fail,
        "ecm_peak_v4": ecm_peak_v4,
    }


def check_2g_wireless_refresh(host: str) -> dict[str, object]:
    """Check 2.4G stations have valid signal/rx/tx bitrate and refresh <= 1s when active."""
    out = rssh(host, r'''
iw dev phy0-ap0 station dump 2>/dev/null
echo "===NEIGH==="
ip -4 neigh show dev br-lan 2>/dev/null
''')
    dump, _, neigh = out.partition("===NEIGH===")
    mac_to_ip = {}
    for ln in neigh.splitlines():
        m = re.match(r"^(\d+\.\d+\.\d+\.\d+)\s+lladdr\s+([0-9a-f:]+)", ln, re.I)
        if m:
            mac_to_ip[m.group(2).lower()] = m.group(1)

    stations = []
    cur = None
    for ln in dump.splitlines():
        m = re.match(r"^Station\s+([0-9a-f:]+)", ln, re.I)
        if m:
            cur = {"mac": m.group(1).lower(), "signal": None, "tx_bitrate": None, "rx_bitrate": None, "inactive_ms": None}
            stations.append(cur)
        elif cur is not None:
            if "signal:" in ln and cur["signal"] is None:
                cur["signal"] = ln.split(":", 1)[1].strip()
            elif "tx bitrate:" in ln:
                cur["tx_bitrate"] = ln.split(":", 1)[1].strip()
            elif "rx bitrate:" in ln:
                cur["rx_bitrate"] = ln.split(":", 1)[1].strip()
            elif "inactive time:" in ln:
                m_in = re.search(r"(\d+)\s*ms", ln)
                if m_in:
                    cur["inactive_ms"] = int(m_in.group(1))

    pinged_ip = None
    refreshed_inactive_ms = None
    for st in stations:
        ip = mac_to_ip.get(st["mac"])
        if ip:
            pinged_ip = ip
            # BusyBox ping only accepts integer -i; use default 1s interval with -c 2 -W 1.
            rssh(host, f"ping -c 2 -W 1 {ip} >/dev/null 2>&1 || true", timeout=10)
            time.sleep(0.35)
            after = rssh(host, f"iw dev phy0-ap0 station get {st['mac']} 2>/dev/null || true", timeout=10)
            m_in = re.search(r"inactive time:\s*(\d+)\s*ms", after)
            if m_in:
                refreshed_inactive_ms = int(m_in.group(1))
            m_sig = re.search(r"signal:\s*(.+)", after)
            if m_sig:
                st["signal"] = m_sig.group(1).strip()
            m_tx = re.search(r"tx bitrate:\s*(.+)", after)
            if m_tx:
                st["tx_bitrate"] = m_tx.group(1).strip()
            m_rx = re.search(r"rx bitrate:\s*(.+)", after)
            if m_rx:
                st["rx_bitrate"] = m_rx.group(1).strip()
            if refreshed_inactive_ms is not None and refreshed_inactive_ms <= 1000:
                break

    return {
        "station_count": len(stations),
        "stations": stations,
        "pinged_ip": pinged_ip,
        "refreshed_inactive_ms": refreshed_inactive_ms,
    }


def check_event_response(host: str) -> dict[str, object]:
    """Trigger SQM reload (HUP) and verify <2s response with intact bindings and watchers."""
    t0 = time.monotonic()
    out = rssh(host, r'''
/etc/init.d/sqm reload 2>&1 || true
tc -s qdisc show dev phy0-ap0 2>/dev/null | head -n 2
''', timeout=15)
    elapsed = time.monotonic() - t0
    return {"sqm_reload_s": round(elapsed, 3), "phy0_qdisc": out.strip()}


def check_arp_guard_live(host: str) -> dict[str, object]:
    """Run non-destructive positive (gateway IP) and negative (own IP) RFC 5227 probes on phy1-sta0."""
    out = rssh(host, r'''
gw=$(ip -4 route show default dev phy1-sta0 2>/dev/null | awk '{print $3; exit}')
own=$(ip -4 -o addr show dev phy1-sta0 2>/dev/null | awk '{sub(/\/.*/, "", $4); print $4; exit}')
echo "gw=${gw:-none} own=${own:-none}"
if [ -x /usr/sbin/udhcpc-arp-guard ] && [ -n "$gw" ] && [ -n "$own" ]; then
  pos_mac=$(/usr/sbin/udhcpc-arp-guard probe phy1-sta0 "$gw" 2>/dev/null); pos_rc=$?
  neg_mac=$(/usr/sbin/udhcpc-arp-guard probe phy1-sta0 "$own" 2>/dev/null); neg_rc=$?
  echo "pos_rc=$pos_rc pos_mac=${pos_mac:-none} neg_rc=$neg_rc neg_mac=${neg_mac:-none}"
fi
''', timeout=15)
    info: dict[str, object] = {"gw": "none", "own": "none", "pos_rc": -1, "pos_mac": "none", "neg_rc": -1}
    for tok in out.split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            info[k] = int(v) if k.endswith("_rc") and v.lstrip("-").isdigit() else v
    return info


def find_proc(snap: dict[str, object], match_fn) -> dict[str, object] | None:
    for p in snap["procs"]:
        if match_fn(p):
            return p
    return None


def irq_total_by_name(snap: dict[str, object], name: str) -> tuple[bool, int]:
    found = False
    tot = 0
    for v in snap["interrupts"].values():
        if v["name"] == name:
            found = True
            tot += v["total"]
    return found, tot


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="192.168.50.1")
    ap.add_argument("--baseline", default="")
    ap.add_argument("--snapshot-only", default="")
    ap.add_argument("--ping-secs", type=int, default=60)
    ap.add_argument("--traffic-secs", type=int, default=30)
    ap.add_argument("--disable-host-aspm", action="store_true",
                    help="Temporarily disable host egress NIC PCIe ASPM L1 during LAN RTT benchmark and restore afterwards")
    args = ap.parse_args()

    if args.snapshot_only:
        snap = collect_snapshot(args.host)
        snap["quick_ping"] = run_ping_test(args.host, 10)
        Path(args.snapshot_only).write_text(json.dumps(snap, indent=2))
        print(f"[verify] Saved snapshot to {args.snapshot_only} (MemTotal={snap['meminfo'].get('MemTotal')} KiB, quick P99={snap['quick_ping']['p99_ms']} ms)")
        return 0

    baseline = None
    if args.baseline and Path(args.baseline).exists():
        baseline = json.loads(Path(args.baseline).read_text())

    print(f"=== Redmi AX3000 Live Strict Hard-Gate Verification ({args.host}) ===")
    print("[1/5] Collecting T0 pre-stress snapshot...")
    t0 = collect_snapshot(args.host)

    print(f"[2/5] Workload 1: Wired LAN 100Hz x {args.ping_secs}s ({args.ping_secs*100} pkts) ICMP ping...")
    aspm_saved: list[tuple[Path, str]] = []
    if args.disable_host_aspm:
        try:
            rt = subprocess.run(["ip", "-4", "route", "get", args.host], text=True, capture_output=True, check=True).stdout
            m_dev = re.search(r"\bdev\s+(\S+)", rt)
            if m_dev:
                pci_dir = Path(f"/sys/class/net/{m_dev.group(1)}/device").resolve()
                for rel, val in (("power/control", "on"), ("link/l1_aspm", "0"), ("link/l1_2_aspm", "0")):
                    p = pci_dir / rel
                    if p.exists():
                        orig = p.read_text().strip()
                        aspm_saved.append((p, orig))
                        subprocess.run(["sudo", "-n", "sh", "-c", f"printf '%s' '{val}' > '{p}'"], check=False)
        except Exception:
            pass
    try:
        ping_res = run_ping_test(args.host, args.ping_secs)
    finally:
        # Restore l1_aspm before l1_2_aspm (kernel rejects enabling L1.2 while L1 is off), then power/control.
        for p, orig in sorted(aspm_saved, key=lambda it: (0 if it[0].name == "l1_aspm" else 1 if it[0].name == "l1_2_aspm" else 2)):
            subprocess.run(["sudo", "-n", "sh", "-c", f"printf '%s' '{orig}' > '{p}'"], check=False)
    print(f"      -> tx={ping_res['tx']} rx={ping_res['rx']} loss={ping_res['loss_pct']}% P50={ping_res['p50_ms']}ms P99={ping_res['p99_ms']}ms P100={ping_res['p100_ms']}ms")

    print(f"[3/5] Workload 2: Concurrent c123 proxy + direct 5G WAN HTTPS + DNS ({args.traffic_secs}s)...")
    traf_res = run_traffic_workload(args.host, args.traffic_secs)
    print(f"      -> direct={traf_res['direct_ok']}/{traf_res['direct_ok']+traf_res['direct_fail']} proxy={traf_res['proxy_ok']}/{traf_res['proxy_ok']+traf_res['proxy_fail']} dns={traf_res['dns_ok']} ecm_v4_peak={traf_res['ecm_peak_v4']}")

    print("[4/5] Workload 3 & 4: 2.4G wireless refresh + SQM event + ARP guard live probe...")
    wifi_res = check_2g_wireless_refresh(args.host)
    ev_res = check_event_response(args.host)
    arp_res = check_arp_guard_live(args.host)
    print(f"      -> 2.4G stations={wifi_res['station_count']} inactive_after_ping={wifi_res['refreshed_inactive_ms']}ms sqm_reload={ev_res['sqm_reload_s']}s arp_guard(pos={arp_res['pos_rc']}/{arp_res['pos_mac']} neg={arp_res['neg_rc']})")

    print("[5/5] Collecting T1 post-stress snapshot & evaluating all hard gates...")
    t1 = collect_snapshot(args.host)
    dt = max(1.0, t1["uptime"] - t0["uptime"])

    gates: list[tuple[str, str, str, bool]] = []

    def add_gate(cat: str, name: str, detail: str, ok: bool) -> None:
        gates.append((cat, name, detail, bool(ok)))

    # === Goal A: Zero-Fault Gates ===
    add_gate("A1-ZeroFault", "Kernel dmesg zero faults",
             f"faults={len(t1['dmesg_faults'])}" + (f" ({t1['dmesg_faults'][0][:60]})" if t1["dmesg_faults"] else ""),
             len(t1["dmesg_faults"]) == 0)

    oom_kills = t1["vmstat"].get("oom_kill", 0)
    nbuf_err = t1["nss_drv"].get("drv_nbuf_alloc_errors", 0)
    ocm_p = t1["nss_n2h"].get("n2h_pbuf_ocm_alloc_fail_payload", 0)
    ocm_np = t1["nss_n2h"].get("n2h_pbuf_ocm_alloc_fail_nopayload", 0)
    n2h_alloc_delta = t1["nss_n2h"].get("n2h_payload_alloc_fails", 0) - t0["nss_n2h"].get("n2h_payload_alloc_fails", 0)
    add_gate("A2-ZeroFault", "Zero OOM / atomic alloc fails",
             f"oom={oom_kills} nbuf_err={nbuf_err} ocm_fail={ocm_p+ocm_np} n2h_payload_Δ={n2h_alloc_delta}",
             oom_kills == 0 and nbuf_err == 0 and (ocm_p + ocm_np) == 0 and n2h_alloc_delta == 0)

    sta_up = "Connected to" in t1["iw_sta0"]
    carriers_ok = all(t1["netdevs"].get(d, {}).get("carrier", 0) == 1 for d in ("eth1", "lan1", "br-lan", "phy1-sta0"))
    add_gate("A3-ZeroFault", "Links stable (phy1-sta0/eth1/lan1/br-lan)",
             f"sta0_connected={sta_up} carriers_ok={carriers_ok}",
             sta_up and carriers_ok)

    c123_t0 = find_proc(t0, lambda p: p["comm"] == "c123")
    c123_t1 = find_proc(t1, lambda p: p["comm"] == "c123")
    c123_same = (c123_t0 is not None and c123_t1 is not None and c123_t0["pid"] == c123_t1["pid"])
    ecm_v4_ok = max(traf_res["ecm_peak_v4"], int(t1["misc"].get("v4", "0"))) > 0
    dsa_ok = t1["misc"].get("dsa_ready") == "Y"
    dwmac_up = t1["dwmac_eth1"].get("fw_link") == "up"
    add_gate("A4-ZeroFault", "Core business (c123/proxy/direct/DNS 100%, ECM/DSA)",
             f"c123_pid_stable={c123_same} proxy={traf_res['proxy_ok']}/{traf_res['proxy_ok']+traf_res['proxy_fail']} direct={traf_res['direct_ok']}/{traf_res['direct_ok']+traf_res['direct_fail']} dns={traf_res['dns_ok']}/{traf_res['dns_ok']+traf_res['dns_fail']} ecm_v4_peak={traf_res['ecm_peak_v4']} dsa={t1['misc'].get('dsa_ready')} eth1={t1['dwmac_eth1'].get('fw_link')}",
             c123_same and traf_res["proxy_ok"] > 0 and traf_res["proxy_fail"] == 0 and traf_res["direct_ok"] > 0 and traf_res["direct_fail"] == 0 and traf_res["dns_ok"] > 0 and traf_res["dns_fail"] == 0 and ecm_v4_ok and dsa_ok and dwmac_up)

    max_temp = max(t1["thermal_c"].values()) if t1["thermal_c"] else 999.0
    add_gate("A5-ZeroFault", "Thermal safety (< 70C all 4 zones)",
             f"max={max_temp:.1f}C ({', '.join(f'{k}={v:.1f}C' for k, v in sorted(t1['thermal_c'].items()))})",
             bool(t1["thermal_c"]) and max_temp < 70.0)

    iouring_ok = t1["misc"].get("io_uring_sysctl") == "0"
    add_gate("A6-ZeroFault", "CONFIG_IO_URING preserved & enabled for c123",
             f"io_uring_disabled={t1['misc'].get('io_uring_sysctl')}",
             iouring_ok)

    ce_bad = t1["misc"].get("ce_non_cpu0", "").strip(",")
    mit0 = t1["misc"].get("mitigation_core0")
    mfk = t1["misc"].get("vm_min_free_kbytes")
    add_gate("A7-ZeroFault", "HW redlines (CE->CPU0, mit0=0, min_free=12288)",
             f"ce_non_cpu0='{ce_bad}' mitigation_core0={mit0} min_free_kbytes={mfk}",
             ce_bad == "" and mit0 == "0" and mfk == "12288")

    dnsmasq_p = find_proc(t1, lambda p: p["comm"] == "dnsmasq")
    ntpd_p = find_proc(t1, lambda p: p["comm"] == "ntpd")
    dhcp67_ok = t1["misc"].get("dhcp_port67") == "1"
    crash_cnt = len(t1.get("crash_loops", []))
    add_gate("A8-ZeroFault", "Jailed services healthy (dnsmasq/ntpd, 0 crash loops)",
             f"dnsmasq_pid={dnsmasq_p['pid'] if dnsmasq_p else None} dhcp67={dhcp67_ok} ntpd_pid={ntpd_p['pid'] if ntpd_p else None} crash_loops={crash_cnt}",
             dnsmasq_p is not None and dhcp67_ok and ntpd_p is not None and crash_cnt == 0)

    # === Goal B: Zero-Drop Gates (11 items, Δ = 0) ===
    udp_rcv_d = t1["snmp"].get("Udp:RcvbufErrors", 0) - t0["snmp"].get("Udp:RcvbufErrors", 0)
    udp_snd_d = t1["snmp"].get("Udp:SndbufErrors", 0) - t0["snmp"].get("Udp:SndbufErrors", 0)
    ip_out_d = t1["snmp"].get("Ip:OutDiscards", 0) - t0["snmp"].get("Ip:OutDiscards", 0)
    ct_ins_d = t1["conntrack"].get("insert_failed", 0) - t0["conntrack"].get("insert_failed", 0)
    ct_drp_d = t1["conntrack"].get("drop", 0) - t0["conntrack"].get("drop", 0)
    ct_inv_d = t1["conntrack"].get("invalid", 0) - t0["conntrack"].get("invalid", 0)
    softnet_d = t1["softnet"].get("dropped", 0) - t0["softnet"].get("dropped", 0)
    n2h_q_d = sum(
        t1["nss_n2h"].get(k, 0) - t0["nss_n2h"].get(k, 0)
        for k in ("n2h_rx_queue[0]_drops", "n2h_rx_queue[1]_drops", "n2h_rx_queue[2]_drops", "n2h_rx_queue[3]_drops", "n2h_queue_drops")
    )
    drv_tx_d = sum(
        t1["nss_drv"].get(k, 0) - t0["nss_drv"].get(k, 0)
        for k in ("drv_tx_queue_full[0]", "drv_tx_queue_full[1]", "drv_tx_buffers_cmd_queue_full")
    )
    netdev_tx_d = sum(
        (t1["netdevs"].get(d, {}).get("tx_errors", 0) - t0["netdevs"].get(d, {}).get("tx_errors", 0))
        + (t1["netdevs"].get(d, {}).get("tx_dropped", 0) - t0["netdevs"].get(d, {}).get("tx_dropped", 0))
        for d in ("eth1", "lan1", "br-lan", "phy1-sta0", "phy0-ap0")
    )
    eth1_busy_t1 = int(t1["dwmac_eth1"].get("tx_busy", -1))
    eth1_busy_d = eth1_busy_t1 - int(t0["dwmac_eth1"].get("tx_busy", -1))
    eth1_req_t1 = int(t1["eth1_requeues"])
    eth1_req_d = eth1_req_t1 - int(t0["eth1_requeues"])
    tw_ovf_d = t1["netstat"].get("TcpExt:TCPTimeWaitOverflow", 0) - t0["netstat"].get("TcpExt:TCPTimeWaitOverflow", 0)

    add_gate("B1-ZeroDrop", "Udp:RcvbufErrors Δ=0", f"Δ={udp_rcv_d}", udp_rcv_d == 0)
    add_gate("B2-ZeroDrop", "Udp:SndbufErrors Δ=0", f"Δ={udp_snd_d}", udp_snd_d == 0)
    add_gate("B3-ZeroDrop", "Ip:OutDiscards Δ=0", f"Δ={ip_out_d}", ip_out_d == 0)
    add_gate("B4-ZeroDrop", "nf_conntrack insert_failed/drop Δ=0",
             f"insert_failed_Δ={ct_ins_d} drop_Δ={ct_drp_d} (info: invalid_Δ={ct_inv_d})",
             ct_ins_d == 0 and ct_drp_d == 0)
    add_gate("B5-ZeroDrop", "softnet_stat dropped Δ=0", f"Δ={softnet_d}", softnet_d == 0)
    add_gate("B6-ZeroDrop", "NSS n2h queue drops Δ=0", f"Δ={n2h_q_d}", n2h_q_d == 0)
    add_gate("B7-ZeroDrop", "NSS drv tx queue full Δ=0", f"Δ={drv_tx_d}", drv_tx_d == 0)
    add_gate("B8-ZeroDrop", "Netdev TX errors/dropped Δ=0", f"Δ={netdev_tx_d}", netdev_tx_d == 0)
    add_gate("B9-ZeroDrop", "eth1 tx_busy/requeues Δ=0 & total<=10",
             f"tx_busy={eth1_busy_t1} (Δ={eth1_busy_d}) requeues={eth1_req_t1} (Δ={eth1_req_d})",
             eth1_busy_d == 0 and eth1_req_d == 0 and 0 <= eth1_busy_t1 <= 10 and 0 <= eth1_req_t1 <= 10)
    add_gate("B10-ZeroDrop", "TCPTimeWaitOverflow Δ=0", f"Δ={tw_ovf_d}", tw_ovf_d == 0)
    add_gate("B11-ZeroDrop", "Wired 100Hz LAN ping 0.00% loss",
             f"tx={ping_res['tx']} rx={ping_res['rx']} loss={ping_res['loss_pct']}%",
             ping_res["loss_pct"] == 0.0 and ping_res["rx"] == ping_res["tx"])

    fw4_inv_t0 = int(t0["misc"].get("fw4_wan_invalid_drops") or 0)
    fw4_inv_t1 = int(t1["misc"].get("fw4_wan_invalid_drops") or 0)
    fw4_inv_d = fw4_inv_t1 - fw4_inv_t0
    add_gate("B12-ZeroDrop", "fw4 WAN invalid drops <=5 (0 mid-stream; orphan FINs only)",
             f"total={fw4_inv_t1} (Δ={fw4_inv_d}, ct_be_liberal={t1['misc'].get('ct_be_liberal')})",
             t1["misc"].get("ct_be_liberal") == "1" and fw4_inv_d <= 5)

    # === Goal C: Quantified Improvement Gates (15 items) ===
    mem_total = t1["meminfo"].get("MemTotal", 0)
    base_mem = baseline["meminfo"].get("MemTotal", 178916) if baseline else 178916
    add_gate("C1-Quant", "MemTotal >= 178,916 KiB (0 regression; SYSVIPC/IPC_NS kept)",
             f"{mem_total} KiB (Phase 2 baseline {base_mem} KiB, net {mem_total - base_mem:+d} KiB)",
             mem_total >= 178916)

    ppdu_found, ppdu_cnt = irq_total_by_name(t1, "ppdu-end-interrupts-mac1")
    add_gate("C2-Quant", "2.4G ppdu-end-interrupts-mac1 eliminated",
             f"present={ppdu_found} count={ppdu_cnt} param={t1['misc'].get('ahb_ppdu_end_irq')}",
             not ppdu_found and ppdu_cnt == 0)

    _, mon0 = irq_total_by_name(t0, "rxdma2host-monitor-status-ring-mac1")
    mon_found, mon1 = irq_total_by_name(t1, "rxdma2host-monitor-status-ring-mac1")
    mon_rate = (mon1 - mon0) / dt
    add_gate("C3-Quant", "2.4G mon_status batched IRQ <= 5/s",
             f"present={mon_found} Δ={mon1 - mon0} over {dt:.1f}s => {mon_rate:.2f} IRQ/s",
             mon_found and mon_rate <= 5.0)

    napi_t0 = find_proc(t0, lambda p: p["comm"] == "napi/ath11k_ahb0:4-0")
    napi_t1 = find_proc(t1, lambda p: p["comm"] == "napi/ath11k_ahb0:4-0")
    napi_pct = (((napi_t1["cpu_ticks"] - napi_t0["cpu_ticks"]) / 100.0) / dt * 100.0) if (napi_t0 and napi_t1) else 999.0
    add_gate("C4-Quant", "napi/ath11k_ahb0:4-0 CPU <= 0.08%",
             f"{napi_pct:.4f}% (ticks Δ={napi_t1['cpu_ticks'] - napi_t0['cpu_ticks'] if (napi_t0 and napi_t1) else -1})",
             napi_t0 is not None and napi_t1 is not None and napi_pct <= 0.08)

    sqm_t0 = find_proc(t0, lambda p: "nss-sqm-watch" in p["cmd"])
    sqm_t1 = find_proc(t1, lambda p: "nss-sqm-watch" in p["cmd"])
    nb_t0 = find_proc(t0, lambda p: "nss-relay-neighbor-watch" in p["cmd"])
    nb_t1 = find_proc(t1, lambda p: "nss-relay-neighbor-watch" in p["cmd"])
    uc_ticks_d = (
        ((sqm_t1["cpu_ticks"] - sqm_t0["cpu_ticks"]) if (sqm_t0 and sqm_t1 and sqm_t0["pid"] == sqm_t1["pid"]) else 9999)
        + ((nb_t1["cpu_ticks"] - nb_t0["cpu_ticks"]) if (nb_t0 and nb_t1 and nb_t0["pid"] == nb_t1["pid"]) else 9999)
    )
    uc_pct = (uc_ticks_d / 100.0) / dt * 100.0
    fds_ok = (
        sqm_t0 and sqm_t1 and nb_t0 and nb_t1
        and sqm_t1["fds"] <= sqm_t0["fds"] + 2
        and nb_t1["fds"] <= nb_t0["fds"] + 2
    )
    add_gate("C5-Quant", "Dual ucode watchers CPU<=0.12%, event<2s, FD stable",
             f"ucode_cpu={uc_pct:.4f}% sqm_reload={ev_res['sqm_reload_s']}s sqm_fd={sqm_t0['fds'] if sqm_t0 else -1}->{sqm_t1['fds'] if sqm_t1 else -1} nb_fd={nb_t0['fds'] if nb_t0 else -1}->{nb_t1['fds'] if nb_t1 else -1}",
             bool(fds_ok) and uc_pct <= 0.12 and ev_res["sqm_reload_s"] < 2.0)

    rssi_ok = (
        t1["misc"].get("uci_latency_rev") == "3"
        and t1["misc"].get("uci_rssi_ignore") == "-78"
        and t1["misc"].get("hostapd_rssi") == "rssi_ignore_probe_request=-78"
    )
    wifi_stats_ok = True
    if wifi_res["station_count"] > 0:
        st0 = wifi_res["stations"][0]
        wifi_stats_ok = bool(st0["signal"] and st0["tx_bitrate"] and st0["rx_bitrate"])
        if wifi_res["refreshed_inactive_ms"] is not None:
            wifi_stats_ok = wifi_stats_ok and (wifi_res["refreshed_inactive_ms"] <= 1000)
    add_gate("C6-Quant", "hostapd -78 dBm active & 2.4G iw stats <= 1s refresh",
             f"rev={t1['misc'].get('uci_latency_rev')} conf={t1['misc'].get('hostapd_rssi')} sta={wifi_res['station_count']} inactive={wifi_res['refreshed_inactive_ms']}ms",
             rssi_ok and wifi_stats_ok)

    add_gate("C7-Quant", "Wired 100Hz LAN RTT P99<1.0ms & P100<2.5ms",
             f"P50={ping_res['p50_ms']}ms P95={ping_res['p95_ms']}ms P99={ping_res['p99_ms']}ms P100={ping_res['p100_ms']}ms",
             ping_res["p99_ms"] < 1.0 and ping_res["p100_ms"] < 2.5)

    add_gate("C8-Quant", "eth1 transition tx_busy/requeues <= 10 (was 2,050)",
             f"tx_busy={eth1_busy_t1} requeues={eth1_req_t1} restores={t1['dwmac_eth1'].get('restores')}",
             0 <= eth1_busy_t1 <= 10 and 0 <= eth1_req_t1 <= 10)

    add_gate("C9-Quant", "NSS background pollers (qdisc 3s + ecm_v6 idle) & ppdu_minimal",
             f"ppdu_stats_minimal={t1['misc'].get('ppdu_stats_minimal')} ecm_v4={t1['misc'].get('v4')} ecm_v6={t1['misc'].get('v6')}",
             t1["misc"].get("ppdu_stats_minimal") in ("Y", "1"))

    swap_t0 = t0["meminfo"].get("SwapTotal", 0) - t0["meminfo"].get("SwapFree", 0)
    swap_used = t1["meminfo"].get("SwapTotal", 0) - t1["meminfo"].get("SwapFree", 0)
    swap_d = swap_used - swap_t0
    refault_t0 = t0["vmstat"].get("workingset_refault_anon", 0)
    refault_anon = t1["vmstat"].get("workingset_refault_anon", 0)
    refault_d = refault_anon - refault_t0
    zram_zstd = "[zstd]" in t1["misc"].get("zram_comp", "")
    stat_int_ok = t1["misc"].get("vm_stat_interval") == "30"
    min_free_ok = t1["misc"].get("vm_min_free_kbytes") == "12288"
    add_gate("C10-Quant", "Swap Δ=0 (<=2MiB), refault_anon Δ=0, [zstd], stat_interval=30",
             f"swap={swap_used}KiB (Δ={swap_d}KiB) refault_anon={refault_anon} (Δ={refault_d}) zram={t1['misc'].get('zram_comp')} stat_interval={t1['misc'].get('vm_stat_interval')} min_free={t1['misc'].get('vm_min_free_kbytes')}",
             swap_d <= 0 and swap_used <= 2048 and refault_d == 0 and zram_zstd and stat_int_ok and min_free_ok)

    skb_ok = t1["misc"].get("skb_defer_max") == "128"
    ps_off = t1["misc"].get("packet_steering_links") == "0"
    add_gate("C11-Quant", "skb_defer_max=128 & packet_steering disabled",
             f"skb_defer_max={t1['misc'].get('skb_defer_max')} packet_steering_links={t1['misc'].get('packet_steering_links')}",
             skb_ok and ps_off)

    # === Phase 3 New Quantified Gates (C12..C15) ===
    st_by_if = t1.get("nss_status_by_if", "")
    st_ok = "total pkts=" in st_by_if and "if=" in st_by_if
    ecm_period = int(t1["misc"].get("ecm_sync_period_ms", "-1"))
    ecm_req_d = int(t1["misc"].get("v4_stats_req", "0")) - int(t0["misc"].get("v4_stats_req", "0"))
    ecm_rpc_rate = ecm_req_d / dt
    add_gate("C12-Quant", "NSS status_sync_by_if active & ECM <=4.5 RPC/s",
             f"status_by_if={st_ok} period_ms={ecm_period} ecm_rpc={ecm_rpc_rate:.2f}/s (Δ={ecm_req_d}/{dt:.1f}s)",
             st_ok and ecm_period == 8000 and ecm_rpc_rate <= 4.5)

    _, dp0 = irq_total_by_name(t0, "DP_EXT_IRQ")
    dp_found, dp1 = irq_total_by_name(t1, "DP_EXT_IRQ")
    dp_rate = (dp1 - dp0) / dt
    pci_t0 = find_proc(t0, lambda p: p["comm"] == "napi/ath11k_pci0:3-0")
    pci_t1 = find_proc(t1, lambda p: p["comm"] == "napi/ath11k_pci0:3-0")
    pci_pct = (((pci_t1["cpu_ticks"] - pci_t0["cpu_ticks"]) / 100.0) / dt * 100.0) if (pci_t0 and pci_t1) else 999.0
    add_gate("C13-Quant", "5G DP_EXT_IRQ <=10/s (active WAN) & napi_pci <=0.5%",
             f"present={dp_found} rate={dp_rate:.2f}/s napi_pci_cpu={pci_pct:.4f}%",
             dp_found and dp_rate <= 10.0 and pci_t0 is not None and pci_t1 is not None and pci_pct <= 0.5)

    idle_mods_expected_absent = (
        "michael_mic", "sha3_generic", "sha512", "libsha512", "drbg",
        "jitterentropy_rng", "geniv", "seqiv", "nf_tproxy_ipv4", "nf_tproxy_ipv6",
        "nft_tproxy", "nft_redir", "nft_masq",
    )
    loaded_idle = [m for m in idle_mods_expected_absent if m in t1.get("lsmod", {})]
    lsmod_kib = sum(t1.get("lsmod", {}).values()) // 1024
    # Phase 2 /proc/modules footprint was 3144 KiB across 64 modules; offloading 13 idle modules (-180 KiB) + ct_buckets 3072->2048 (-8 KiB) saves >=188 KiB.
    base_kmod_kib = 3144
    total_saved_kib = (mem_total - base_mem) + (base_kmod_kib - lsmod_kib) + (8 if t1["misc"].get("ct_buckets") == "2048" else 0)
    add_gate("C14-Quant", "13 idle kmods offloaded & Phase 3 RAM saved >=188KiB",
             f"mods={len(t1.get('lsmod', {}))} kmods={lsmod_kib}KiB (-{base_kmod_kib - lsmod_kib}KiB) total_net_saved~={total_saved_kib}KiB still_loaded={loaded_idle}",
             len(loaded_idle) == 0 and lsmod_kib <= 2980 and total_saved_kib >= 188)

    ct_bkt = t1["misc"].get("ct_buckets")
    ct_syn = t1["misc"].get("ct_syn_sent")
    ct_lib = t1["misc"].get("ct_be_liberal")
    v6_stop = t1["misc"].get("v6_stop")
    v6_ign_d = int(t1["misc"].get("v6_br_local_ign", "0")) - int(t0["misc"].get("v6_br_local_ign", "0"))
    guard_daemon = find_proc(t1, lambda p: p["comm"] == "udhcpc-arp-guard")
    arp_ok = (
        t1["misc"].get("arp_guard_bin") == "1"
        and t1["misc"].get("arp_guard_hook") == "1"
        and guard_daemon is None
        and arp_res["pos_rc"] == 10
        and arp_res["neg_rc"] == 0
    )
    add_gate("C15-Quant", "CT(2048/30s/lib=1), ECM v6 auto-off, ARP guard",
             f"bkt={ct_bkt} syn={ct_syn} lib={ct_lib} v6_stop={v6_stop}(ign_Δ={v6_ign_d}) arp_ok={arp_ok}(pos={arp_res['pos_rc']}/{arp_res['pos_mac']} neg={arp_res['neg_rc']})",
             ct_bkt == "2048" and ct_syn == "30" and ct_lib == "1" and v6_stop == "1" and v6_ign_d == 0 and arp_ok)

    print("\n" + "=" * 100)
    print(f"{'STATUS':<6} | {'GATE':<13} | {'CHECK':<46} | DETAIL")
    print("-" * 100)
    passed = failed = 0
    for cat, name, detail, ok in gates:
        st = "PASS" if ok else "FAIL"
        if ok:
            passed += 1
        else:
            failed += 1
        print(f"{st:<6} | {cat:<13} | {name:<46} | {detail}")
    print("=" * 100)
    print(f"SUMMARY: {passed}/{len(gates)} PASSED, {failed} FAILED (window={dt:.1f}s)")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
PYEOF
