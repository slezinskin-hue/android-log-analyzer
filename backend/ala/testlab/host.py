"""The Linux host Trade Federation runs on: Ubuntu in WSL2 on Windows (or the local Linux).

Trade Federation (cts-tradefed, catbox-tradefed) officially runs only on 64-bit Linux. On
Windows the Test Lab drives it inside a WSL2 distribution set up as in docs/CTS_VTS.md:
JDK 11, adb and aapt2 on PATH, ``networkingMode=mirrored`` and
``ADB_SERVER_SOCKET=tcp:127.0.0.1:5037`` so the Linux adb uses the Windows adb server and sees
the same devices (emulator-5554 ...).

Suites are installed in ``~/testlab/suites/<suite id>/`` on the Linux file system: Tradefed
on a Windows drive mounted under /mnt is very slow.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from ala.testlab.catalog import SUITES, Suite

ENV_DISTRO = "ALA_WSL_DISTRO"
DEFAULT_DISTRO = "Ubuntu"
SUITES_DIR = "testlab/suites"  # under the Linux user's home
_DISTRO = re.compile(r"^[A-Za-z0-9._-]+$")


class HostError(RuntimeError):
    """The Linux host is missing or not usable (message meant for the user)."""


@dataclass(slots=True)
class Host:
    """Runs bash on the Linux host: ``wsl -d <distro> --exec bash -lc`` on Windows."""

    distro: str | None = None

    def __post_init__(self) -> None:
        if sys.platform == "win32":
            self.distro = self.distro or os.environ.get(ENV_DISTRO) or DEFAULT_DISTRO
            if not _DISTRO.match(self.distro):
                raise HostError(f"invalid WSL distribution name {self.distro!r}")
        else:
            self.distro = None

    @property
    def is_wsl(self) -> bool:
        return self.distro is not None

    def argv(self, script: str) -> list[str]:
        if self.is_wsl:
            assert self.distro is not None
            # --exec: no second shell on the Linux side, so the script arrives unchanged
            return ["wsl.exe", "-d", self.distro, "--exec", "bash", "-lc", script]
        return ["bash", "-lc", script]

    def run(self, script: str, timeout: float = 60) -> subprocess.CompletedProcess[str]:
        env = {**os.environ, "WSL_UTF8": "1"}
        try:
            return subprocess.run(
                self.argv(script),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
                env=env,
            )
        except FileNotFoundError:
            raise HostError(
                "WSL is not installed: run 'wsl --install -d Ubuntu' (see docs/CTS_VTS.md)"
            ) from None
        except subprocess.TimeoutExpired:
            raise HostError(f"the Linux host did not answer within {timeout:.0f} s") from None

    def popen(self, script: str) -> subprocess.Popen[str]:
        """A long-running command with stdout and stderr merged, read line by line."""
        return subprocess.Popen(
            self.argv(script),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env={**os.environ, "WSL_UTF8": "1"},
        )

    def windows_path(self, linux_path: str) -> Path:
        """Where a Linux path is visible to this (Windows) process."""
        if not self.is_wsl:
            return Path(linux_path)
        # \\?\UNC\ lifts the 260-character path limit (Tradefed log paths are long)
        root = Path(f"\\\\?\\UNC\\wsl.localhost\\{self.distro}\\")
        return root.joinpath(*PurePosixPath(linux_path).relative_to("/").parts)

    # -- state ----------------------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        """What is ready: host, Java, adb, the adb server link, devices and installed suites."""
        out: dict[str, Any] = {
            "platform": "wsl" if self.is_wsl else "linux",
            "distro": self.distro,
            "ok": False,
            "problems": [],
        }
        if self.is_wsl and shutil.which("wsl.exe") is None and shutil.which("wsl") is None:
            out["problems"].append("WSL is not installed: run 'wsl --install -d Ubuntu'.")
            return out
        checks = ['echo "home=$HOME"', 'echo "java=$(java -version 2>&1 | head -1)"']
        checks.append('echo "adb=$(adb version 2>/dev/null | sed -n 2p)"')
        checks.append('echo "adb_server_socket=${ADB_SERVER_SOCKET:-}"')
        checks.append('echo "devices=$(adb devices 2>/dev/null | tail -n +2 | tr "\\n" ";")"')
        for s in SUITES:
            launcher = f"$HOME/{SUITES_DIR}/{s.id}/{s.folder}/{s.launcher}"
            checks.append(f'[ -x "{launcher}" ] && echo "suite_{s.id}=installed" || true')
        try:
            res = self.run("; ".join(checks), timeout=60)
        except HostError as exc:
            out["problems"].append(str(exc))
            return out
        if res.returncode != 0 and "home=" not in res.stdout:
            message = (res.stderr or res.stdout).strip().splitlines()
            out["problems"].append(
                f"the WSL distribution {self.distro!r} does not start: "
                + (message[0] if message else f"exit code {res.returncode}")
            )
            return out
        values = dict(line.split("=", 1) for line in res.stdout.splitlines() if "=" in line)
        out["home"] = values.get("home", "")
        out["java"] = values.get("java", "")
        out["adb"] = values.get("adb", "")
        out["adb_server_socket"] = values.get("adb_server_socket", "")
        out["devices"] = [d.split()[0] for d in values.get("devices", "").split(";") if d.strip()]
        out["suites"] = {s.id: values.get(f"suite_{s.id}") == "installed" for s in SUITES}
        if "openjdk" not in out["java"] and "java version" not in out["java"]:
            out["problems"].append("Java is missing on the Linux host (JDK 11 for CTS 11+).")
        if not out["adb"]:
            out["problems"].append("adb is missing on the Linux host (platform-tools).")
        if self.is_wsl and not out["adb_server_socket"]:
            out["problems"].append(
                "ADB_SERVER_SOCKET is not set: the Linux adb would not see the Windows devices."
            )
        out["ok"] = not out["problems"]
        return out

    def suite_dir(self, home: str, s: Suite) -> str:
        return f"{home}/{SUITES_DIR}/{s.id}"


def quote(value: str) -> str:
    return shlex.quote(value)
