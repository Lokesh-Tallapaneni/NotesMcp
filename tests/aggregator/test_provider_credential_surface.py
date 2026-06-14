from notesmcp.aggregator.provider import SourceProvider


def test_protocol_declares_credential_schema() -> None:
    """Concrete sources must expose CREDENTIAL_SCHEMA: ClassVar[CredentialSchema]."""
    assert "CREDENTIAL_SCHEMA" in SourceProvider.__annotations__
