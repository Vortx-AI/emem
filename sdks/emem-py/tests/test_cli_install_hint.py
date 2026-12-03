"""`ememdev rlvr` names the package to install instead of printing a traceback."""

from __future__ import annotations

import pathlib
import sys

import pytest

from ememdev.__main__ import main

V = pathlib.Path(__file__).parent / "vectors" / "rlvr"


def test_a_missing_blake3_prints_the_install_line(monkeypatch, capsys):
    # A None entry makes `import blake3` fail, as on an install without it.
    monkeypatch.setitem(sys.modules, "blake3", None)
    code = main(["rlvr", "verify-proof", str(V / "proof-12345.json"), str(V / "anchor-3487000.digicert.tsr")])
    err = capsys.readouterr().err
    assert code == 2
    assert "pip install blake3" in err
    assert "Traceback" not in err


def test_another_import_error_is_not_hidden(monkeypatch):
    from ememdev.rlvr import cli as rlvr_cli

    def boom(_args):
        raise ImportError("something else", name="not_a_dependency")

    monkeypatch.setattr(rlvr_cli, "run", boom)
    with pytest.raises(ImportError):
        main(["rlvr", "verify-proof", "a.json", "b.tsr"])


def test_blake3_is_a_core_dependency():
    text = (pathlib.Path(__file__).parent.parent / "pyproject.toml").read_text("utf-8")
    core = text.split("dependencies = [", 1)[1].split("]", 1)[0]
    assert '"blake3>=' in core
