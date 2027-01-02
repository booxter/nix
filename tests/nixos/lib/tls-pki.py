import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

server = os.environ["SERVER_NAME"]
client = os.environ.get("CLIENT_NAME", "")


def test_key(role: str) -> ec.EllipticCurvePrivateKey:
    # Test-only, publicly predictable keys. Cached trust bundles must match
    # certificates rebuilt independently on other builders.
    seed = hashlib.sha256(f"{server}:{client}:{role}".encode()).digest()
    return ec.derive_private_key(int.from_bytes(seed, "big"), ec.SECP384R1())


def subject(name: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])


ca_key = test_key("ca")
ca_name = f"Test CA for {server}"
issuer = subject(ca_name)


def ca_usage() -> x509.KeyUsage:
    return x509.KeyUsage(
        digital_signature=False,
        content_commitment=False,
        key_encipherment=False,
        data_encipherment=False,
        key_agreement=False,
        key_cert_sign=True,
        crl_sign=True,
        encipher_only=None,
        decipher_only=None,
    )


def issue(role: str, name: str, serial: int) -> None:
    key = ca_key if role == "ca" else test_key(role)
    builder = (
        x509.CertificateBuilder()
        .issuer_name(issuer)
        .subject_name(subject(name))
        .public_key(key.public_key())
        .serial_number(serial)
        .not_valid_before(datetime(2020, 1, 1, tzinfo=UTC))
        .not_valid_after(datetime(2120, 1, 1, tzinfo=UTC))
        .add_extension(x509.BasicConstraints(ca=role == "ca", path_length=None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False
        )
    )

    if role == "ca":
        builder = builder.add_extension(ca_usage(), critical=True)
    else:
        if role == "server":
            usage = x509.ExtendedKeyUsageOID.SERVER_AUTH
            builder = builder.add_extension(
                x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False
            )
        else:
            usage = x509.ExtendedKeyUsageOID.CLIENT_AUTH

        builder = builder.add_extension(x509.ExtendedKeyUsage([usage]), critical=False)
        Path(f"{role}.key").write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )

    certificate = builder.sign(ca_key, hashes.SHA384(), ecdsa_deterministic=True)
    Path(f"{role}.crt").write_bytes(certificate.public_bytes(serialization.Encoding.PEM))


issue("ca", ca_name, 1)
issue("server", server, 2)
if client:
    issue("client", client, 3)
for number, (role, name) in enumerate(json.loads(os.environ["CLIENTS"]).items(), start=4):
    issue(role, name, number)
