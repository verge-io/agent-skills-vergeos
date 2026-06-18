# Linux System Diagnostics Reference

## VergeOS-Specific Context

**Read this section first** — these VergeOS behaviors override standard Linux expectations:

| Item | Status | Explanation |
|------|--------|-------------|
| `/ybos` at 100% | **NORMAL** | Read-only loop mount of VergeOS OS image. Always 100%. Do NOT flag. |
| Root filesystem (`/`) | Overlay on tmpfs | 8 GB total. This is the only writable system space. |
| No swap | **By design** | VergeOS nodes intentionally have no swap. Do NOT flag missing swap. |
| High `Mlocked` memory | **NORMAL** | VMs pin guest RAM via `mlock()`. 80%+ Mlocked is typical on VM hosts. |
| High `Unevictable` memory | **NORMAL** | Same reason — mlocked pages are unevictable. |
| `/vsan` | FUSE mount | vSAN filesystem mounted via `ybvsan` daemon. Capacity reflects vSAN tier usage. |

### Critical VergeOS Processes

These processes **must** be running on every node:

| Process | Role | Missing = |
|---------|------|-----------|
| `ybvsan` | vSAN FUSE daemon | CRITICAL — storage offline |
| `ybfabric` | Fabric mesh daemon | CRITICAL — cluster communication lost |
| `appserver` | VergeOS application server | CRITICAL on controller nodes only |
| `qemu-system-x86_64` | VM instances | Normal — count = running VMs |

### Systemd Service Ordering

```
yb-config → basic.target → vsan.service → appserver.service
```

If `vsan.service` fails, `appserver` cannot start (no storage access).

### Watchdog Crash Recovery

If `ybvsan` crashes:
1. Watchdog archives syslog to `/tmp/boot-part/vsan-logs/`
2. Writes JSON boot message with crash details
3. Forces hard reboot (unless `/boot/.no-vsan-reboot` file exists)

**Evidence in bundle**: Check `yottabyte-boot.log` for crash recovery messages and `boot-syslog` for early boot after crash.

### VergeOS Syslog Patterns

Search for these VergeOS-specific patterns in syslog:
```
"ybvsan"         — vSAN daemon messages (errors, warnings)
"ybfabric"       — Fabric daemon messages
"appserver"      — Application server issues
"hard reset"     — Watchdog-triggered reboot
"clock.*jump"    — Time synchronization issues (affects cluster)
"vsan"           — General vSAN-related messages
```

## System Resource Analysis

### Memory (free.txt, proc/meminfo.txt)

**Key metrics:**
```
MemTotal:     Total physical RAM
MemFree:      Unused memory
MemAvailable: Memory available for new processes (best indicator)
Buffers:      Kernel buffers
Cached:       Page cache
Mlocked:      Memory locked by VMs (NORMAL to be high)
SwapTotal:    0 kB (by design on VergeOS)
```

**Thresholds:**
| Metric | Normal | Warning | Critical |
|--------|--------|---------|----------|
| MemAvailable | >30% | 15-30% | <15% |
| Swap | N/A | N/A | N/A (no swap by design) |

**Important**: When calculating available memory pressure, factor out `Mlocked` — it's expected to be consumed by VMs. The concern is when `MemAvailable` is low AND there's no VM memory to reclaim.

**OOM indicators:**
```bash
grep -i "oom\|out of memory\|killed process" syslog
grep "invoked oom-killer" syslog
```

Also check `proc/vmstat.txt` for `oom_kill` count.

### CPU and Load (psaux.txt, sysstat/)

**Load average interpretation:**
- 1-minute, 5-minute, 15-minute averages
- Compare to CPU count: load > CPU count = potential bottleneck
- Sustained high load = investigate processes
- High CPU from `qemu-system-x86_64` = normal VM workload

**Historical analysis with sar:**
```bash
sar -u -f sysstat/sa15

# Key columns: %user, %system, %iowait, %idle
# High %iowait = storage bottleneck (check vSAN health)
# High %system = kernel activity
# Low %idle = CPU saturated
```

**Sustained %iowait >20%** = storage bottleneck, cross-reference with vSAN device latency.

### Disk Space (df.txt)

**VergeOS-specific filesystem checks:**

| Mount | Warning | Critical | Notes |
|-------|---------|----------|-------|
| `overlay` (`/`) | >85% | >90% | Main writable space (8GB tmpfs) |
| `/vsan` | — | — | Reflects vSAN tier usage, check clusterusage.txt instead |
| `/ybos` | 100% | — | **ALWAYS 100% — NORMAL. Do NOT flag.** |
| `/tmp` | >80% | >90% | Temporary files |

**Common causes of full overlay (`/`):**
- Core dumps accumulating
- Log rotation failure
- Large temporary files from operations

### I/O Performance (proc/diskstats.txt, sysstat/)

```bash
sar -d -f sysstat/sa15

# Key columns:
# await - Average wait time (ms) - high = slow storage
# svctm - Service time (ms)
# %util - Utilization - >80% sustained = bottleneck
```

## Process Analysis

### Process States (psaux.txt)

| State | Meaning | Concern |
|-------|---------|---------|
| R | Running | Normal |
| S | Sleeping | Normal |
| D | Uninterruptible sleep | Usually I/O wait — many D-state = storage issue |
| Z | Zombie | Parent not reaping — too many = problem |
| T | Stopped | Normal if debugging |

**VergeOS-specific process checks:**
```bash
# Verify critical processes running
grep ybvsan psaux.txt      # Must exist on all nodes
grep ybfabric psaux.txt    # Must exist on all nodes
grep appserver psaux.txt   # Must exist on controller nodes

# D-state processes (stuck I/O — may indicate vSAN issue)
grep " D " psaux.txt

# Zombie count
grep " Z " psaux.txt
```

### File Descriptors (lsof.txt)

**Exhaustion indicators:**
- Count open files per process — `ybvsan` typically has many (normal)
- System limit check: `/proc/sys/fs/file-max`

## Boot and Startup Analysis

### VergeOS Boot Log (yottabyte-boot.log)

Contains VergeOS-specific boot sequence:
- Kernel selection and boot
- `ybfabric` daemon start
- vSAN mount sequence
- `appserver` start (controller nodes)
- Error messages during boot

### Early Boot (boot-syslog)

Kernel and init messages from early boot. Check for:
- Hardware detection failures
- Driver load errors
- Filesystem mount failures

### Boot Configuration

| File | Contents |
|------|----------|
| `boot/ybos-version.txt` | VergeOS version string |
| `boot/install-settings.txt` | Original installation configuration |
| `boot/network-config.txt` | Network configuration at install time |

### Kernel Modules (lsmod.txt)

Verify these modules are loaded:

| Module | Purpose |
|--------|---------|
| `vfio` / `vfio_pci` | PCI passthrough for VMs |
| `kvm` / `kvm_intel` or `kvm_amd` | KVM virtualization |
| `bonding` | Network bonding |
| `vxlan` | VXLAN overlay networking |
| `overlay` | OverlayFS for root filesystem |

## Kernel and System Logs

### Syslog Patterns (syslog, syslog.1)

**Critical patterns to search:**
```bash
# VergeOS-specific
grep -i "ybvsan\|ybfabric\|appserver" syslog
grep -i "hard reset" syslog
grep -iE "clock.*jump" syslog

# Kernel errors
grep -i "kernel.*error\|kernel.*fail" syslog

# OOM events
grep -i "oom\|out of memory\|killed process" syslog

# Hardware issues
grep -i "hardware error\|mce\|machine check" syslog

# Service failures
grep -i "segfault\|core dumped" syslog
```

### Kernel Ring Buffer (kernel_logs/)

```bash
grep -iE "error|fail|warn|critical" kernel_logs/*
grep -i "scsi\|ata\|nvme" kernel_logs/*    # Storage
grep -i "eth\|net\|link" kernel_logs/*      # Network
grep -i "mce\|edac\|ecc" kernel_logs/*      # Memory
```

## Common Linux Issues Checklist

### Performance
- [ ] Load average vs CPU count
- [ ] MemAvailable percentage (factor out Mlocked)
- [ ] Disk I/O wait (%iowait in sar) — >20% sustained = investigate vSAN
- [ ] Overlay (/) disk space — >85% warning
- [ ] **Do NOT flag**: /ybos 100%, no swap, high Mlocked

### Stability
- [ ] OOM killer invocations (`oom_kill` in vmstat)
- [ ] Kernel errors in syslog/dmesg
- [ ] ybvsan/ybfabric crashes or restarts
- [ ] D-state processes (stuck I/O)
- [ ] Zombie processes

### Critical Processes
- [ ] `ybvsan` running on all nodes
- [ ] `ybfabric` running on all nodes
- [ ] `appserver` running on controller nodes

## Diagnostic Commands (Live System)

```bash
# Real-time monitoring
top -b -n1                    # Process snapshot
vmstat 1 5                    # Memory/CPU stats
iostat -x 1 5                 # I/O stats
ss -s                         # Socket summary

# System info
uname -a                      # Kernel version
uptime                        # Load and uptime
last reboot                   # Recent reboots
```
