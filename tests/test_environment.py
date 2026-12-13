import tempfile
from pathlib import Path


def test_pytest_temp_root_is_inside_project_cache():
    project_root = Path(__file__).parents[1].resolve()

    assert Path(tempfile.gettempdir()).resolve() == (
        project_root / ".superpowers" / "pytest-temp"
    ).resolve()
