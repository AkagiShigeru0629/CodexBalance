from __future__ import annotations

import logging
from pathlib import Path


_LOGGER_NAME = "codex_balance"
_HANDLER_MARKER = "_codex_balance_runtime_log"


def configure_runtime_logging(app_data: Path) -> Path:
    """配置运行日志；日志不可写时返回目标路径并保留核心启动流程。"""
    log_path = Path(app_data) / "logs" / "runtime.log"
    logger = logging.getLogger(_LOGGER_NAME)
    logger.setLevel(logging.INFO)

    for handler in list(logger.handlers):
        if not getattr(handler, _HANDLER_MARKER, False):
            continue
        if getattr(handler, "baseFilename", None) == str(log_path):
            return log_path
        logger.removeHandler(handler)
        handler.close()

    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(log_path, encoding="utf-8")
    except OSError:
        return log_path

    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s %(message)s"
        )
    )
    setattr(handler, _HANDLER_MARKER, True)
    logger.addHandler(handler)
    logger.info("runtime_log path=%s", log_path)
    return log_path
