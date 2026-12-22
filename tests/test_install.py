"""Exercise the shell installer in an isolated home without downloading packages."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform.startswith("linux"), "Instalador para Linux")
class InstallerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.project = self.home / "Meu IRC"
        (self.project / "nexusirc").mkdir(parents=True)
        for filename in ("install.sh", "run.sh", "nexusirc/nexusirc.svg"):
            shutil.copy2(ROOT / filename, self.project / filename)
        (self.project / "requirements.txt").touch()
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.desktop = self.home / "Área de Trabalho"
        self.apps = self.home / "dados/applications"
        self.env = dict(os.environ, HOME=str(self.home), XDG_DATA_HOME=str(self.home / "dados"),
                        XDG_CONFIG_HOME=str(self.home / "configs"), PIP_NO_INDEX="1",
                        PIP_DISABLE_PIP_VERSION_CHECK="1", PATH=f"{self.bin}:/usr/bin:/bin")
        self.script("xdg-user-dir", 'echo "$HOME/Área de Trabalho"')
        self.env["GIO_MODULE_DIR"] = "/snap/editor/gio-modules"
        self.script("gio", 'test -z "$GIO_MODULE_DIR" && printf "%s\\n" "$@" > "$HOME/gio-args"')

    def script(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)

    def install(self):
        result = subprocess.run(["bash", self.project / "install.sh"], cwd=self.home,
                                env=self.env, text=True, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def test_desktop_entry_and_reinstall(self):
        # Simulate a Python without SQLite ahead of Ubuntu's Python on PATH.
        self.script("python3", "exit 1")
        self.install()
        self.install()
        shortcut = self.desktop / "nexusirc.desktop"
        menu = self.apps / shortcut.name
        self.assertEqual(list(self.desktop.iterdir()), [shortcut])
        self.assertTrue(os.access(shortcut, os.X_OK))
        self.assertEqual(menu.read_bytes(), shortcut.read_bytes())
        self.assertIn(f'Exec="{self.project}/run.sh"', menu.read_text())
        self.assertIn(f"Icon={self.project}/nexusirc/nexusirc.svg", menu.read_text())
        self.assertEqual((self.home / "gio-args").read_text().splitlines(),
                         ["set", str(shortcut), "metadata::trusted", "true"])
        self.assertFalse(list(self.project.glob(".venv-anterior.*")))
        if shutil.which("desktop-file-validate"):
            subprocess.run(["desktop-file-validate", shortcut], check=True)
        # Launch from outside the project with a stub entry point, no GUI or network.
        (self.project / "nexusirc/__main__.py").write_text("import sqlite3; print('OK')\n")
        result = subprocess.run([self.project / "run.sh"], cwd=self.home, check=True,
                                env=self.env, text=True, capture_output=True)
        self.assertEqual(result.stdout.strip(), "OK")

    def test_desktop_fallback_and_disabled_directory(self):
        # Stub pip on an existing venv to keep these cases independent of the host.
        python = self.project / ".venv/bin/python"
        python.parent.mkdir(parents=True)
        python.write_text("#!/bin/sh\nexit 0\n")
        python.chmod(0o755)
        self.script("xdg-user-dir", "exit 1")
        self.script("gio", "exit 1")
        self.desktop.mkdir()
        self.assertIn("Permitir iniciar", self.install())
        self.assertTrue((self.desktop / "nexusirc.desktop").is_file())
        self.script("xdg-user-dir", 'echo "$HOME/"')
        self.assertIn("desativada", self.install())
        self.assertFalse((self.home / "nexusirc.desktop").exists())
        self.assertTrue((self.apps / "nexusirc.desktop").is_file())


@unittest.skipUnless(shutil.which("git"), "Requer Git")
class GitIgnoreTests(unittest.TestCase):
    def test_private_files_ignored_but_sources_included(self):
        with tempfile.TemporaryDirectory() as folder:
            shutil.copy(ROOT / ".gitignore", folder)
            subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
            ignored = [".venv/bin/python", ".venv-anterior.ABC/venv/pyvenv.cfg",
                       "tests/__pycache__/test_ui.pyc", "nexusirc.egg-info/PKG-INFO",
                       "profiles.json", "profiles.tmp", "history.sqlite3", "history.sqlite3-wal",
                       "logs/conversa.txt", "client.pem", "irc.key", ".env", "nexusirc.desktop",
                       "updates.ini", "updates.ini.lock", "NexusIRC-0.1.0.tar.gz", "alerts.ini",
                       "alerts.ini.lock", "NexusIRC-perfis-1.json",
                       "results/python.sarif", "dist/app.whl", "chave.token"]
            sources = ["nexusirc/app.py", "nexusirc/nexusirc.svg", "docs/preview.png",
                       "install.sh", "run.sh", "tests/test_install.py", ".env.example",
                       "LICENSE", "requirements.txt", ".github/workflows/ci.yml", "CHANGELOG.md"]
            result = subprocess.run(["git", "-c", "core.excludesFile=/dev/null", "check-ignore", "--stdin"],
                                    cwd=folder, text=True, input="\n".join(ignored + sources) + "\n",
                                    capture_output=True, check=True)
            self.assertEqual(result.stdout.splitlines(), ignored)
