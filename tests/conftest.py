import os
import tempfile
from pathlib import Path


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
project_temp = Path(__file__).parents[1] / ".superpowers" / "pytest-temp"
project_temp.mkdir(parents=True, exist_ok=True)
tempfile.tempdir = str(project_temp)
os.environ["TMP"] = str(project_temp)
os.environ["TEMP"] = str(project_temp)
