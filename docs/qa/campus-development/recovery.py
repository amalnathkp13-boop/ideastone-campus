"""Real encrypted snapshot/restore check using a disposable identity and QA DB."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch

assert env.cr.dbname == "ci" or "advanced_qa" in env.cr.dbname, "Disposable QA database required"  # noqa: F821
with tempfile.TemporaryDirectory(prefix="campus-recovery-qa-") as temporary:
    directory = Path(temporary)
    identity = directory / "identity.txt"
    subprocess.run(["age-keygen", "-o", str(identity)], check=True, capture_output=True)
    identity.chmod(0o600)
    recipient = subprocess.run(["age-keygen", "-y", str(identity)], check=True, capture_output=True, text=True).stdout.strip()
    with patch.dict(os.environ, CAMPUS_BACKUP_RECIPIENT=recipient, CAMPUS_BACKUP_IDENTITY_FILE=str(identity), CAMPUS_BACKUP_DIR=str(directory / "encrypted")):
        policy = env["campus.backup.policy"].create({"name": "Disposable QA encrypted restore proof", "enabled": False, "verify_restore": True})  # noqa: F821
        policy.action_queue()
        env["campus.backup.policy"]._cron_backup()  # noqa: F821
        run = policy.run_ids
        if run.state != "done":
            diagnostic = directory / "encrypted" / (run.name + ".error.log")
            if diagnostic.is_file():
                # Only the native error headline, not SQL statements or copied row data.
                print("Recovery tool error:", "\n".join(line for line in diagnostic.read_text(errors="replace").splitlines() if line.startswith("pg_restore: error:") or line.startswith("pg_dump: error:")))
        assert len(run) == 1 and run.state == "done" and run.verified, run.details
        encrypted = directory / "encrypted" / run.filename
        assert encrypted.is_file() and encrypted.stat().st_size > 0
        run.write({"details": run.details + " QA proof only: its temporary identity and encrypted archive are removed after the test; this is not a production recovery copy."})
        print(json.dumps({"passed": True, "encrypted_bytes": run.size_bytes, "database_filestore_restore_verified": run.verified,
            "disposable_key_and_backup_removed_after_test": True}))
        env.cr.commit()  # noqa: F821
