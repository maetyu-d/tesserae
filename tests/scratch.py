"""Every test imports this before anything of tesserae's. It gives a run one temporary folder, which goes when the run is
over with whatever was left in it: sounds are large, and some tests kill the app, which then cannot tidy up. An app that a
test starts makes its files there too. The settings are kept there, so no test reads or changes the real ones."""
import atexit
import os
import shutil
import tempfile

FOLDER = tempfile.mkdtemp(prefix="tesserae-tests-")
atexit.register(shutil.rmtree, FOLDER, True)
tempfile.tempdir = os.environ["TMPDIR"] = FOLDER
os.environ.setdefault("TESSERAE_SETTINGS", os.path.join(FOLDER, "tesserae.ini"))
