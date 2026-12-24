"""Creates a private certificate authority and one certificate per store:  python -m medroute.certs

Runs once as root in its own container. Every store gets only its own key. The app gets only the public CA file.
"""
import datetime as dt
import ipaddress
import os
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

SERVERS = {"postgres": (0, 70, 0o640), "rabbitmq": (100, 101, 0o400), "seaweedfs": (1000, 1000, 0o400)}  # uid, gid, mode of the key
DAYS = 365
PEM, PLAIN = serialization.Encoding.PEM, serialization.NoEncryption()


def name(cn):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def certificate(subject, public_key, issuer, issuer_key, extensions):
    now = dt.datetime.now(dt.timezone.utc)
    b = (x509.CertificateBuilder().subject_name(name(subject)).issuer_name(name(issuer)).public_key(public_key)
         .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
         .not_valid_after(now + dt.timedelta(days=DAYS)))
    for ext, critical in extensions:
        b = b.add_extension(ext, critical)
    return b.sign(issuer_key, hashes.SHA256())


def main(server_dir=Path("/certs"), ca_dir=Path("/ca")):
    ca_file = ca_dir / "ca.crt"
    if ca_file.exists():
        left = x509.load_pem_x509_certificate(ca_file.read_bytes()).not_valid_after_utc - dt.datetime.now(dt.timezone.utc)
        if left > dt.timedelta(days=30) and all((server_dir / s / "tls.crt").exists() for s in SERVERS):
            print("Certificates already exist")
            return
    ca_key = ec.generate_private_key(ec.SECP256R1())  # kept in memory only, never written
    ca = certificate("SplitRestore local CA", ca_key.public_key(), "SplitRestore local CA", ca_key, [
        (x509.BasicConstraints(ca=True, path_length=0), True),
        (x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), False),
        (x509.KeyUsage(False, False, False, False, False, True, True, False, False), True)])
    for server, (uid, gid, mode) in SERVERS.items():
        key = ec.generate_private_key(ec.SECP256R1())
        crt = certificate(server, key.public_key(), "SplitRestore local CA", ca_key, [
            (x509.BasicConstraints(ca=False, path_length=None), True),
            (x509.SubjectAlternativeName([x509.DNSName(server), x509.DNSName("localhost"),
                                          x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False),
            (x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), False),
            (x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)])
        d = server_dir / server
        d.mkdir(parents=True, exist_ok=True)
        (d / "tls.crt").write_bytes(crt.public_bytes(PEM))
        (d / "tls.key").write_bytes(key.private_bytes(PEM, serialization.PrivateFormat.PKCS8, PLAIN))
        os.chown(d / "tls.key", uid, gid)
        (d / "tls.key").chmod(mode)
    # PostgreSQL: passwords are accepted over TLS only
    (server_dir / "postgres" / "pg_hba.conf").write_text("local all all trust\nhostssl all all all scram-sha-256\n")
    ca_dir.mkdir(exist_ok=True)
    ca_file.write_bytes(ca.public_bytes(PEM))
    print("Created a local certificate authority and certificates for " + ", ".join(SERVERS))


if __name__ == "__main__":
    main()
