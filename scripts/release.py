"""Prepare a version locally and validate the exact notes used by GitHub Releases."""
import argparse
from pathlib import Path
import re

from nexusirc import __version__
from nexusirc.version import version_key

ROOT = Path(__file__).resolve().parents[1]


def notes_for(version, text):
    version_key(version)
    parts = re.split(r"^## (.+)$", text, flags=re.MULTILINE)
    versions = parts[1::2]
    if not versions or versions[0] != version:
        raise ValueError("A primeira versão do CHANGELOG.md deve coincidir com a do aplicativo.")
    numbers = [version_key(v) for v in versions]
    if numbers != sorted(set(numbers), reverse=True):
        raise ValueError("Liste cada versão uma vez, em ordem decrescente.")
    notes = parts[2].strip()
    if not notes or len(notes) > 16000:
        raise ValueError("Escreva entre 1 e 16.000 caracteres de novidades.")
    return notes


def prepare(root, current, new, changes):
    if version_key(new) <= version_key(current):
        raise ValueError("A versão precisa aumentar.")
    if not changes or any(not line.strip() or len(line.splitlines()) > 1 for line in changes):
        raise ValueError("Informe pelo menos uma novidade, uma por argumento.")
    source = root / "nexusirc/__init__.py"
    log = root / "CHANGELOG.md"
    code = source.read_text(encoding="utf-8")
    marker = f'__version__ = "{current}"'
    if code.count(marker) != 1:
        raise ValueError("Confira a versão em nexusirc/__init__.py.")
    previous = log.read_text(encoding="utf-8")
    notes_for(current, previous)
    entries = "\n".join(f"- {line.strip()}" for line in changes)
    updated = previous.replace(f"\n## {current}\n", f"\n## {new}\n\n{entries}\n\n## {current}\n", 1)
    notes_for(new, updated)
    log.write_text(updated, encoding="utf-8")
    source.write_text(code.replace(marker, f'__version__ = "{new}"'), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    update = commands.add_parser("prepare")
    update.add_argument("version")
    update.add_argument("changes", nargs="+")
    commands.add_parser("notes")
    version = commands.add_parser("version")
    version.add_argument("--previous", default="")
    args = parser.parse_args()
    try:
        if args.cmd == "prepare":
            prepare(ROOT, __version__, args.version, args.changes)
            print(f"Versão {args.version} preparada. Confira git diff antes de enviar.")
            return
        notes = notes_for(__version__, (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
        if args.cmd == "notes":
            print(notes)
        else:
            if args.previous and version_key(__version__) < version_key(args.previous):
                raise ValueError("A versão é anterior à última publicação.")
            print(__version__)
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
