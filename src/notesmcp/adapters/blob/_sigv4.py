"""AWS Signature Version 4 request signing (hand-rolled, no boto3)."""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime
from urllib.parse import quote

_ALGORITHM = "AWS4-HMAC-SHA256"


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _signing_key(secret: str, date: str, region: str, service: str) -> bytes:
    k_date = _hmac(f"AWS4{secret}".encode(), date)
    k_region = _hmac(k_date, region)
    k_service = _hmac(k_region, service)
    return _hmac(k_service, "aws4_request")


def sign_request(
    *,
    method: str,
    path: str,
    region: str,
    service: str,
    access_key: str,
    secret_key: str,
    headers: dict[str, str],
    payload: bytes,
    amz_date: str,
    query: dict[str, str] | None = None,
) -> dict[str, str]:
    """Return the headers to add to authenticate an AWS request.

    `headers` must already include `Host` (and any other headers to sign).
    `amz_date` is the request timestamp in `YYYYMMDDTHHMMSSZ` form — passed
    explicitly so the result is deterministic and testable.
    Returns a dict with `Authorization`, `x-amz-date`, `x-amz-content-sha256`.
    """
    date = amz_date[:8]  # YYYYMMDD
    payload_hash = _sha256_hex(payload)

    # Headers actually signed: the caller's headers + x-amz-date + content hash.
    sign_headers = {k.lower(): v.strip() for k, v in headers.items()}
    sign_headers["x-amz-date"] = amz_date
    sign_headers["x-amz-content-sha256"] = payload_hash

    signed_names = sorted(sign_headers)
    canonical_headers = "".join(f"{n}:{sign_headers[n]}\n" for n in signed_names)
    signed_headers_str = ";".join(signed_names)

    canonical_uri = quote(path, safe="/~")
    if query:
        canonical_query = "&".join(
            f"{quote(k, safe='~')}={quote(v, safe='~')}" for k, v in sorted(query.items())
        )
    else:
        canonical_query = ""

    canonical_request = "\n".join(
        [
            method.upper(),
            canonical_uri,
            canonical_query,
            canonical_headers,
            signed_headers_str,
            payload_hash,
        ]
    )

    scope = f"{date}/{region}/{service}/aws4_request"
    string_to_sign = "\n".join(
        [
            _ALGORITHM,
            amz_date,
            scope,
            _sha256_hex(canonical_request.encode("utf-8")),
        ]
    )

    signing_key = _signing_key(secret_key, date, region, service)
    signature = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    authorization = (
        f"{_ALGORITHM} Credential={access_key}/{scope}, "
        f"SignedHeaders={signed_headers_str}, Signature={signature}"
    )
    return {
        "Authorization": authorization,
        "x-amz-date": amz_date,
        "x-amz-content-sha256": payload_hash,
    }


def amz_datestamp(now: datetime) -> str:
    """Format a datetime as an AWS amz-date (YYYYMMDDTHHMMSSZ, UTC)."""
    return now.strftime("%Y%m%dT%H%M%SZ")
