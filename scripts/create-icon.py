from __future__ import annotations

import os
import struct
from pathlib import Path


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, Qt
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QPainter,
    QPen,
    QPixmap,
)


SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def render_coin(size: int) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 256.0, size / 256.0)
    painter.setBrush(QColor("#5b8cff"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(12, 12, 232, 232)

    pen = QPen(QColor("#ffffff"), 18)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawLine(QPointF(84, 72), QPointF(128, 128))
    painter.drawLine(QPointF(172, 72), QPointF(128, 128))
    painter.drawLine(QPointF(128, 126), QPointF(128, 190))
    painter.drawLine(QPointF(88, 143), QPointF(168, 143))
    painter.drawLine(QPointF(88, 167), QPointF(168, 167))
    painter.end()
    return pixmap


def png_bytes(pixmap: QPixmap) -> bytes:
    image_data = QByteArray()
    buffer = QBuffer(image_data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not pixmap.save(buffer, "PNG"):
        raise RuntimeError("无法渲染应用图标")
    buffer.close()
    return bytes(image_data)


def main() -> None:
    app = QGuiApplication.instance() or QGuiApplication([])
    images = [(size, png_bytes(render_coin(size))) for size in SIZES]

    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = bytearray()
    payload = bytearray()
    for size, image in images:
        dimension = 0 if size == 256 else size
        entries.extend(
            struct.pack(
                "<BBBBHHII",
                dimension,
                dimension,
                0,
                0,
                1,
                32,
                len(image),
                offset,
            )
        )
        payload.extend(image)
        offset += len(image)

    output = (
        Path(__file__).parents[1]
        / "src"
        / "codex_balance"
        / "resources"
        / "icon.ico"
    )
    output.write_bytes(header + entries + payload)
    del app


if __name__ == "__main__":
    main()
