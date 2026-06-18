# Network Diagnostics Reference

## VergeOS SDN Architecture

VergeOS implements software-defined networking where every virtual network (vnet) runs as an **LXC container** with its own dedicated network namespace. This provides full isolation between networks.

### Network Roles

| Network | Purpose | Subnet |
|---------|---------|--------|
| **Core** | vSAN traffic, inter-node communication | 100.96.0.x/24 |
| **DMZ** | VM-to-VM traffic via internal routing | 100.64.0.0/10 |
| **External** | Management, WAN, public connectivity | Site-specific |

### VXLAN Fabric

VergeOS uses VXLAN overlay for cluster-wide L2 connectivity:
- **Bridge**: `br2` (core fabric bridge)
- **VXLAN interface**: `vx2`
- **VNI**: 2
- **UDP port**: 4789
- **Multicast group**: 239.0.0.1
- **FDB aging**: 45 seconds
- **MTU**: Physical NIC MTU - 50 (overhead for VXLAN encapsulation)

### ybfabric Daemon

The `ybfabric` process (port 14202) manages:
- Peer discovery and health monitoring
- FDB (Forwarding Database) management for VXLAN
- Time synchronization across cluster nodes
- Bidirectional path verification (`confirmed` flag)

## Essential Files

| File | Purpose | Problem Indicators |
|------|---------|-------------------|
| `network/ybfabric.txt` | Fabric health JSON | Connectivity loss, score degradation |
| `network/ifconfig.txt` | Interface configuration | Interfaces down, errors, drops |
| `network/ipaddr.txt` | IP addressing details | Missing/duplicate IPs |
| `network/nicinfo.txt` | NIC model, driver, link speed | Speed mismatch, wrong driver |
| `network/arp.txt` | ARP table | Incomplete entries |
| `network/iproute.txt` | Routing tables | Missing routes |
| `network/lldpneighbors.txt` | LLDP discovery | Physical connectivity |
| `network/bridgefdb.txt` | Bridge forwarding DB | Missing peers, stale entries |
| `network/bond*` | Bond configuration | Mode, slave status, failover |

## Fabric Connectivity (ybfabric.txt)

### Score Interpretation

**Fabric score maps to NIC link speed — it is NOT a fixed 200 scale:**

| NIC Link Speed | Expected Max Score |
|----------------|-------------------|
| 10 Gbps | 20 |
| 25 Gbps | 50 |
| 50 Gbps | 100 |
| 100 Gbps | 200 |

**To determine expected score**: Read `nicinfo.txt` for link speed, then compare fabric score against the table above. A score below the expected max for the link speed indicates degradation.

### Fabric JSON Structure

```json
{
  "node1": {
    "paths": [
      {"ip": "172.16.1.1", "score": 20, "confirmed": true},
      {"ip": "172.16.2.1", "score": 20, "confirmed": true}
    ],
    "vxlans": [2],
    "syncing_time": false
  }
}
```

### Fabric Health Checks

| Field | Expected | Alert |
|-------|----------|-------|
| `confirmed` | `true` | `false` = CRITICAL (connectivity lost, path not verified bidirectionally) |
| `score` | Max for link speed | Below max = WARNING (degraded path) |
| `syncing_time` | `false` | `true` = WARNING (should be false after boot completes) |
| `vxlans` | `[2]` present | Missing = VXLAN tunnel not established |
| Missing peer nodes | All cluster nodes present | Missing = CRITICAL (cluster partition) |

### Cross-Node Fabric Analysis

- Compare scores across all nodes — if one node has lower scores to all peers, the issue is on that node's NIC/cable/switch port
- All nodes should see the same set of peers — missing peers from one node = that node is isolated
- Multiple paths per peer = multi-homed fabric (redundant)

## NIC Information (nicinfo.txt)

Contains udev and ethtool output per NIC. Key checks:

| Check | Why |
|-------|-----|
| Link speed | All fabric NICs should match speed; mismatched speeds degrade performance |
| Driver | Verify correct driver loaded (e.g., `i40e`, `mlx5_core`, `ixgbe`) |
| Link detected | `yes` required for active NICs |
| Duplex | Should be `Full` for fabric NICs |

## Interface Analysis (ifconfig.txt)

### Bond Interface Health

```
bond6: RX packets 141743750924 bytes 193596609312706
       RX errors 0 dropped 7085806
```

| Metric | Acceptable | Investigate |
|--------|------------|-------------|
| Drop rate | <0.01% of total packets | >0.1% |
| Errors | 0 or very low | Any significant count |
| Overruns | 0 | >0 = buffer exhaustion |

### VXLAN Tunnel Status (vx2)

```
vx2: flags=4163<UP,BROADCAST,RUNNING,MULTICAST>  mtu 8900
```

- **Must be**: UP,BROADCAST,RUNNING
- **MTU**: Should equal physical NIC MTU - 50 (e.g., NIC 8950 → vx2 8900)
- Active packet counters (RX/TX in billions = normal production traffic)

### Core Bridge (br2)

- Must be UP
- Should have MAC addresses for all cluster nodes in FDB

## MTU Verification Chain

Correct MTU ordering (each layer must accommodate the next):

```
Physical switch >= NIC MTU >= VXLAN MTU (NIC-50) = br2 MTU >= VM vNIC MTU
```

Example: Switch 9000 >= NIC 8950 >= vx2 8900 = br2 8900 >= VM 1500

**Common failure**: Physical switch port configured with default 1500 MTU while VergeOS expects jumbo frames → VXLAN packets get fragmented or dropped.

## Bond Configuration

Check `network/bond*` files for:

| Setting | Purpose | Notes |
|---------|---------|-------|
| Mode | Aggregation type | `802.3ad` (LACP) or `active-backup` common |
| Slave status | Per-interface health | All slaves should be `up` |
| `miimon` | Link check interval (ms) | Typically 100ms |
| `updelay` | Delay before activating link | Prevents flapping |
| `downdelay` | Delay before deactivating link | Prevents flapping |
| LACP rate | Fast (1s) or slow (30s) | Fast preferred for quick failover |

**Slave status check**: All bonded interfaces should show `MII Status: up`. A slave with `MII Status: down` = cable/switch/NIC issue.

## LLDP Neighbors

`network/lldpneighbors.txt` shows physical switch connections:
- Verify expected switch ports
- Check for missing neighbors
- Identify cabling issues
- Cross-reference with bond slave status

## ARP Table (arp.txt)

| Entry State | Meaning |
|-------------|---------|
| Complete | Normal — resolved MAC address |
| Incomplete | WARNING — cannot resolve MAC, connectivity issue |
| Stale | Normal — will refresh on next use |

Multiple `incomplete` entries for cluster node IPs = connectivity problem.

## VergeOS-Specific Failure Scenarios

### Fabric Split-Brain
- **Symptom**: Some nodes see `confirmed=false` for others, but not all
- **Cause**: Network partition — switch failure, VLAN misconfiguration, or cable issue
- **Check**: Compare ybfabric.txt across all nodes to map the partition boundary

### VXLAN MTU Mismatch
- **Symptom**: Large packets fail, small packets work. VMs can ping with small packets but fail with large.
- **Cause**: Physical switch MTU too low for VXLAN encapsulation
- **Check**: vx2 MTU vs physical NIC MTU, compare with switch config via LLDP

### Single-Path Fabric
- **Symptom**: Only one path per peer in ybfabric.txt instead of expected two
- **Cause**: One NIC/cable/switch port down, bond slave failure
- **Impact**: No redundancy — single point of failure for fabric
- **Check**: Bond slave status, NIC link detection

### Fabric Score Degradation
- **Symptom**: Score below expected max for link speed
- **Cause**: NIC negotiated lower speed, cable quality, switch port issue
- **Check**: nicinfo.txt for actual negotiated speed vs expected

## Common Issues

### Interface Down
1. Check `ifconfig.txt` for interface status
2. Verify physical connectivity via `lldpneighbors.txt`
3. Check bond slave status

### Connectivity Lost
1. Check fabric status in `ybfabric.txt` — `confirmed=false` is most critical
2. Verify routing in `iproute.txt`
3. Check ARP resolution
4. Review bridge FDB for missing entries

### High Packet Loss
1. Check interface error counters (drops, errors, overruns)
2. Review bond configuration and slave health
3. Check switch-side counters via LLDP
4. Look for MTU mismatches in the chain
