"""Offline tests for smart home control: no network, no real devices, temp database."""
import asyncio
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from smart_home import phrases, service as service_module, storage as storage_module  # noqa: E402
from smart_home.changes import Applied, Change  # noqa: E402
from smart_home.drivers import Driver, LoginField, atomberg, load_drivers  # noqa: E402
from smart_home.drivers.kasa import Kasa  # noqa: E402
from smart_home.service import SmartHomeService  # noqa: E402


def device(name, room="Home", kind="light", maker="Acme", **more):
    return {"id": name, "external_id": name, "name": name, "room": room,
            "device_type": kind, "manufacturer": maker, "is_on": False, "traits": {}, **more}


class UnderstandTests(unittest.TestCase):
    def check(self, sentence, *changes):
        self.assertEqual(phrases.understand(sentence), list(changes), sentence)

    def test_power(self):
        on, off = Change("power", True), Change("power", False)
        self.check("turn on the fan", on)
        self.check("Turn the fan off, please", off)
        self.check("switch off the lamp on the desk", off)
        self.check("turn the lamp on the desk off", off)
        self.check("deactivate the plug", off)
        self.check("close the curtain", off)
        self.check("turn on the fan at speed 3", on)

    def test_cycles_keep_the_spoken_order_and_are_capped(self):
        on, off = Change("power", True), Change("power", False)
        self.check("turn the light off and on 2 times", off, on, off, on)
        self.check("turn it on and then turn it back off", on, off)
        self.check("turn off the fan and the light on the porch", off)
        self.assertEqual(len(phrases.understand("light on and off 900 times")), 2 * phrases.MAX_REPEATS)
        self.check("toggle the plug twice", Change("toggle"), Change("toggle"))

    def test_levels(self):
        self.check("set fan 2 speed to 5", Change("speed", 5))
        self.check("fan at maximum speed", Change("speed", 6))
        self.check("set the brightness of lamp 2 to 40%", Change("brightness", 40))
        self.check("dim the lamp", Change("nudge_brightness", -20))
        self.check("set the colour temperature to 4000", Change("temperature", 4000))
        self.check("put the ac in cool mode", Change("mode", "cool"))
        self.check("reboot the plug", Change("restart"))

    def test_unclear_commands_do_nothing(self):
        self.check("set the fan speed")
        self.check("what a lovely evening")
        self.check("")


class FindTargetsTests(unittest.TestCase):
    home = [
        device("Lamp", "Kitchen"),
        device("Desk Lamp", "Office"),
        device("Bedroom Light", "Bedroom"),
        device("Bedroom AC", "Bedroom", "ac"),
        device("Breeze", "Bedroom", "fan", maker=""),
        device("Heater", "Office", "plug"),
    ]

    def check(self, sentence, *names):
        self.assertEqual({d["name"] for d in phrases.find_targets(sentence, self.home)}, set(names), sentence)

    def test_names_rooms_and_kinds(self):
        self.check("turn on the desk lamp", "Desk Lamp")
        self.check("turn on the bedroom light", "Bedroom Light")
        self.check("turn on the bedroom fan", "Breeze")
        self.check("turn off the bedroom", "Bedroom Light", "Bedroom AC", "Breeze")
        self.check("turn off all the lights", "Lamp", "Desk Lamp", "Bedroom Light")
        self.check("turn everything off", *[d["name"] for d in self.home])

    def test_verb_switch_is_not_a_plug(self):
        self.check("switch on the light", "Lamp", "Desk Lamp", "Bedroom Light")
        self.check("turn on the switch", "Heater")

    def test_things_the_home_does_not_have_match_nothing(self):
        self.check("turn on the kitchen fan")
        self.check("turn on the tv")
        self.check("turn on the sprinkler")

    def test_a_single_device_needs_no_name(self):
        only = [device("Lamp")]
        self.assertEqual(phrases.find_targets("turn it on", only), only)
        self.assertEqual(phrases.find_targets("turn on the fan", only), [])


class RecordingDriver(Driver):
    key, name = "rec", "Recorder"
    login = (LoginField("token", "Token", required=True),)

    def __init__(self):
        self.done, self.broken = [], set()

    def scan(self, login):
        return [device("Lamp", "Office"), device("Fan", "Bedroom", "fan"), device("Porch", "Outside")]

    def apply(self, dev, login, change):
        if dev["name"] in self.broken or change.kind == "restart":
            raise RuntimeError("offline")
        self.done.append((dev["name"], *change, login["token"]))
        if change.kind == "power":
            return Applied(f"{dev['name']} switched.", change.value)
        return Applied(f"{dev['name']} set.", traits={change.kind: change.value})


class ServiceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for target, value in ((storage_module, {"CONFIG_DIR": root}), (service_module, {"PAUSE": 0})):
            patch = mock.patch.multiple(target, **value)
            patch.start()
            self.addCleanup(patch.stop)
        vault = storage_module.CredentialVault(root / "home.key")
        with mock.patch.object(storage_module, "CredentialVault", lambda *a, **k: vault):
            store = storage_module.SmartHomeStorage(db_path=root / "home.sqlite3")
        self.driver = RecordingDriver()
        self.home = SmartHomeService(store, {"rec": self.driver})

    def connect(self, *names):
        return self.home.connect_devices("rec", "", {"token": " t "}, list(names or ("Lamp", "Fan", "Porch")))

    def by_name(self, name):
        return next(d for d in self.home.list_devices() if d["name"] == name)

    def test_connecting(self):
        with self.assertRaisesRegex(ValueError, "Token"):
            self.home.preview_discovery("rec", {})
        self.assertEqual(len(self.home.preview_discovery("rec", {"token": "t"})["devices"]), 3)
        self.assertEqual(self.home.home_status(), {"connected": False, "device_count": 0})
        self.assertEqual(self.connect("nothing here"), [])
        self.assertEqual(len(self.connect("Lamp", "Fan")), 2)
        self.assertEqual(self.home.home_status(), {"connected": True, "device_count": 2})

    def test_voice_command_changes_and_remembers_the_device(self):
        self.connect()
        self.assertEqual(self.home.execute_command("turn on the lamp")["targets"], ["Lamp"])
        self.home.execute_command("toggle the lamp 3 times")
        self.assertEqual([d[2] for d in self.driver.done], [True, False, True, False])
        self.assertEqual(self.driver.done[0], ("Lamp", "power", True, "t"))
        self.assertFalse(self.by_name("Lamp")["is_on"])
        self.home.execute_command("set lamp brightness to 90%")
        self.home.execute_command("brighten the lamp")
        self.assertEqual(self.by_name("Lamp")["traits"]["brightness"], 100)

    def test_one_offline_device_does_not_stop_the_others(self):
        self.connect()
        self.driver.broken = {"Fan"}
        result = self.home.execute_command("turn on everything")
        self.assertIn("Fan failed: offline", result["detail"])
        self.assertTrue(self.by_name("Lamp")["is_on"] and self.by_name("Porch")["is_on"])
        with self.assertRaisesRegex(RuntimeError, "offline"):
            self.home.execute_command("turn on the fan")

    def test_commands_that_cannot_run_say_why(self):
        with self.assertRaisesRegex(ValueError, "connected"):
            self.home.execute_command("turn on the fan")
        self.connect()
        for sentence in ("hello there", "turn on the tv"):
            with self.assertRaises(ValueError):
                self.home.execute_command(sentence)
        self.assertEqual(self.driver.done, [])

    def test_page_buttons(self):
        self.connect()
        lamp = self.by_name("Lamp")["id"]
        self.assertTrue(self.home.execute_device_action(lamp, "power", {"is_on": True})["device"]["is_on"])
        self.home.execute_device_action(lamp, "volume", {"volume": 30})
        self.assertEqual(self.home.get_device(lamp)["traits"]["volume"], 30)
        self.home.rename_device(lamp, "  ")
        self.home.rename_device(lamp, " Reading Lamp ")
        self.assertEqual(self.home.get_device(lamp)["name"], "Reading Lamp")
        self.home.restart_device(lamp)
        self.assertIn("Restart failed: offline", [a["detail"] for a in self.home.recent_activity(50)])
        self.home.forget_device(lamp)
        self.home.forget_device(lamp)
        self.assertEqual(self.home.device_count(), 2)
        with self.assertRaises(ValueError):
            self.home.execute_device_action(lamp, "power", {"is_on": True})


class DriverListTests(unittest.TestCase):
    def test_built_in_brands(self):
        with tempfile.TemporaryDirectory() as empty:
            drivers = load_drivers(Path(empty))
        self.assertEqual(set(drivers), {"atomberg", "kasa", "hue", "lg", "daikin", "tuya", "nest", "smartthings"})
        self.assertEqual({k for k, d in drivers.items() if not d.simulated}, {"atomberg", "kasa"})
        for driver in drivers.values():
            if driver.simulated:
                found = driver.scan({})[0]
                done = driver.apply(found, {}, Change("power", not found["is_on"]))
                self.assertEqual(done.is_on, not found["is_on"])
                self.assertIn("sample", done.detail)

    def test_plugins_load_and_broken_ones_are_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "good.py").write_text(
                "from smart_home.drivers import Driver\n"
                "class Mine(Driver):\n"
                "    key = 'hue'; name = 'My Hue'\n"
                "    def scan(self, login): return []\n"
                "    def apply(self, device, login, change): pass\n"
                "def register(): return [Mine, 'not a driver']\n", encoding="utf-8")
            Path(tmp, "bad.py").write_text("raise RuntimeError('boom')", encoding="utf-8")
            self.assertEqual(load_drivers(Path(tmp))["hue"].name, "My Hue")


class FakeAtomberg:
    """Stands in for requests.request. Knows one fan; a token works until it is revoked."""
    def __init__(self):
        self.tokens = self.refusals = 0
        self.commands, self.state = [], {"device_id": "F1", "power": False, "last_recorded_speed": 2}

    def __call__(self, method, url, json=None, timeout=None, headers=None):
        path = url.removeprefix(atomberg.API)
        code, status, message = 200, "Success", None
        if path == "get_access_token":
            self.tokens += 1
            message = {"access_token": f"T{self.tokens}"}
        elif headers["Authorization"] != f"Bearer T{self.tokens}":
            code = 401
        elif path == "get_list_of_devices":
            message = {"devices_list": [{"device_id": "F1", "name": "Hall Fan", "model": "Renesa"}, {"name": "no id"}]}
        elif path.startswith("get_device_state"):
            message = {"device_state": [self.state]}
        elif self.refusals:
            status, message = "Failed", "device offline"
        else:
            self.commands.append(json)
            self.state.update(json["command"])

        def raise_for_status():
            if code != 200:
                raise RuntimeError(f"HTTP {code}")
        return types.SimpleNamespace(status_code=code, raise_for_status=raise_for_status,
                                     json=lambda: {"status": status, "message": message})


class AtombergTests(unittest.TestCase):
    login = {"api_key": "K", "refresh_token": "R"}

    def setUp(self):
        atomberg._tokens.clear()
        self.cloud = FakeAtomberg()
        patch = mock.patch.object(atomberg.requests, "request", self.cloud)
        patch.start()
        self.addCleanup(patch.stop)
        self.fan = atomberg.Atomberg()

    def test_scan_then_control(self):
        found, = self.fan.scan(self.login)
        self.assertEqual((found["name"], found["traits"]["speed"], found["is_on"]), ("Hall Fan", 2, False))
        done = self.fan.apply(found, self.login, Change("speed", 99))
        self.assertEqual(self.cloud.commands, [{"device_id": "F1", "command": {"speed": 6}}])
        self.assertEqual((done.detail, done.traits["speed"]), ("Hall Fan speed set to 6.", 6))
        self.assertEqual(self.cloud.tokens, 1)

    def test_an_expired_token_is_renewed_once(self):
        found, = self.fan.scan(self.login)
        self.cloud.tokens += 1       # the cloud moved on; ours is stale
        self.assertTrue(self.fan.apply(found, self.login, Change("power", True)).is_on)
        self.assertEqual(self.cloud.tokens, 3)

    def test_a_refused_command_is_not_reported_as_done(self):
        self.cloud.refusals = 1
        with self.assertRaisesRegex(RuntimeError, "device offline"):
            self.fan.apply(device("F1"), self.login, Change("power", True))
        with self.assertRaises(ValueError):
            self.fan.apply(device("F1"), self.login, Change("volume", 3))


class FakeLight:
    brightness, color_temp = 10, 2700

    def has_feature(self, name):
        return name == "brightness"

    async def set_brightness(self, value):
        self.brightness = value


class FakeKasaDevice:
    def __init__(self, host="10.0.0.5", locked=False):
        self.host, self.locked = host, locked
        self.alias, self.model, self.mac, self.rssi = "Bulb", "L530", "AA", -40
        self.device_type = types.SimpleNamespace(value="bulb")
        self.modules = {"Light": FakeLight()}
        self.is_on, self.closed = False, 0

    async def update(self):
        if self.locked:
            raise RuntimeError("needs a login")

    async def turn_on(self):
        self.is_on = True

    async def turn_off(self):
        self.is_on = False

    async def disconnect(self):
        self.closed += 1


class KasaTests(unittest.TestCase):
    def setUp(self):
        self.bulb, self.locked = FakeKasaDevice(), FakeKasaDevice("10.0.0.6", locked=True)
        tests = self

        class Discover:
            @staticmethod
            async def discover_single(host, **account):
                tests.account = account
                return tests.bulb if host == tests.bulb.host else None

            @staticmethod
            async def discover(**account):
                return {d.host: d for d in (tests.bulb, tests.locked)}

        fake = types.ModuleType("kasa")
        fake.Discover = Discover
        fake.Module = types.SimpleNamespace(Light="Light", LightEffect="LightEffect")
        patch = mock.patch.dict(sys.modules, {"kasa": fake})
        patch.start()
        self.addCleanup(patch.stop)

    def test_scan_skips_locked_devices_and_closes_connections(self):
        found, = Kasa().scan({})
        self.assertEqual((found["external_id"], found["device_type"]), ("10.0.0.5", "light"))
        self.assertEqual(found["traits"]["brightness"], 10)
        self.assertNotIn("color_temp", found["traits"])
        self.assertEqual((self.bulb.closed, self.locked.closed), (1, 1))

    def test_control_works_from_inside_a_running_event_loop(self):
        # AURON's voice loop calls the service from a coroutine.
        async def voice():
            return Kasa().apply(device("10.0.0.5"), {"username": "only"}, Change("power", True))
        done = asyncio.run(voice())
        self.assertTrue(done.is_on)
        self.assertEqual(self.account, {})
        self.assertEqual(self.bulb.closed, 1)

    def test_levels_and_unsupported_changes(self):
        bulb = device("10.0.0.5")
        self.assertEqual(Kasa().apply(bulb, {}, Change("brightness", 250)).traits["brightness"], 100)
        for change in (Change("temperature", 3000), Change("mode", "Party"), Change("speed", 2)):
            with self.assertRaises(ValueError):
                Kasa().apply(bulb, {}, change)
        with self.assertRaisesRegex(RuntimeError, "10.0.0.9"):
            Kasa().apply(device("10.0.0.9"), {}, Change("power", True))


if __name__ == "__main__":
    unittest.main()
