from __future__ import annotations

import os
from pathlib import Path


def atomic_write_text(path: Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        try:
            os.replace(temporary, path)
        except OSError as exc:
            error_code = exc.winerror or exc.errno
            if error_code not in {17, 18}:
                raise
            path.write_text(text, encoding="utf-8")
    finally:
        temporary.unlink(missing_ok=True)
