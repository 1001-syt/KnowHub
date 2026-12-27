"""Offline MySQL and document snapshot. Use an encrypted, private backup volume."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

from app.db.connection import database_url
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, inspect, text

PRIVATE_DIRS = ("stage", "project-stage", "versions")
KEYS = ("KH_MODEL_MASTER_KEY", "KH_SERVICE_KEY", "KH_EXECUTION_KEY")


def mysql(url, program, stream):
    args = [
        program,
        "--no-defaults",
        "--protocol=tcp",
        "--host",
        url.host,
        "--port",
        str(url.port),
        "--user",
        url.username,
        "--default-character-set=utf8mb4",
    ]
    if program == "mysqldump":
        args.extend(
            [
                "--single-transaction",
                "--no-tablespaces",
                "--set-gtid-purged=OFF",
                "--hex-blob",
                "--skip-add-drop-table",
            ]
        )
    subprocess.run(
        [*args, url.database],
        env={
            "PATH": os.environ["PATH"],
            "MYSQL_PWD": url.password,
            "SystemRoot": os.environ.get("SystemRoot", ""),
        },
        check=True,
        **stream,
    )


def hashes(folder):
    result = {}
    for p in folder.rglob("*"):
        if p.is_symlink():
            raise ValueError("symbolic link")
        if p.is_file() and p != folder / "manifest.enc":
            with p.open("rb") as f:
                result[p.relative_to(folder).as_posix()] = hashlib.file_digest(
                    f, "sha256"
                ).hexdigest()
    return result


def save(url, root, dest, key):
    box = Fernet(key)
    secrets = {k: os.environ[k] for k in KEYS}
    dest.mkdir(mode=0o700)
    with (dest / "data.sql").open("xb") as f:
        mysql(url, "mysqldump", {"stdout": f})
    for name in PRIVATE_DIRS:
        if (root / name).exists():
            shutil.copytree(root / name, dest / name, symlinks=True)
    bundle = {"keys": secrets, "files": hashes(dest)}
    (dest / "manifest.enc").write_bytes(box.encrypt(json.dumps(bundle).encode()))


def restore(url, root, dest, key):
    bundle = json.loads(Fernet(key).decrypt((dest / "manifest.enc").read_bytes()))
    if bundle["files"] != hashes(dest) or (root.exists() and any(root.iterdir())):
        raise ValueError("invalid snapshot or nonempty volume")
    engine = create_engine(url, hide_parameters=True)
    try:
        if inspect(engine).get_table_names():
            raise ValueError("restore only to a new database")
        with (dest / "data.sql").open("rb") as f:
            mysql(url, "mysql", {"stdin": f})
        root.mkdir(mode=0o700, exist_ok=True)
        for name in PRIVATE_DIRS:
            if (dest / name).exists():
                shutil.copytree(dest / name, root / name)
        files = hashes(root)
        with engine.begin() as c:
            c.execute(text("DELETE FROM login_tokens"))
            c.execute(
                text(
                    "UPDATE job_outbox o JOIN jobs j ON j.id=o.job_id SET o.sent_at=NULL WHERE j.state='queued'"
                )
            )
            rows = c.execute(
                text(
                    "SELECT d.project_id,d.id,v.id,v.digest FROM documents d JOIN document_versions v ON v.document_id=d.id"
                )
            )
            for pid, did, vid, digest in rows:
                if files.get(f"versions/{pid}/{did}/{vid}") != digest:
                    raise ValueError("version digest mismatch")
            schema = inspect(c)
            if schema.has_table("file_versions"):
                versions = c.execute(text("SELECT source_id,path_id,id,digest FROM file_versions"))
                for sid, path_id, vid, digest in versions:
                    if files.get(f"versions/sources/{sid}/{path_id}/{vid}") != digest:
                        raise ValueError("source version digest mismatch")
            if schema.has_table("source_stages"):
                stages = c.execute(
                    text("SELECT items FROM source_stages WHERE state IN ('preview','confirmed')")
                )
                for (items,) in stages:
                    for item in json.loads(items):
                        if (
                            "key" in item
                            and files.get("project-stage/" + item["key"]) != item["digest"]
                        ):
                            raise ValueError("project stage digest mismatch")
    finally:
        engine.dispose()
    return bundle["keys"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("save", "restore"))
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    params = (
        database_url(True),
        Path(os.environ["KH_DOCUMENT_ROOT"]),
        args.directory,
        os.environ["KH_BACKUP_KEY"].encode(),
    )
    if args.action == "save":
        save(*params)
    else:
        keys = restore(*params)
        with Path(os.environ["KH_RECOVERED_KEYS"]).open("x") as f:
            json.dump(keys, f)
