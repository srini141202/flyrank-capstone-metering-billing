"""Creates API keys and hashes them. No database, no HTTP."""

import hashlib
import secrets

def generate_api_key() -> str:
    """Return a new random API key that is practically impossible to guess."""
    return secrets.token_urlsafe(32)


def hash_api_key(key: str) -> str:
    """Return the SHA-256 hash of the key, as 64 hexadecimal characters."""
    key_bytes = key.encode()
    key_hash = hashlib.sha256(key_bytes)
    return key_hash.hexdigest()