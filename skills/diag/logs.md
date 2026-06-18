# Log Analysis Reference

## Log Priority Order

When investigating system-wide issues:

1. **Active Alarms** (`alarms.json`, `alarm_history.json`) - Immediate issue indicators
2. **System Logs** (`syslog`, `kernel_logs/`) - Hardware/kernel/VergeOS issues
3. **VergeOS Boot Log** (`yottabyte-boot.log`) - Boot and startup issues
4. **vSAN Logs** (`vsan/*.txt`) - Storage problems
5. **Network Logs** (`network/*.txt`) - Connectivity issues
6. **Container Logs** (`container_logs/vnet*/`) - Service container problems
7. **Tenant Logs** (`Tenant_Logs/*/`) - Tenant-specific issues

## VergeOS-Specific Log Sources

### Boot Logs

| File | Contents | Check For |
|------|----------|-----------|
| `yottabyte-boot.log` | VergeOS boot sequence | ybfabric start, vSAN mount, kernel selection errors, crash recovery |
| `boot-syslog` | Early kernel/init messages | Hardware detection failures, driver errors |
| `boot/ybos-version.txt` | VergeOS version string | Version identification |

### Configuration Files in Bundle

| File | Contents | Use For |
|------|----------|---------|
| `system-settings.json` | Cloud name, domain, NTP, MTU | System identity and context |
| `boot/install-settings.txt` | Original installation config | Baseline comparison |
| `boot/network-config.txt` | Network config at install | Network troubleshooting baseline |

### Alarm System

**`alarms.json`** — Active alarms at time of diagnostic collection:

```json
{
  "owner": "nodes/2",
  "type": "node_high_temp",
  "level": "warning",
  "message": "Node temperature above threshold",
  "resolvable": true
}
```

| Owner Pattern | Scope |
|---------------|-------|
| `system` | System-wide alarm |
| `nodes/N` | Physical node N |
| `vms/N` | Virtual machine N |
| `vnets/N` | Virtual network N |
| `tenants/N` | Tenant N |

| Level | Severity |
|-------|----------|
| `info` | Informational |
| `warning` | Needs attention soon |
| `error` | Service degraded |
| `critical` | Immediate action required |

**`alarm_history.json`** — Recently resolved alarms. Check for:
- Recurring patterns (same alarm repeatedly)
- Timeline correlation with other events
- Alarms that resolved themselves (transient issues)

### System Settings (system-settings.json)

Key fields for context:
- `cloud_name` — System identity
- `domain` — Domain name
- `ntp_servers` — Time sync configuration
- `mtu` — Configured MTU

## Main System Log (syslog, syslog.1)

Primary log containing kernel, service, and VergeOS messages.

### VergeOS-Specific Syslog Patterns

```bash
# VergeOS daemon messages
grep -i "ybvsan" syslog           # vSAN daemon — errors, warnings, crashes
grep -i "ybfabric" syslog         # Fabric daemon — peer issues, sync
grep -i "appserver" syslog        # App server — API, DB, management

# Critical events
grep -i "hard reset" syslog       # Watchdog-triggered reboot
grep -iE "clock.*jump" syslog     # Time sync issues (affects cluster coordination)
grep -i "vsan" syslog             # General vSAN messages
```

### General Severity Search

```bash
grep -i "error\|critical\|panic\|fail" syslog
grep -i "oom\|out of memory\|killed process" syslog
grep -i "segfault\|core dumped" syslog
```

## Compressed Log Handling

Many logs are compressed to save space:

| Extension | Read | Search |
|-----------|------|--------|
| `.xz` | `xzcat file.xz \| less` | `xzcat file.xz \| grep pattern` |
| `.gz` | `zcat file.gz \| less` | `zcat file.gz \| grep pattern` |
| `.tgz` | `tar -tzf file.tgz` | Extract first, then search |

**Examples:**
```bash
xzcat syslog.xz | grep -i error
zcat syslog.2.gz | grep -i warning

# Search multiple compressed logs
for f in syslog*.gz; do
  echo "=== $f ==="
  zcat "$f" | grep -i error
done
```

### Log Archives (*-logs.tgz)

Bundles may include `*-logs.tgz` files — these are timestamped archives from `/vsan/vol/nodes/`. They contain historical logs from before the diagnostic collection point. Extract and search when investigating issues that predate the main syslog window.

## Systemd Journal (journal/)

Binary journal files analyzed with `journalctl`:

```bash
journalctl -D ./journal/ --no-pager -p err    # Errors only
journalctl -D ./journal/ --no-pager -p warning # Warnings and above
journalctl -D ./journal/ -b -1 --no-pager     # Previous boot
journalctl -D ./journal/ -u vsan.service       # vSAN service
```

## Kernel Logs (kernel_logs/)

Critical for hardware failures and driver issues:

```bash
grep -iE "error|critical|panic|oops|mce" kernel_logs/*
grep -i "hardware\|driver\|device" kernel_logs/*
grep -i "scsi\|ata\|nvme" kernel_logs/*    # Storage
grep -i "eth\|net\|link" kernel_logs/*      # Network
grep -i "mce\|edac\|ecc" kernel_logs/*      # Memory
```

## Performance Logs (sysstat/)

| File | Purpose | Analysis |
|------|---------|----------|
| `sa[01-31]` | Daily binary data | Use `sar` command |
| `sar[01-31]` | Human-readable reports | Direct reading |

```bash
sar -u -f sysstat/sa15    # CPU utilization
sar -r -f sysstat/sa15    # Memory usage
sar -b -f sysstat/sa15    # I/O statistics
sar -n DEV -f sysstat/sa15  # Network statistics
sar -d -f sysstat/sa15    # Disk I/O per device
```

## Database Health

| File | Contents | Check For |
|------|----------|-----------|
| `db_rowcounts.txt` | Table row counts | Unexpected growth in specific tables |
| `db_sizes.txt` | Table sizes on disk | Large tables, potential fragmentation |

**Interpretation:**
- Very large `logs` table = log retention too long or excessive logging
- Large `stats` table = historical stats accumulating
- Mismatch between row count and size = fragmentation, consider maintenance

## Process and File Information

| File | Purpose | Key Indicators |
|------|---------|----------------|
| `psaux.txt` | Process list | High CPU/memory, D-state, zombies |
| `lsof.txt` | Open files | File handle exhaustion |
| `proc/diskstats.txt` | Disk I/O stats | High await, queue depth |
| `proc/interrupts.txt` | Interrupt counters | IRQ storms, imbalance |
| `proc/vmstat.txt` | VM statistics | `oom_kill` count |

## Common Log Patterns

### Out of Memory
```bash
grep -i "oom\|out of memory\|killed process" syslog
```

### Disk Errors
```bash
grep -i "i/o error\|disk\|sda\|sdb\|nvme" syslog
```

### Network Issues
```bash
grep -i "link down\|carrier\|network\|eth\|bond" syslog
```

### Service Failures
```bash
grep -i "failed\|restart\|segfault\|core dump" syslog
```

### Time Sync Issues
```bash
grep -i "ntp\|time\|clock\|chrony" syslog
```

## Log Timestamps

When investigating issues, note:
- Timestamp format in logs
- Timezone (usually UTC)
- Time correlation between different logs and nodes
- Gaps in log timestamps (restarts, collection issues)
- Clock jumps (can indicate time sync problems that affect cluster coordination)
