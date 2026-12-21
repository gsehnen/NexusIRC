"""Make CodeQL findings block the release, even if the SARIF upload succeeded."""
import json
from pathlib import Path
import sys


def check(folder):
    reports = list(folder.glob("*.sarif"))
    if not reports:
        raise ValueError("O CodeQL não gerou relatórios.")
    findings = 0
    for report in reports:
        runs = json.loads(report.read_text(encoding="utf-8"))["runs"]
        if not runs:
            raise ValueError("Relatório do CodeQL sem análises.")
        for run in runs:
            findings += len(run["results"])
    if findings:
        raise ValueError(f"CodeQL encontrou {findings} alerta(s). Confira Security → Code scanning.")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
