"""The Smart Home panel, driven like a person would, with no devices or network."""
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

pytest.importorskip("PyQt6.QtWebEngineWidgets")   # core.ui needs it before the app starts
page_module = pytest.importorskip("smart_home_page")
from PyQt6.QtWidgets import QApplication, QLineEdit  # noqa: E402

from smart_home.drivers.samples import SAMPLE_BRANDS  # noqa: E402
from smart_home.service import SmartHomeService  # noqa: E402
from smart_home.storage import SmartHomeStorage  # noqa: E402

APP = QApplication.instance() or QApplication([])


class SmartHomePageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.home = SmartHomeService(SmartHomeStorage(root / "h.sqlite3", root / "h.key"),
                                     {b.key: b for b in SAMPLE_BRANDS})
        self.page = page_module.SmartHomePage(service=self.home)
        self.page.resize(980, 640)
        self.page.show()
        self.addCleanup(self.page.close)
        self.addCleanup(self.settle)      # Windows can't delete a database that is still in use

    def settle(self):
        """Let the panel's background work finish, and show its result."""
        for thread in threading.enumerate():
            if thread.name == "smart-home-panel":
                thread.join(10)
        APP.processEvents()

    def wait(self, ready):
        end = time.monotonic() + 10
        while time.monotonic() < end:
            APP.processEvents()
            if ready():
                return
            time.sleep(0.01)
        self.fail("the panel never got there")

    def add(self, brand):
        self.page.add_button.click()
        adding = self.page.adding
        adding.brand.setCurrentIndex(adding.brand.findData(brand))
        adding.find.click()
        self.wait(lambda: adding._ticks and adding.add.isEnabled())
        count = self.home.device_count()
        adding.add.click()
        self.wait(lambda: self.home.device_count() > count and self.page.adding.isHidden())
        return next(d for d in self.home.list_devices() if d["provider_key"] == brand)

    def test_adding_devices_works_from_the_button_to_the_list(self):
        self.assertEqual(self.page.status.text(), "No devices yet")
        lamp = self.add("hue")
        self.assertIn(lamp["id"], self.page.rows)
        self.assertEqual(self.page.status.text(), "1 device, 0 on")

    def test_the_form_follows_the_brand_and_hides_secrets(self):
        self.page.add_button.click()
        adding = self.page.adding
        adding.brand.setCurrentIndex(adding.brand.findData("lg"))
        adding.brand.setCurrentIndex(adding.brand.findData("tuya"))
        self.assertEqual(set(adding._inputs), {"access_id", "secret"})
        self.assertEqual(adding._inputs["secret"].echoMode(), QLineEdit.EchoMode.Password)
        self.assertIn("sample only", adding.brand.currentText())

    def test_a_failed_sign_in_is_explained(self):
        def refuse(*_):
            raise RuntimeError("wrong password")
        self.home.preview_discovery = refuse
        self.page.add_button.click()
        self.page.adding.find.click()
        self.wait(lambda: self.page.adding._note.text() == "wrong password")
        self.assertTrue(self.page.adding.find.isEnabled())

    def test_switching_and_sliding(self):
        lamp = self.add("hue")["id"]
        self.page.rows[lamp].power.click()
        self.wait(lambda: self.page.rows[lamp].power.isChecked() and self.page.rows[lamp].power.isEnabled())
        self.assertTrue(self.home.get_device(lamp)["is_on"])
        self.page.rows[lamp].chosen.emit(lamp)
        for step in (60, 50, 35):
            self.page.details.slider.setValue(step)
        self.wait(lambda: self.home.get_device(lamp)["traits"]["brightness"] == 35)
        self.settle()                     # the activity is written just after the device
        self.assertIn("35%", page_module._summary(self.home.get_device(lamp)))
        sent = [a for a in self.home.recent_activity(50) if "updated" in a["detail"]]
        self.assertEqual(len(sent), 1)

    def test_a_device_that_fails_says_so(self):
        lamp = self.add("hue")["id"]

        def offline(*_):
            raise RuntimeError("no answer")
        self.home.execute_device_action = offline
        self.page.rows[lamp].power.click()
        self.wait(lambda: self.page.status.text() == "no answer")
        self.assertFalse(self.page.rows[lamp].power.isChecked())

    def test_renaming_and_forgetting(self):
        lamp = self.add("hue")["id"]
        self.page.rows[lamp].chosen.emit(lamp)
        self.page.details.name.setText("Reading <b>lamp</b>")
        self.page.details.name.returnPressed.emit()
        self.assertEqual(self.home.get_device(lamp)["name"], "Reading <b>lamp</b>")
        self.page.details.forget_button.click()
        self.assertEqual(self.home.device_count(), 1)
        self.page.details.forget_button.click()
        self.assertEqual(self.home.device_count(), 0)
        self.assertIsNone(self.page.details)


if __name__ == "__main__":
    unittest.main()
