"""Maintenance backup and disposable database restore check. No HTTP or production restore.

Uses the established age executable and PostgreSQL tools. Secrets stay in server
environment/mounted files. Run as the same OS user as Odoo's filestore.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import uuid
from pathlib import Path

import psycopg2
from psycopg2 import sql


def command(args, **kw):
    result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=900, check=False, **kw)
    if result.returncode:
        diagnostics = os.environ.get("CAMPUS_BACKUP_DIAGNOSTICS")
        if diagnostics:
            path = Path(diagnostics)
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(result.stderr)
        # Native tool diagnostics stay in an operator-only file, never the UI.
        raise RuntimeError(f"{Path(args[0]).name} failed (exit {result.returncode}); inspect restricted server diagnostics.")
    return result.stdout


def connect(database):
    return psycopg2.connect(dbname=database, host=os.environ.get("PGHOST", "db"), port=os.environ.get("PGPORT", "5432"), user=os.environ["PGUSER"], password=os.environ["PGPASSWORD"])


def postgres_tool(name, connection):
    # Newer pg_dump versions can emit settings an older server cannot restore.
    major = connection.server_version // 10000
    matching = Path(f"/usr/lib/postgresql/{major}/bin/{name}")
    if matching.is_file():
        return str(matching)
    executable = shutil.which(name)
    if executable and f"(PostgreSQL) {major}." in command([executable, "--version"]).decode():
        return executable
    raise RuntimeError(f"Install PostgreSQL {major} client tools matching the database server.")


def file_path(root, name):
    # Odoo attachment names are content-addressed paths, never arbitrary files.
    if not re.fullmatch(r"[0-9a-f]{2}/[0-9a-f]{40}", name):
        raise RuntimeError("Invalid filestore reference; backup stopped.")
    if (root / name).is_symlink():
        raise RuntimeError("A filestore attachment cannot be a symbolic link.")
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file() or path.is_symlink():
        raise RuntimeError("A referenced filestore attachment is missing or unsafe.")
    return path


def backup(database, directory, work, backup_id):
    recipient = os.environ.get("CAMPUS_BACKUP_RECIPIENT", "")
    if not recipient.startswith(("age1", "ssh-ed25519 ", "ssh-rsa ")):
        raise RuntimeError("Configure a valid public age recipient on the server.")
    root = Path(os.environ["CAMPUS_DATA_DIR"]) / "filestore" / database
    dump = work / "database.dump"
    bundle = work / "snapshot.tar"
    connection = connect(database)
    try:
        connection.set_session(isolation_level="REPEATABLE READ", readonly=False)
        with connection.cursor() as cursor:
            # Block attachment metadata changes while its matching filestore is copied.
            cursor.execute("SET LOCAL lock_timeout='30s'")
            cursor.execute("LOCK TABLE ir_attachment IN SHARE MODE")
            cursor.execute("SELECT pg_export_snapshot()")
            snapshot = cursor.fetchone()[0]
            cursor.execute("SELECT DISTINCT store_fname FROM ir_attachment WHERE store_fname IS NOT NULL")
            names = sorted(row[0] for row in cursor.fetchall())
            command([postgres_tool("pg_dump", connection), "--format=custom", "--no-owner", "--snapshot=" + snapshot, "--file=" + str(dump), database])
            with tarfile.open(bundle, "w") as archive:
                archive.add(dump, arcname="database.dump", recursive=False)
                for name in names:
                    archive.add(file_path(root, name), arcname="filestore/" + name, recursive=False)
                manifest = work / "manifest.json"
                manifest.write_text(json.dumps({"format": 1, "database": database, "attachments": names}), encoding="utf-8")
                archive.add(manifest, arcname="manifest.json", recursive=False)
    finally:
        connection.rollback()
        connection.close()
    output = directory / (backup_id + ".tar.age")
    pending = directory / (backup_id + ".pending")
    try:
        command(["age", "-r", recipient, "-o", str(pending), str(bundle)])
        pending.chmod(0o600)
        pending.replace(output)
    finally:
        pending.unlink(missing_ok=True)
    return output


def verify(database, encrypted, work):
    identity = Path(os.environ.get("CAMPUS_BACKUP_IDENTITY_FILE", ""))
    if not identity.is_file():
        raise RuntimeError("Mount the private age identity file to verify recovery.")
    restored = work / "restore.tar"
    command(["age", "--decrypt", "-i", str(identity), "-o", str(restored), str(encrypted)])
    extracted = work / "restored"
    extracted.mkdir(mode=0o700)
    with tarfile.open(restored) as archive:
        members = archive.getmembers()
        seen = set()
        for member in members:
            if not member.isfile() or member.name in seen or (member.name not in {"database.dump", "manifest.json"} and not re.fullmatch(r"filestore/[0-9a-f]{2}/[0-9a-f]{40}", member.name)):
                raise RuntimeError("Backup archive contains an unexpected entry.")
            seen.add(member.name)
        if not {"database.dump", "manifest.json"} <= seen:
            raise RuntimeError("Incomplete backup archive.")
        # All members have been constrained to exact relative file paths above.
        archive.extractall(extracted, members=members)
    manifest = json.loads((extracted / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("format") != 1 or manifest.get("database") != database:
        raise RuntimeError("Backup belongs to a different database or format.")
    name = "campus_restorecheck_" + uuid.uuid4().hex
    admin = connect(database)
    admin.autocommit = True
    created = False
    try:
        with admin.cursor() as cursor:
            cursor.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))
            created = True
        command([postgres_tool("pg_restore", admin), "--exit-on-error", "--no-owner", "--dbname=" + name, str(extracted / "database.dump")])
        check = connect(name)
        try:
            with check.cursor() as cursor:
                cursor.execute("SELECT COUNT(*) FROM res_company")
                companies = cursor.fetchone()[0]
                cursor.execute("SELECT COUNT(*) FROM ir_module_module WHERE name='ideastone_campus' AND state='installed'")
                if not companies or not cursor.fetchone()[0]:
                    raise RuntimeError("Restored database failed campus schema checks.")
                cursor.execute("SELECT DISTINCT store_fname FROM ir_attachment WHERE store_fname IS NOT NULL")
                actual = sorted(row[0] for row in cursor.fetchall())
                if actual != manifest["attachments"]:
                    raise RuntimeError("Restored attachment references differ from the snapshot.")
                for filename in actual:
                    file_path(extracted / "filestore", filename)
        finally:
            check.close()
    finally:
        # This exact generated database is the only database this tool may remove.
        if created and re.fullmatch(r"campus_restorecheck_[0-9a-f]{32}", name):
            with admin.cursor() as cursor:
                cursor.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
        admin.close()
    return {"companies": companies, "attachments": len(actual)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("database")
    parser.add_argument("backup_id")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9a-f]{32}", args.backup_id):
        raise RuntimeError("Invalid server backup identifier.")
    directory = Path(os.environ.get("CAMPUS_BACKUP_DIR", "/var/lib/odoo/campus-backups"))
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix="campus-backup-") as temporary:
        work = Path(temporary)
        output = backup(args.database, directory, work, args.backup_id)
        result = {"filename": output.name, "bytes": output.stat().st_size, "verified": False}
        if args.verify:
            result.update(verify(args.database, output, work), verified=True)
        print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as exc:
        print(json.dumps({"error": str(exc)}))
        sys.exit(1)
