from __future__ import annotations

import os
import ssl
from typing import Optional, Tuple

try:  # Optional dependency for a reliable CA bundle
    import certifi  # type: ignore
except Exception:  # pragma: no cover
    certifi = None  # type: ignore


def _get_env_bool(name: str, default: bool = False) -> bool:
    v = os.environ.get(name)
    if v is None:
        return default
    return str(v).strip().lower() in {"1", "true", "yes", "on"}


def pick_ca_bundle_path() -> Tuple[Optional[str], str]:
    """Return (cafile, source) for TLS verification.

    Order of preference:
    1) MEDMIND_CA_BUNDLE env var (explicit override)
    2) SSL_CERT_FILE env var (common Python/openssl override)
    3) REQUESTS_CA_BUNDLE env var (commonly set in dev setups)
    4) certifi bundle if available
    5) None -> use system defaults
    """
    env_vars = [
        ("MEDMIND_CA_BUNDLE", "env:MEDMIND_CA_BUNDLE"),
        ("SSL_CERT_FILE", "env:SSL_CERT_FILE"),
        ("REQUESTS_CA_BUNDLE", "env:REQUESTS_CA_BUNDLE"),
    ]
    for name, label in env_vars:
        path = os.environ.get(name)
        if path and os.path.isfile(path):
            return path, label
    if certifi is not None:
        try:
            return certifi.where(), "certifi"
        except Exception:
            pass
    return None, "system"


def make_ssl_context(insecure_env: str = "MEDMIND_INSECURE_TLS") -> Optional[ssl.SSLContext]:
    """Create an SSL context honoring our env-based configuration.

    - If MEDMIND_INSECURE_TLS=1, returns an unverified context (discouraged; dev only).
    - Otherwise, uses CA bundle from env overrides or certifi, falling back to the system store.
    """
    try:
        if _get_env_bool(insecure_env, False):
            return ssl._create_unverified_context()
        cafile, _ = pick_ca_bundle_path()
        if cafile:
            return ssl.create_default_context(cafile=cafile)
        return ssl.create_default_context()
    except Exception:
        # As a last resort, return None and let callers fall back
        return None


def tls_diagnostics() -> dict:
    """Report how TLS will be configured for outbound HTTPS requests."""
    insecure = _get_env_bool("MEDMIND_INSECURE_TLS", False)
    cafile, source = pick_ca_bundle_path()
    return {
        "insecure_tls": insecure,
        "ca_source": source,
        "ca_file": cafile,
    }

