"""Version format shared by release tooling and the desktop client."""
import re


def version_key(value: str) -> tuple[int, ...]:
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}", value):
        raise ValueError("Use uma versão numérica no formato X.Y.Z.")
    return tuple(map(int, value.split(".")))
