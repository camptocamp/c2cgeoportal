# Copyright (c) 2026, Camptocamp SA
# All rights reserved.

# Redistribution and use in source and binary forms, with or without
# modification, are permitted provided that the following conditions are met:

# 1. Redistributions of source code must retain the above copyright notice, this
#    list of conditions and the following disclaimer.
# 2. Redistributions in binary form must reproduce the above copyright notice,
#    this list of conditions and the following disclaimer in the documentation
#    and/or other materials provided with the distribution.

# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
# ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
# WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
# DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE LIABLE FOR
# ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES
# (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;
# LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND
# ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
# (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
# SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

# The views and conclusions contained in the software and documentation are those
# of the authors and should not be interpreted as representing official policies,
# either expressed or implied, of the FreeBSD Project.

"""Tests for the pre-commit store repair of the upgrade script."""

from __future__ import annotations

import importlib.util
import sqlite3
from importlib.machinery import SourceFileLoader
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType

MANIFEST = ".pre-commit-hooks.yaml"


def _load_upgrade_script() -> ModuleType:
    script = Path(__file__).resolve().parents[2] / "scripts" / "upgrade"
    # The script has no .py extension to be able to change its language, import it by path.
    loader = SourceFileLoader("c2cgeoportal_upgrade_script", str(script))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _create_store(store_dir: Path, entries: list[tuple[str, str, str]]) -> None:
    store_dir.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(store_dir / "db.db") as db:
        db.executescript(
            "CREATE TABLE repos ("
            "    repo TEXT NOT NULL,"
            "    ref TEXT NOT NULL,"
            "    path TEXT NOT NULL,"
            "    PRIMARY KEY (repo, ref)"
            ");",
        )
        db.executemany("INSERT INTO repos (repo, ref, path) VALUES (?, ?, ?)", entries)


def _stored_paths(store_dir: Path) -> list[str]:
    with sqlite3.connect(store_dir / "db.db") as db:
        return [path for (path,) in db.execute("SELECT path FROM repos").fetchall()]


def test_repair_removes_only_dead_entries(tmp_path: Path) -> None:
    module = _load_upgrade_script()
    store_dir = tmp_path / "pre-commit"

    valid_repo = store_dir / "repoValid"
    valid_repo.mkdir(parents=True)
    (valid_repo / MANIFEST).write_text("[]", encoding="utf-8")

    empty_repo = store_dir / "repoEmpty"
    empty_repo.mkdir(parents=True)  # directory without manifest -> InvalidManifestError

    _create_store(
        store_dir,
        [
            ("https://github.com/valid/repo", "v1.0.0", str(valid_repo)),
            ("https://github.com/empty/repo", "v2.0.0", str(empty_repo)),
            ("https://github.com/old/repo", "v3.0.0", "/tmp/.cache/pre-commit/repoOld"),
        ],
    )

    module._repair_pre_commit_store(str(store_dir))  # pylint: disable=protected-access

    assert _stored_paths(store_dir) == [str(valid_repo)]


def test_repair_without_database(tmp_path: Path) -> None:
    module = _load_upgrade_script()
    store_dir = tmp_path / "pre-commit"

    module._repair_pre_commit_store(str(store_dir))  # pylint: disable=protected-access

    assert not store_dir.exists()


def test_repair_with_corrupted_database(tmp_path: Path) -> None:
    module = _load_upgrade_script()
    store_dir = tmp_path / "pre-commit"
    store_dir.mkdir(parents=True)
    (store_dir / "db.db").write_text("This is not a SQLite database", encoding="utf-8")

    # A corrupted cache must not block the upgrade, the error is only reported.
    module._repair_pre_commit_store(str(store_dir))  # pylint: disable=protected-access

    assert (store_dir / "db.db").read_text(encoding="utf-8") == "This is not a SQLite database"
