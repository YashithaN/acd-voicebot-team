"""Tests for sensitive-text redaction."""

from context_reasoning.privacy import redact_sensitive_text


def test_redacts_email_addresses():
    text = "Contact alex.reader@example.org or ops@example.com."

    assert redact_sensitive_text(text) == (
        f"Contact [REDACTED] or [REDACTED]."
    )


def test_redacts_credentials_in_assignments():
    text = 'api_key="test-key-value" password: summer-test token=opaque-token'

    assert redact_sensitive_text(text) == (
        "api_key=[REDACTED] password: [REDACTED] token=[REDACTED]"
    )


def test_redacts_bearer_tokens_jwts_and_common_api_key_formats():
    text = (
        "Authorization: Bearer abc.def_123 "
        "JWT eyJhbGciOi.testpayload.signature "
        "sk-test_12345678901234567890 "
        "ghp_abcdefghijklmnopqrstuvwxyz123456 "
        "AKIA1234567890ABCDEF"
    )

    assert redact_sensitive_text(text) == (
        "Authorization: Bearer [REDACTED] "
        "JWT [REDACTED] [REDACTED] [REDACTED] [REDACTED]"
    )


def test_redacts_phone_numbers_as_personal_contact_details():
    text = "Call +1 (415) 555-2671 or 212.555.0184."

    assert redact_sensitive_text(text) == (
        "Call [REDACTED] or [REDACTED]."
    )


def test_preserves_ordinary_text_and_is_idempotent():
    text = "The project status is in progress; item-001 supports this."

    redacted = redact_sensitive_text(text)

    assert redacted == text
    assert redact_sensitive_text(redacted) == redacted
