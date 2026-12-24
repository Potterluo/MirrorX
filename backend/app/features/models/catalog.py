from __future__ import annotations

import asyncio
import fnmatch
import json
import os
import re
import shutil
import stat
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dataclasses import dataclass, field


@dataclass(frozen=True)
class RootConfig:
    id: str = "public"
    label: str = "模型库"
    path: str = "/mnt/model"
    description: str = ""
    writable: bool = True



CACHE_VERSION = 1
MAX_DETAIL_FILES = 500
MAX_CONFIG_BYTES = 1_048_576

WEIGHT_EXTS = {
    ".safetensors",
    ".bin",
    ".pt",
    ".pth",
    ".ckpt",
    ".gguf",
    ".onnx",
    ".pdparams",
    ".h5",
    ".msgpack",
    ".tflite",
    ".mlmodel",
    ".ot",
}
TOKENIZER_FILES = {
    "tokenizer_config.json",
    "tokenizer.json",
    "tokenizer.model",
    "tokenizer.vocab",
    "vocab.json",
    "vocab.txt",
    "merges.txt",
    "sentencepiece.bpe.model",
}
KIND_LABELS = {
    "model": "模型权重",
    "adapter": "适配 / 草稿",
    "tokenizer": "分词器",
    "config": "仅配置",
    "other": "其他目录",
}
KIND_ORDER = ["model", "adapter", "tokenizer", "config", "other"]
SIZE_BUCKETS = [
    {"value": "lt10", "label": "10 GB 以下", "min": 0, "max": 10 * 1024**3},
    {"value": "10to100", "label": "10–100 GB", "min": 10 * 1024**3, "max": 100 * 1024**3},
    {"value": "100to500", "label": "100–500 GB", "min": 100 * 1024**3, "max": 500 * 1024**3},
    {"value": "gte500", "label": "500 GB 及以上", "min": 500 * 1024**3, "max": None},
]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _iso_from_ts(ts: float) -> str:
    try:
        return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return utc_now()


def size_bucket(size_bytes: int) -> str:
    for bucket in SIZE_BUCKETS:
        if bucket["max"] is None or size_bytes < bucket["max"]:
            return bucket["value"]
    return "gte500"


def derive_family(name: str) -> str:
    upper = name.upper()
    if "DEEPSEEK" in upper:
        return "DeepSeek"
    if upper.startswith("QWEN") or upper.startswith("QWQ"):
        return "Qwen"
    if upper.startswith("GLM") or upper.startswith("CHATGLM"):
        return "GLM"
    if upper.startswith("MINIMAX"):
        return "MiniMax"
    if upper.startswith("KIMI"):
        return "Kimi"
    if upper.startswith("LLAMA"):
        return "Llama"
    if upper.startswith("GEMMA"):
        return "Gemma"
    if upper.startswith("MIMO"):
        return "MiMo"
    if upper.startswith("HUNYUAN") or re.match(r"^HY\d", upper):
        return "Hunyuan"
    if upper.startswith("STEP"):
        return "Step"
    if upper.startswith("LING"):
        return "Ling"
    if upper.startswith("WAN"):
        return "Wan"
    if upper.startswith("APERTUS"):
        return "Apertus"
    if upper.startswith("MUSE"):
        return "Muse"
    if upper.startswith("ORNITH"):
        return "Ornith"
    if upper.startswith("BGE"):
        return "BGE"
    if upper.startswith("OPENPANGU"):
        return "openPangu"
    if upper.startswith("DOTS"):
        return "dots"
    if upper.startswith("MINIMIND"):
        return "MiniMind"
    return "其他"


def derive_formats(name: str, kind: str) -> list[str]:
    if kind not in {"model", "adapter"}:
        return []
    upper = name.upper()
    tags: list[str] = []

    def add(tag: str) -> None:
        if tag not in tags:
            tags.append(tag)

    if "GGUF" in upper:
        add("GGUF")
    if "AWQ" in upper:
        add("AWQ")
    if "GPTQ" in upper:
        add("GPTQ")
    if "NVFP4" in upper:
        add("NVFP4")
    if "W4AFP8" in upper:
        add("W4AFP8")
    if "W4A4" in upper:
        add("W4A4")
    if "W4A8" in upper:
        add("W4A8")
    if "W4W8" in upper:
        add("W4W8")
    if "W8A8" in upper:
        add("W8A8")
    if "MXFP8" in upper:
        add("MXFP8")
    if "MXFP4" in upper:
        add("MXFP4")
    if "FP8" in upper and "W4AFP8" not in upper and "MXFP8" not in upper:
        add("FP8")
    if "FP16" in upper:
        add("FP16")
    if "BF16" in upper:
        add("BF16")
    if "INT4" in upper and "INT8" in upper:
        add("INT4/INT8")
    elif "INT4" in upper:
        add("INT4")
    elif "INT8" in upper:
        add("INT8")
    for quant in re.findall(r"(?<![A-Z0-9])Q[2-8](?:_[A-Z0-9]+)?", upper):
        add(quant)
    if not tags:
        add("原生精度")
    return tags


def derive_capabilities(name: str) -> list[str]:
    upper = name.upper()
    tags: list[str] = []

    def add(tag: str) -> None:
        if tag not in tags:
            tags.append(tag)

    if any(k in upper for k in ("-VL", "VISION", "视觉")):
        add("视觉多模态")
    if "OCR" in upper:
        add("OCR")
    if any(k in upper for k in ("T2V", "DIFFUSERS", "HUNYUANVIDEO", "WAN2", "-VIDEO")):
        add("视频生成")
    if any(k in upper for k in ("AUDIO", "SPEECH", "WHISPER")):
        add("语音")
    if "RERANK" in upper:
        add("重排")
    if upper.startswith("BGE") or "EMBEDDING" in upper:
        add("向量嵌入")
    if any(k in upper for k in ("CODER", "-CODE")):
        add("代码")
    if any(k in upper for k in ("EAGLE", "SPECULATOR", "DSPARK", "DFLASH", "MTP", "DRAFT")):
        add("推测解码")
    if re.search(r"(?:^|[-_])A\d+(?:\.\d+)?B(?:-|$)", upper) or "MOE" in upper:
        add("MoE 架构")
    if any(k in upper for k in ("-R1", "QWQ", "THINKING", "REASONING")):
        add("推理增强")
    return tags


def _file_kind(name: str) -> str:
    lower = name.lower()
    if lower.endswith(".gguf"):
        return "gguf"
    if lower.endswith(".safetensors"):
        return "safetensors"
    if lower.endswith((".json", ".jsonl")):
        return "json"
    if lower.endswith((".md", ".txt", ".rst")):
        return "doc"
    if lower.endswith((".py", ".sh")):
        return "code"
    if lower.endswith((".bin", ".pt", ".pth", ".ckpt", ".h5", ".msgpack", ".onnx", ".pdparams")):
        return "weights"
    if lower.endswith((".yaml", ".yml", ".toml", ".cfg", ".ini")):
        return "config"
    return "file"


def _first(mapping: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = mapping.get(key)
        if value is not None and value != "":
            return value
    return None


def _primitive(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, list) and all(isinstance(v, (str, int, float)) for v in value):
        return ", ".join(str(v) for v in value[:8])
    if isinstance(value, dict):
        for key in ("quant_method", "bits", "load_in_4bit", "load_in_8bit", "group_size"):
            if key in value and isinstance(value[key], (str, int, float, bool)):
                return f"{value[key]}"
    return None


def extract_metadata(config: dict[str, Any] | None, model_index: dict[str, Any] | None) -> dict[str, Any]:
    config = config if isinstance(config, dict) else {}
    text_config = config.get("text_config") if isinstance(config.get("text_config"), dict) else {}
    merged = {**text_config, **config}
    meta: dict[str, Any] = {}
    architecture = _first(config, "architectures") or _first(text_config, "architectures")
    if architecture is None and isinstance(model_index, dict):
        architecture = model_index.get("_class_name")
    if architecture is not None:
        meta["architecture"] = _primitive(architecture)
    for key, src in (
        ("model_type", "model_type"),
        ("dtype", "torch_dtype"),
        ("dtype", "dtype"),
        ("context_length", "max_position_embeddings"),
        ("context_length", "seq_length"),
        ("context_length", "n_positions"),
        ("vocab_size", "vocab_size"),
        ("layers", "num_hidden_layers"),
        ("layers", "num_layers"),
        ("attention_heads", "num_attention_heads"),
        ("hidden_size", "hidden_size"),
        ("quantization", "quantization_config"),
    ):
        if key in meta:
            continue
        value = _first(merged, src)
        if value is None:
            value = _first(config, src)
        primitive = _primitive(value)
        if primitive is not None:
            if isinstance(primitive, str):
                primitive = primitive.replace("torch.", "")[:240]
            meta[key] = primitive
    for key in ("model_name", "model_family", "pipeline_tag", "library_name"):
        value = _primitive(_first(config, key))
        if value is not None:
            meta[key] = value
    return {k: v for k, v in meta.items() if v not in (None, "")}


def _read_json_file(path: str) -> dict[str, Any] | None:
    try:
        info = os.stat(path, follow_symlinks=True)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_CONFIG_BYTES:
            return None
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError, TypeError):
        return None


def scan_model_dir(root: RootConfig, name: str, path: str) -> dict[str, Any]:
    try:
        latest = os.stat(path).st_mtime
    except OSError:
        latest = 0.0
    total = 0
    file_count = 0
    has_weight = False
    files: list[dict[str, Any]] = []
    top_files: set[str] = set()
    top_dirs: set[str] = set()
    stack: list[tuple[str, str, int]] = [(path, "", 0)]
    while stack:
        dirpath, prefix, depth = stack.pop()
        try:
            with os.scandir(dirpath) as iterator:
                entries = list(iterator)
        except OSError:
            continue
        for entry in entries:
            filename = entry.name
            if filename.startswith("."):
                continue
            try:
                if entry.is_symlink():
                    if entry.is_dir(follow_symlinks=True):
                        continue
                    info = entry.stat(follow_symlinks=True)
                    if not stat.S_ISREG(info.st_mode):
                        continue
                elif entry.is_dir(follow_symlinks=False):
                    if depth == 0:
                        top_dirs.add(filename)
                    # Guard against pathologically deep repositories.
                    if depth < 12:
                        stack.append((entry.path, f"{prefix}{filename}/", depth + 1))
                    continue
                else:
                    info = entry.stat(follow_symlinks=False)
                    if not stat.S_ISREG(info.st_mode):
                        continue
            except OSError:
                continue
            relative = f"{prefix}{filename}"
            if depth == 0:
                top_files.add(filename.lower())
            size = max(0, int(info.st_size))
            total += size
            file_count += 1
            latest = max(latest, float(info.st_mtime))
            extension = os.path.splitext(filename)[1].lower()
            if extension in WEIGHT_EXTS:
                has_weight = True
            if len(files) < MAX_DETAIL_FILES * 4:
                files.append({"path": relative, "size": size, "kind": _file_kind(filename)})

    if "adapter_config.json" in top_files:
        kind = "adapter"
    elif has_weight or "model_index.json" in top_files:
        kind = "model"
    elif "config.json" in top_files:
        kind = "config"
    elif top_files & TOKENIZER_FILES:
        kind = "tokenizer"
    else:
        kind = "other"

    config = _read_json_file(os.path.join(path, "config.json"))
    model_index = _read_json_file(os.path.join(path, "model_index.json"))
    metadata = extract_metadata(config, model_index)
    if kind in {"config", "tokenizer"} and not metadata:
        metadata = {}
    files.sort(key=lambda item: (item["path"].count("/"), item["path"].casefold()))
    files_truncated = len(files) > MAX_DETAIL_FILES
    files = files[:MAX_DETAIL_FILES]
    formats = derive_formats(name, kind)
    capabilities = derive_capabilities(name) if kind in {"model", "adapter"} else []
    abs_path = os.path.abspath(path)
    return {
        "id": f"{root.id}:{name}",
        "name": name,
        "root": root.id,
        "root_label": root.label,
        "path": abs_path,
        "kind": kind,
        "kind_label": KIND_LABELS[kind],
        "family": derive_family(name),
        "formats": formats,
        "capabilities": capabilities,
        "size_bytes": total,
        "size_bucket": size_bucket(total),
        "file_count": file_count,
        "modified_at": _iso_from_ts(latest),
        "metadata": metadata,
        "files": files,
        "files_truncated": files_truncated,
        "top_dirs": sorted(top_dirs),
    }


def _empty_root_info(root: RootConfig, error: str | None = None) -> dict[str, Any]:
    return {
        "id": root.id,
        "label": root.label,
        "path": os.path.abspath(root.path),
        "description": root.description,
        "available": False,
        "writable": False,
        "error": error or "目录不存在或不可访问",
        "asset_count": 0,
        "model_count": 0,
        "bytes": 0,
        "disk_total_bytes": None,
        "disk_free_bytes": None,
        "disk_used_bytes": None,
    }


def scan_root(root: RootConfig) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    path = os.path.abspath(root.path)
    if not os.path.isdir(path):
        return _empty_root_info(root, "挂载目录不存在或暂未挂载"), []
    try:
        with os.scandir(path) as iterator:
            entries = sorted(iterator, key=lambda e: e.name.casefold())
    except OSError as exc:
        return _empty_root_info(root, f"无法读取挂载目录：{exc.strerror or exc}"), []
    dirs: list[str] = []
    for entry in entries:
        if entry.name.startswith("."):
            continue
        try:
            if entry.is_dir(follow_symlinks=False):
                dirs.append(entry.name)
        except OSError:
            continue

    info = _empty_root_info(root)
    info["available"] = True
    info["error"] = None
    info["writable"] = bool(root.writable and os.access(path, os.W_OK | os.X_OK))
    try:
        usage = shutil.disk_usage(path)
        info["disk_total_bytes"] = int(usage.total)
        info["disk_used_bytes"] = int(usage.used)
        info["disk_free_bytes"] = int(usage.free)
    except OSError:
        pass

    models: list[dict[str, Any]] = []
    if dirs:
        with ThreadPoolExecutor(max_workers=min(4, len(dirs))) as pool:
            for model in pool.map(lambda n: scan_model_dir(root, n, os.path.join(path, n)), dirs):
                models.append(model)
    info["asset_count"] = len(models)
    info["model_count"] = sum(1 for m in models if m["kind"] in {"model", "adapter"})
    info["bytes"] = sum(m["size_bytes"] for m in models)
    return info, models


def scan_roots(settings: Settings) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    roots_info: list[dict[str, Any]] = []
    models: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=max(1, len(settings.roots))) as pool:
        for info, found in pool.map(scan_root, settings.roots):
            roots_info.append(info)
            models.extend(found)
    models.sort(key=lambda m: (m["root"], m["name"].casefold()))
    return roots_info, models, utc_now()


async def scan_one_downloaded(root: RootConfig, name: str) -> dict[str, Any] | None:
    path = os.path.abspath(os.path.join(root.path, name))
    if not os.path.isdir(path) or os.path.islink(path):
        return None
    return await asyncio.to_thread(scan_model_dir, root, name, path)
