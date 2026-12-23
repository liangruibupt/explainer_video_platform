"""Shared Foundry helpers: keyless token and resource configuration (docs/FOUNDRY_MEDIA.md s2).

Only environment variables name the resource; nothing here is a secret or an endpoint.
"""
import os

SCOPE = "https://cognitiveservices.azure.com/.default"
_cred = None


def token() -> str:
    """Bearer token from DefaultAzureCredential (managed identity or `az login`). No keys."""
    global _cred
    if _cred is None:
        from azure.identity import DefaultAzureCredential
        _cred = DefaultAzureCredential()
    return _cred.get_token(SCOPE).token


def env(name: str) -> str:
    v = os.environ.get(name, "").strip()
    if not v:
        raise RuntimeError(f"{name} is not set")
    return v
