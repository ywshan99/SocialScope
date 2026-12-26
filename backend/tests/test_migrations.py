import os
from pathlib import Path
import sqlite3
import subprocess
import sys


def test_migration_cycle(tmp_path):
    path = tmp_path / "cycle.db"

    def migrate(*args):
        subprocess.run([sys.executable, "-m", "alembic", *args], check=True,
                       cwd=Path(__file__).resolve().parents[1],
                       env={**os.environ, "SOCIALSCOPE_DB": str(path)})

    migrate("upgrade", "001")
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO subjects (id, name, note, created_at, updated_at) VALUES (1,'test','','t','t')")
        db.execute("INSERT INTO accounts (id, platform, handle, nickname, subject_id, created_at, updated_at) "
                   "VALUES (1,'test','abc','',1,'t','t')")
    db.close()
    migrate("upgrade", "002")
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO raw_items (id,account_id,external_id,version,created_at,updated_at) "
                   "VALUES (1,1,'sample',1,'t','t')")
        db.execute("INSERT INTO raw_revisions VALUES (1,1,'sample text','','','','','t','a.csv','hash',1,'own','test','abc','test',1)")
    db.close()
    migrate("upgrade", "head")
    migrate("check")
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT handle FROM accounts").fetchone() == ("abc",)
        assert db.execute("SELECT expires_at FROM raw_items").fetchone() == (None,)
        assert db.execute("SELECT text FROM raw_revisions").fetchone() == ("sample text",)
        assert db.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name='release_media'").fetchone()
        assert db.execute("PRAGMA foreign_key_list(raw_revisions)").fetchone()[6] == "CASCADE"
    db.close()
    migrate("downgrade", "008")
    with sqlite3.connect(path) as db:
        assert "field_map" not in {row[1] for row in db.execute("pragma table_info(raw_revisions)")}
        assert db.execute("select text from raw_revisions").fetchone() == ("sample text",)
    db.close()
    migrate("upgrade", "009")
    migrate("check")
    with sqlite3.connect(path) as db:
        assert db.execute("select field_map from raw_revisions").fetchone() == (None,)
    db.close()
    migrate("downgrade", "002")
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT text FROM raw_revisions").fetchone() == ("sample text",)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    db.close()
    migrate("downgrade", "001")
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT handle FROM accounts").fetchone() == ("abc",)
    db.close()
    with sqlite3.connect(path) as db:
        assert db.execute("pragma foreign_key_list(accounts)").fetchone()[6] == "CASCADE"
    db.close()
    migrate("downgrade", "base")
    migrate("upgrade", "head")



