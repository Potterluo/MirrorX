"""Upstream consistency and local integrity verification for model directories.

A hidden ``.mirrorx-integrity.json`` file records the upstream provider,
repository, revision, resolved commit and a hash for every expected file.
MirrorX compares local files against the live upstream file tree and reports
files that are missing, extra, resized or whose content hash changed.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import stat
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

from .catalog import utc_now
from .settings_adapter import ModelSettings as Settings


REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*$")
REVISION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_./-]*$")


MANIFEST_NAME = ".mirrorx-integrity.json"
MANIFEST_SCHEMA = "mirrorx-integrity/v1"
MANIFEST_VERSION = 1
USER_AGENT = "MirrorX/1.2 (model integrity verification)"
OFFICIAL_HF = "https://huggingface.co"
OFFICIAL_MS = "https://www.modelscope.cn"
INTERNAL_DIRS = {".cache", ".msc", ".mv", "._____temp", ".git"}
OWN_FILES = {".mirrorx.json", MANIFEST_NAME}
MS_SKIP_NAMES = {".gitignore", ".gitattributes"}
HASH_CHUNK = 1024 * 1024


class IntegrityError(Exception):
    def __init__(self, detail: str, status_code: int = 502):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def normalize_patterns(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return []


def _as_int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _safe_relative_path(value: Any) -> str | None:
    path = str(value or "").strip().replace("\\", "/")
    if not path or path.startswith("/") or "\x00" in path:
        return None
    parts = path.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        return None
    return path


def _matches_patterns(path: str, allow: list[str], ignore: list[str]) -> bool:
    if ignore and any(fnmatch.fnmatch(path, pattern) for pattern in ignore):
        return False
    if allow and not any(fnmatch.fnmatch(path, pattern) for pattern in allow):
        return False
    return True


def normalize_hf_files(
    entries: list[Any],
    *,
    allow_patterns: list[str] | None = None,
    ignore_patterns: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Convert Hugging Face tree entries into expected manifest file records.

    LFS files carry a real SHA-256 in ``lfs.oid``. Regular files use the git
    blob SHA-1 in ``oid``; the local hasher reproduces the ``blob <size>\\0``
    prefix so both kinds can be verified without downloading the file again.
    """
    allow = normalize_patterns(allow_patterns)
    ignore = normalize_patterns(ignore_patterns)
    result: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("type") != "file":
            continue
        path = _safe_relative_path(entry.get("path"))
        if not path or not _matches_patterns(path, allow, ignore):
            continue
        lfs = entry.get("lfs")
        if isinstance(lfs, dict) and lfs.get("oid"):
            algorithm = "sha256"
            digest = str(lfs["oid"])
            size = _as_int(lfs.get("size") if lfs.get("size") is not None else entry.get("size"))
        else:
            algorithm = "git-sha1"
            digest = str(entry.get("oid") or "")
            size = _as_int(entry.get("size"))
        if not digest:
            raise IntegrityError(f"Hugging Face 上游没有返回文件哈希：{path}")
        result.append({"path": path, "size": size, "algorithm": algorithm, "hash": digest})
    result.sort(key=lambda item: item["path"])
    return result


def normalize_modelscope_files(
    entries: list[Any],
    *,
    allow_patterns: list[str] | None = None,
    ignore_patterns: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Convert ModelScope file entries into expected manifest records.

    The official SDK's ``get_model_files`` intentionally skips ``.gitignore``
    and ``.gitattributes``, so those are not expected in downloaded snapshots.
    """
    allow = normalize_patterns(allow_patterns)
    ignore = normalize_patterns(ignore_patterns)
    result: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("Type") == "tree":
            continue
        name = str(entry.get("Name") or "")
        path = _safe_relative_path(entry.get("Path") or name)
        if not path or not _matches_patterns(path, allow, ignore):
            continue
        if name in MS_SKIP_NAMES or path.rsplit("/", 1)[-1] in MS_SKIP_NAMES:
            continue
        digest = str(entry.get("Sha256") or "")
        if not digest:
            raise IntegrityError(f"ModelScope 上游没有返回文件哈希：{path}")
        result.append(
            {
                "path": path,
                "size": _as_int(entry.get("Size")),
                "algorithm": "sha256",
                "hash": digest,
            }
        )
    result.sort(key=lambda item: item["path"])
    return result


def hash_local_file(path: str | os.PathLike[str], algorithm: str) -> str:
    if algorithm == "sha256":
        hasher = hashlib.sha256()
    elif algorithm == "git-sha1":
        size = os.stat(path).st_size
        hasher = hashlib.sha1(f"blob {size}\0".encode("ascii"))
    else:
        raise IntegrityError(f"不支持的哈希算法：{algorithm}", 500)
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(HASH_CHUNK)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def _iter_local_files(model_dir: str | os.PathLike[str], provider: str) -> dict[str, int]:
    root = os.fspath(model_dir)
    files: dict[str, int] = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = [name for name in dirnames if name not in INTERNAL_DIRS]
        for filename in filenames:
            full = os.path.join(dirpath, filename)
            relative = os.path.relpath(full, root).replace(os.sep, "/")
            if relative in OWN_FILES or filename.startswith(f"{MANIFEST_NAME}.") or filename.startswith(".mirrorx.json."):
                continue
            # ModelScope creates hidden state files (for example .msc, .mv and
            # ._____temp) next to the model; these are SDK bookkeeping, not
            # upstream content.
            if any(part in INTERNAL_DIRS for part in relative.split("/")):
                continue
            if provider == "modelscope" and relative.rsplit("/", 1)[-1] in MS_SKIP_NAMES:
                continue
            try:
                info = os.stat(full, follow_symlinks=True)
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                files[relative] = int(info.st_size)
    return files


def compare_local_files(
    model_dir: str | os.PathLike[str],
    provider: str,
    expected_files: list[dict[str, Any]],
) -> dict[str, Any]:
    expected = {str(item["path"]): item for item in expected_files}
    local = _iter_local_files(model_dir, provider)
    issues: list[dict[str, Any]] = []
    verified = 0
    for path in sorted(expected):
        item = expected[path]
        if path not in local:
            issues.append(
                {
                    "path": path,
                    "type": "missing",
                    "expected_size": int(item["size"]),
                    "algorithm": item["algorithm"],
                    "expected_hash": item["hash"],
                }
            )
            continue
        actual_size = local[path]
        if actual_size != int(item["size"]):
            issues.append(
                {
                    "path": path,
                    "type": "size_mismatch",
                    "expected_size": int(item["size"]),
                    "actual_size": actual_size,
                    "algorithm": item["algorithm"],
                    "expected_hash": item["hash"],
                }
            )
            continue
        try:
            actual_hash = hash_local_file(os.path.join(model_dir, path), str(item["algorithm"]))
        except OSError:
            issues.append({"path": path, "type": "unreadable", "expected_size": int(item["size"])})
            continue
        if actual_hash.lower() != str(item["hash"]).lower():
            issues.append(
                {
                    "path": path,
                    "type": "modified",
                    "expected_size": int(item["size"]),
                    "actual_size": actual_size,
                    "algorithm": item["algorithm"],
                    "expected_hash": item["hash"],
                    "actual_hash": actual_hash,
                }
            )
            continue
        verified += 1
    for path in sorted(set(local) - set(expected)):
        issues.append({"path": path, "type": "extra", "actual_size": local[path]})

    def count(kind: str) -> int:
        return sum(1 for issue in issues if issue["type"] == kind)

    counts = {
        "expected_files": len(expected),
        "local_files": len(local),
        "verified": verified,
        "missing": count("missing"),
        "extra": count("extra"),
        "modified": count("modified"),
        "size_mismatch": count("size_mismatch"),
        "unreadable": count("unreadable"),
    }
    return {
        "status": "consistent" if not issues else "mismatch",
        "counts": counts,
        "expected_bytes": sum(int(item["size"]) for item in expected.values()),
        "local_bytes": sum(local.values()),
        "issues": issues,
    }


def manifest_path(model_dir: str | os.PathLike[str]) -> Path:
    return Path(model_dir, MANIFEST_NAME)


def read_manifest(model_dir: str | os.PathLike[str]) -> dict[str, Any] | None:
    try:
        data = json.loads(manifest_path(model_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if data.get("schema") != MANIFEST_SCHEMA or data.get("version") != MANIFEST_VERSION:
        return None
    if data.get("provider") not in {"huggingface", "modelscope"}:
        return None
    if not isinstance(data.get("files"), list):
        return None
    return data


def write_manifest(model_dir: str | os.PathLike[str], manifest: dict[str, Any]) -> None:
    path = manifest_path(model_dir)
    tmp = Path(model_dir, f"{MANIFEST_NAME}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise IntegrityError(f"无法写入隐藏校验清单 {MANIFEST_NAME}：{exc}", 409) from exc


def summarize_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema": manifest.get("schema"),
        "provider": manifest.get("provider"),
        "repo_id": manifest.get("repo_id"),
        "revision": manifest.get("revision"),
        "commit": manifest.get("commit"),
        "endpoint": manifest.get("endpoint"),
        "source": manifest.get("source"),
        "generated_at": manifest.get("generated_at"),
        "allow_patterns": manifest.get("allow_patterns") or [],
        "ignore_patterns": manifest.get("ignore_patterns") or [],
        "file_count": manifest.get("file_count", len(manifest.get("files") or [])),
        "total_bytes": manifest.get("total_bytes", 0),
        "last_check": manifest.get("last_check"),
        "manifest_file": MANIFEST_NAME,
    }


class IntegrityService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._timeout = max(5, int(getattr(settings, "integrity_timeout", 20)))

    # ---------- upstream metadata ----------

    def _hf_candidates(self, endpoint_hint: str | None, token: str | None) -> list[str]:
        primary = (
            self.settings.hf_endpoint
            or os.getenv("MODEL_HF_ENDPOINT")
            or os.getenv("HF_ENDPOINT")
            or OFFICIAL_HF
        ).rstrip("/")
        candidates: list[str] = []
        for value in [endpoint_hint, primary, *self.settings.hf_fallback_endpoints]:
            endpoint = (value or "").strip().rstrip("/")
            if endpoint and endpoint not in candidates:
                candidates.append(endpoint)
        if token:
            return candidates[:1]
        return candidates

    def _request_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        token: str | None = None,
    ) -> Any:
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            response = requests.get(
                url,
                params=params,
                headers=headers,
                timeout=(min(5.0, float(self._timeout)), float(self._timeout)),
            )
        except requests.RequestException as exc:
            raise IntegrityError(f"无法连接上游：{type(exc).__name__}: {exc}") from exc
        if response.status_code != 200:
            snippet = response.content.decode("utf-8", errors="replace")[:180]
            raise IntegrityError(f"上游返回 HTTP {response.status_code}：{snippet}")
        try:
            return json.loads(response.content.decode("utf-8", errors="replace"))
        except (ValueError, UnicodeError) as exc:
            raise IntegrityError(f"上游响应解析失败：{type(exc).__name__}") from exc

    def _hf_fetch_at(
        self,
        endpoint: str,
        repo_id: str,
        revision: str,
        token: str | None,
        allow: list[str],
        ignore: list[str],
    ) -> dict[str, Any]:
        repo_path = quote(repo_id, safe="/")
        revision_path = quote(revision, safe="")
        revision_data = self._request_json(
            f"{endpoint}/api/models/{repo_path}/revision/{revision_path}",
            token=token,
        )
        if not isinstance(revision_data, dict):
            raise IntegrityError("Hugging Face 上游版本响应格式异常")
        commit = str(revision_data.get("sha") or "") or None
        tree = self._request_json(
            f"{endpoint}/api/models/{repo_path}/tree/{revision_path}",
            params={"recursive": "true"},
            token=token,
        )
        if not isinstance(tree, list):
            raise IntegrityError("Hugging Face 上游文件清单格式异常")
        files = normalize_hf_files(tree, allow_patterns=allow, ignore_patterns=ignore)
        return {
            "provider": "huggingface",
            "repo_id": repo_id,
            "revision": revision,
            "commit": commit,
            "endpoint": endpoint,
            "files": files,
        }

    def _hf_fetch(
        self,
        repo_id: str,
        revision: str,
        *,
        endpoint_hint: str | None,
        token: str | None,
        allow: list[str],
        ignore: list[str],
    ) -> dict[str, Any]:
        candidates = self._hf_candidates(endpoint_hint, token)
        if len(candidates) == 1:
            try:
                return self._hf_fetch_at(candidates[0], repo_id, revision, token, allow, ignore)
            except IntegrityError as exc:
                raise IntegrityError(f"Hugging Face 上游获取失败：{exc.detail}") from exc

        errors: list[BaseException] = []
        pool = ThreadPoolExecutor(max_workers=len(candidates), thread_name_prefix="mirrorx-integrity-hf")
        futures = {
            pool.submit(self._hf_fetch_at, endpoint, repo_id, revision, token, allow, ignore): endpoint
            for endpoint in candidates
        }
        try:
            for future in as_completed(futures):
                try:
                    result = future.result()
                except BaseException as exc:  # keep trying other endpoints
                    errors.append(exc)
                    continue
                pool.shutdown(wait=False, cancel_futures=True)
                return result
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        # Prefer an actionable rate-limit / not-found message if available.
        chosen = next(
            (err for err in errors if any(token in str(err).lower() for token in ("429", "404", "not found", "401", "403"))),
            errors[-1] if errors else IntegrityError("Hugging Face 上游暂时不可用"),
        )
        raise IntegrityError(f"Hugging Face 上游获取失败：{chosen}") from chosen

    def _ms_fetch_at(
        self,
        endpoint: str,
        repo_id: str,
        revision: str,
        token: str | None,
        allow: list[str],
        ignore: list[str],
    ) -> dict[str, Any]:
        base = endpoint.rstrip("/")
        repo_path = quote(repo_id, safe="/")
        files_data = self._request_json(
            f"{base}/api/v1/models/{repo_path}/repo/files",
            params={"Revision": revision, "Recursive": "True"},
            token=token,
        )
        if not isinstance(files_data, dict) or files_data.get("Success") is False or files_data.get("Code") not in (None, 200):
            message = files_data.get("Message") if isinstance(files_data, dict) else "响应格式异常"
            raise IntegrityError(f"ModelScope 上游返回错误：{message}")
        data = files_data.get("Data") or {}
        raw_files = data.get("Files") if isinstance(data, dict) else None
        if not isinstance(raw_files, list):
            raise IntegrityError("ModelScope 上游文件清单格式异常")
        files = normalize_modelscope_files(raw_files, allow_patterns=allow, ignore_patterns=ignore)
        commit: str | None = None
        try:
            commits_data = self._request_json(
                f"{base}/api/v1/models/{repo_path}/commits",
                params={"Ref": revision, "PageNumber": 1, "PageSize": 1},
                token=token,
            )
            if isinstance(commits_data, dict) and commits_data.get("Success") is not False:
                commit_data = commits_data.get("Data") or {}
                commits = commit_data.get("Commit") if isinstance(commit_data, dict) else None
                if isinstance(commits, list) and commits and isinstance(commits[0], dict):
                    commit = str(commits[0].get("Id") or "") or None
        except IntegrityError:
            # The file hashes are still useful if commit metadata is unavailable.
            commit = None
        return {
            "provider": "modelscope",
            "repo_id": repo_id,
            "revision": revision,
            "commit": commit,
            "endpoint": base,
            "files": files,
        }

    def _ms_fetch(
        self,
        repo_id: str,
        revision: str,
        *,
        endpoint_hint: str | None,
        token: str | None,
        allow: list[str],
        ignore: list[str],
    ) -> dict[str, Any]:
        configured = (self.settings.modelscope_endpoint or OFFICIAL_MS).rstrip("/")
        candidates: list[str] = []
        for value in [endpoint_hint, configured]:
            endpoint = (value or "").strip().rstrip("/")
            if endpoint and endpoint not in candidates:
                candidates.append(endpoint)
        if token:
            candidates = candidates[:1]
        last_error: IntegrityError | None = None
        for endpoint in candidates:
            try:
                return self._ms_fetch_at(endpoint, repo_id, revision, token, allow, ignore)
            except IntegrityError as exc:
                last_error = exc
        raise IntegrityError(f"ModelScope 上游获取失败：{last_error or '端点不可用'}")

    def fetch_upstream(
        self,
        provider: str,
        repo_id: str,
        revision: str | None = None,
        *,
        endpoint_hint: str | None = None,
        token: str | None = None,
        allow_patterns: list[str] | None = None,
        ignore_patterns: list[str] | None = None,
    ) -> dict[str, Any]:
        if provider not in {"huggingface", "modelscope"}:
            raise IntegrityError("不支持的模型来源。", 422)
        repo_id = (repo_id or "").strip()
        if not REPO_RE.match(repo_id) or any(part in {".", ".."} for part in repo_id.split("/")):
            raise IntegrityError("仓库 ID 格式应为 owner/repository，例如 Qwen/Qwen3-8B", 422)
        revision = (revision or ("main" if provider == "huggingface" else "master")).strip()
        if not REVISION_RE.match(revision) or ".." in revision or "//" in revision:
            raise IntegrityError("版本号格式不合法。", 422)
        allow = normalize_patterns(allow_patterns)
        ignore = normalize_patterns(ignore_patterns)
        if provider == "huggingface":
            result = self._hf_fetch(
                repo_id, revision, endpoint_hint=endpoint_hint, token=token, allow=allow, ignore=ignore
            )
        else:
            result = self._ms_fetch(
                repo_id, revision, endpoint_hint=endpoint_hint, token=token, allow=allow, ignore=ignore
            )
        result["allow_patterns"] = allow
        result["ignore_patterns"] = ignore
        return result

    # ---------- manifests ----------

    def _build_manifest(self, upstream: dict[str, Any], source: str) -> dict[str, Any]:
        files = list(upstream.get("files") or [])
        return {
            "schema": MANIFEST_SCHEMA,
            "version": MANIFEST_VERSION,
            "provider": upstream["provider"],
            "repo_id": upstream["repo_id"],
            "revision": upstream["revision"],
            "commit": upstream.get("commit"),
            "endpoint": upstream.get("endpoint"),
            "source": source,
            "generated_at": utc_now(),
            "allow_patterns": upstream.get("allow_patterns") or [],
            "ignore_patterns": upstream.get("ignore_patterns") or [],
            "file_count": len(files),
            "total_bytes": sum(int(item["size"]) for item in files),
            "files": files,
        }

    def bind_model(
        self,
        model_dir: str | os.PathLike[str],
        *,
        provider: str,
        repo_id: str,
        revision: str | None = None,
        token: str | None = None,
        allow_patterns: list[str] | None = None,
        ignore_patterns: list[str] | None = None,
        source: str = "bind",
    ) -> dict[str, Any]:
        allow = normalize_patterns(allow_patterns)
        ignore = normalize_patterns(ignore_patterns)
        upstream = self.fetch_upstream(
            provider,
            repo_id,
            revision,
            token=token,
            allow_patterns=allow,
            ignore_patterns=ignore,
        )
        # Keep the recorded filters authoritative even if an upstream helper
        # returns metadata without echoing them.
        upstream["allow_patterns"] = allow
        upstream["ignore_patterns"] = ignore
        manifest = self._build_manifest(upstream, source)
        write_manifest(model_dir, manifest)
        return manifest

    def write_manifest_for_download(self, task: dict[str, Any]) -> dict[str, Any] | None:
        target = str(task.get("target_path") or "")
        if not target or not os.path.isdir(target):
            return None
        return self.bind_model(
            target,
            provider=str(task.get("provider") or ""),
            repo_id=str(task.get("repo_id") or ""),
            revision=task.get("revision"),
            token=None,
            allow_patterns=task.get("allow_patterns") or [],
            ignore_patterns=task.get("ignore_patterns") or [],
            source="download",
        )

    def status(self, model_dir: str | os.PathLike[str]) -> dict[str, Any]:
        manifest = read_manifest(model_dir)
        if manifest is None:
            return {"bound": False, "manifest": None, "last_check": None}
        return {
            "bound": True,
            "manifest": summarize_manifest(manifest),
            "last_check": manifest.get("last_check"),
        }

    def verify_model(
        self,
        model_dir: str | os.PathLike[str],
        manifest: dict[str, Any],
        *,
        token: str | None = None,
    ) -> dict[str, Any]:
        provider = str(manifest.get("provider") or "")
        repo_id = str(manifest.get("repo_id") or "")
        revision = manifest.get("revision")
        upstream = self.fetch_upstream(
            provider,
            repo_id,
            revision,
            endpoint_hint=manifest.get("endpoint"),
            token=token,
            allow_patterns=manifest.get("allow_patterns") or [],
            ignore_patterns=manifest.get("ignore_patterns") or [],
        )
        report = compare_local_files(model_dir, provider, list(upstream.get("files") or []))
        manifest_commit = manifest.get("commit")
        upstream_commit = upstream.get("commit")
        commit_changed = bool(manifest_commit and upstream_commit and manifest_commit != upstream_commit)
        if report["status"] == "consistent" and commit_changed:
            report["status"] = "upstream_changed"
        report.update(
            {
                "checked_at": utc_now(),
                "provider": provider,
                "repo_id": repo_id,
                "revision": upstream.get("revision"),
                "manifest_commit": manifest_commit,
                "upstream_commit": upstream_commit,
                "commit_changed": commit_changed,
                "endpoint": upstream.get("endpoint"),
                "manifest_file": MANIFEST_NAME,
            }
        )
        manifest = dict(manifest)
        manifest["last_check"] = {
            key: report[key]
            for key in ("status", "checked_at", "upstream_commit", "commit_changed", "counts", "expected_bytes", "local_bytes")
        }
        manifest["last_check"]["manifest_commit"] = manifest_commit
        manifest["last_check"]["issues"] = (report.get("issues") or [])[:200]
        write_manifest(model_dir, manifest)
        return report
