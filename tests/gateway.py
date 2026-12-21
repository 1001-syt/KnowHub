"""Loopback-only HTTPS harness using the release proxy routes."""

import datetime as dt
import ipaddress
import os
import ssl
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from app.db.models import Job
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy.orm import Session

ORIGIN = "https://127.0.0.1:18443"


def certificate(folder):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=1))
        .not_valid_after(now + dt.timedelta(hours=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False
        )
        .sign(key, hashes.SHA256())
    )
    (folder / "privkey.pem").write_bytes(
        key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())
    )
    pem = cert.public_bytes(ser.Encoding.PEM)
    (folder / "fullchain.pem").write_bytes(pem)
    return ssl.create_default_context(cadata=pem.decode())


@contextmanager
def proxy(engine, password):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "logs").mkdir()
        (root / "temp").mkdir()
        ctx = certificate(root)
        routes = (Path(__file__).parents[1] / "deploy/nginx.conf").read_text()
        routes = (
            routes.replace("listen 443", "listen 127.0.0.1:18443")
            .replace("/tls/", "")
            .replace("api:8000", "127.0.0.1:18004")
            .replace("web:3000", "127.0.0.1:13004")
        )
        (root / "gateway.conf").write_text(
            "daemon off; master_process off; events {} http {\n" + routes + "\n}"
        )
        cmd = [os.environ["KH_NGINX"], "-p", root.as_posix() + "/", "-c", "gateway.conf"]
        subprocess.run([*cmd, "-t"], cwd=root, check=True)
        with (
            subprocess.Popen(cmd, cwd=root) as proc,
            httpx.Client(base_url=ORIGIN, verify=ctx, trust_env=False, timeout=20) as client,
        ):
            try:
                for _ in range(50):
                    assert proc.poll() is None
                    try:
                        if client.get("/health/live").status_code == 200:
                            break
                    except httpx.ConnectError:
                        pass
                    time.sleep(0.1)
                else:
                    raise RuntimeError("gateway timeout")
                assert client.get("/api/auth/me").status_code == 401
                for path in (
                    "/internal/check",
                    "/internal/run",
                    "/internal/probe",
                    "/api/internal/run",
                ):
                    assert client.get(path).status_code == 404
                csrf = client.get("/api/auth/csrf").json()["csrf"]
                res = client.post(
                    "/api/auth/login",
                    json={"account": "editor", "password": password},
                    headers={"Origin": ORIGIN, "x-csrf-token": csrf},
                )
                assert res.status_code == 204
                cookie = res.headers["set-cookie"].lower()
                assert all(
                    v in cookie
                    for v in ("__host-kh_session", "secure", "httponly", "samesite=strict")
                )
                yield
                with Session(engine) as s:
                    jid = s.query(Job).filter_by(kind="answer", state="succeeded").first().id
                path = f"/api/jobs/{jid}/stream"
                with client.stream("GET", path) as stream:
                    assert "text/event-stream" in stream.headers["content-type"]
                    cursor = next(x[4:] for x in stream.iter_lines() if x.startswith("id: "))
                retry = client.get(path, headers={"Last-Event-ID": cursor})
                ids = [int(x[4:]) for x in retry.text.splitlines() if x.startswith("id: ")]
                assert ids and min(ids) > int(cursor) and "succeeded" in retry.text
                print("TLS, cookie, private routes, SSE resume OK", cursor, ids)
            finally:
                proc.terminate()
                proc.wait(timeout=10)
