"""Functions of ``start-aurafarm.ps1`` in a real Windows PowerShell, with made-up folders."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "start-aurafarm.ps1"
SHELL = shutil.which("powershell")
pytestmark = pytest.mark.skipif(SHELL is None, reason="Windows only")

LOAD = """
param($script, $root)
$ast = [System.Management.Automation.Language.Parser]::ParseFile($script, [ref]$null, [ref]$null)
$kind = [System.Management.Automation.Language.FunctionDefinitionAst]
foreach ($f in $ast.FindAll({ $args[0] -is $kind }, $true)) {
    . ([scriptblock]::Create($f.Extent.Text))
}
Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
$ui = Join-Path $root 'ui'
$venv = Join-Path $root '.venv'
"""


def _run(folder: Path, text: str) -> str:
    script = folder / "test.ps1"
    script.write_text(LOAD + text, encoding="ascii")
    command = [SHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script, SCRIPT, folder]
    done = subprocess.run([str(item) for item in command], capture_output=True, timeout=60)
    return done.stdout.decode(errors="replace") + done.stderr.decode(errors="replace")


def test_a_changed_tsconfig_makes_a_new_build(tmp_path: Path) -> None:
    said = _run(
        tmp_path,
        """
$files = 'src\\a.ts', 'index.html', 'vite.config.ts', 'tsconfig.json', 'package.json',
    'package-lock.json', 'dist\\index.html'
foreach ($name in $files) { New-Item -Force -ItemType File (Join-Path $ui $name) | Out-Null }
$page = Get-Item (Join-Path $ui 'dist\\index.html')
$page.LastWriteTimeUtc = (Get-Date).ToUniversalTime().AddMinutes(1)
"before: $(Test-UiBuild)"
(Get-Item (Join-Path $ui 'tsconfig.json')).LastWriteTimeUtc = $page.LastWriteTimeUtc.AddMinutes(1)
"after: $(Test-UiBuild)"
""",
    )
    assert "before: True" in said, said
    assert "after: False" in said


def test_an_old_python_in_the_venv_is_named(tmp_path: Path) -> None:
    said = _run(
        tmp_path,
        """
$python = Join-Path $root 'python.cmd'
Set-Content $python "@echo False"
Set-Content (Join-Path $root 'requirements.txt') 'x'
try { Install-Python } catch { "stopped" }
""",
    )
    assert "older than 3.12" in said, said
    assert "stopped" in said
