#!/usr/bin/env python3
"""Safely inspect, patch, and restore macOS iPhone Mirroring eligibility."""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
import plistlib
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path


TARGET = Path("/private/var/db/os_eligibility/eligibility.plist")
APP = Path("/System/Applications/iPhone Mirroring.app")
DOMAIN = "OS_ELIGIBILITY_DOMAIN_IRON"
ANSWER = "os_eligibility_answer_t"
STATUS = "status"
COUNTRY_BILLING = "OS_ELIGIBILITY_INPUT_COUNTRY_BILLING"
COUNTRY_LOCATION = "OS_ELIGIBILITY_INPUT_COUNTRY_LOCATION"
PATCH_VALUES = {
    ANSWER: 4,
    COUNTRY_BILLING: 3,
    COUNTRY_LOCATION: 3,
}
IMMUTABLE_FLAG = stat.UF_IMMUTABLE
BACKUP_DIR = Path(
    os.environ.get(
        "IPHONE_MIRRORING_BACKUP_DIR",
        str(Path(__file__).resolve().parent / "backups"),
    )
)
LOCK_PATH = Path("/tmp/iphone-mirroring-eligibility-tool.lock")


class ToolError(RuntimeError):
    pass


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def require_root() -> None:
    if os.geteuid() != 0:
        raise ToolError("This command needs root access. Re-run it with sudo.")


def read_plist(path: Path) -> tuple[bytes, dict]:
    try:
        raw = path.read_bytes()
    except PermissionError as exc:
        access_app = os.environ.get(
            "IPHONE_MIRRORING_ACCESS_APP",
            "the terminal or launcher running this tool",
        )
        raise ToolError(
            f"Cannot read {path}. Grant Full Disk Access to {access_app}, then retry."
        ) from exc
    try:
        parsed = plistlib.loads(raw)
    except Exception as exc:
        raise ToolError(f"{path} is not a valid plist: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ToolError(f"{path} does not contain a plist dictionary.")
    return raw, parsed


def iron_values(plist: dict) -> dict[str, object]:
    domain = plist.get(DOMAIN)
    if not isinstance(domain, dict):
        raise ToolError(f"Missing or invalid {DOMAIN} dictionary; refusing to continue.")
    status_values = domain.get(STATUS)
    if not isinstance(status_values, dict):
        raise ToolError(f"Missing or invalid {DOMAIN}.{STATUS}; refusing to continue.")
    missing = [
        key
        for key, container in (
            (ANSWER, domain),
            (COUNTRY_BILLING, status_values),
            (COUNTRY_LOCATION, status_values),
        )
        if key not in container
    ]
    if missing:
        raise ToolError(f"Missing expected keys: {', '.join(missing)}; refusing to continue.")
    return {
        ANSWER: domain[ANSWER],
        COUNTRY_BILLING: status_values[COUNTRY_BILLING],
        COUNTRY_LOCATION: status_values[COUNTRY_LOCATION],
    }


def metadata(path: Path) -> dict[str, object]:
    info = path.stat()
    xattrs: dict[str, str] = {}
    names = subprocess.run(
        ["/usr/bin/xattr", str(path)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    for name in names:
        xattrs[name] = subprocess.run(
            ["/usr/bin/xattr", "-px", name, str(path)],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.replace(" ", "").replace("\n", "")
    return {
        "uid": info.st_uid,
        "gid": info.st_gid,
        "mode": stat.S_IMODE(info.st_mode),
        "flags": info.st_flags,
        "xattrs_hex": xattrs,
    }


def create_backup(raw: bytes) -> Path:
    source_metadata = metadata(TARGET)
    BACKUP_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp = dt.datetime.now().astimezone().strftime("%Y%m%dT%H%M%S%z")
    destination = BACKUP_DIR / f"eligibility-{stamp}.plist"
    suffix = 1
    while destination.exists():
        destination = BACKUP_DIR / f"eligibility-{stamp}-{suffix}.plist"
        suffix += 1
    destination.write_bytes(raw)
    os.chmod(destination, 0o600)
    manifest = {
        "created_at": dt.datetime.now().astimezone().isoformat(),
        "source": str(TARGET),
        "sha256": sha256(raw),
        "size": len(raw),
        "metadata": source_metadata,
    }
    manifest_path = destination.with_suffix(".json")
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    os.chmod(manifest_path, 0o600)
    if destination.read_bytes() != raw:
        raise ToolError("Backup verification failed; target was not changed.")
    return destination


def manifest_for(backup: Path) -> dict:
    manifest_path = backup.with_suffix(".json")
    if not manifest_path.is_file():
        raise ToolError(f"Backup manifest not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    raw = backup.read_bytes()
    if manifest.get("source") != str(TARGET):
        raise ToolError("Backup manifest has an unexpected source path.")
    if manifest.get("sha256") != sha256(raw) or manifest.get("size") != len(raw):
        raise ToolError("Backup checksum or size verification failed.")
    plistlib.loads(raw)
    return manifest


def atomic_replace(raw: bytes, original_metadata: dict[str, object]) -> None:
    plistlib.loads(raw)
    fd, temporary_name = tempfile.mkstemp(prefix=".eligibility.", dir=TARGET.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(raw)
            file.flush()
            os.fsync(file.fileno())
        os.chown(temporary, int(original_metadata["uid"]), int(original_metadata["gid"]))
        os.chmod(temporary, int(original_metadata["mode"]))
        for name, value in dict(original_metadata.get("xattrs_hex", {})).items():
            subprocess.run(
                ["/usr/bin/xattr", "-wx", name, value, str(temporary)],
                check=True,
                capture_output=True,
                text=True,
            )
        os.replace(temporary, TARGET)
        os.chflags(TARGET, int(original_metadata.get("flags", 0)))
        directory_fd = os.open(TARGET.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        temporary.unlink(missing_ok=True)


def print_status(
    plist: dict,
    raw: bytes,
    *,
    label: Path = TARGET,
    flags: int | None = None,
) -> None:
    print(f"Target: {label}")
    print(f"SHA-256: {sha256(raw)}")
    if flags is None:
        flags = label.stat().st_flags
    print(f"Immutable lock: {'enabled' if flags & IMMUTABLE_FLAG else 'disabled'}")
    for key, value in iron_values(plist).items():
        print(f"{key}: {value!r}")


def confirm(expected: str, assume_yes: bool) -> None:
    if assume_yes:
        return
    response = input(f"Type {expected} to continue: ").strip()
    if response != expected:
        raise ToolError("Cancelled; no changes were made.")


def patched_bytes(plist: dict) -> bytes:
    domain = plist[DOMAIN]
    domain[ANSWER] = PATCH_VALUES[ANSWER]
    domain[STATUS][COUNTRY_BILLING] = PATCH_VALUES[COUNTRY_BILLING]
    domain[STATUS][COUNTRY_LOCATION] = PATCH_VALUES[COUNTRY_LOCATION]
    return plistlib.dumps(plist, fmt=plistlib.FMT_BINARY, sort_keys=False)


def restore_exact(raw: bytes, source_metadata: dict[str, object]) -> None:
    current_flags = TARGET.stat().st_flags
    if current_flags & IMMUTABLE_FLAG:
        os.chflags(TARGET, current_flags & ~IMMUTABLE_FLAG)
    atomic_replace(raw, source_metadata)
    restored_raw, _ = read_plist(TARGET)
    if restored_raw != raw:
        raise ToolError("Exact restoration validation failed.")


class LaunchEnvironment:
    def app_exists(self) -> bool:
        return APP.is_dir()

    def console_user(self) -> str:
        console_user = os.environ.get("SUDO_USER")
        if not console_user or console_user == "root":
            console_user = subprocess.run(
                ["/usr/bin/stat", "-f", "%Su", "/dev/console"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
        if not console_user or console_user in {"root", "loginwindow"}:
            raise ToolError("Could not identify the logged-in macOS user.")
        return console_user

    def read_target(self) -> tuple[bytes, dict]:
        return read_plist(TARGET)

    def target_metadata(self) -> dict[str, object]:
        return metadata(TARGET)

    def create_backup(self, raw: bytes) -> Path:
        return create_backup(raw)

    def write_patched(self, plist: dict, source_metadata: dict[str, object]) -> None:
        atomic_replace(patched_bytes(plist), source_metadata)

    def enable_immutable_lock(self) -> None:
        os.chflags(TARGET, TARGET.stat().st_flags | IMMUTABLE_FLAG)

    def open_app(self, console_user: str) -> None:
        subprocess.run(
            ["/usr/bin/sudo", "-u", console_user, "/usr/bin/open", str(APP)],
            check=True,
        )

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def restore(self, raw: bytes, source_metadata: dict[str, object]) -> None:
        restore_exact(raw, source_metadata)


def run_temporary_launch(
    hold_seconds: float,
    *,
    assume_yes: bool,
    env: LaunchEnvironment | None = None,
) -> None:
    if env is None:
        env = LaunchEnvironment()
    if not 1.0 <= hold_seconds <= 30.0:
        raise ToolError("--hold-seconds must be between 1 and 30.")
    if not env.app_exists():
        raise ToolError(f"iPhone Mirroring app not found: {APP}")
    console_user = env.console_user()

    original_raw, plist = env.read_target()
    before = iron_values(plist)
    if before == PATCH_VALUES:
        raise ToolError("Target is already patched; restore the original before launch.")
    confirm("LAUNCH", assume_yes)
    source_metadata = env.target_metadata()
    backup = env.create_backup(original_raw)
    changed = False
    try:
        env.write_patched(plist, source_metadata)
        changed = True
        env.enable_immutable_lock()
        patched_raw, patched_plist = env.read_target()
        if iron_values(patched_plist) != PATCH_VALUES:
            raise ToolError("Launch patch validation failed.")
        print(f"Temporary patch validated: {sha256(patched_raw)}")
        env.open_app(console_user)
        env.sleep(hold_seconds)
    finally:
        if changed:
            env.restore(original_raw, source_metadata)

    print(f"Original restored and unlocked: {sha256(original_raw)}")
    print(f"Safety backup: {backup}")
    print("iPhone Mirroring can remain open; no system modification remains.")


def command_status(_: argparse.Namespace) -> None:
    require_root()
    raw, plist = read_plist(TARGET)
    print_status(plist, raw)


def command_backup(_: argparse.Namespace) -> None:
    require_root()
    raw, plist = read_plist(TARGET)
    iron_values(plist)
    backup = create_backup(raw)
    print(f"Verified backup: {backup}")
    print(f"SHA-256: {sha256(raw)}")


def command_patch(args: argparse.Namespace) -> None:
    require_root()
    raw, plist = read_plist(TARGET)
    before = iron_values(plist)
    print("Planned changes:")
    for key, new_value in PATCH_VALUES.items():
        print(f"  {key}: {before[key]!r} -> {new_value!r}")
    if before == PATCH_VALUES:
        if args.lock and not TARGET.stat().st_flags & IMMUTABLE_FLAG:
            backup = create_backup(raw)
            os.chflags(TARGET, TARGET.stat().st_flags | IMMUTABLE_FLAG)
            print(f"Already patched; immutable lock enabled. Backup: {backup}")
        else:
            print("Already patched; no file was changed.")
        return
    confirm("PATCH", args.yes)
    backup = create_backup(raw)
    source_metadata = metadata(TARGET)
    patched = patched_bytes(plist)
    atomic_replace(patched, source_metadata)
    if args.lock:
        os.chflags(TARGET, TARGET.stat().st_flags | IMMUTABLE_FLAG)
    written_raw, written_plist = read_plist(TARGET)
    if iron_values(written_plist) != PATCH_VALUES:
        raise ToolError(f"Post-write validation failed. Restore from {backup}")
    print(f"Patched and validated. Backup: {backup}")
    print(f"Immutable lock: {'enabled' if args.lock else 'disabled'}")
    print(f"New SHA-256: {sha256(written_raw)}")


def command_restore(args: argparse.Namespace) -> None:
    require_root()
    backup = args.backup.expanduser().resolve()
    if not backup.is_file():
        raise ToolError(f"Backup not found: {backup}")
    manifest = manifest_for(backup)
    current_raw, current_plist = read_plist(TARGET)
    backup_raw, backup_plist = read_plist(backup)
    print("Current values:")
    print_status(current_plist, current_raw)
    print("Backup values:")
    print_status(
        backup_plist,
        backup_raw,
        label=backup,
        flags=int(manifest["metadata"].get("flags", 0)),
    )
    confirm("RESTORE", args.yes)
    pre_restore = create_backup(current_raw)
    restore_exact(backup_raw, manifest["metadata"])
    restored_raw, _ = read_plist(TARGET)
    if sha256(restored_raw) != manifest["sha256"]:
        raise ToolError(f"Restore validation failed. Pre-restore backup: {pre_restore}")
    print(f"Restored and checksum-verified from: {backup}")
    print(f"Pre-restore safety backup: {pre_restore}")


def command_unlock(args: argparse.Namespace) -> None:
    require_root()
    flags = TARGET.stat().st_flags
    if not flags & IMMUTABLE_FLAG:
        print("Immutable lock is already disabled; no change was made.")
        return
    confirm("UNLOCK", args.yes)
    os.chflags(TARGET, flags & ~IMMUTABLE_FLAG)
    if TARGET.stat().st_flags & IMMUTABLE_FLAG:
        raise ToolError("Failed to remove immutable lock.")
    print("Immutable lock disabled. Plist contents were not changed.")


def command_launch(args: argparse.Namespace) -> None:
    require_root()
    run_temporary_launch(args.hold_seconds, assume_yes=args.yes)


def command_backups(_: argparse.Namespace) -> None:
    require_root()
    backups = sorted(BACKUP_DIR.glob("eligibility-*.plist")) if BACKUP_DIR.exists() else []
    if not backups:
        print("No backups found.")
        return
    for backup in backups:
        try:
            manifest = manifest_for(backup)
            print(f"{backup}  {manifest['sha256']}  verified")
        except Exception as exc:
            print(f"{backup}  INVALID: {exc}")


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    commands = result.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="show the three relevant eligibility values").set_defaults(func=command_status)
    commands.add_parser("backup", help="create and verify an unchanged backup").set_defaults(func=command_backup)
    patch = commands.add_parser("patch", help="back up, patch once, and validate")
    patch.add_argument("--yes", action="store_true", help="skip the PATCH confirmation")
    patch.add_argument(
        "--lock",
        action="store_true",
        help="set the reversible user-immutable flag after patching",
    )
    patch.set_defaults(func=command_patch)
    restore = commands.add_parser("restore", help="restore and verify a named backup")
    restore.add_argument("backup", type=Path)
    restore.add_argument("--yes", action="store_true", help="skip the RESTORE confirmation")
    restore.set_defaults(func=command_restore)
    unlock = commands.add_parser("unlock", help="remove only the immutable flag")
    unlock.add_argument("--yes", action="store_true", help="skip the UNLOCK confirmation")
    unlock.set_defaults(func=command_unlock)
    launch = commands.add_parser(
        "launch",
        help="temporarily patch, launch Mirroring, then restore automatically",
    )
    launch.add_argument(
        "--hold-seconds",
        type=float,
        default=3.0,
        help="seconds to keep the launch patch active (default: 3)",
    )
    launch.add_argument("--yes", action="store_true", help="skip the LAUNCH confirmation")
    launch.set_defaults(func=command_launch)
    commands.add_parser("backups", help="list and checksum-verify local backups").set_defaults(func=command_backups)
    return result


def main() -> int:
    args = parser().parse_args()
    try:
        if args.command == "backups":
            args.func(args)
            return 0
        LOCK_PATH.touch(mode=0o600, exist_ok=True)
        with LOCK_PATH.open("r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            args.func(args)
    except (ToolError, PermissionError, OSError, plistlib.InvalidFileException) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
