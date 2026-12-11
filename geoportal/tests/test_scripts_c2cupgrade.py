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
# ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, LIABILITY, OR CONSEQUENTIAL DAMAGES
# (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;
# LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND
# ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
# (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
# SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

# The views and conclusions contained in the software and documentation are those
# of the authors and should not be interpreted as representing official policies,
# either expressed or implied, of the FreeBSD Project.

"""Tests for the style fixes of the upgrade script."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from c2cgeoportal_geoportal.scripts.c2cupgrade import (
    _use_create_template_prettierignore,  # pylint: disable=protected-access
)

if TYPE_CHECKING:
    from pathlib import Path


def test_no_create_template(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without create template the project file is left untouched."""
    monkeypatch.chdir(tmp_path)
    project_ignore = tmp_path / ".prettierignore"
    project_ignore.write_text("*.min.js\n", encoding="utf8")

    with _use_create_template_prettierignore():
        assert project_ignore.read_text(encoding="utf8") == "*.min.js\n"

    assert project_ignore.read_text(encoding="utf8") == "*.min.js\n"


def test_swap_and_restore(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The create template file is used during the context and the project file is restored."""
    monkeypatch.chdir(tmp_path)
    template_dir = tmp_path / "CONST_create_template"
    template_dir.mkdir()
    (template_dir / ".prettierignore").write_text(
        "*.min.js\n**/js/apps/Controller*.js\n",
        encoding="utf8",
    )
    project_ignore = tmp_path / ".prettierignore"
    project_ignore.write_text("*.min.js\n", encoding="utf8")

    with _use_create_template_prettierignore():
        assert project_ignore.read_text(encoding="utf8") == "*.min.js\n**/js/apps/Controller*.js\n"

    assert project_ignore.read_text(encoding="utf8") == "*.min.js\n"


def test_swap_without_project_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A project file created for the context is removed at the end."""
    monkeypatch.chdir(tmp_path)
    template_dir = tmp_path / "CONST_create_template"
    template_dir.mkdir()
    (template_dir / ".prettierignore").write_text("*.min.js\n", encoding="utf8")
    project_ignore = tmp_path / ".prettierignore"

    with _use_create_template_prettierignore():
        assert project_ignore.read_text(encoding="utf8") == "*.min.js\n"

    assert not project_ignore.exists()


def test_restore_on_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The project file is restored even when the context body fails."""
    monkeypatch.chdir(tmp_path)
    template_dir = tmp_path / "CONST_create_template"
    template_dir.mkdir()
    (template_dir / ".prettierignore").write_text("*.min.js\n**/js/apps/Controller*.js\n", encoding="utf8")
    project_ignore = tmp_path / ".prettierignore"
    project_ignore.write_text("*.min.js\n", encoding="utf8")

    with pytest.raises(RuntimeError, match="boom"), _use_create_template_prettierignore():
        raise RuntimeError("boom")

    assert project_ignore.read_text(encoding="utf8") == "*.min.js\n"
