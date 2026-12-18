import plistlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from signalloft import config, isolated, local, resources, verge
from signalloft.formats import FormatError


class LocalSettingsTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.settings = self.root / ".local/settings.yaml"
        self.settings.parent.mkdir()
        self.volume = {"mount": str(self.root), "uuid": "demo-volume"}

    def test_fresh_install_uses_private_per_install_credentials_and_no_sources(self):
        tokens = set()
        for directory in ("one", "two"):
            target = self.root / directory / "config.yaml"
            self.assertTrue(config.initialize(target))
            self.assertFalse(config.initialize(target))
            self.assertEqual(target.stat().st_mode & 0o077, 0)
            cfg = config.load_config(target)
            self.assertEqual(cfg["server"]["host"], "127.0.0.1")
            self.assertEqual(cfg["sources"], [])
            self.assertEqual(cfg["local"], {})
            self.assertTrue(cfg["onboarding"])
            self.assertFalse(cfg["tg"]["enabled"])
            self.assertEqual(Path(cfg["paths"]["state_dir"]), target.parent)
            tokens.update(cfg["server"][key] for key in ("ui_token", "sub_token"))
        self.assertEqual(len(tokens), 4)

    def test_default_and_alternate_instances_keep_separate_settings(self):
        state = self.root / "state"
        alternate = self.root / "alternate/config.yaml"
        with patch.object(config, "PROJECT_DIR", self.root), patch.object(config, "DEFAULT_STATE_DIR", state):
            config.initialize(None)
            config.initialize(alternate)
            self.assertEqual(config.load_config()["local"], {})
            self.settings.write_text("proxy_ports: [18080]")
            self.assertEqual(config.load_config(state / "config.yaml")["local"], {"proxy_ports": [18080]})
            self.assertEqual(config.load_config(alternate)["local"], {})
            data = config.load_yaml(alternate)
            del data["ai"]
            alternate.write_text(yaml.safe_dump(data))
            self.assertIsNone(config.load_config(alternate)["ai"]["preferred"])
            data["ai"] = {"preferred": {"source": "demo", "original": "示例"}}
            alternate.write_text(yaml.safe_dump(data))
            self.assertEqual(config.load_config(alternate)["ai"], {**data["ai"], "max_auto_multiplier": 1})

    def test_invalid_private_settings_are_rejected(self):
        for bad in ({"server": {}}, {"proxy_ports": [True]}, {"proxy_ports": [0, 65536]},
                    {"proxy_ports": [80, 80]}, {"proxy_domains": ["https://example.invalid/sub"]},
                    {"proxy_domains": ["a.example.invalid,DIRECT"]}, {"external_volume": {}},
                    {"external_volume": dict(self.volume, runtime="../outside")}):
            self.settings.write_text(yaml.safe_dump(bad))
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                local.load(self.settings)
        self.settings.unlink()
        self.settings.symlink_to(self.root / "missing")
        with self.assertRaises(ValueError):
            local.load(self.settings)

    @patch("signalloft.local.subprocess.check_output")
    @patch("signalloft.verge.sys.platform", "darwin")
    def test_external_directories_are_pinned_and_never_fall_back(self, disk):
        cfg = {"local": {"external_volume": self.volume}}
        info = {"MountPoint": str(self.root), "VolumeUUID": self.volume["uuid"]}
        for wrong in ({"MountPoint": "/"}, {"VolumeUUID": "other"}, {"ReadOnlyVolume": True}):
            disk.return_value = plistlib.dumps({**info, **wrong})
            self.assertFalse(local.extra_app_dirs(self.volume))
            with self.assertRaises(FormatError):
                verge.install_dir(self.volume)
            with self.assertRaises(isolated.IsolationError):
                isolated._runtime(cfg)
        self.assertFalse((self.root / "Applications").exists())
        disk.return_value = plistlib.dumps(info)
        with patch("signalloft.local.shutil.disk_usage") as capacity:
            capacity.return_value.free = 2 * 1024**3
            apps = verge.install_dir(self.volume)
            self.assertEqual((apps,), local.extra_app_dirs(self.volume))
            self.assertEqual(isolated._runtime(cfg), self.root / "signalloft/runtime")
            capacity.return_value.free = 1
            with self.assertRaises(isolated.IsolationError):
                isolated._runtime(cfg)
            with self.assertRaises(FormatError):
                verge.install_dir(self.volume)

    def test_linked_environment_must_be_the_active_virtual_environment(self):
        env = self.root / "env"
        env.mkdir()
        (env / "pyvenv.cfg").write_text("test")
        (self.root / ".venv").symlink_to(env)
        with patch("signalloft.resources.sys.prefix", str(env)):
            self.assertEqual(resources._program(self.root), 4)
        with self.assertRaises(OSError):
            resources._program(self.root)
