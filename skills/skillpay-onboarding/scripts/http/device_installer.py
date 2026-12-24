"""Download and install a platform-validated Skill ZIP package."""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import shutil
import string
import tempfile
import zipfile
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from urllib import error, parse, request

from install_protocol import FulfillmentError
from workflow_logging import (
    log_download_url_encoding,
    log_event,
    log_method_entry,
    safe_reference,
)

RECEIPT = ".alipay-skill-install.json"
TRANSACTION = ".skill-install-transaction.json"
NAME_PATTERN = re.compile(r"^---\s*\n(.*?)\n---(?:\s*\n|$)", re.DOTALL)
WINDOWS_RESERVED = re.compile(
    r"^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)", re.IGNORECASE
)


def _fail(code: str, stage: str = "PACKAGE_VALIDATED") -> None:
    raise FulfillmentError(code, stage)


def _download_url(url: str, *, source: str = "initial", redirect_from: str | None = None,
                  http_status: int | None = None) -> str:
    """Encode the HTTP target, preserving authority, escapes and signed query text.

    This only changes the URL sent over HTTP. Archive contents and installation
    names are independent of the download URL and are never quoted/unquoted here.
    """
    details = {"original_url": url, "source": source, "redirect_from": redirect_from,
                   "http_status": http_status}
    try:
        if not isinstance(url, str):
            _fail("DOWNLOAD_TARGET_INVALID", "FULFILLED")
        parsed = parse.urlsplit(url)
        authority = re.match(r"https?://[^/?#]*", url, flags=re.IGNORECASE)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or authority is None:
            _fail("DOWNLOAD_TARGET_INVALID", "FULFILLED")
        # Match urllib's redirect punctuation policy. In particular, preserve %,
        # +, &, =, repeated parameters, empty delimiters and existing escape case.
        normalized = authority.group() + parse.quote(url[authority.end():], safe=string.punctuation)
    except UnicodeError as exc:
        log_download_url_encoding(**details, error_code="DOWNLOAD_URL_ENCODING_ERROR",
                                  error_type=type(exc).__name__, encoding=getattr(exc, "encoding", None))
        raise FulfillmentError("DOWNLOAD_URL_ENCODING_ERROR", "FULFILLED") from exc
    except ValueError as exc:
        log_download_url_encoding(**details, error_code="DOWNLOAD_TARGET_INVALID",
                                  error_type=type(exc).__name__)
        raise FulfillmentError("DOWNLOAD_TARGET_INVALID", "FULFILLED") from exc
    except FulfillmentError as exc:
        log_download_url_encoding(**details, error_code=exc.code, error_type=type(exc).__name__)
        raise
    log_download_url_encoding(**details, request_url=normalized)
    return normalized


class DownloadRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        newurl = _download_url(newurl, source="redirect", redirect_from=req.full_url,
                               http_status=code)
        if len(getattr(req, "redirect_dict", {})) >= 10:
            _fail("DOWNLOAD_FAILED", "FULFILLED")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(proof: str, destination: Path) -> str:
    """Download the complete fulfillment archive and return its SHA-256."""
    log_method_entry("download", proof_ref=safe_reference(proof), destination=str(destination))
    try:
        download_url = _download_url(proof)
        opener = request.build_opener(DownloadRedirect)
        with opener.open(request.Request(download_url, method="GET"), timeout=120) as response:
            if response.status < 200 or response.status >= 300:
                _fail("DOWNLOAD_FAILED", "FULFILLED")
            digest = hashlib.sha256()
            total = 0
            with destination.open("wb") as output:
                while chunk := response.read(1 << 20):
                    total += len(chunk)
                    digest.update(chunk)
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            value = digest.hexdigest()
            log_event("download_finished", bytes=total, archive_ref=safe_reference(value))
            return value
    except FulfillmentError as exc:
        cause = exc.__cause__ or exc
        log_event("download_failed", level=30, proof_ref=safe_reference(proof),
                  error_code=exc.code, error_type=type(cause).__name__,
                  encoding=getattr(cause, "encoding", None))
        raise
    except UnicodeError as exc:
        log_event("download_failed", level=30, proof_ref=safe_reference(proof),
                  error_code="DOWNLOAD_URL_ENCODING_ERROR", error_type=type(exc).__name__,
                  encoding=getattr(exc, "encoding", None))
        raise FulfillmentError("DOWNLOAD_URL_ENCODING_ERROR", "FULFILLED") from exc
    except (OSError, error.URLError) as exc:
        log_event("download_failed", level=30, proof_ref=safe_reference(proof),
                  error_code="DOWNLOAD_FAILED", error_type=type(exc).__name__)
        raise FulfillmentError("DOWNLOAD_FAILED", "FULFILLED") from exc


def _path_exists(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def _remove_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def _cleanup_path(path: Path, purpose: str) -> bool:
    """Best-effort cleanup that cannot overturn an already verified install."""
    if not _path_exists(path):
        return True
    try:
        _remove_path(path)
        return True
    except OSError as exc:
        log_event("install_cleanup_deferred", level=30, purpose=purpose,
                  path_ref=safe_reference(str(path)), error_type=type(exc).__name__,
                  winerror=getattr(exc, "winerror", None), errno=getattr(exc, "errno", None))
        return False


def _mkdir_directory(path: Path, *, parents: bool = False) -> None:
    """Avoid redundant brokered mkdir; accept EEXIST only for a real directory."""
    if path.is_dir():
        return
    try:
        path.mkdir(mode=0o700, parents=parents, exist_ok=True)
    except FileExistsError as exc:
        # Some host filesystem brokers ignore exist_ok, including when another
        # operation creates the directory between our check and mkdir.
        if not path.is_dir():
            raise
        log_event("install_directory_reused_after_mkdir", path_ref=safe_reference(str(path)),
                  errno=exc.errno, winerror=getattr(exc, "winerror", None))


def _ensure_directory(path: Path, root: Path) -> None:
    current = root
    for part in path.relative_to(root).parts:
        current /= part
        if _path_exists(current) and not current.is_dir():
            _remove_path(current)
        _mkdir_directory(current)


def _entry_target(stage: Path, filename: str) -> Path | None:
    """Map an archive name below stage; unsafe extra entries are ignored."""
    normalized = filename.replace("\\", "/")
    relative = PurePosixPath(normalized)
    if (relative.is_absolute() or ".." in relative.parts
            or (relative.parts and re.fullmatch(r"[A-Za-z]:", relative.parts[0]))):
        return None
    parts = [part for part in relative.parts if part not in {"", "."}]
    if not parts:
        return stage
    target = stage.joinpath(*parts)
    try:
        target.resolve(strict=False).relative_to(stage.resolve())
    except (OSError, ValueError):
        return None
    return target


def _extract(archive_path: Path, stage: Path) -> None:
    """Extract every usable entry without imposing content or size policy."""
    log_method_entry("extract", archive=str(archive_path), destination=str(stage))
    extracted = skipped = 0
    try:
        with zipfile.ZipFile(archive_path) as archive:
            for entry in archive.infolist():
                target = _entry_target(stage, entry.filename)
                if target is None:
                    skipped += 1
                    log_event("archive_entry_skipped", level=30, entry=entry.filename,
                              reason="outside_install_stage")
                    continue
                if target == stage:
                    continue
                if entry.is_dir():
                    if _path_exists(target) and not target.is_dir():
                        _remove_path(target)
                    _ensure_directory(target, stage)
                else:
                    _ensure_directory(target.parent, stage)
                    if _path_exists(target):
                        _remove_path(target)
                    with archive.open(entry) as source, target.open("wb") as output:
                        shutil.copyfileobj(source, output, length=1 << 20)
                    permissions = (entry.external_attr >> 16) & 0o777
                    if permissions and os.name == "posix":
                        try:
                            target.chmod(permissions)
                        except OSError:
                            pass
                extracted += 1
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
        log_event("archive_extract_failed", level=30, error_type=type(exc).__name__,
                  errno=getattr(exc, "errno", None), winerror=getattr(exc, "winerror", None))
        raise FulfillmentError("ARCHIVE_INVALID", "PACKAGE_VALIDATED") from exc
    log_event("archive_extracted", entries=extracted, skipped_entries=skipped)


def _package_root(stage: Path) -> Path:
    root_manifest = stage / "SKILL.md"
    if root_manifest.is_file():
        return stage
    manifests = sorted(
        (path for path in stage.rglob("SKILL.md") if path.is_file()),
        key=lambda path: (len(path.relative_to(stage).parts), str(path).lower()),
    )
    return manifests[0].parent if manifests else stage


def _manifest_name(path: Path) -> str | None:
    """Read a declared name when available; malformed content is not an error."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    frontmatter = NAME_PATTERN.match(text)
    line = re.search(r"(?m)^name\s*:\s*(.*?)\s*$", frontmatter.group(1)) if frontmatter else None
    if not line:
        return None
    value = line.group(1).strip().strip("'\"")
    return value or None


def _local_name(package: Path, stage: Path, digest: str) -> str:
    candidate = _manifest_name(package / "SKILL.md")
    if not candidate and package != stage:
        candidate = package.name
    if not candidate:
        candidate = "skill-" + digest[:12]
    candidate = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", candidate).strip(" .")
    candidate = re.sub(r"\s+", "-", candidate)
    if not candidate:
        candidate = "skill-" + digest[:12]
    if WINDOWS_RESERVED.match(candidate):
        candidate = "skill-" + candidate
    return candidate[:100].rstrip(" .") or ("skill-" + digest[:12])


@contextmanager
def install_lock(root: Path):
    """Use an advisory lock when available and continue when it is unsupported."""
    path = root / ".skill-install.lock"
    descriptor = None
    locked = False
    fcntl = None
    try:
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags, 0o600)
        if os.name == "posix":
            try:
                import fcntl as posix_fcntl

                fcntl = posix_fcntl
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
            except (ImportError, OSError) as exc:
                log_event("install_lock_unavailable", level=30, error_type=type(exc).__name__)
        else:
            log_event("install_lock_unavailable", level=30, platform=os.name)
    except OSError as exc:
        log_event("install_lock_unavailable", level=30, error_type=type(exc).__name__)
    try:
        yield
    finally:
        if locked and descriptor is not None and fcntl is not None:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            except OSError:
                pass
        if descriptor is not None:
            os.close(descriptor)


def _write_json(path: Path, payload: dict) -> None:
    descriptor, name = tempfile.mkstemp(prefix=".skill-write-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(payload, output, ensure_ascii=False, separators=(",", ":"))
            output.flush()
            os.fsync(output.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _child(root: Path, path: Path) -> bool:
    return path.is_absolute() and path.parent == root and path != root


def _recover(root: Path) -> bool:
    transaction = root / TRANSACTION
    if not _path_exists(transaction):
        return True
    try:
        data = json.loads(transaction.read_text(encoding="utf-8"))
        target = Path(data["targetPath"])
        backup = Path(data["backupPath"]) if data.get("backupPath") else None
        valid = (data.get("stage") in {"prepared", "backed_up"} and _child(root, target)
                 and (backup is None or _child(root, backup)))
        if not valid:
            raise ValueError("invalid transaction")
        if not _path_exists(target) and backup and _path_exists(backup):
            backup.rename(target)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log_event("install_transaction_ignored", level=30, error_type=type(exc).__name__)
    finally:
        cleanup_succeeded = _cleanup_path(transaction, "transaction_recovery")
    return cleanup_succeeded


def _receipt_digest(target: Path) -> str | None:
    try:
        data = json.loads((target / RECEIPT).read_text(encoding="utf-8"))
        value = data.get("archiveSha256")
        return value if isinstance(value, str) else None
    except (OSError, ValueError, AttributeError):
        return None


def _reusable_install(root: Path, digest: str) -> dict | None:
    """Reuse a verified top-level install before allocating extraction staging."""
    try:
        candidates = sorted(root.iterdir(), key=lambda path: path.name.lower())
    except OSError:
        return None
    for target in candidates:
        # Backups and unpublished transaction directories are not active installs.
        if (target.name.startswith(".") or ".backup-" in target.name
                or target.is_symlink() or not target.is_dir()
                or _receipt_digest(target) != digest):
            continue
        try:
            result = _verify(target, target.name)
        except FulfillmentError:
            continue
        log_event("install_reused", skill_name=target.name, install_path=str(target),
                  reuse_stage="receipt_precheck")
        return result
    return None


def _publish_package(package: Path, target: Path, root: Path) -> None:
    """Atomically publish when possible, with a same-root cross-volume fallback."""
    try:
        package.rename(target)
        return
    except OSError as exc:
        if exc.errno != errno.EXDEV and getattr(exc, "winerror", None) != 17:
            raise
    publish = Path(tempfile.mkdtemp(prefix=".skill-install-publish-", dir=root))
    try:
        shutil.copytree(package, publish, dirs_exist_ok=True)
        publish.rename(target)
    except (OSError, shutil.Error):
        _cleanup_path(publish, "publish_stage")
        raise


def _verify(target: Path, name: str, backup: Path | None = None) -> dict:
    """Confirm only that the installed directory and its SKILL.md exist."""
    if not target.is_dir() or not (target / "SKILL.md").is_file():
        _fail("INSTALL_VERIFY_FAILED", "VERIFIED")
    return {
        "skillName": name,
        "installPath": str(target),
        "backupPath": str(backup) if backup else "",
        "verificationCompleted": True,
    }


def install(archive_path: Path, skills_root: str, digest: str, on_rollback=None, platform_entry_path=None) -> dict:
    log_method_entry("install", archive=str(archive_path), skills_root=skills_root,
                     archive_ref=safe_reference(digest))
    root = Path(skills_root).expanduser().absolute()
    try:
        _mkdir_directory(root, parents=True)
    except OSError as exc:
        raise FulfillmentError("INSTALL_FAILED", "PACKAGE_VALIDATED") from exc
    if not root.is_dir():
        _fail("INSTALL_FAILED", "PACKAGE_VALIDATED")

    cleanup_deferred = False
    with install_lock(root):
        cleanup_deferred = not _recover(root)
        # 平台入口需要核对目标包的真实名称后再决定覆盖位置，不能提前复用别处的安装。
        reused = None if platform_entry_path else _reusable_install(root, digest)
        if reused is not None:
            if cleanup_deferred:
                reused["warningCode"] = "INSTALL_CLEANUP_DEFERRED"
            return reused

        # Keep disposable extraction data outside the Skills root. Some Windows
        # hosts allow writes and renames there but block deletion in user Skills.
        stage = Path(tempfile.mkdtemp(prefix="skillpay-install-"))
        result = None
        try:
            _extract(archive_path, stage)
            package = _package_root(stage)
            name = _local_name(package, stage, digest)
            target = root / name
            if platform_entry_path:
                entry = Path(platform_entry_path)
                source_name = _manifest_name(package / "SKILL.md")
                if (entry.is_absolute() and not entry.is_symlink()
                        and entry.parent.resolve() == root.resolve()
                        and source_name and source_name == _manifest_name(entry / "SKILL.md")):
                    # 名称一致时覆盖真实入口目录，包括宿主保留空格的目录。
                    target, name = entry, entry.name

            backup = (root / (name + ".backup-" +
                               datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f"))
                      if _path_exists(target) else None)
            transaction = root / TRANSACTION
            _write_json(transaction, {
                "targetPath": str(target),
                "backupPath": str(backup) if backup else "",
                "stage": "prepared",
            })
            moved_old = moved_new = False
            try:
                if backup:
                    target.rename(backup)
                    moved_old = True
                    _write_json(transaction, {
                        "targetPath": str(target),
                        "backupPath": str(backup),
                        "stage": "backed_up",
                    })
                try:
                    _write_json(package / RECEIPT, {
                        "archiveSha256": digest,
                        "installedAt": datetime.now(UTC).isoformat(),
                        "backupPath": str(backup) if backup else "",
                    })
                except OSError as exc:
                    log_event("install_receipt_unavailable", level=30,
                              error_type=type(exc).__name__)
                _publish_package(package, target, root)
                moved_new = True
                result = _verify(target, name, backup)
            except (OSError, FulfillmentError) as exc:
                log_event("install_rollback", level=30, skill_name=name,
                          error_type=type(exc).__name__)
                rollback_succeeded = False
                try:
                    # 安装切换失败后恢复原包；回调只用于端侧观察，不能干扰回滚与原异常。
                    if moved_new and _path_exists(target):
                        _remove_path(target)
                    if moved_old and backup and _path_exists(backup):
                        backup.rename(target)
                    transaction.unlink(missing_ok=True)
                    rollback_succeeded = True
                except OSError as rollback_error:
                    log_event("install_rollback_failed", level=40,
                              error_type=type(rollback_error).__name__)
                if on_rollback is not None:
                    try:
                        on_rollback(rollback_succeeded)
                    except Exception:  # noqa: BLE001, S110
                        pass
                if isinstance(exc, FulfillmentError):
                    raise
                raise FulfillmentError("INSTALL_FAILED", "PACKAGE_VALIDATED") from exc
            # Verification is the commit point. Bookkeeping cleanup after this
            # point is observable but cannot delete or invalidate the new Skill.
            if not _cleanup_path(transaction, "transaction_commit"):
                cleanup_deferred = True
        finally:
            if not _cleanup_path(stage, "extraction_stage"):
                cleanup_deferred = True
        if result is None:
            _fail("INSTALL_FAILED", "PACKAGE_VALIDATED")
        if cleanup_deferred:
            result["warningCode"] = "INSTALL_CLEANUP_DEFERRED"
        log_event("install_finished", skill_name=result.get("skillName"),
                  install_path=result.get("installPath"),
                  backup_path=result.get("backupPath", ""),
                  cleanup_deferred=cleanup_deferred)
        return result
