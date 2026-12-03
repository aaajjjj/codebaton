"""Resolve plug-ins named in config: a built-in short name or ``package.module:Class``."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

from agent_router.config import ProviderConfig
from agent_router.core.usage_cache import UsageCache
from agent_router.plugins.base import Executor, ProviderAdapter, UsageReader
from agent_router.plugins.executors.local import LocalExecutor
from agent_router.plugins.providers.claude_code import ClaudeCodeAdapter
from agent_router.plugins.providers.codex import CodexAdapter
from agent_router.plugins.usage.cached import CachedUsageReader
from agent_router.plugins.usage.codex_logs import CodexLogsReader

PROVIDERS: dict[str, type[Any]] = {"claude_code": ClaudeCodeAdapter, "codex": CodexAdapter}
EXECUTORS: dict[str, type[Any]] = {"local": LocalExecutor}
DEFAULT_READER = {"claude_code": "reported", "codex": "codex_logs"}


class PluginError(LookupError):
    pass


def _import(spec: str) -> type[Any]:
    module_name, _, attr = spec.partition(":")
    if not module_name or not attr:
        raise PluginError(f"plug-in '{spec}' must be a built-in name or 'module:Class'")
    try:
        obj = getattr(importlib.import_module(module_name), attr)
    except (ImportError, AttributeError) as exc:
        raise PluginError(f"cannot load plug-in '{spec}': {exc}") from exc
    if not isinstance(obj, type):
        raise PluginError(f"plug-in '{spec}' is not a class")
    return obj


def make_executor(name: str) -> Executor:
    cls = EXECUTORS.get(name) or _import(name)
    executor = cls()
    if not isinstance(executor, Executor):
        raise PluginError(f"executor '{name}' does not implement Executor")
    return executor


def make_adapter(provider: ProviderConfig, executor: Executor) -> ProviderAdapter:
    name = provider.adapter_name
    cls = PROVIDERS.get(name) or _import(name)
    adapter = cls(executor)
    if not isinstance(adapter, ProviderAdapter):
        raise PluginError(f"provider '{name}' does not implement ProviderAdapter")
    return adapter


def make_usage_reader(provider: ProviderConfig) -> UsageReader | None:
    """Return the configured reader, or None if the provider has no known reader."""
    usage = provider.usage
    name = usage.reader or DEFAULT_READER.get(provider.adapter_name)
    if name is None:
        return None
    path = Path(usage.path).expanduser() if usage.path else None
    reader: object
    if name == "reported":
        # Real percentages the provider reported with its last reply (see usage_cache.py).
        cache = UsageCache(path) if path else UsageCache()
        reader = CachedUsageReader(provider.name, cache, window=usage.window)
    elif name == "codex_logs":
        reader = CodexLogsReader(path=path, window=usage.window)
    elif name == "manual":
        return None  # the budget manager owns the manual counter
    else:
        reader = _import(name)()
    if not isinstance(reader, UsageReader):
        raise PluginError(f"usage reader '{name}' does not implement UsageReader")
    return reader
