"""TLS context helpers for MOEX ISS using the normal verified certificate chain."""
from __future__ import annotations

import os
import ssl
from pathlib import Path


def create_iss_ssl_context() -> ssl.SSLContext:
    """Create a verified TLS context, optionally with an explicit CA bundle.

    MOEX moved its public TLS endpoints to certificates issued by the Russian
    National Certification Authority. Callers may set MOEX_CA_BUNDLE to a PEM
    bundle containing the system roots plus the official Russian root and
    issuing certificates. Certificate and hostname verification stay enabled.
    """
    bundle = os.environ.get("MOEX_CA_BUNDLE", "").strip()
    if not bundle:
        return ssl.create_default_context()
    path = Path(bundle)
    if not path.is_file():
        raise FileNotFoundError(f"MOEX_CA_BUNDLE does not exist: {path}")
    return ssl.create_default_context(cafile=str(path))
