# Hardware Diagnostics Reference

## VergeOS Node Types

| Node Type | Role | Key Characteristics |
|-----------|------|---------------------|
| **Controller** | Database, PXE boot, bootstrap | Runs `appserver`, manages cluster state, at least 2 for HA |
| **Compute** | VM workload execution | Runs `qemu-system-x86_64` for VMs, no appserver |
| **Storage+Compute** | Hyperconverged | Both VM workloads and vSAN storage devices |

All nodes run `ybvsan` and `ybfabric` regardless of type.

## IPMI/BMC Files

| File | Purpose | Critical Values |
|------|---------|-----------------|
| `ipmisensor.txt` | Temperature, voltage, fan readings | Temps >51C |
| `ipmisel.txt` | System Event Log from BMC | Hardware errors |
| `ipmifru.txt` | Field Replaceable Unit info | Component ID |
| `ipmichassis.txt` | Chassis and power status | PSU failures |
| `sensors.txt` | Live temperature/voltage | Current readings |
| `dmidecode.txt` | BIOS, memory config, CPU model | System inventory |

## Temperature Thresholds

| Component | Normal | Warning | Critical |
|-----------|--------|---------|----------|
| CPU | <70C | 70-85C | >85C |
| Drives | <45C | 45-51C | >51C |
| Ambient | <35C | 35-40C | >40C |

## SMART Drive Analysis

All `smart/*.txt` files should be checked.

### NVMe Drives (smart/nvme*.txt)

| Metric | WARNING | CRITICAL | Action |
|--------|---------|----------|--------|
| Available Spare | <15% | <10% | Schedule replacement |
| Percentage Used | >90% | >95% | Schedule replacement |
| Media Errors | — | >0 | Investigate/replace |
| Unsafe Shutdowns | High count | — | Investigate power issues |
| Temperature | >45C | >51C | Improve cooling |

### SATA/SAS Drives

| Metric | WARNING | CRITICAL | Action |
|--------|---------|----------|--------|
| Reallocated Sector Count | >0 | >1 | Plan replacement |
| Current Pending Sector | >0 | >1 | Immediate attention |
| Offline Uncorrectable | — | >0 | Replace drive |
| Wear Leveling (remaining) | <10% | <5% | Schedule replacement |
| Temperature | >45C | >51C | Improve cooling |
| Power-On Hours | >40000 | >43800 (5yr) | Monitor closely |

### VergeOS SMART DB Fields

The system tracks these per-drive internally:

| DB Field | SMART Attribute | Alert |
|----------|----------------|-------|
| `realloc_sectors` | Reallocated Sector Count | >0 WARNING |
| `wear_level` | Wear Leveling Count | <10% WARNING |
| `hours` | Power-On Hours | >40000 WARNING |
| `temp` | Temperature | >45C WARNING |
| `current_pending_sector` | Current Pending Sector | >0 WARNING |
| `offline_uncorrectable` | Offline Uncorrectable | >0 CRITICAL |

## Drive Layout (lsblk/)

Per-drive JSON files in `lsblk/` directory (e.g., `lsblk_sda.json`, `lsblk_nvme0n1.json`).

### Standard VergeOS Partition Layout

| Partition | Purpose | Notes |
|-----------|---------|-------|
| `p1` / `1` | Boot partition | Contains VergeOS OS image |
| `p2` / `2` | vSAN data partition | Bulk of drive, used by vSAN |

**Checks:**
- Verify expected partition count (should be 2)
- Verify vSAN partition exists and is the largest
- Cross-reference with `vsan/devicelist.txt` paths

## PCI Device Inventory (lspci.txt)

Check for:

| Device Type | Why |
|-------------|-----|
| NVMe controllers | Storage devices available for vSAN |
| Network adapters | Fabric and management NICs |
| GPU/VGA | Available for VM passthrough |
| IOMMU groups | SR-IOV and PCI passthrough capability |
| RAID controllers | Should NOT be in RAID mode for vSAN (use JBOD/HBA) |

**Common issue**: RAID controller in RAID mode instead of JBOD/HBA pass-through — vSAN needs direct drive access.

## Memory Errors (ras-edac-info.txt)

| Error Type | Severity | Action |
|------------|----------|--------|
| Correctable ECC (infrequent) | INFO | Monitor |
| Correctable ECC (frequent) | WARNING | Schedule DIMM replacement |
| Uncorrectable ECC | CRITICAL | Immediate DIMM replacement — data corruption risk |

Identify affected DIMM slot from EDAC output, cross-reference with `dmidecode.txt` for physical location.

## Memory Analysis (proc/meminfo.txt)

```
MemTotal:       1056052064 kB  (~1TB)
MemAvailable:   171012904 kB   (~16% available)
Mlocked:        867531036 kB   (~82% locked for VMs)
SwapTotal:      0 kB           (No swap)
```

**VergeOS-specific interpretation:**
- **Mlocked >80%**: **NORMAL** for VM hosts — memory locked for guest VMs via `mlock()`
- **MemAvailable <15%**: Memory pressure — WARNING/CRITICAL
- **No Swap (SwapTotal: 0)**: **By design** on VergeOS — do NOT flag as an issue
- **Committed_AS > MemTotal**: Overcommit active, monitor for OOM events
- **High Unevictable**: **NORMAL** — mlocked pages are unevictable

## System Event Log (ipmisel.txt)

Common critical events to flag:
- Power supply failures
- CPU thermal events (throttling, over-temp)
- Memory errors (ECC correctable/uncorrectable)
- Fan failures (RPM = 0)
- Voltage out of range
- Drive slot events
- System reboot/power cycle events

## Cross-Node Hardware Comparison

When analyzing multi-node clusters:
1. **Homogeneity check**: Compare CPU model, RAM total, drive counts across nodes
2. **Temperature comparison**: Same workload should produce similar temps — outlier = cooling issue
3. **Drive health comparison**: One node with more SMART errors = investigate that node's drives
4. **Memory config**: All nodes should have matching ECC support
5. **NIC models**: All fabric NICs should be same model/speed for consistent fabric performance

## Hardware Failure Workflow

1. **Check Sensors** — `ipmisensor.txt` and `sensors.txt` for current readings
2. **Review Event Log** — `ipmisel.txt` for recent hardware events
3. **Check Drives** — `smart/*.txt` for SMART health, `lsblk/*.json` for layout
4. **Check Memory** — `ras-edac-info.txt` for ECC, `proc/meminfo.txt` for usage
5. **Check PCI** — `lspci.txt` for device inventory, missing devices
6. **Review Kernel Logs** — `kernel_logs/*` for hardware errors, MCE events
