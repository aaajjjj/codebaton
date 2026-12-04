"""Local models (Ollama): memory safety check, install, and the Codex-ready variant.

Why this exists: a model that does not fit in memory freezes the whole Mac (it happened
with gpt-oss-20b on an 18 GB machine: ~14 GB resident plus a growing prompt cache; see
docs/decisions.md D-038/D-039). So before downloading or loading a local model the router
estimates how much memory it needs *while running* and compares that with the machine.

How the estimate works (no download needed):
- The Ollama registry serves a model's manifest (layer sizes) and its GGUF weights file. We
  read only the first megabytes of the GGUF file, whose header holds the model's own numbers:
  ``<arch>.context_length``, ``<arch>.block_count`` (layers), ``attention.head_count_kv``
  and ``attention.key_length`` / ``value_length``.
- Running memory = weights + context cache + overhead. The context cache (KV cache) for
  ``ctx`` tokens is ``ctx * layers * kv_heads * (key_len + value_len) * bytes_per_value``;
  Ollama here runs with ``OLLAMA_KV_CACHE_TYPE=q8_0`` (about 1.06 bytes per value).
- Codex sends ~40-47K tokens of instructions with every request, so local models run with a
  64K context (``AGENT_CONTEXT``); models whose maximum context is smaller cannot be used.

Estimates are saved in ``~/.agent_router/models.json`` so the launch-time check is instant.
"""

from __future__ import annotations

import json
import re
import struct
import subprocess
import sys
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from agent_router.core.usage_cache import router_home

REGISTRY = "https://registry.ollama.ai/v2"
AGENT_CONTEXT = 65536  # tokens; Codex's own prompt needs ~40-47K
MIN_CONTEXT = AGENT_CONTEXT
KV_BYTES_PER_VALUE = 1.0625  # q8_0
OVERHEAD_GB = 1.0  # runtime buffers and a margin for the prompt cache
RECOMMENDED_MODEL = "qwen3:4b"
GB = 1e9


@dataclass
class ModelEstimate:
    name: str  # base model, e.g. qwen3:4b
    download_gb: float
    max_context: int | None
    weights_gb: float
    kv_gb: float
    need_gb: float  # running memory at AGENT_CONTEXT
    context: int = AGENT_CONTEXT
    exact: bool = True  # False when we fell back to a rough rule of thumb


@dataclass(frozen=True)
class Assessment:
    level: str  # ok | tight | too_big
    need_gb: float
    total_gb: float
    free_gb: float | None

    def summary(self) -> str:
        free = (
            f"{self.free_gb:.1f} GB free right now"
            if self.free_gb is not None
            else "free memory unknown"
        )
        verdict = {
            "ok": "fits comfortably",
            "tight": "tight: close other apps first",
            "too_big": "too big: your Mac may freeze",
        }[self.level]
        return (
            f"needs about {self.need_gb:.1f} GB of memory while running; "
            f"your Mac has {self.total_gb:.0f} GB total, {free} -> {verdict}"
        )


# -- machine memory ---------------------------------------------------------------------------


def total_memory_gb() -> float:
    try:
        out = subprocess.run(
            ["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, check=False
        ).stdout
        return int(out.strip()) / (1024**3)
    except (OSError, ValueError):
        return 0.0


def parse_vm_stat(text: str) -> float | None:
    """Free memory in GB from macOS ``vm_stat``: free + inactive + speculative + purgeable."""
    page = re.search(r"page size of (\d+) bytes", text)
    if not page:
        return None
    size = int(page.group(1))
    pages = 0
    for key in ("Pages free", "Pages inactive", "Pages speculative", "Pages purgeable"):
        m = re.search(rf"{key}:\s+(\d+)", text)
        if m:
            pages += int(m.group(1))
    return pages * size / (1024**3)


def free_memory_gb() -> float | None:
    if sys.platform != "darwin":
        return None
    try:
        out = subprocess.run(["vm_stat"], capture_output=True, text=True, check=False).stdout
    except OSError:
        return None
    return parse_vm_stat(out)


def assess(need_gb: float, total_gb: float, free_gb: float | None) -> Assessment:
    """ok: at most half of the machine and currently free. too_big: over 75% of the machine."""
    if total_gb <= 0:
        return Assessment("tight", need_gb, total_gb, free_gb)
    if need_gb > 0.75 * total_gb:
        level = "too_big"
    elif need_gb > 0.5 * total_gb or (free_gb is not None and need_gb > free_gb):
        level = "tight"
    else:
        level = "ok"
    return Assessment(level, need_gb, total_gb, free_gb)


# -- registry + GGUF header ---------------------------------------------------------------------


def _split(name: str) -> tuple[str, str]:
    repo, _, tag = name.partition(":")
    if "/" not in repo:
        repo = f"library/{repo}"
    return repo, tag or "latest"


def _get(url: str, headers: dict[str, str], timeout: float = 30) -> bytes:
    req = urllib.request.Request(url, headers=headers)  # noqa: S310 - fixed https registry URL
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        data: bytes = resp.read()
        return data


def parse_gguf_header(data: bytes) -> dict[str, Any]:
    """Return the key/value metadata from the start of a GGUF file (arrays are skipped)."""
    if data[:4] != b"GGUF":
        raise ValueError("not a GGUF file")
    off = 8
    _, n_kv = struct.unpack_from("<QQ", data, off)
    off += 16
    sizes = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
    fmts = {
        0: "<B",
        1: "<b",
        2: "<H",
        3: "<h",
        4: "<I",
        5: "<i",
        6: "<f",
        7: "<?",
        10: "<Q",
        11: "<q",
        12: "<d",
    }

    def read_str() -> str:
        nonlocal off
        (length,) = struct.unpack_from("<Q", data, off)
        off += 8
        text = data[off : off + length].decode("utf-8", "replace")
        off += length
        return text

    def read_value(kind: int) -> Any:
        nonlocal off
        if kind == 8:
            return read_str()
        if kind == 9:  # array: skip contents
            (elem,) = struct.unpack_from("<I", data, off)
            (count,) = struct.unpack_from("<Q", data, off + 4)
            off += 12
            if elem == 8:
                for _ in range(count):
                    read_str()
            else:
                off += sizes[elem] * count
            return None
        (value,) = struct.unpack_from(fmts[kind], data, off)
        off += sizes[kind]
        return value

    meta: dict[str, Any] = {}
    for _ in range(n_kv):
        key = read_str()
        (kind,) = struct.unpack_from("<I", data, off)
        off += 4
        meta[key] = read_value(kind)
    return meta


def kv_cache_gb(meta: dict[str, Any], context: int) -> float | None:
    arch = meta.get("general.architecture")
    layers = meta.get(f"{arch}.block_count")
    kv_heads = meta.get(f"{arch}.attention.head_count_kv")
    heads = meta.get(f"{arch}.attention.head_count")
    width = meta.get(f"{arch}.embedding_length")
    key_len = meta.get(f"{arch}.attention.key_length")
    value_len = meta.get(f"{arch}.attention.value_length")
    if not isinstance(layers, int) or not isinstance(kv_heads, int):
        return None
    if not isinstance(key_len, int) and isinstance(width, int) and isinstance(heads, int) and heads:
        key_len = width // heads
    if not isinstance(value_len, int):
        value_len = key_len
    if not isinstance(key_len, int) or not isinstance(value_len, int):
        return None
    return context * layers * kv_heads * (key_len + value_len) * KV_BYTES_PER_VALUE / GB


def rough_estimate(name: str, download_gb: float, max_context: int | None = None) -> ModelEstimate:
    """Rule of thumb when exact numbers are unavailable: weights + 1.2x weights + overhead.

    Deliberately high: hybrid models (per-layer settings) usually need less.
    """
    kv = download_gb * 1.2
    return ModelEstimate(
        name,
        round(download_gb, 2),
        max_context,
        round(download_gb, 2),
        round(kv, 2),
        round(download_gb + kv + OVERHEAD_GB, 1),
        exact=False,
    )


def registry_estimate(name: str, context: int = AGENT_CONTEXT) -> ModelEstimate:
    """Estimate running memory for ``name`` from the Ollama registry, without downloading it."""
    repo, tag = _split(name)
    manifest = json.loads(
        _get(
            f"{REGISTRY}/{repo}/manifests/{tag}",
            {"Accept": "application/vnd.docker.distribution.manifest.v2+json"},
        )
    )
    layers = manifest.get("layers", [])
    download = sum(int(layer.get("size", 0)) for layer in layers) / GB
    model = next(
        (ly for ly in layers if str(ly.get("mediaType", "")).endswith("image.model")), None
    )
    if model is None:
        return rough_estimate(name, download)
    weights = int(model.get("size", 0)) / GB
    try:
        meta = parse_gguf_header(
            _get(
                f"{REGISTRY}/{repo}/blobs/{model['digest']}",
                {"Range": "bytes=0-16000000"},
                timeout=60,
            )
        )
    except (ValueError, struct.error, OSError):
        return rough_estimate(name, download)
    arch = meta.get("general.architecture")
    max_ctx = meta.get(f"{arch}.context_length")
    kv = kv_cache_gb(meta, context)
    if kv is None:
        return rough_estimate(name, download, max_ctx if isinstance(max_ctx, int) else None)
    return ModelEstimate(
        name=name,
        download_gb=round(download, 2),
        max_context=max_ctx if isinstance(max_ctx, int) else None,
        weights_gb=round(weights, 2),
        kv_gb=round(kv, 2),
        need_gb=round(weights + kv + OVERHEAD_GB, 1),
        context=context,
    )


# -- on-demand Ollama server --------------------------------------------------------------------

OLLAMA_URL = "http://127.0.0.1:11434"
# Same settings Homebrew's service uses; the memory estimate assumes the q8_0 KV cache.
SERVER_ENV = {"OLLAMA_FLASH_ATTENTION": "1", "OLLAMA_KV_CACHE_TYPE": "q8_0"}


def ollama_running(timeout: float = 1.0) -> bool:
    try:
        _get(f"{OLLAMA_URL}/api/version", {}, timeout=timeout)
        return True
    except OSError:
        return False


def start_ollama_server(log_path: Path, wait_seconds: float = 20) -> subprocess.Popen[bytes] | None:
    """Start `ollama serve` for this session if no server is running. Returns the process we
    started (to stop later), or None if one was already running or it could not start."""
    import os
    import time

    if ollama_running():
        return None
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log = log_path.open("ab")
    try:
        proc = subprocess.Popen(
            ["ollama", "serve"],
            stdout=log,
            stderr=log,
            env={**os.environ, **SERVER_ENV},
            start_new_session=True,  # not tied to the terminal; we stop it ourselves
        )
    except OSError:
        log.close()
        return None
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if ollama_running(timeout=0.5):
            return proc
        if proc.poll() is not None:
            return None
        time.sleep(0.3)
    return proc


def stop_ollama_server(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def models_dir() -> Path:
    import os

    return Path(os.environ.get("OLLAMA_MODELS", Path.home() / ".ollama" / "models"))


def installed_models(root: Path | None = None) -> list[str]:
    """Installed model names, read from Ollama's manifest folders (no server needed).

    Layout: <dir>/<registry>/<namespace>/<model>/<tag>, where <dir> is ``manifests`` (pulled
    models) or ``manifests-v2`` (newer Ollama; entries are symlinks into ``blobs``, and models
    made with ``ollama create`` live only here). The "library" namespace is left out of the
    name, as ``ollama list`` does.
    """
    base = root or models_dir()
    names: set[str] = set()
    for folder in ("manifests", "manifests-v2"):
        top = base / folder
        if not top.is_dir():
            continue
        for tag_file in top.glob("*/*/*/*"):
            if not (tag_file.is_file() or tag_file.is_symlink()):
                continue
            namespace, model, tag = tag_file.parts[-3], tag_file.parts[-2], tag_file.parts[-1]
            prefix = "" if namespace == "library" else f"{namespace}/"
            names.add(f"{prefix}{model}:{tag}")
    return sorted(names)


# -- curated choices --------------------------------------------------------------------------

# Models known to fit Codex's ~64K-token prompt (max context >= 128K) and to support tools,
# strongest first. Sizes are not hard-coded: each is estimated live for the user's machine.
CANDIDATES: list[tuple[str, str]] = [
    ("qwen3-coder:30b", "coding specialist"),
    ("devstral:24b", "built for agent-style coding"),
    ("gpt-oss:20b", "strong all-rounder"),
    ("qwen3:4b", "small and capable (thinking model)"),
    ("granite4:3b", "lightest"),
]


@dataclass(frozen=True)
class Choice:
    name: str
    note: str
    estimate: ModelEstimate | None
    fit: str  # ok | tight | too_big | unknown (judged on total memory, not momentary free)
    recommended: bool = False


def choices(total_gb: float, estimator: Any = None) -> list[Choice]:
    """Estimate every candidate (in parallel) and recommend the strongest that fits."""
    from concurrent.futures import ThreadPoolExecutor

    estimate_fn = estimator or registry_estimate

    def one(item: tuple[str, str]) -> tuple[str, str, ModelEstimate | None]:
        try:
            return item[0], item[1], estimate_fn(item[0])
        except Exception:
            return item[0], item[1], None

    with ThreadPoolExecutor(max_workers=len(CANDIDATES)) as pool:
        rows = list(pool.map(one, CANDIDATES))
    result: list[Choice] = []
    picked = False
    for name, note, est in rows:
        fit = assess(est.need_gb, total_gb, None).level if est else "unknown"
        recommend = fit == "ok" and not picked
        picked = picked or recommend
        result.append(Choice(name, note, est, fit, recommend))
    if not picked:  # nothing fits comfortably: suggest the smallest known one
        sized = [c for c in result if c.estimate is not None]
        if sized:
            smallest = min(sized, key=lambda c: c.estimate.need_gb if c.estimate else 0.0)
            result = [Choice(c.name, c.note, c.estimate, c.fit, c is smallest) for c in result]
    return result


# -- saved estimates and the Codex-ready variant ----------------------------------------------


def estimates_path() -> Path:
    return router_home() / "models.json"


def save_estimate(local_name: str, estimate: ModelEstimate) -> None:
    path = estimates_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    data[local_name] = asdict(estimate)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def load_estimate(local_name: str) -> ModelEstimate | None:
    try:
        data = json.loads(estimates_path().read_text(encoding="utf-8"))
        bare = local_name.removesuffix(":latest")
        entry = data.get(local_name) or data.get(bare) or data.get(f"{bare}:latest")
        return ModelEstimate(**entry) if isinstance(entry, dict) else None
    except (OSError, json.JSONDecodeError, TypeError):
        return None


def agent_variant_name(name: str) -> str:
    """qwen3:4b -> qwen3-4b-agent:latest (same weights, 64K context for Codex)."""
    base = name.removesuffix(":latest").replace(":", "-").replace("/", "-")
    return f"{base}-agent:latest"


def modelfile(name: str, context: int = AGENT_CONTEXT) -> str:
    return f"FROM {name}\nPARAMETER num_ctx {context}\n"


def set_router_model(router_yaml: Path, model: str) -> None:
    """Point ``ollama.model`` in router.yaml at ``model``, keeping comments and layout."""
    text = router_yaml.read_text(encoding="utf-8") if router_yaml.exists() else ""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if re.match(r"^ollama:\s*(#.*)?$", line)), None)
    entry = f"  model: {model}   # set by agent-router install-model"
    if start is None:
        lines += ["ollama:", "  enabled: true", entry]
    else:
        end = start + 1
        while end < len(lines) and (lines[end].startswith(" ") or not lines[end].strip()):
            end += 1
        for i in range(start + 1, end):
            if re.match(r"^\s+#?\s*model:", lines[i]):
                lines[i] = entry
                break
        else:
            lines.insert(start + 1, entry)
    router_yaml.write_text("\n".join(lines) + "\n", encoding="utf-8")
