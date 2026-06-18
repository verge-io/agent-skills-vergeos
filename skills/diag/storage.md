# vSAN Storage Analysis Reference

## vSAN Architecture Overview

VergeOS vSAN is a **content-addressed distributed block storage engine**:
- **Block size**: 64 KB, identified by SHA-1 hash (20 bytes)
- **Redundancy**: Default 2 copies (primary + replica on separate drives/nodes)
- **Mount**: FUSE filesystem at `/vsan` (process: `ybvsan`, type: ybfs/YBFSv2)
- **Core network**: 100.96.0.x/24, MTU 8950, port 14201
- **Master node**: Accepts write transactions, coordinates repair walks, manages tier device maps

**Watchdog**: If `ybvsan` crashes, watchdog archives syslog to `/tmp/boot-part/vsan-logs/`, writes JSON boot message, forces hard reboot (unless `/boot/.no-vsan-reboot` exists).

## Tier System (0-7)

| Tier | Media | Purpose |
|------|-------|---------|
| 0 | NVMe/SSD | System metadata (reserved, internal use) |
| 1 | NVMe SSD | Primary workload: VM disks, active DB |
| 2 | SATA SSD | Secondary workload: less-active VMs |
| 3 | HDD/SAS | Bulk storage: large files, backups |
| 4-7 | Extended | Custom configurations |

**Note**: `detected_tier` in devicelist.txt may differ from assigned `tier` — this is normal when admin overrides placement.

**Tier status states**: `online`, `noredundant`, `repairing`, `initializing`, `verifying`, `outofspace`, `offline`

## Data Format

Bundle vSAN files use a serialized format:
```
0) tier_0 = (serstring)
{
     0) tier = (int) 0
     1) redundant = (bool) true
     2) working = (bool) false
}
```
Types: `(serstring)`, `(int)`, `(uint64)`, `(bool)`, `(string)`

## Critical Files Priority Order

| Priority | File | Key Check |
|----------|------|-----------|
| 1 | `vsan/tierstatus.txt` | `working=false` CRITICAL, `redundant=false` WARNING |
| 2 | `vsan/journalstatus.txt` | Journal health, master node, tier lag |
| 3 | `vsan/clusterusage.txt` | Per-tier capacity (`used_pct` >=85% WARNING, >=91% CRITICAL) |
| 4 | `vsan/repairstatus.txt` | All values should be 0 |
| 5 | `vsan/devicestatus.txt` | Per-device errors, latency, throttle |
| 6 | `vsan/clusterrates.txt` | Performance, write throttle status |
| 7 | `vsan/fuseinfo.txt` | FUSE throttling counters |
| 8 | `vsan/integcheckstatus.txt` | Integrity check results |
| 9 | `vsan/cacheinfo.txt` | Cache hit rate |
| 10 | `vsan/currentmaster.txt` | Master node identity |
| 11 | `vsan/runningconf.txt` | Throttle thresholds, config |
| 12 | `smart/*.txt` | Drive SMART health |

Also check: `deviceusage.txt`, `devicelist.txt`, `nodelist.txt`, `vsan.conf`

## Device List Configuration (devicelist.txt)

Per-device configuration from the vSAN device map:

| Field | Type | Meaning |
|-------|------|---------|
| `enabled` | bool | Device in use by vSAN |
| `path` | string | Block device path (e.g., `/dev/nvme0n1p2`) |
| `direct` | bool | Direct-attached (true) vs networked storage |
| `tier` | int | Assigned tier (admin-configured) |
| `detected_tier` | int | Auto-detected tier based on media type |
| `rotational` | bool | `true` = HDD, `false` = SSD/NVMe |
| `devicesize` | string | Raw device capacity (e.g., `"1.75TB"`) |
| `maxdatablocks` | uint64 | Max 64KB blocks device can hold |
| `node` | string | Owning node name |

**Notes**:
- `tier` != `detected_tier` is normal when admin overrides placement
- `enabled=false` devices are excluded from vSAN but may still have SMART data
- Partition layout: `p1` = boot, `p2` = vSAN data

## Tier Status Analysis (tierstatus.txt)

**Per-tier fields**:
| Field | Meaning | Alert |
|-------|---------|-------|
| `working` | Tier operational | `false` = CRITICAL |
| `redundant` | Has redundancy | `false` = WARNING |
| `bad_drives` | Unavailable drives | `>0` = CRITICAL |
| `repairs` | Blocks re-replicated since boot | `>0` = INFO (active repair) |
| `progress` | Walk progress (0-100) | Ongoing verification |
| `fullwalk` | Full walk in progress | `true` = intensive verify |
| `transaction` | Current transaction sequence | For cross-tier comparison |
| `last_walk_time_ms` | Last incremental walk duration | Baseline comparison |
| `last_fullwalk_time_ms` | Last full walk duration | Baseline comparison |

**Decision tree for `working=false`**:
- `bad_drives > 0` → Drive failure, check devicestatus.txt and SMART
- `bad_drives = 0` → Investigate journal status, fabric connectivity, node health
- Tier 0 `working=false` with tier 3 `working=true` → Metadata-only issue, not full outage

## Journal Status (journalstatus.txt)

Key-value format (not serialized):
```
status=collapsing tree
alive=1
cur_transaction=2284589
redundant=1
curmaster=node1
tier 3=verify 39%
repairs=0
encrypted=0
```

| Field | Expected | Alert |
|-------|----------|-------|
| `status` | `idle` or `collapsing tree` | `active` for extended time = check I/O |
| `alive` | `1` | `0` = CRITICAL |
| `redundant` | `1` | `0` = WARNING (journal not redundant) |
| `curmaster` | Node name | Identify master for context |
| `repairs` | `0` | `>0` = active repair |
| `encrypted` | `0` or `1` | Informational |
| `tier N=verify X%` | Progress | Ongoing verification walk |

**Journal auto-pause**: When tiers lag 6+ transactions behind tier 0, journal auto-pauses (2-hour timeout). Check `status=paused` and tier transaction numbers.

## Cluster Usage (clusterusage.txt)

Per-tier capacity:
```
0) tier_0 = (serstring)
{
     0) used_blocks = (uint64) 2134136
     1) max_blocks = (uint64) 122001556
     2) used = (string) "130GB"
     3) max = (string) "7.27TB"
     4) used_pct = (uint64) 1
     5) repairs = (uint64) 0
}
```

| `used_pct` | Status | Impact |
|------------|--------|--------|
| <85% | Normal | No action |
| 85-90% | WARNING | Plan capacity expansion |
| 91-95% | CRITICAL | Throttling active (10ms latency added) |
| 96%+ | CRITICAL | Severe throttling (50ms latency added) |

## Device Status (devicestatus.txt)

Per-device health and performance:

| Field | Expected | Alert |
|-------|----------|-------|
| `online` | `true` | `false` = CRITICAL |
| `rd_errs` | `0` | `>0` = CRITICAL (read errors) |
| `wr_errs` | `0` | `>0` = CRITICAL (write errors) |
| `mismatch` | `0` | `>0` = CRITICAL (data integrity) |
| `oos_blocks` | `0` | `>0` = WARNING (out-of-sync blocks) |
| `throttle` | `0` | `>0` = WARNING (active throttling, bytes/sec) |
| `repairs` | `0` | `>0` = INFO (repair in progress) |
| `pending_delete` | Low | High = delete backlog |

**Latency fields** (microseconds):
| Field | Normal | WARNING | CRITICAL |
|-------|--------|---------|----------|
| `lat_w_avg_full` | <100µs | >1000µs | >5000µs |
| `lat_w_top_full` | <5000µs | >10000µs | >50000µs |
| `lat_w_max_full` | Varies | Spike reference | Context only |

**Performance fields** (per device):
- `rops`/`wops` — Current read/write IOPS
- `rrate`/`wrate` — Current read/write throughput (human-readable)
- `rops_max`/`wops_max` — Peak IOPS observed
- `rrate_max`/`wrate_max` — Peak throughput observed

## Cluster Rates (clusterrates.txt)

Per-tier aggregate performance:
```
0) tier_0 = (serstring)
{
     0) rops = (uint64) 1781
     2) rrate = (string) "111MB/sec"
     5) wops = (uint64) 0
     8) wrate = (string) "0B/sec"
     10) write_throttle = (string) "unlimited"
}
```

| Indicator | Alert |
|-----------|-------|
| `write_throttle` != `"unlimited"` | CRITICAL — tier is being throttled |
| `wrate` = `"0B/sec"` with active VMs | WARNING — no writes may indicate stall |
| `wrate` < 1KB/sec with expected writes | CRITICAL — severe write performance |

## FUSE Info (fuseinfo.txt)

```
throttled_reads = (int) 0
throttled_writes = (int) 0
workers = (int) 33
busy = (int) 0
```

| Field | Alert |
|-------|-------|
| `throttled_reads > 0` | WARNING — reads being throttled |
| `throttled_writes > 0` | WARNING — writes being throttled |
| `busy` near `max_workers` | WARNING — FUSE worker exhaustion |

## Throttling Configuration (runningconf.txt)

| Config Field | Default | Meaning |
|-------------|---------|---------|
| `throttle_low_space_pct` | 91 | Usage % where low-space throttle starts |
| `throttle_low_space_lat` | 10 | Added latency in ms at low space |
| `throttle_crit_space_pct` | 96 | Usage % where critical throttle starts |
| `throttle_crit_space_lat` | 50 | Added latency in ms at critical space |
| `max_scaleout_used_pct` | 90 | Max tier usage for sync/scale operations |
| `write_log_slow_time` | 1000 | Threshold (ms) for slow write logging |
| `repair_abort_timeout` | 3600 | Seconds before repair operation aborts |

## Integrity Check (integcheckstatus.txt)

```
0) status = (string) "complete"
4) scanned_blocks = (uint64) 0
5) scanned_files = (uint64) 17481
6) scanned_dirs = (uint64) 2693
7) bad_blocks = (uint64) 0
8) bad_files = (uint64) 0
9) bad_dirs = (uint64) 0
13) missing_search_count = (int) 351
```

| Field | Expected | Alert |
|-------|----------|-------|
| `bad_blocks` | `0` | `>0` = CRITICAL |
| `bad_files` | `0` | `>0` = CRITICAL |
| `bad_dirs` | `0` | `>0` = CRITICAL |
| `missing_search_count` | Low | High = investigate missing references |

## Cache Analysis (cacheinfo.txt)

```
cache_hits = (uint64) 3175915460
cache_misses = (uint64) 1144779028
meta_cache_hits = (uint64) 8465669237
meta_cache_misses = (uint64) 40686898
writers = (int) 13
writers_busy = (int) 0
free = (string) "0B"
```

**Calculate hit rates**:
- Data cache: `cache_hits / (cache_hits + cache_misses)` — expect >70%
- Meta cache: `meta_cache_hits / (meta_cache_hits + meta_cache_misses)` — expect >95%

| Indicator | Alert |
|-----------|-------|
| Data cache hit rate <70% | WARNING |
| Data cache hit rate <50% | CRITICAL |
| `writers_busy > 0` sustained | WARNING — write pressure |
| `free = "0B"` | NORMAL — cache fully utilized is expected |

## Current Master (currentmaster.txt)

```
0) node = (string) "node1"
1) online = (bool) true
2) last_transaction = (uint64) 2284589
```

Report master node identity. If `online=false`, the master is offline — CRITICAL.

## Repair Status (repairstatus.txt)

Per-device repair counts. All values should be `0` when healthy:
```
0) device_0 = (uint64) 0
1) device_1 = (uint64) 0
```

Non-zero values = active repair operations. Monitor for progress (values should decrease over time).

## SMART Drive Analysis

Check all files in `smart/` directory.

### NVMe Drives (smart/nvme*.txt)

| Metric | WARNING | CRITICAL |
|--------|---------|----------|
| Available Spare | <15% | <10% |
| Percentage Used | >90% | >95% |
| Media Errors | — | >0 |
| Unsafe Shutdowns | High count | Frequent power issues |
| Temperature | >45C | >51C |

### SATA/SAS Drives

| Metric | WARNING | CRITICAL |
|--------|---------|----------|
| Reallocated Sector Count | >0 | >1 |
| Current Pending Sector | >0 | >1 |
| Offline Uncorrectable | — | >0 |
| Wear Leveling (remaining) | <10% | <5% |
| Temperature | >45C | >51C |
| Power-On Hours | >40000 | >43800 (5yr) |

## Cross-Node Analysis

When analyzing multi-node clusters:
1. Compare `tierstatus.txt` across nodes — all should report same tier states
2. Compare `devicestatus.txt` — identify nodes with more errors
3. Compare `clusterrates.txt` — identify performance outliers
4. Verify `currentmaster.txt` is consistent across nodes
5. Check `journalstatus.txt` `curmaster` matches across nodes
