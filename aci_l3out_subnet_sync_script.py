import argparse
import csv
import datetime
import ipaddress
import os
import sys
import time
from pathlib import Path
from typing import Any

import requests
import urllib3
import yaml

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

APIC_HOST = "https://apic.example.com"
APIC_USER = "admin"
APIC_PASS = ""

TENANT = "TENANT_NAME"
L3OUT = "L3OUT_NAME"
EXT_EPG = "EXT_EPG_NAME"
DEFAULT_SCOPE = "export-rtctrl"
DEFAULT_LOG_FILE = "aci_l3out_sync.log"


class RunLogger:
    def __init__(self, log_path: Path | None) -> None:
        self.log_path = log_path
        self.lines: list[str] = []

    def log(self, message: str = "", print_to_console: bool = True) -> None:
        ts = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
        line = f"[{ts}] {message}" if message else ""
        if print_to_console:
            print(message)
        self.lines.append(line)

    def log_block(self, block: str, print_to_console: bool = True) -> None:
        if print_to_console:
            print(block)
        self.lines.extend(block.splitlines())

    def flush(self) -> None:
        if not self.log_path:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write("\n".join(self.lines) + "\n" + ("=" * 80) + "\n")


def normalize_cidr(raw_prefix: str) -> str:
    net = ipaddress.ip_network(raw_prefix, strict=True)
    return f"{net.network_address}/{net.prefixlen}"


def load_desired_prefixes(file_path: Path, default_scope: str) -> dict[str, str]:
    if not file_path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    ext = file_path.suffix.lower()
    desired: dict[str, str] = {}

    if ext == ".csv":
        with file_path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            if not reader.fieldnames:
                raise ValueError(f"CSV file {file_path} is empty or has no headers.")

            fields = {name.strip().lower(): name for name in reader.fieldnames if name}
            prefix_col = fields.get("prefix") or fields.get("cidr")
            if not prefix_col:
                raise ValueError("CSV must contain a 'prefix' or 'cidr' column.")
            scope_col = fields.get("scope")

            for row in reader:
                raw_prefix = (row.get(prefix_col) or "").strip()
                if not raw_prefix:
                    continue
                raw_scope = (row.get(scope_col) or "").strip() if scope_col else ""
                cidr = normalize_cidr(raw_prefix)
                desired[cidr] = raw_scope if raw_scope else default_scope

    elif ext in (".yaml", ".yml"):
        with file_path.open("r", encoding="utf-8") as f:
            data: Any = yaml.safe_load(f)

        if isinstance(data, dict) and "prefixes" in data:
            raw_list = data["prefixes"]
        elif isinstance(data, list):
            raw_list = data
        else:
            raise ValueError("YAML must contain a list or a 'prefixes' key.")

        if not isinstance(raw_list, list):
            raise ValueError("'prefixes' items must be a list.")

        for entry in raw_list:
            if isinstance(entry, str):
                raw_prefix = entry.strip()
                scope = default_scope
            elif isinstance(entry, dict):
                raw_prefix = str(entry.get("prefix") or entry.get("cidr") or "").strip()
                raw_scope = str(entry.get("scope") or "").strip()
                scope = raw_scope if raw_scope else default_scope
            else:
                raise ValueError(f"Unsupported item format in YAML: {entry!r}")

            if not raw_prefix:
                continue
            cidr = normalize_cidr(raw_prefix)
            desired[cidr] = scope
    else:
        raise ValueError(f"Unsupported file extension '{ext}'. Use .csv, .yaml, or .yml.")

    return desired


def build_subnet_dn(tenant: str, l3out: str, ext_epg: str, cidr: str) -> str:
    return f"uni/tn-{tenant}/out-{l3out}/instP-{ext_epg}/extsubnet-[{cidr}]"


def apic_login(session: requests.Session, base_url: str, username: str, password: str) -> None:
    resp = session.post(
        f"{base_url}/api/aaaLogin.json",
        json={"aaaUser": {"attributes": {"name": username, "pwd": password}}},
        timeout=15,
    )
    resp.raise_for_status()
    token = resp.json()["imdata"][0]["aaaLogin"]["attributes"]["token"]
    session.cookies.set("APIC-Cookie", token)


def get_current_subnets(
    session: requests.Session,
    base_url: str,
    tenant: str,
    l3out: str,
    ext_epg: str,
    logger: RunLogger | None = None,
    host_bits_out: list[dict[str, str]] | None = None,
) -> dict[str, tuple[str, str]]:
    """Return a dict {normalized_cidr: (dn, scope)} for current l3extSubnet objects in APIC."""
    parent_dn = f"uni/tn-{tenant}/out-{l3out}/instP-{ext_epg}"
    url = f"{base_url}/api/node/mo/{parent_dn}.json?query-target=children&target-subtree-class=l3extSubnet"

    resp = session.get(url, timeout=15)
    resp.raise_for_status()
    imdata = resp.json().get("imdata", [])

    current: dict[str, tuple[str, str]] = {}
    host_bits_entries: list[dict[str, str]] = []
    for item in imdata:
        attrs = item.get("l3extSubnet", {}).get("attributes", {})
        raw_ip = attrs.get("ip", "")
        dn = attrs.get("dn", "")
        scope = attrs.get("scope", "")
        if raw_ip and dn:
            try:
                cidr = normalize_cidr(raw_ip)
            except ValueError as exc:
                if "has host bits set" in str(exc):
                    net = ipaddress.ip_network(raw_ip, strict=False)
                    host_bits_entries.append(
                        {
                            "ip": raw_ip,
                            "canonical": f"{net.network_address}/{net.prefixlen}",
                            "scope": scope,
                            "dn": dn,
                        }
                    )
                    continue
                raise
            current[cidr] = (dn, scope)

    if host_bits_entries:
        if host_bits_out is not None:
            host_bits_out.extend(host_bits_entries)
        lines = [f"[HOST-BITS] Found {len(host_bits_entries)} l3extSubnet entries with host bits set:"]
        for entry in host_bits_entries:
            lines.append(
                f"  ! ip={entry['ip']} -> canonical={entry['canonical']} "
                f"scope={entry['scope'] or '-'} dn={entry['dn']}"
            )
        block = "\n".join(lines)
        if logger:
            logger.log_block(block)
        else:
            print(block)

    return current


def format_subnets_table(
    current: dict[str, tuple[str, str]],
    tenant: str,
    l3out: str,
    ext_epg: str,
) -> str:
    """Format current l3extSubnet prefixes in the External EPG as an ASCII table."""
    title = f"Current l3extSubnet prefixes in APIC ({tenant}/{l3out}/{ext_epg}) — total: {len(current)}"
    if not current:
        return f"{title}\n(no prefixes configured)"

    rows: list[tuple[str, str, str, str]] = []
    for idx, (cidr, (dn, scope)) in enumerate(sorted(current.items()), start=1):
        rows.append((str(idx), cidr, scope or "-", dn))

    col_idx = max(len("#"), *(len(r[0]) for r in rows))
    col_cidr = max(len("Prefix (CIDR)"), *(len(r[1]) for r in rows))
    col_scope = max(len("Scope"), *(len(r[2]) for r in rows))
    col_dn = max(len("DN"), *(len(r[3]) for r in rows))

    sep = f"+-{'-' * col_idx}-+-{'-' * col_cidr}-+-{'-' * col_scope}-+-{'-' * col_dn}-+"
    header = (
        f"| {'#'.rjust(col_idx)} | {'Prefix (CIDR)'.ljust(col_cidr)} "
        f"| {'Scope'.ljust(col_scope)} | {'DN'.ljust(col_dn)} |"
    )

    lines = [title, sep, header, sep]
    for idx_s, cidr_s, scope_s, dn_s in rows:
        lines.append(
            f"| {idx_s.rjust(col_idx)} | {cidr_s.ljust(col_cidr)} "
            f"| {scope_s.ljust(col_scope)} | {dn_s.ljust(col_dn)} |"
        )
    lines.append(sep)
    return "\n".join(lines)


def export_subnets_to_csv(
    current: dict[str, tuple[str, str]],
    csv_path: Path,
    logger: RunLogger,
) -> None:
    """Export current l3extSubnet prefixes to a CSV file."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["prefix", "scope", "dn"])
        for cidr, (dn, scope) in sorted(current.items()):
            writer.writerow([cidr, scope, dn])
    logger.log(f"[EXPORT-CSV] Exported {len(current)} prefixes to {csv_path}")


def export_subnets_to_yaml(
    current: dict[str, tuple[str, str]],
    yaml_path: Path,
    logger: RunLogger,
) -> None:
    """Export current l3extSubnet prefixes to a YAML file."""
    yaml_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "prefixes": [
            {"prefix": cidr, "scope": scope, "dn": dn}
            for cidr, (dn, scope) in sorted(current.items())
        ]
    }
    with yaml_path.open("w", encoding="utf-8") as f:
        yaml.safe_dump(payload, f, sort_keys=False, allow_unicode=True)
    logger.log(f"[EXPORT-YAML] Exported {len(current)} prefixes to {yaml_path}")


def query_faults_under_dn(session: requests.Session, base_url: str, dn: str) -> list[dict[str, str]]:
    url = f"{base_url}/api/node/mo/{dn}.json?query-target=subtree&target-subtree-class=faultInst"
    resp = session.get(url, timeout=15)
    resp.raise_for_status()
    imdata = resp.json().get("imdata", [])

    faults: list[dict[str, str]] = []
    for item in imdata:
        attrs = item.get("faultInst", {}).get("attributes", {})
        if attrs:
            faults.append(
                {
                    "code": attrs.get("code", ""),
                    "severity": attrs.get("severity", ""),
                    "cause": attrs.get("cause", ""),
                    "dn": attrs.get("dn", ""),
                    "descr": attrs.get("descr", ""),
                }
            )
    return faults


def check_post_change_faults(
    session: requests.Session,
    base_url: str,
    tenant: str,
    l3out: str,
    ext_epg: str,
    wait_seconds: float,
    logger: RunLogger,
) -> list[dict[str, str]]:
    if wait_seconds > 0:
        logger.log(f"Waiting {wait_seconds}s before checking faultInst in APIC...")
        time.sleep(wait_seconds)

    epg_dn = f"uni/tn-{tenant}/out-{l3out}/instP-{ext_epg}"
    l3out_dn = f"uni/tn-{tenant}/out-{l3out}"

    epg_faults = query_faults_under_dn(session, base_url, epg_dn)
    l3out_faults = query_faults_under_dn(session, base_url, l3out_dn)

    by_dn: dict[str, dict[str, str]] = {}
    for f in epg_faults + l3out_faults:
        key = f["dn"] or f"{f['code']}:{f['descr']}"
        by_dn[key] = f

    faults = list(by_dn.values())
    if not faults:
        logger.log("[FAULT-CHECK] No active faultInst found under External EPG or L3Out.")
    else:
        logger.log(f"[FAULT-CHECK] Found {len(faults)} faultInst:")
        for f in faults:
            logger.log(
                f"  ! code={f['code']} severity={f['severity']} cause={f['cause']} dn={f['dn']} descr={f['descr']}"
            )
    return faults


def upsert_subnet(
    session: requests.Session,
    base_url: str,
    tenant: str,
    l3out: str,
    ext_epg: str,
    cidr: str,
    scope: str,
    dry_run: bool,
    logger: RunLogger,
    old_scope: str | None = None,
) -> None:
    dn = build_subnet_dn(tenant, l3out, ext_epg, cidr)
    url = f"{base_url}/api/node/mo/{dn}.json"
    payload = {
        "l3extSubnet": {
            "attributes": {
                "dn": dn,
                "ip": cidr,
                "scope": scope,
            }
        }
    }

    if dry_run:
        if old_scope is not None:
            logger.log(f"[DRY-RUN] POST {url} -> ip={cidr}, scope: {old_scope or '-'} -> {scope}")
        else:
            logger.log(f"[DRY-RUN] POST {url} -> ip={cidr}, scope={scope}")
        return

    resp = session.post(url, json=payload, timeout=15)
    if resp.status_code >= 400:
        raise RuntimeError(f"POST error for {cidr}: HTTP {resp.status_code} -> {resp.text}")
    if old_scope is not None:
        logger.log(f"[UPDATED] {cidr} (scope: {old_scope or '-'} -> {scope})")
    else:
        logger.log(f"[APPLIED] {cidr} (scope={scope})")


def delete_subnet(
    session: requests.Session,
    base_url: str,
    cidr: str,
    dn: str,
    dry_run: bool,
    logger: RunLogger,
) -> None:
    url = f"{base_url}/api/node/mo/{dn}.json"

    if dry_run:
        logger.log(f"[DRY-RUN] DELETE {url} (prefix={cidr})")
        return

    resp = session.delete(url, timeout=15)
    if resp.status_code >= 400:
        raise RuntimeError(f"DELETE error for {cidr} ({dn}): HTTP {resp.status_code} -> {resp.text}")
    logger.log(f"[DELETED] {cidr} ({dn})")


def confirm_deletion(lines_to_display: list[str], header: str, logger: RunLogger) -> bool:
    logger.log(f"\n{header}")
    for line in lines_to_display:
        logger.log(line)

    if not sys.stdin.isatty():
        logger.log("Deletion aborted: --yes flag is required in non-interactive mode.")
        return False

    answer = input("Confirm deletion from APIC? Type 'yes' to continue: ").strip().lower()
    if answer in ("yes", "y"):
        logger.log("Deletion confirmed by user.")
        return True

    logger.log("Deletion cancelled by user.")
    return False


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Inspect and sync Cisco ACI l3extSubnet prefixes with fault checks and logging."
    )
    parser.add_argument("-f", "--file", type=Path, help="Path to CSV, YAML, or YML file (required unless --list-only is set).")
    parser.add_argument("-l", "--list-only", action="store_true", help="Only fetch and print a table of current subnets from APIC.")
    parser.add_argument("--export-csv", type=Path, help="Export current l3extSubnet prefixes from APIC to a CSV file.")
    parser.add_argument("--export-yaml", type=Path, help="Export current l3extSubnet prefixes from APIC to a YAML file.")
    parser.add_argument("--dry-run", action="store_true", help="Show diff and planned requests without modifying APIC.")
    parser.add_argument("--prune", action="store_true", help="Delete prefixes from APIC that are not present in the file.")
    parser.add_argument("--prune-host-bits", action="store_true", help="Delete l3extSubnet entries in APIC that have host bits set.")
    parser.add_argument("-y", "--yes", action="store_true", help="Confirm deletion with --prune or --prune-host-bits without interactive prompt.")
    parser.add_argument("--scope", default=DEFAULT_SCOPE, help=f"Default scope (default: {DEFAULT_SCOPE}).")
    parser.add_argument("--log-file", type=Path, default=Path(DEFAULT_LOG_FILE), help=f"Path to report log file (default: {DEFAULT_LOG_FILE}).")
    parser.add_argument("--no-log-file", action="store_true", help="Do not write report to a log file.")
    parser.add_argument("--fault-wait", type=float, default=2.0, help="Wait time in seconds before checking faultInst after changes (default: 2.0).")
    parser.add_argument("--fail-on-fault", action="store_true", help="Exit with status 1 if any faultInst is detected after changes.")
    parser.add_argument("--no-proxy", action="store_true", help="Bypass system and environment proxy settings when connecting to APIC.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    log_path = None if args.no_log_file else args.log_file
    logger = RunLogger(log_path)

    exit_code = 0
    try:
        if not args.list_only and not args.file and not args.prune_host_bits:
            logger.log("Error: specify -f/--file, --list-only, or --prune-host-bits.")
            exit_code = 1
            return

        if not APIC_PASS:
            logger.log("Error: set APIC_PASS in the environment.")
            exit_code = 1
            return

        desired: dict[str, str] = {}
        if not args.list_only and args.file:
            desired = load_desired_prefixes(args.file, args.scope)

        logger.log(
            f"Start: host={APIC_HOST}, tenant={TENANT}, l3out={L3OUT}, ext_epg={EXT_EPG}, "
            f"list_only={args.list_only}, export_csv={args.export_csv}, export_yaml={args.export_yaml}, "
            f"file={args.file}, dry_run={args.dry_run}, prune={args.prune}, "
            f"prune_host_bits={args.prune_host_bits}, no_proxy={args.no_proxy}"
        )

        with requests.Session() as session:
            session.verify = False
            if args.no_proxy:
                session.trust_env = False
            apic_login(session, APIC_HOST, APIC_USER, APIC_PASS)
            host_bits_entries: list[dict[str, str]] = []
            current = get_current_subnets(
                session,
                APIC_HOST,
                TENANT,
                L3OUT,
                EXT_EPG,
                logger=logger,
                host_bits_out=host_bits_entries,
            )

            table_text = format_subnets_table(current, TENANT, L3OUT, EXT_EPG)
            logger.log_block(table_text)

            if args.export_csv:
                export_subnets_to_csv(current, args.export_csv, logger)

            if args.export_yaml:
                export_subnets_to_yaml(current, args.export_yaml, logger)

            if args.list_only:
                logger.log("--list-only mode: no changes applied.")
                return

            to_add: list[tuple[str, str]] = []
            to_update: list[tuple[str, str, str]] = []
            to_delete: list[tuple[str, str, str]] = []

            if args.file:
                for cidr, scope in desired.items():
                    if cidr not in current:
                        to_add.append((cidr, scope))
                    else:
                        _, cur_scope = current[cidr]
                        if cur_scope != scope:
                            to_update.append((cidr, cur_scope, scope))

                to_delete = [
                    (cidr, dn, cur_scope)
                    for cidr, (dn, cur_scope) in current.items()
                    if cidr not in desired
                ]

                logger.log(
                    f"Diff summary: +{len(to_add)} to add, ~{len(to_update)} to update, -{len(to_delete)} extra in APIC."
                )

                for cidr, scope in to_add:
                    logger.log(f"  + {cidr} (scope={scope})")
                for cidr, old_s, new_s in to_update:
                    logger.log(f"  ~ {cidr} (scope: {old_s} -> {new_s})")
                for cidr, _, cur_s in to_delete:
                    tag = "will be deleted (--prune)" if args.prune else "skipped (--prune required)"
                    logger.log(f"  - {cidr} (scope={cur_s}) [{tag}]")

            mutations_performed = False

            for cidr, scope in to_add:
                upsert_subnet(session, APIC_HOST, TENANT, L3OUT, EXT_EPG, cidr, scope, args.dry_run, logger)
                if not args.dry_run:
                    mutations_performed = True

            for cidr, old_s, new_s in to_update:
                upsert_subnet(session, APIC_HOST, TENANT, L3OUT, EXT_EPG, cidr, new_s, args.dry_run, logger, old_scope=old_s)
                if not args.dry_run:
                    mutations_performed = True

            deleted_count = 0
            if args.prune and to_delete:
                prune_lines = [f"  - {cidr} (scope={cur_scope})" for cidr, _, cur_scope in to_delete]
                prune_header = f"Warning: the following prefixes will be deleted ({len(to_delete)}):"
                if args.dry_run or args.yes or confirm_deletion(prune_lines, prune_header, logger):
                    for cidr, dn, _ in to_delete:
                        delete_subnet(session, APIC_HOST, cidr, dn, args.dry_run, logger)
                        if not args.dry_run:
                            mutations_performed = True
                            deleted_count += 1

            deleted_host_bits_count = 0
            if args.prune_host_bits:
                if host_bits_entries:
                    hb_lines = [
                        f"  - {entry['ip']} (canonical={entry['canonical']}, scope={entry['scope'] or '-'})"
                        for entry in host_bits_entries
                    ]
                    hb_header = (
                        f"Warning: the following l3extSubnet entries with host bits set will be deleted "
                        f"({len(host_bits_entries)}):"
                    )
                    if args.dry_run or args.yes or confirm_deletion(hb_lines, hb_header, logger):
                        for entry in host_bits_entries:
                            label = f"{entry['ip']} (canonical={entry['canonical']})"
                            delete_subnet(session, APIC_HOST, label, entry["dn"], args.dry_run, logger)
                            if not args.dry_run:
                                mutations_performed = True
                                deleted_host_bits_count += 1
                else:
                    logger.log("[HOST-BITS] No l3extSubnet entries with host bits set to delete.")

            faults: list[dict[str, str]] = []
            if not args.dry_run and mutations_performed:
                faults = check_post_change_faults(
                    session=session,
                    base_url=APIC_HOST,
                    tenant=TENANT,
                    l3out=L3OUT,
                    ext_epg=EXT_EPG,
                    wait_seconds=args.fault_wait,
                    logger=logger,
                )
                if args.fail_on_fault and faults:
                    logger.log("Exiting with error: --fail-on-fault is set and faultInst entries were found.")
                    exit_code = 1
            elif args.dry_run:
                logger.log("[FAULT-CHECK] Skipped in --dry-run mode.")
            else:
                logger.log("[FAULT-CHECK] No changes applied to APIC — faultInst check not needed.")

            logger.log(
                f"Report finished: added={len(to_add) if not args.dry_run else 0}, "
                f"updated={len(to_update) if not args.dry_run else 0}, "
                f"deleted={deleted_count}, deleted_host_bits={deleted_host_bits_count}, "
                f"faults_found={len(faults)}, status={'FAIL' if exit_code else 'OK'}"
            )

    except Exception as exc:
        logger.log(f"[ERROR] {type(exc).__name__}: {exc}")
        exit_code = 1
    finally:
        logger.flush()
        if exit_code:
            sys.exit(exit_code)


if __name__ == "__main__":
    main()