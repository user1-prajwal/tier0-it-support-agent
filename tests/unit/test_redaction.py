from app.llm.redact import redact

JWT = "eyJ" + "hbGciOiJIUzI1NiJ9" + "." + "eyJzdWIiOiIxIn0abc" + "." + "c2lnbmF0dXJlMTIz"
BEGIN, END = "-----BEGIN " + "RSA PRIVATE KEY-----", "-----END " + "RSA PRIVATE KEY-----"

# (text containing a secret, the secret part that must not survive)
SECRETS = [
    ("Authorization: Bearer abc123def456ghi789jkl012", "abc123def456ghi789jkl012"),
    ('curl -H "Authorization: Bearer ' + JWT + '" https://x.example', JWT),
    ("my token is bearer 9f8e7d6c5b4a39281706f5e4", "9f8e7d6c5b4a39281706f5e4"),
    ("it fails with password=hunter2hunter2 set", "hunter2hunter2"),
    ('DB_PASSWORD="s3cr3t value here"', "s3cr3t value here"),
    ('{"api_key": "abcd1234efgh5678"}', "abcd1234efgh5678"),
    (f"{BEGIN}\nMIIEowIBAAKCAQEAfakebody\n{END}", "MIIEowIBAAKCAQEAfakebody"),
    (f"I pasted {BEGIN}\nMIIEowIBAAKCAQEAfakebody and lost the rest", "MIIEowIBAAKCAQEAfakebody"),
    ("key gsk_" + "Ab12" * 10, "Ab12" * 10),
    ("key sk-" + "Zz9y" * 8, "Zz9y" * 8),
    ("id AKIA" + "Q7W8E9R0T1Y2U3I4", "Q7W8E9R0T1Y2U3I4"),
    ("tok ghp_" + "a1B2c3D4e5" * 4, "a1B2c3D4e5" * 4),
    # ("digest " + "0123456789abcdef" * 3, "0123456789abcdef" * 3),
]

# Text a support question or document really contains. None of it may change.
ORDINARY = [
    "Please unlock the account for alice@demo.local: she is locked out after five failures.",
    "Error VPN-809 on vpn.demo.local port 443 for request ARQ-2607 and asset LT-4826.",
    "The gateway gw-vpn-07.demo.local uses vault label EMBER-VAULT-2 and policy POL-SEC-014.",
    "How do I reset my password? My token expired yesterday.",
    "Bearer authentication is described in the VPN guide.",
    "Open https://portal.demo.local/reset?user=alice and follow the steps.",
    "Northstar Connect 5.4 requires version 5.4.2 or later.",
    "What is the recovery record 3f9a1c0b7d2e4a58b6c1d0e9f8a7b6c5 for device LT-4826?",
    "Digest " + "0123456789abcdef" * 4 + " matches the installer.",
    "Device id 7c9e6679-7425-40de-944b-e07fc1f90ae7 is registered.",
    "Serial SN" + "A1B2C3D4E5F6" * 3 + " was returned.",
]


def test_secret_shaped_text_is_redacted():
    for text, secret in SECRETS:
        cleaned = redact(text)
        assert secret not in cleaned, text
        assert "[REDACTED]" in cleaned, text


def test_ordinary_support_text_is_untouched_and_redaction_is_idempotent():
    for text in ORDINARY:
        assert redact(text) == text
    for text, _ in SECRETS:
        assert redact(redact(text)) == redact(text)