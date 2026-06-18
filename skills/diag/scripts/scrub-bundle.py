#!/usr/bin/env python3
"""
Scrub PII from a VergeOS diagnostic bundle.

Usage: scrub-bundle.py /path/to/extracted/bundle

Creates a scrubbed *copy* inside the bundle's own ``tmp/`` subdirectory
(``<bundle>/tmp/<bundle-name>/``), scrubs that copy in place, writes a
``.pii-scrubbed`` marker, and prints the scrubbed copy's path to stdout. The
original bundle is left untouched. Re-running reuses an existing scrubbed copy
instead of rebuilding it.

Scrubs: customer domains, email addresses, login IPs, session tokens, public IPs.
Preserves: cloud_name hostnames, UUIDs, MACs, serials, RFC1918 IPs, VergeOS internal IPs.

Pure standard library — no rsync, bash, or third-party dependencies — so it runs
the same whether the skill is installed as a Claude Code plugin or run in-repo.
"""

import gzip
import ipaddress
import json
import lzma
import os
import re
import shutil
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Directories and extensions to skip (no PII / binary data)
# ---------------------------------------------------------------------------
SKIP_DIRS = {"smart", "lsblk", "proc", "sysstat", "tmp"}
BINARY_EXTS = {".tgz", ".gz", ".xz", ".gdb"}
TEXT_EXTS = {".txt", ".json", ".log", ".conf", ".cfg", ".xml", ".yaml", ".yml", ".csv"}

# ---------------------------------------------------------------------------
# IP ranges to keep (not scrubbed)
# ---------------------------------------------------------------------------
KEEP_NETWORKS = [
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("100.64.0.0/10"),   # CGNAT + VergeOS DMZ + core fabric
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),   # link-local
    ipaddress.ip_network("224.0.0.0/4"),      # multicast
    ipaddress.ip_network("255.255.255.255/32"),
]

# Regex fragments
IP_RE = re.compile(r"\b(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})\b")
# Require alpha TLD (2+ chars) after @domain — avoids matching node1@100.96.0.2.
# Exclude systemd unit suffixes (.service, .socket, .target, .mount, .timer, .device, .slice, .scope)
SYSTEMD_SUFFIXES = re.compile(r"\.(?:service|socket|target|mount|timer|device|slice|scope)\b")
EMAIL_RE = re.compile(r"[\w.+\-]+@[a-zA-Z][\w.\-]*\.[a-zA-Z]{2,}")
LOGIN_IP_RE = re.compile(r"(Logged in from )\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}")
SESSION_RE = re.compile(r"((?:session|base): )[a-f0-9]{40}")


def is_private_or_kept(ip_str: str) -> bool:
    """Return True if this IP should NOT be scrubbed."""
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return True  # not a valid IP, leave it alone
    return any(addr in net for net in KEEP_NETWORKS)


def is_sar_binary(name: str) -> bool:
    """Detect sar binary files like sa01, sa02, etc."""
    return bool(re.match(r"^sa\d+$", name))


def _get_setting(data, key: str):
    """Extract a setting value from system-settings.json (dict or list-of-dicts format)."""
    if isinstance(data, dict):
        return data.get(key)
    elif isinstance(data, list):
        for item in data:
            if isinstance(item, dict):
                if item.get("key") == key:
                    return item.get("value")
                val = item.get(key)
                if val:
                    return val
    return None


def _extract_domain_from_hostname(hostname: str):
    """Extract the registrable domain from an FQDN (e.g., 'time.amcs.foo.net' -> 'foo.net')."""
    parts = hostname.strip().rstrip(".").split(".")
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return None


def detect_domain(bundle_dir: Path):
    """Extract customer domain from system-settings.json.

    Tries in order: cloud_name (if FQDN), cloud_domain, ntp_servers.
    """
    for settings_file in bundle_dir.rglob("system-settings.json"):
        try:
            data = json.loads(settings_file.read_text(errors="replace"))

            # 1. cloud_name with dot (e.g., "vanknsnvrg01.dsans.int")
            cloud_name = _get_setting(data, "cloud_name")
            if cloud_name and "." in cloud_name:
                domain = cloud_name.split(".", 1)[1]
                print(f"[scrub] Detected domain: {domain} (from cloud_name: {cloud_name})", file=sys.stderr)
                return domain

            # 2. cloud_domain field
            cloud_domain = _get_setting(data, "cloud_domain")
            if cloud_domain and "." in cloud_domain:
                domain = cloud_domain.strip().rstrip(".")
                print(f"[scrub] Detected domain: {domain} (from cloud_domain)", file=sys.stderr)
                return domain

            # 3. ntp_servers — extract domain from first non-pool hostname
            ntp = _get_setting(data, "ntp_servers")
            if ntp:
                for server in ntp.split():
                    # Skip generic pool/public NTP servers
                    if any(skip in server for skip in ("pool.ntp", "ntp.org", "time.google", "time.windows", "time.apple")):
                        continue
                    domain = _extract_domain_from_hostname(server)
                    if domain:
                        print(f"[scrub] Detected domain: {domain} (from ntp_servers: {server})", file=sys.stderr)
                        return domain

        except (json.JSONDecodeError, OSError):
            continue
    return None


class Scrubber:
    def __init__(self, domain):
        self.domain = domain
        self.email_map = {}
        self.email_counter = 0
        self.public_ip_map = {}
        self.public_ip_counter = 0
        self.stats = {
            "domains": 0,
            "emails": 0,
            "login_ips": 0,
            "tokens": 0,
            "public_ips": 0,
            "files_processed": 0,
        }

    def _get_email_placeholder(self, email: str) -> str:
        lower = email.lower()
        if lower not in self.email_map:
            self.email_counter += 1
            self.email_map[lower] = f"REDACTED_EMAIL_{self.email_counter}"
        return self.email_map[lower]

    def _get_public_ip_placeholder(self, ip: str) -> str:
        if ip not in self.public_ip_map:
            self.public_ip_counter += 1
            self.public_ip_map[ip] = f"REDACTED_PUBLIC_IP_{self.public_ip_counter}"
        return self.public_ip_map[ip]

    def scrub_text(self, text: str) -> str:
        """Apply all scrubbing rules to text content."""
        # 1. Domain scrub
        if self.domain:
            escaped = re.escape(self.domain)
            underscore_domain = self.domain.replace(".", "_")
            escaped_underscore = re.escape(underscore_domain)

            count = len(re.findall(escaped, text, re.IGNORECASE))
            if count:
                text = re.sub(escaped, "REDACTED.local", text, flags=re.IGNORECASE)
                self.stats["domains"] += count

            count_u = len(re.findall(escaped_underscore, text, re.IGNORECASE))
            if count_u:
                text = re.sub(escaped_underscore, "REDACTED_local", text, flags=re.IGNORECASE)
                self.stats["domains"] += count_u

        # 2. Email scrub (skip systemd unit names like serial-getty@tty1.service)
        def email_replacer(m: re.Match) -> str:
            match_str = m.group(0)
            if SYSTEMD_SUFFIXES.search(match_str):
                return match_str
            self.stats["emails"] += 1
            return self._get_email_placeholder(match_str)
        text = EMAIL_RE.sub(email_replacer, text)

        # 3. Login IP scrub
        def login_ip_replacer(m: re.Match) -> str:
            self.stats["login_ips"] += 1
            return m.group(1) + "REDACTED_LOGIN_IP"
        text = LOGIN_IP_RE.sub(login_ip_replacer, text)

        # 4. Session token scrub
        def session_replacer(m: re.Match) -> str:
            self.stats["tokens"] += 1
            return m.group(1) + "REDACTED_TOKEN"
        text = SESSION_RE.sub(session_replacer, text)

        # 5. Public IP scrub
        def public_ip_replacer(m: re.Match) -> str:
            ip = m.group(1)
            if is_private_or_kept(ip):
                return m.group(0)
            self.stats["public_ips"] += 1
            return self._get_public_ip_placeholder(ip)
        text = IP_RE.sub(public_ip_replacer, text)

        return text

    def should_process_file(self, path: Path) -> bool:
        """Determine if a file should be processed for scrubbing."""
        name = path.name
        suffix = path.suffix.lower()

        # Skip sar binary files
        if is_sar_binary(name):
            return False

        # Skip known binary extensions (but .gz and .xz handled separately)
        if suffix in {".tgz", ".gdb"}:
            return False

        # Process known text extensions
        if suffix in TEXT_EXTS:
            return True

        # Process compressed text files
        if suffix in {".gz", ".xz"}:
            return True

        # Process files with no extension (syslog, messages, etc.)
        if not suffix:
            return True

        # Process rotated log files (syslog.1, messages.2, etc.)
        if re.match(r"^\.\d+$", suffix):
            return True

        return False

    def process_file(self, path: Path) -> None:
        """Process a single file for scrubbing."""
        suffix = path.suffix.lower()

        try:
            if suffix == ".gz":
                self._process_gz(path)
            elif suffix == ".xz":
                self._process_xz(path)
            else:
                self._process_text(path)
            self.stats["files_processed"] += 1
        except (OSError, UnicodeDecodeError) as e:
            print(f"[scrub] Warning: skipping {path}: {e}", file=sys.stderr)

    def _process_text(self, path: Path) -> None:
        """Process a plain text file."""
        try:
            text = path.read_text(errors="replace")
        except (OSError, UnicodeDecodeError):
            return
        scrubbed = self.scrub_text(text)
        if scrubbed != text:
            path.write_text(scrubbed)

    def _process_gz(self, path: Path) -> None:
        """Decompress, scrub, recompress a .gz file."""
        try:
            with gzip.open(path, "rt", errors="replace") as f:
                text = f.read()
        except (OSError, gzip.BadGzipFile, EOFError):
            return
        scrubbed = self.scrub_text(text)
        if scrubbed != text:
            with gzip.open(path, "wt") as f:
                f.write(scrubbed)

    def _process_xz(self, path: Path) -> None:
        """Decompress, scrub, recompress a .xz file."""
        try:
            with lzma.open(path, "rt", errors="replace") as f:
                text = f.read()
        except (OSError, lzma.LZMAError, EOFError):
            return
        scrubbed = self.scrub_text(text)
        if scrubbed != text:
            with lzma.open(path, "wt") as f:
                f.write(scrubbed)

    def scrub_bundle(self, bundle_dir: Path) -> Path:
        """Walk the bundle directory and scrub all eligible files in place. Returns final path."""
        for root, dirs, files in os.walk(bundle_dir):
            # Skip directories that don't contain PII
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]

            for filename in files:
                filepath = Path(root) / filename
                if self.should_process_file(filepath):
                    self.process_file(filepath)

        # Rename bundle directory if it contains the domain
        final_dir = bundle_dir
        if self.domain and self.domain in bundle_dir.name:
            new_name = bundle_dir.name.replace(self.domain, "REDACTED.local")
            new_path = bundle_dir.parent / new_name
            bundle_dir.rename(new_path)
            final_dir = new_path
            print(f"[scrub] Renamed bundle dir: {bundle_dir.name} -> {new_name}", file=sys.stderr)

        return final_dir


def find_existing_scrubbed(scrub_root: Path):
    """Return an existing scrubbed copy (dir containing .pii-scrubbed), or None."""
    if not scrub_root.is_dir():
        return None
    for marker in scrub_root.glob("*/.pii-scrubbed"):
        return marker.parent
    return None


def main():
    if len(sys.argv) < 2:
        print("Usage: scrub-bundle.py /path/to/extracted/bundle", file=sys.stderr)
        sys.exit(1)

    bundle_dir = Path(sys.argv[1]).resolve()
    if not bundle_dir.is_dir():
        print(f"Error: {bundle_dir} is not a directory", file=sys.stderr)
        sys.exit(1)

    # If we were handed an already-scrubbed copy, just echo it back.
    if (bundle_dir / ".pii-scrubbed").exists():
        print(str(bundle_dir))
        return

    # Reuse an existing scrubbed copy under <bundle>/tmp/ if present.
    scrub_root = bundle_dir / "tmp"
    existing = find_existing_scrubbed(scrub_root)
    if existing:
        print(f"[scrub] Reusing existing scrubbed copy: {existing}", file=sys.stderr)
        print(str(existing))
        return

    # Copy the bundle into <bundle>/tmp/<name>/ (excluding the tmp/ dir itself),
    # then scrub the copy in place. The original is never modified.
    scrub_root.mkdir(parents=True, exist_ok=True)
    dest = scrub_root / bundle_dir.name
    if dest.exists():
        shutil.rmtree(dest)
    print(f"[scrub] Creating scrubbed copy in {dest} ...", file=sys.stderr)
    shutil.copytree(bundle_dir, dest, ignore=shutil.ignore_patterns("tmp"), symlinks=True)

    # Detect customer domain from the copy.
    domain = detect_domain(dest)
    if not domain:
        print("[scrub] Warning: could not detect customer domain from system-settings.json", file=sys.stderr)

    scrubber = Scrubber(domain)
    final_dir = scrubber.scrub_bundle(dest)

    # Print summary to stderr.
    s = scrubber.stats
    print(f"[scrub] Complete: {s['files_processed']} files processed", file=sys.stderr)
    print(f"[scrub]   Domains replaced: {s['domains']}", file=sys.stderr)
    print(f"[scrub]   Emails scrubbed: {s['emails']} ({len(scrubber.email_map)} unique)", file=sys.stderr)
    print(f"[scrub]   Login IPs scrubbed: {s['login_ips']}", file=sys.stderr)
    print(f"[scrub]   Session tokens scrubbed: {s['tokens']}", file=sys.stderr)
    print(f"[scrub]   Public IPs scrubbed: {s['public_ips']} ({len(scrubber.public_ip_map)} unique)", file=sys.stderr)

    # Write marker so re-runs reuse this copy.
    (final_dir / ".pii-scrubbed").touch()

    # The scrubbed copy's path is the one usable artifact — print it to stdout.
    print(str(final_dir))


if __name__ == "__main__":
    main()
