"""Add a "LiveTranslator" entry to the current user's Start menu.

Re-run it after moving the project folder or changing the Python install:
    python scripts/create_start_menu_shortcut.py
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Values are passed as environment variables, so paths need no quoting here.
CREATE_LINK = """
$ErrorActionPreference = 'Stop'
$link = Join-Path ([Environment]::GetFolderPath('Programs')) 'LiveTranslator.lnk'
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
$s.TargetPath = $env:LT_TARGET
$s.Arguments = $env:LT_ARGS
$s.WorkingDirectory = $env:LT_ROOT
$s.IconLocation = $env:LT_ICON
$s.Description = 'Real-time audio translation subtitles'
$s.Save()
Write-Output "Created: $link"
"""


def main() -> None:
    # pythonw.exe runs without a console window
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.exists():
        sys.exit(f"pythonw.exe not found: {pythonw}")

    env = {
        **os.environ,
        "LT_TARGET": str(pythonw),
        "LT_ARGS": f'"{ROOT / "main.py"}"',
        "LT_ROOT": str(ROOT),  # config.yaml is looked up relative to this
        "LT_ICON": f"{ROOT / 'assets' / 'icon.ico'},0",
    }
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", CREATE_LINK], env=env
    )
    if result.returncode != 0:
        sys.exit("Could not create the shortcut.")
    print(f"Target:  {pythonw} {env['LT_ARGS']}")


if __name__ == "__main__":
    main()
