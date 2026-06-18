# Container Services Reference

## VergeOS Container Architecture

VergeOS uses **LXC containers** for network services. Each virtual network (vnet) runs as a container with its own network namespace, providing full isolation.

### Container Templates

| Template | Purpose |
|----------|---------|
| `yb-vnet` | Standard virtual network container |
| `yb-tenant` | Tenant network container |
| `yb-unpriv` | Unprivileged container for user workloads |

### Writable Mount Sizes

Containers have minimal writable space (rest is read-only):

| Mount | Size | Notes |
|-------|------|-------|
| `/` (root) | 1 MB | Minimal writable overlay |
| `/tmp` | 128 MB | Temporary files, cleared on restart |
| `/var/log` | 5 MB | Log storage, cleared on restart |
| `/run` | 1 MB | Runtime data, cleared on restart |

**Important**: All writable mounts are cleared on container restart. Persistent configuration comes from the VergeOS database, not the container filesystem.

### Init Sequence

Container boot order:
1. `/etc/init.d/rcS` — Init script runner
2. `/boot/init` — VergeOS initialization
3. `syslogd` start — Logging
4. `mount -a` — Mount filesystems
5. `ip_forward` enable — Routing
6. `/tmp/INIT` — Service-specific initialization (generated from DB config)

### Container Services Inventory

Containers may run any combination of:

| Service | Purpose | Config Source |
|---------|---------|---------------|
| **nftables** | Firewall rules | Generated from DB firewall rules |
| **dnsmasq** | DHCP server + DNS forwarder | `/tmp/dnsmasq.conf` |
| **BIND9** | Authoritative DNS | When DNS service enabled |
| **strongSwan** | IPsec VPN | When IPsec configured |
| **WireGuard** | WireGuard VPN | When WireGuard configured |
| **FRRouting** | Dynamic routing (BGP/OSPF) | When routing configured |
| **HAProxy** | Load balancer | When LB rules configured |

## Standard vnet Containers

### vnet1 (DMZ) - Internal Network Layer

**Primary Services:**
- **dnsmasq**: DHCP server and DNS forwarder

**Default Configuration:**
- DHCP range: 100.64.191.254 - 100.64.255.254
- Nameserver: 100.64.0.11#53
- Lease time: 1 hour

**Log Patterns:**
```
Normal:  daemon.info dnsmasq[14]: using nameserver 100.64.0.11#53
Warning: daemon.warn dnsmasq[14]: no servers found
Error:   DHCP pool exhaustion messages
```

### vnet2 (Core) - Cluster Management

**Primary Services:**
- Internal cluster communication
- Management API services (appserver)
- Database coordination

**Monitor for:**
- Service connectivity to all nodes
- Database sync status
- API response times
- appserver errors or crashes

### vnet3 (External) - Public Connectivity

**Primary Services:**
- External routing
- NAT/firewall services
- Public IP management

**Common Issues:**
- Gateway unreachable
- NAT table exhaustion
- Firewall rule conflicts
- Upstream connectivity loss

## Identifying Arbitrary Containers

Real bundles include containers beyond vnet1/2/3 — for example: `nfstap25`, `vnet24`, `tenant5`, etc.

**To identify a container's purpose:**
1. Check `container_logs/[name]/container_name.txt` — contains the display name
2. Cross-reference with `containerslist.txt` for state and type
3. Container name prefixes indicate type:
   - `vnet*` — Virtual network
   - `tenant*` — Tenant network
   - `nfstap*` — NAS/NFS tap
   - Other — User-created or service-specific

## Container Power States

From `containerslist.txt` or container config:

| Field | Value | Meaning |
|-------|-------|---------|
| `powerstate` | `true` | Container running |
| `powerstate` | `false` | Container stopped |
| `need_restart` | `true` | Config changed, restart needed |
| `need_fw_apply` | `true` | Firewall rules changed, apply needed |
| `need_dns_apply` | `true` | DNS config changed, apply needed |

## Alarm Analysis (alarms.json)

Alarms are a critical source of issue identification. Found at the bundle top level.

### Alarm Format

```json
{
  "owner": "vnets/3",
  "type": "vnet_no_gateway",
  "level": "warning",
  "message": "No gateway configured for external network",
  "resolvable": true,
  "timestamp": "2026-02-17T15:30:00Z"
}
```

### Owner Types

| Owner Pattern | Meaning |
|---------------|---------|
| `vms/N` | Virtual machine alarm |
| `nodes/N` | Physical node alarm |
| `vnets/N` | Virtual network alarm |
| `system` | System-wide alarm |
| `tenants/N` | Tenant alarm |

### Alarm Levels

| Level | Action |
|-------|--------|
| `info` | Informational, no action needed |
| `warning` | Address soon, may impact performance |
| `error` | Service degraded, needs attention |
| `critical` | Immediate action required |

### Alarm History (alarm_history.json)

If present, shows recently resolved alarms. Useful for:
- Identifying recurring issues (same alarm appearing multiple times)
- Understanding timeline of events
- Correlating alarms with other findings

## Container Log Locations

Logs are found in:
```
container_logs/vnet1/messages    # DMZ services
container_logs/vnet2/messages    # Core services
container_logs/vnet3/messages    # External services
container_logs/[name]/messages   # Any other container
container_logs/[name]/container_name.txt  # Display name
```

Also check `containerslist.txt` for container inventory.

## Troubleshooting Quick Reference

| Symptom | Check These Logs | Likely Cause |
|---------|------------------|--------------|
| No DHCP leases | vnet1/messages | dnsmasq down or pool exhausted |
| DNS failures | vnet1/messages | No upstream nameserver ("no servers found") |
| External connectivity lost | vnet3/messages | Gateway or NAT issues |
| Management UI issues | vnet2/messages | Core services problem |
| Container not starting | containerslist.txt | Failed to initialize, check powerstate |
| Firewall not applying | Container pending flags | need_fw_apply=true, restart needed |

## Reading dnsmasq Logs

**Normal Startup Sequence:**
1. `syslogd started: BusyBox`
2. `dnsmasq[PID]: started, version X.XX`
3. `DHCP, IP range configured`
4. `using nameserver X.X.X.X#53`

**Configuration Reload:**
```
daemon.info dnsmasq[14]: read /tmp/hosts - 1 names
daemon.info dnsmasq-dhcp[14]: read /tmp/dhcp-hosts.conf
```
This occurs on network configuration changes. Frequent reloads may indicate instability.

**Warning Signs:**
- Timestamps jumping (service restarts)
- `daemon.warn` entries increasing
- "no servers found" persisting
- Multiple nameserver changes quickly

## Service Dependencies

```
vnet1 (DMZ)
  └── DHCP/DNS for internal networks

vnet2 (Core)
  └── Management services
  └── Database (appserver)
  └── API

vnet3 (External)
  └── Gateway
  └── NAT
  └── External routing
```

When troubleshooting, start with the service that others depend on.
