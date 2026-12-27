"""Windows DPAPI 기반 비밀값(API 키 · 패스 토큰) 암호화 및 마스킹 유틸리티."""

from __future__ import annotations

import base64
import ctypes
import logging
import sys
from ctypes import wintypes

logger = logging.getLogger(__name__)

DPAPI_PREFIX = "dpapi:"
PLAIN_PREFIX = "plain:"


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi_protect_bytes(raw: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    buf = ctypes.create_string_buffer(raw, len(raw))
    in_blob = _DATA_BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DATA_BLOB()

    if not crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "DalbitVoiceSecret",
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    ):
        raise ctypes.WinError()

    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect_bytes(encrypted: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    buf = ctypes.create_string_buffer(encrypted, len(encrypted))
    in_blob = _DATA_BLOB(len(encrypted), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DATA_BLOB()
    desc = wintypes.LPWSTR()

    if not crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        ctypes.byref(desc),
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    ):
        raise ctypes.WinError()

    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if desc:
            kernel32.LocalFree(desc)
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


def protect_secret(plaintext: str) -> str:
    """민감 문자열을 현재 Windows 계정 전용 DPAPI 형식으로 암호화한다."""
    raw = (plaintext or "").strip()
    if not raw:
        return ""
    if sys.platform == "win32":
        try:
            encrypted = _dpapi_protect_bytes(raw.encode("utf-8"))
            return DPAPI_PREFIX + base64.b64encode(encrypted).decode("ascii")
        except Exception as exc:
            logger.warning("DPAPI 암호화 실패, plain 폴백 사용: %s", exc)
    return PLAIN_PREFIX + raw


def unprotect_secret(stored: str) -> str:
    """protect_secret으로 저장된 값을 복호화한다. 실패 시 빈 문자열 반환."""
    val = (stored or "").strip()
    if not val:
        return ""
    if val.startswith(DPAPI_PREFIX):
        if sys.platform != "win32":
            logger.warning("비-Windows 환경에서는 DPAPI 비밀값을 복호화할 수 없습니다.")
            return ""
        b64 = val[len(DPAPI_PREFIX):]
        try:
            encrypted = base64.b64decode(b64.encode("ascii"))
            return _dpapi_unprotect_bytes(encrypted).decode("utf-8")
        except Exception as exc:
            logger.warning("DPAPI 복호화 실패: %s", exc)
            return ""
    if val.startswith(PLAIN_PREFIX):
        return val[len(PLAIN_PREFIX):]
    return val


def mask_secret(secret: str) -> str:
    """로그 및 UI 표시용 안전 마스킹."""
    val = (secret or "").strip()
    if not val:
        return ""
    if len(val) < 10:
        return "****"
    return f"{val[:6]}...{val[-4:]}"
