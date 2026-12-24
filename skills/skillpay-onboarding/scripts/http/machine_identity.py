#!/usr/bin/env python3
"""Resolve a persistent device ID, with fallbacks for restricted hosts.

This is a local environment correlation signal, not proof of machine ownership.
Existing hardware fingerprints remain unchanged when first saved successfully.
"""

import argparse
import errno
import hashlib
import json
import os
import plistlib
import re
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from workflow_logging import log_event, log_method_entry, safe_reference

VERSION = 1
TOKEN_STORE_VERSION = 1
COMMAND_TIMEOUT = 5
LOCK_TIMEOUT = 25
LINUX_NET_DIR = Path("/sys/class/net")
HEX_32 = re.compile(r"[0-9a-fA-F]{32}\Z")
HEX_12 = re.compile(r"[0-9a-fA-F]{12}\Z")


class IdentityError(Exception):
    def __init__(self, message, code="DEVICE_IDENTITY_UNAVAILABLE"):
        super().__init__(message)
        self.code = code


def identity_failure(source, exc):
    # Never log command output, raw system IDs, MAC addresses or exception text.
    cause = exc.__cause__
    log_event("device_identity_source_failed", level=30, source=source,
              error_code=getattr(exc, "code", "DEVICE_IDENTITY_UNAVAILABLE"),
              error_type=type(exc).__name__,
              cause_type=type(cause).__name__ if cause else None)


def run_command(args):
    try:
        return subprocess.run(args, check=True, capture_output=True,
                              timeout=COMMAND_TIMEOUT).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        log_event("device_identity_command_failed", level=30,
                  command=Path(args[0]).name, error_type=type(exc).__name__,
                  exit_code=getattr(exc, "returncode", None),
                  reason="timeout" if isinstance(exc, subprocess.TimeoutExpired) else "command_failed")
        raise IdentityError("cannot read the required system information") from exc


def normalized_system_id(value):
    value = value.strip()
    if not HEX_32.fullmatch(value.replace("-", "")):
        raise IdentityError("system ID is missing or invalid", "DEVICE_SYSTEM_ID_INVALID")
    result = str(uuid.UUID(value))
    if result == str(uuid.UUID(int=0)):
        raise IdentityError("system ID is empty", "DEVICE_SYSTEM_ID_INVALID")
    return result


def system_id(platform):
    if platform == "darwin":
        try:
            records = plistlib.loads(run_command(
                ["ioreg", "-a", "-r", "-c", "IOPlatformExpertDevice"]
            ))
            for record in records:
                if isinstance(record, dict) and record.get("IOPlatformUUID"):
                    return normalized_system_id(record["IOPlatformUUID"])
            raise IdentityError("system ID is missing", "DEVICE_SYSTEM_ID_UNAVAILABLE")
        except (IdentityError, ValueError, TypeError, plistlib.InvalidFileException) as exc:
            identity_failure("macos_ioreg_plist", exc)
        # Some sandboxes block ioreg's XML output while allowing plain text.
        output = run_command(["ioreg", "-r", "-c", "IOPlatformExpertDevice"]).decode(
            "utf-8", errors="replace")
        match = re.search(r'"IOPlatformUUID"\s*=\s*"([0-9a-fA-F-]+)"', output)
        if match:
            return normalized_system_id(match.group(1))
    elif platform == "linux":
        for path in (Path("/etc/machine-id"), Path("/var/lib/dbus/machine-id")):
            try:
                return normalized_system_id(path.read_text(encoding="ascii"))
            except (OSError, ValueError, UnicodeError, IdentityError):
                continue
    elif platform == "win32":
        import winreg

        access = winreg.KEY_READ | winreg.KEY_WOW64_64KEY
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"SOFTWARE\Microsoft\Cryptography", 0, access) as key:
                value, _ = winreg.QueryValueEx(key, "MachineGuid")
        except OSError as exc:
            raise IdentityError("cannot read Windows MachineGuid") from exc
        return normalized_system_id(value)
    else:
        raise IdentityError("unsupported operating system")
    raise IdentityError("system ID is missing", "DEVICE_SYSTEM_ID_UNAVAILABLE")


def linux_adapters(net_dir=LINUX_NET_DIR):
    adapters = []
    try:
        interfaces = sorted(net_dir.iterdir(), key=lambda path: path.name)
    except OSError as exc:
        raise IdentityError("cannot list network interfaces") from exc
    for interface in interfaces:
        # /device exists for hardware adapters, but not virtual interfaces.
        if not (interface / "device").exists():
            continue
        try:
            if (interface / "type").read_text(encoding="ascii").strip() != "1":
                continue
            assignment = interface / "addr_assign_type"
            if assignment.exists() and assignment.read_text(encoding="ascii").strip() != "0":
                continue
            address = (interface / "address").read_text(encoding="ascii").strip()
        except OSError:
            continue
        adapters.append((interface.name, address))
    return adapters


def macos_adapters():
    output = run_command(["networksetup", "-listallhardwareports"]).decode(
        "utf-8", errors="replace"
    )
    if "AuthorizationCreate() failed" in output:
        log_event("device_identity_command_failed", level=30, command="networksetup",
                  exit_code=0, reason="authorization_failed")
        raise IdentityError("network adapter access denied", "DEVICE_ADAPTER_ACCESS_DENIED")
    adapters = []
    for block in re.split(r"\n\s*\n", output):
        fields = dict(line.split(":", 1) for line in block.splitlines() if ":" in line)
        port = fields.get("Hardware Port", "").strip().lower()
        if not any(kind in port for kind in ("ethernet", "wi-fi", "airport")):
            continue
        name = fields.get("Device", "").strip()
        address = fields.get("Ethernet Address", "").strip()
        if name and address:
            adapters.append((name, address))
    return adapters


def windows_adapters():
    command = (
        "$a = @(Get-NetAdapter -Physical | Select-Object InterfaceIndex, MacAddress); "
        "ConvertTo-Json -InputObject $a -Compress"
    )
    output = run_command(["powershell.exe", "-NoProfile", "-NonInteractive",
                          "-Command", command])
    try:
        records = json.loads(output.decode("utf-8-sig"))
    except (UnicodeError, ValueError) as exc:
        raise IdentityError("cannot parse Windows network adapters") from exc
    if records is None:
        return []
    if isinstance(records, dict):
        records = [records]
    if not isinstance(records, list):
        raise IdentityError("cannot parse Windows network adapters")
    return [(str(record["InterfaceIndex"]), record["MacAddress"])
            for record in records if isinstance(record, dict)
            and record.get("InterfaceIndex") is not None and record.get("MacAddress")]


def adapters(platform):
    if platform == "linux":
        return linux_adapters()
    if platform == "darwin":
        return macos_adapters()
    if platform == "win32":
        return windows_adapters()
    raise IdentityError("unsupported operating system")


def normalized_mac(value):
    address = value.replace(":", "").replace("-", "").strip().lower()
    if not HEX_12.fullmatch(address):
        return None
    first_octet = int(address[:2], 16)
    # Reject zero, multicast and locally assigned (often randomized) addresses.
    if int(address, 16) == 0 or first_octet & 0x03:
        return None
    return address


def selected_macs(found, interface=None):
    if interface is not None:
        found = [(name, mac) for name, mac in found if name == interface]
        if not found:
            raise IdentityError("selected physical network interface was not found")
    macs = sorted({mac for _, address in found if (mac := normalized_mac(address))})
    if not macs:
        raise IdentityError("no stable physical MAC address was found", "DEVICE_ADAPTERS_UNAVAILABLE")
    return macs


def fingerprint(platform, os_id, macs):
    log_method_entry("fingerprint", platform=platform, mac_count=len(macs))
    payload = json.dumps({"version": VERSION, "platform": platform,
                          "system_id": normalized_system_id(os_id),
                          "macs": sorted(set(macs))},
                         sort_keys=True, separators=(",", ":")).encode("ascii")
    digest = hashlib.sha256(b"alipay-cli-machine-fingerprint\x00" + payload).digest()
    value = f"{int.from_bytes(digest[:16], 'big'):039d}"
    log_event("machine_identity_finished", platform=platform, mac_count=len(macs))
    return value


def token_store_path():
    return Path.home() / ".skillpay" / "token.json"


def read_identity_store(path):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise IdentityError("token store must be a regular file", "TOKEN_STORE_INVALID")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"version": TOKEN_STORE_VERSION, "sessions": {}}
    except OSError as exc:
        raise IdentityError("cannot read token store", "TOKEN_STORE_UNAVAILABLE") from exc
    except (ValueError, UnicodeError) as exc:
        raise IdentityError("token store is invalid", "TOKEN_STORE_INVALID") from exc
    if (not isinstance(value, dict) or value.get("version") != TOKEN_STORE_VERSION
            or not isinstance(value.get("sessions"), dict)):
        raise IdentityError("token store is invalid", "TOKEN_STORE_INVALID")
    return value


def saved_device_id(value, environment):
    # Prefer the current environment; an existing ID in the other environment
    # also avoids generating another identity. Tokens themselves never cross envs.
    for name in dict.fromkeys((environment, "prod", "pre")):
        record = value["sessions"].get(name)
        if record is not None and not isinstance(record, dict):
            raise IdentityError("token session is invalid", "TOKEN_STORE_INVALID")
        if not record or record.get("deviceId") in (None, ""):
            continue
        device = record["deviceId"]
        # Preserve existing IDs verbatim, including historical nonnumeric formats.
        if (not isinstance(device, str) or not device.strip() or len(device) > 128
                or any(ord(char) < 32 or ord(char) == 127 for char in device)):
            raise IdentityError("stored device ID is invalid", "TOKEN_STORE_INVALID")
        return device
    return None


@contextmanager
def token_store_lock(path):
    """OS locks release on process exit; the lock file is never removed."""
    if path.parent.is_symlink():
        raise IdentityError("token directory must not be a symlink", "TOKEN_STORE_INVALID")
    fd = None
    locked = False
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        lock_path = path.with_suffix(".lock")
        if lock_path.is_symlink():
            raise IdentityError("token lock must not be a symlink", "TOKEN_STORE_INVALID")
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise IdentityError("token lock must be a regular file", "TOKEN_STORE_INVALID")
        # Windows byte-range locks require at least one byte in the file.
        if os.fstat(fd).st_size == 0:
            os.write(fd, b"0")
        if os.name == "nt":
            import msvcrt
            def acquire():
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            def release():
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            def acquire():
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            def release():
                fcntl.flock(fd, fcntl.LOCK_UN)
        deadline = time.monotonic() + LOCK_TIMEOUT
        while True:
            try:
                acquire()
                locked = True
                break
            except OSError as exc:
                if exc.errno not in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
                    raise
                if time.monotonic() >= deadline:
                    raise IdentityError("token store lock unavailable", "TOKEN_STORE_BUSY") from exc
                time.sleep(0.05)
        yield
    except OSError as exc:
        raise IdentityError("cannot persist token store", "TOKEN_STORE_UNAVAILABLE") from exc
    finally:
        if fd is not None:
            try:
                if locked:
                    release()
            finally:
                os.close(fd)


def save_identity_store(path, value):
    temporary = None
    try:
        fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".token-", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(value, output, separators=(",", ":"))
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    except OSError as exc:
        raise IdentityError("cannot persist token store", "TOKEN_STORE_UNAVAILABLE") from exc
    finally:
        if temporary is not None:
            Path(temporary).unlink(missing_ok=True)


def generate_device_identity(platform):
    try:
        macs = selected_macs(adapters(platform))
    except (IdentityError, OSError, ValueError) as exc:
        identity_failure("physical_adapters", exc)
        macs = []
    try:
        os_id = system_id(platform)
    except (IdentityError, OSError, ValueError, plistlib.InvalidFileException) as exc:
        identity_failure("system_id", exc)
        os_id = None
    if os_id is not None and macs:
        value, source = fingerprint(platform, os_id, macs), "hardware"
    elif os_id is not None:
        # Domain separation keeps fallback identities distinct from v1 fingerprints.
        payload = (platform + "\0" + os_id).encode("ascii")
        digest = hashlib.sha256(b"skillpay-system-device-v1\0" + payload).digest()
        value, source = f"{int.from_bytes(digest[:16], 'big'):039d}", "system"
    else:
        value, source = f"{uuid.uuid4().int:039d}", "random"
    return {"deviceId": value, "source": source,
            "platform": platform, "mac_count": len(macs)}


def _resolve_device_identity(platform=None, interface=None, *, environment="prod", token_path=None):
    resolved_platform = platform or sys.platform
    if interface is not None:
        # Explicit interface selection remains a read-only hardware diagnostic.
        macs = selected_macs(adapters(resolved_platform), interface)
        return fingerprint(resolved_platform, system_id(resolved_platform), macs), len(macs)
    path = Path(token_path) if token_path is not None else token_store_path()
    try:
        store = read_identity_store(path)
        device = saved_device_id(store, environment)
        source, mac_count = "token_store", 0
        cached = device is not None
        if device is None:
            with token_store_lock(path):
                store = read_identity_store(path)
                device = saved_device_id(store, environment)
                cached = device is not None
                if device is None:
                    identity = generate_device_identity(resolved_platform)
                    device, source, mac_count = identity["deviceId"], identity["source"], identity["mac_count"]
                    # A pending login needs a stable ID too. Do not invent a token
                    # or bind credentials lacking a device ID to the new identity.
                    store["sessions"][environment] = {"deviceId": device}
                    save_identity_store(path, store)
        log_event("device_identity_resolved", source=source, cached=cached,
                  environment=environment, platform=resolved_platform, mac_count=mac_count,
                  device_ref=safe_reference(device))
        return device, mac_count
    except IdentityError as exc:
        identity_failure("token_store", exc)
        raise


def resolve_device_id(platform=None, interface=None, *, environment="prod", token_path=None):
    """Reuse token.json's ID or generate and save an ID before the first login."""
    return _resolve_device_identity(platform, interface, environment=environment, token_path=token_path)[0]


def main(argv=None):
    log_method_entry("machine_identity.main")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interface", help="read-only hardware diagnostic using one interface; bypasses token.json")
    parser.add_argument("--json", action="store_true", help="print JSON without raw system identifiers")
    args = parser.parse_args(argv)
    try:
        platform = sys.platform
        value, mac_count = _resolve_device_identity(platform, args.interface)
    except (IdentityError, plistlib.InvalidFileException, ValueError) as exc:
        parser.exit(1, f"machine identity: {exc}\n")
    if args.json:
        print(json.dumps({"version": VERSION, "fingerprint": value,
                          "mac_count": mac_count}, separators=(",", ":")))
    else:
        print(value)


if __name__ == "__main__":
    main()
