from __future__ import annotations

import os
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    args = list(argv if argv is not None else sys.argv)
    try:
        from . import binding_cli, hook_config, session_launch
    except ImportError:
        from codex_balance import binding_cli, hook_config, session_launch

    binding_result = binding_cli.run_binding_command(
        args,
        wrapper_executable=Path(sys.executable),
    )
    if binding_result is not None:
        return binding_result

    if "--session-start" in args:
        return session_launch.run_session_start()
    codex_home = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
    if "--install-codex-hook" in args:
        try:
            hook_config.install_hook(
                codex_home / "hooks.json", Path(sys.executable)
            )
        except hook_config.HookConfigError as exc:
            print(f"Codex hook install failed: {exc}", file=sys.stderr)
            return 0
        print("Codex hook installed. Review and trust it in Codex with /hooks.")
        return 0
    if "--remove-codex-hook" in args:
        try:
            hook_config.remove_hook(codex_home / "hooks.json")
        except hook_config.HookConfigError as exc:
            print(f"Codex hook remove failed: {exc}", file=sys.stderr)
        return 0

    if "--smoke-test" in args:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        from .app import main as app_main
    except ImportError:
        from codex_balance.app import main as app_main

    if "--launch-bound" in args:
        clean_args = [
            arg
            for arg in args
            if arg != "--launch-bound"
        ]
        return app_main(clean_args, bound_start=True)
    return app_main(args)


if __name__ == "__main__":
    raise SystemExit(main())
