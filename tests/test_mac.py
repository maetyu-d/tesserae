"""The name and icon tesserae goes by when it is run from its source on a Mac."""

import os
import plistlib
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from tests import scratch  # noqa: F401  (first: it says where temporary files go)
from tesserae import mac

ROOT = Path(__file__).resolve().parent.parent


class Identity(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "only a Mac has a Dock")
    def test_its_name(self):
        """In a process of its own, since the name stays taken. Core Foundation is asked what the program is called."""
        code = ("import ctypes, ctypes.util\nfrom tesserae import mac\nassert mac.take_name()\n"
                "cf = ctypes.CDLL(ctypes.util.find_library('CoreFoundation'))\nP = ctypes.c_void_p\n"
                "cf.CFBundleGetMainBundle.restype = cf.CFBundleGetValueForInfoDictionaryKey.restype = cf.CFStringCreateWithCString.restype = P\n"
                "cf.CFStringCreateWithCString.argtypes = [P, ctypes.c_char_p, ctypes.c_uint32]\n"
                "cf.CFBundleGetValueForInfoDictionaryKey.argtypes = [P, P]\n"
                "cf.CFStringGetCString.argtypes = [P, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]\n"
                "key = cf.CFStringCreateWithCString(None, b'CFBundleName', 0x08000100)\n"
                "said = ctypes.create_string_buffer(99)\n"
                "cf.CFStringGetCString(cf.CFBundleGetValueForInfoDictionaryKey(cf.CFBundleGetMainBundle(), key), said, 99, 0x08000100)\n"
                "print(said.value.decode())")
        done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual((done.stdout.strip(), done.returncode), ("tesserae", 0), done.stderr)

    def test_the_built_app_is_left_alone(self):
        sys.frozen = True
        try:
            self.assertFalse(mac.take_name())
        finally:
            del sys.frozen

    @unittest.skipUnless(sys.platform == "darwin", "only a Mac has a Dock")
    def test_the_small_app(self):
        """Made once, and it runs the same Python with the same things installed. Whatever is started from it is not told of it."""
        starter = mac.small_app()
        if starter is None:
            self.skipTest("this Python will not run from a copy")
        self.assertEqual(starter.parts[-4:], ("tesserae.app", "Contents", "MacOS", "tesserae"))
        self.assertTrue(str(starter).startswith(os.path.dirname(os.path.realpath(os.environ["TESSERAE_SETTINGS"]))))
        info = plistlib.loads((starter.parents[1] / "Info.plist").read_bytes())
        self.assertEqual((info["CFBundleName"], info["CFBundleExecutable"]), ("tesserae", "tesserae"))
        made = starter.stat().st_ino
        self.assertEqual(mac.small_app().stat().st_ino, made)
        (mac.folder() / "made-for.txt").write_text("another Python")
        self.assertNotEqual(mac.small_app().stat().st_ino, made)
        code = ("import os, sys\nfrom tesserae import mac\nmac.start_as_itself([])\n"
                "print(sys.executable, sys.prefix, mac.program().name, 'PYTHONEXECUTABLE' in os.environ, mac.INSIDE in os.environ)")
        done = subprocess.run([str(starter), "-c", code], cwd=ROOT, capture_output=True, text=True,
                              env=dict(os.environ, PYTHONEXECUTABLE=sys.executable, **{mac.INSIDE: "1"}))
        self.assertEqual(done.stdout.split(), [sys.executable, sys.prefix, "tesserae", "False", "False"], done.stderr)

    @unittest.skipUnless(sys.platform == "darwin", "only a Mac has a Dock")
    def test_it_goes_on_as_the_same_process(self):
        """What replaces the process is asked for, and not done: it would be this test."""
        asked = []
        with mock.patch.dict(os.environ, QT_QPA_PLATFORM="cocoa"), mock.patch.object(os, "execve", lambda *a: asked.append(a)):
            mac.start_as_itself(["song.tesserae"])
            with mock.patch.object(mac, "small_app", lambda: None):
                mac.start_as_itself([])                 # it will not run: nothing is started, and nothing goes wrong
            with mock.patch.object(mac, "small_app", mock.Mock(side_effect=OSError)):
                mac.start_as_itself([])
        with mock.patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"), mock.patch.object(os, "execve", lambda *a: asked.append(a)):
            mac.start_as_itself([])
        self.assertLessEqual(len(asked), 1)
        for starter, words, env in asked:
            self.assertEqual((words[1:], env[mac.INSIDE]), (["-m", "tesserae", "song.tesserae"], "1"))

    def test_its_icon(self):
        try:
            from PySide6.QtGui import QImage
        except ImportError:
            self.skipTest("PySide6 is not installed")
        icon = QImage(str(mac.ICON))
        self.assertEqual((icon.width(), icon.height()), (1024, 1024))
        self.assertEqual((icon.pixelColor(0, 0).alpha(), icon.pixelColor(512, 512).alpha()), (0, 255))      # room round it


if __name__ == "__main__":
    unittest.main()
