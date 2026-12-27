"""Keys of the optional extras: keys.env in the workspace, or environment variables of the same names."""
from __future__ import annotations

import os

from .util import read_text


def get(cfg, name: str, default: str = "") -> str:
    v = os.environ.get(name, "")
    if not v and (cfg.home / "keys.env").is_file():
        for line in read_text(cfg.home / "keys.env").replace("\ufeff", "").splitlines():
            k, sep, x = line.partition("=")
            if sep and k.strip() == name:
                v = x
    return v.replace("\ufeff", "").strip().strip("\"'") or default
