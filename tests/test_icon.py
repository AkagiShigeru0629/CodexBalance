from pathlib import Path
import struct


ICON = (
    Path(__file__).parents[1]
    / "src"
    / "codex_balance"
    / "resources"
    / "icon.ico"
)


def test_application_icon_contains_windows_size_variants():
    data = ICON.read_bytes()
    reserved, image_type, count = struct.unpack_from("<HHH", data)

    assert (reserved, image_type) == (0, 1)
    sizes = set()
    for index in range(count):
        width, height = struct.unpack_from("<BB", data, 6 + index * 16)
        sizes.add((width or 256, height or 256))

    assert {
        (16, 16),
        (20, 20),
        (24, 24),
        (32, 32),
        (48, 48),
        (64, 64),
        (128, 128),
        (256, 256),
    } <= sizes
