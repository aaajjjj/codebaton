"""agent-router: failover router for coding agents."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("agent-router")  # single source of truth: pyproject.toml
except PackageNotFoundError:  # running from a source tree that is not installed
    __version__ = "0.1.0"
