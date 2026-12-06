"""Tests for AWS SigV4 request signing."""

from __future__ import annotations

import re
from datetime import datetime

from notesmcp.adapters.blob._sigv4 import (
    _sha256_hex,
    _signing_key,
    amz_datestamp,
    sign_request,
)

_EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

# AWS-published signing-key hex for:
#   secret=wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY date=20150830 region=us-east-1 service=iam
_AWS_PUBLISHED_KEY_HEX = "c4afb1cc5771d871763a393e44b703571b55cc28424d1a5e86da6ed3c154a4b9"


def test_signing_key_matches_aws_published_vector() -> None:
    """kDate/kRegion/kService/kSigning derivation must match the AWS docs example."""
    key = _signing_key(
        "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY",
        "20150830",
        "us-east-1",
        "iam",
    )
    assert key.hex() == _AWS_PUBLISHED_KEY_HEX


def test_sha256_hex_empty_payload() -> None:
    assert _sha256_hex(b"") == _EMPTY_SHA256


def test_amz_datestamp_format() -> None:
    assert amz_datestamp(datetime(2015, 8, 30, 12, 36, 0)) == "20150830T123600Z"


def test_sign_request_deterministic_and_structured() -> None:
    """Same inputs produce identical output; Authorization has the required fields."""
    kwargs: dict = dict(
        method="GET",
        path="/my-key",
        region="us-east-1",
        service="s3",
        access_key="AKIAIOSFODNN7EXAMPLE",
        secret_key="wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY",
        headers={"Host": "mybucket.s3.amazonaws.com"},
        payload=b"",
        amz_date="20150830T123600Z",
    )
    result1 = sign_request(**kwargs)
    result2 = sign_request(**kwargs)
    assert result1 == result2

    auth = result1["Authorization"]
    assert auth.startswith("AWS4-HMAC-SHA256 Credential=")
    assert "SignedHeaders=" in auth
    sig_match = re.search(r"Signature=([0-9a-f]+)", auth)
    assert sig_match is not None
    assert len(sig_match.group(1)) == 64


def test_sign_request_empty_payload_hash() -> None:
    """x-amz-content-sha256 for an empty body must equal the empty-SHA256 constant."""
    result = sign_request(
        method="GET",
        path="/",
        region="us-east-1",
        service="service",
        access_key="AKIAIOSFODNN7EXAMPLE",
        secret_key="wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY",
        headers={"Host": "example.amazonaws.com"},
        payload=b"",
        amz_date="20150830T123600Z",
    )
    assert result["x-amz-content-sha256"] == _EMPTY_SHA256


def test_the_aws_published_get_object_example() -> None:
    """AWS's documented "GET Object" signature (Signature V4, header authentication)."""
    signed = sign_request(
        method="GET",
        path="/test.txt",
        region="us-east-1",
        service="s3",
        access_key="AKIAIOSFODNN7EXAMPLE",
        secret_key="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
        headers={"Host": "examplebucket.s3.amazonaws.com", "Range": "bytes=0-9"},
        payload=b"",
        amz_date="20130524T000000Z",
    )
    assert signed["Authorization"] == (
        "AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20130524/us-east-1/s3/aws4_request, "
        "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date, "
        "Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"
    )
