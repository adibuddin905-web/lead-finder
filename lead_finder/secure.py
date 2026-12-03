"""Encrypted storage for secrets (Apps Script secret, API keys).

On Windows the data is encrypted with the Windows Data Protection API (DPAPI), which ties it
to the logged-in Windows user. Nothing secret is ever stored in the EXE, the repository,
settings.json or the logs.

On non-Windows systems (only used for automated tests) a plain fallback is used; it is NOT secure.
"""
import base64
import ctypes
import json
import os
import sys
from ctypes import wintypes

from . import paths

_MAGIC_DPAPI = b"LFD1"
_MAGIC_PLAIN = b"LFP1"


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, encrypt: bool) -> bytes:
    crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    buf = ctypes.create_string_buffer(data, len(data))
    inp = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    fn = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    if not fn(ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("Windows could not encrypt/decrypt the saved secrets.")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def protect(data: bytes) -> bytes:
    if sys.platform.startswith("win"):
        return _MAGIC_DPAPI + _dpapi(data, True)
    return _MAGIC_PLAIN + base64.b64encode(data)


def unprotect(blob: bytes) -> bytes:
    if blob.startswith(_MAGIC_DPAPI):
        return _dpapi(blob[len(_MAGIC_DPAPI):], False)
    if blob.startswith(_MAGIC_PLAIN):
        return base64.b64decode(blob[len(_MAGIC_PLAIN):])
    raise ValueError("Unknown secrets format")


class SecretStore:
    """Small key/value store of secrets, encrypted as one file."""

    def __init__(self, path=None):
        self.path = path or paths.secrets_path()

    def _load(self) -> dict:
        try:
            raw = open(self.path, "rb").read()
        except FileNotFoundError:
            return {}
        try:
            return json.loads(unprotect(raw).decode("utf-8"))
        except Exception:
            return {}

    def get(self, key: str, default: str = "") -> str:
        return self._load().get(key, default)

    def set(self, key: str, value: str) -> None:
        data = self._load()
        if value:
            data[key] = value
        else:
            data.pop(key, None)
        blob = protect(json.dumps(data).encode("utf-8"))
        tmp = str(self.path) + ".tmp"
        with open(tmp, "wb") as f:
            f.write(blob)
        if not sys.platform.startswith("win"):
            os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def has(self, key: str) -> bool:
        return bool(self.get(key))
