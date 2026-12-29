"""ememdev: Python client for the emem.dev Earth memory protocol.

The distribution and the module are both named ``ememdev``, on purpose:
the shorter name ``emem`` on PyPI belongs to an unrelated project by
another company, and a module named ``emem`` would collide with it on
disk if both were installed.

This package wraps the REST surface of the hosted instance at
https://emem.dev in a thin, typed client. Every call returns the raw JSON
the server emitted; nothing is reshaped, so the ed25519-signed receipts
and content-addressed CIDs are preserved verbatim for citation and
offline verification.

The responder enumerates its own surface: GET /openapi.json lists every
documented path and POST /mcp `tools/list` every MCP tool. Those are the
counts to quote, since a number written down here goes stale the next
time a route lands.

emem.dev needs an emem account for most reads. Make an API key at
https://emem.dev/account/connect#keys and set EMEM_API_KEY, or pass
``api_key=``. The client sends it to its own base URL only.

Quick start:

    from ememdev import Client, current_fact

    em = Client()  # defaults to https://emem.dev, key from $EMEM_API_KEY
    cell = em.locate("Mount Fuji")["cell64"]
    facts = em.recall(cell, bands=["copdem30m.elevation_mean"])
    print(current_fact(facts, "copdem30m.elevation_mean")["value"])
"""

from importlib.metadata import PackageNotFoundError, version as _pkg_version

__all__ = [
    "verify_receipt_offline",
    "verify_facts",
    "Verdict",
    "FactsVerdict",
    "EMEM_DEV_KEY",
    "AsyncClient",
    "Client",
    "current_fact",
    "EmemError",
    "EmemHTTPError",
    "EmemAuthError",
    "EmemRateLimitError",
    "EmemTimeoutError",
    # Signing surface, resolved lazily below so `import ememdev` needs no
    # crypto. Available with the `signing` extra: pip install ememdev[signing].
    "EmemSigner",
    "load_signer",
    "load_or_create_signer",
]

# Keep the base import dependency-light: the client needs httpx, and the
# signer pulls cryptography. Resolve every name on first access
# (PEP 562), so `from ememdev import Client` works as before while
# `ememdev.rlvr` (its training and evaluation helpers use only the standard
# library) imports where httpx is not installed.
_LAZY_EXPORTS = {
    "AsyncClient": ("ememdev.client", "AsyncClient"),
    "Client": ("ememdev.client", "Client"),
    "EmemAuthError": ("ememdev.client", "EmemAuthError"),
    "EmemError": ("ememdev.client", "EmemError"),
    "EmemHTTPError": ("ememdev.client", "EmemHTTPError"),
    "EmemRateLimitError": ("ememdev.client", "EmemRateLimitError"),
    "EmemTimeoutError": ("ememdev.client", "EmemTimeoutError"),
    "current_fact": ("ememdev.client", "current_fact"),
    "EMEM_DEV_KEY": ("ememdev.verify", "EMEM_DEV_KEY"),
    "FactsVerdict": ("ememdev.verify", "FactsVerdict"),
    "Verdict": ("ememdev.verify", "Verdict"),
    "verify_facts": ("ememdev.verify", "verify_facts"),
    "verify_receipt_offline": ("ememdev.verify", "verify_receipt_offline"),
    "EmemSigner": ("ememdev.signing", "EmemSigner"),
    "load_signer": ("ememdev.identity", "load_signer"),
    "load_or_create_signer": ("ememdev.identity", "load_or_create_signer"),
}


def __getattr__(name: str):
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import importlib

    module, attr = target
    return getattr(importlib.import_module(module), attr)

# Single source of truth: the installed distribution's version, which comes
# from pyproject.toml. Keeps __version__ and the client User-Agent from
# drifting out of sync with what actually ships to PyPI.
try:
    __version__ = _pkg_version("ememdev")
except PackageNotFoundError:  # running from a source checkout, not installed
    __version__ = "0+unknown"
