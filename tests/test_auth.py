from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from google.auth import crypt, jwt

from warning_guide.web.access import NotAllowed
from warning_guide.web.auth import SchedulerGuard

AUDIENCE = "https://warnings.example"
CALLER = "scheduler@project.iam.gserviceaccount.com"


class Issuer:
    """Stands in for Google: a key and the certificate that goes with it."""

    def __init__(self, key_id: str) -> None:
        self.key_id = key_id
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test")])
        now = datetime.now(UTC)
        certificate = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(1)
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=1))
            .sign(key, hashes.SHA256())
        )
        self.certificate = certificate.public_bytes(serialization.Encoding.PEM).decode()
        pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
        self.signer = crypt.RSASigner.from_string(pem, key_id)

    def token(self, **changes: Any) -> str:
        now = int(time.time())
        claims = {
            "iss": "https://accounts.google.com",
            "aud": AUDIENCE,
            "email": CALLER,
            "email_verified": True,
            "iat": now,
            "exp": now + 3600,
            **changes,
        }
        return "Bearer " + jwt.encode(self.signer, claims).decode()


GOOGLE, SOMEBODY = Issuer("one"), Issuer("one")


def guard(**changes: Any) -> SchedulerGuard:
    return SchedulerGuard(
        AUDIENCE, CALLER, **{"certificates": lambda: {"one": GOOGLE.certificate}, **changes}
    )


def test_the_scheduler_may_poll() -> None:
    guard().check(GOOGLE.token())


@pytest.mark.parametrize(
    "authorization",
    [
        "",
        "Bearer",
        "Bearer nonsense",
        "Basic abc",
        SOMEBODY.token(),
        GOOGLE.token(aud="https://other.example"),
        GOOGLE.token(iss="https://evil.example"),
        GOOGLE.token(email="somebody@project.iam.gserviceaccount.com"),
        GOOGLE.token(email_verified=False),
        GOOGLE.token(exp=int(time.time()) - 60, iat=int(time.time()) - 3600),
    ],
)
def test_nobody_else_may(authorization: str) -> None:
    with pytest.raises(NotAllowed):
        guard().check(authorization)


def test_certificates_are_kept_and_renewed() -> None:
    calls = []
    now = [0.0]
    other = Issuer("two")

    def fetch() -> dict[str, str]:
        calls.append(now[0])
        return {"one": GOOGLE.certificate} if len(calls) == 1 else {"two": other.certificate}

    checked = guard(certificates=fetch, clock=lambda: now[0])
    checked.check(GOOGLE.token())
    now[0] = 30
    checked.check(GOOGLE.token())
    with pytest.raises(NotAllowed):
        checked.check(other.token())
    assert calls == [0]
    now[0] = 90
    checked.check(other.token())
    assert calls == [0, 90]


def test_without_certificates_nobody_gets_in() -> None:
    def fetch() -> dict[str, str]:
        raise httpx.ConnectError("no network")

    with pytest.raises(NotAllowed):
        guard(certificates=fetch).check(GOOGLE.token())


def test_settings_are_required() -> None:
    with pytest.raises(ValueError, match="audience"):
        SchedulerGuard("", CALLER)
