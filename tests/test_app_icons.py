import base64
import json
import plistlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from signalloft import app_icons as icons


class AppIconsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "Applications"
        self.root.mkdir()
        for p in (patch.object(icons, "_roots", return_value=(self.root,)),
                  patch.object(icons, "sys", platform="darwin")):
            p.start()
            self.addCleanup(p.stop)

    def app(self, name, bid, **extra):
        path = self.root / (name + ".app")
        (path / "Contents").mkdir(parents=True)
        (path / "Contents/Info.plist").write_bytes(plistlib.dumps(dict(CFBundleIdentifier=bid, **extra)))
        return path.resolve()

    def test_index_bundle_identity_aliases_and_ambiguous_executables(self):
        brave = self.app("Brave Browser", "com.brave.Browser", CFBundleExecutable="Electron")
        ego = self.app("ego lite", "com.citrolabs.ego.lite", CFBundleName="ego lite")
        magpie = self.app("Magpie", "com.yetone.magpie")
        muse = self.app("Muse", "com.meta.endo", CFBundleDisplayName="Muse Desktop")
        terminal = self.app("Utilities/Terminal", "com.apple.Terminal", CFBundleDisplayName="终端")
        self.app("Alpha", "com.example.alpha", CFBundleExecutable="Shared")
        self.app("Beta", "com.example.beta", CFBundleName="Shared")
        idx = icons._index((self.root,))
        for key, expected in {
            "Brave Browser Helper (Aperitif)": brave, "Brave Browser Helper (Aperitif Renderer)": brave,
            "com.brave.Browser": brave, "ego Helper (Aperitif Alerts)": ego, "magpie-bun": magpie,
            "Muse": muse, "com.meta.endo": muse, "Muse Desktop": muse, "终端": terminal,
        }.items():
            self.assertEqual(icons._match(idx, key), expected, key)
        for bad in ("unknown", "@other", "", "Electron", "Shared", "Muse Helper (Backup)",
                    "NotMuse", "Muse Tools", "file:///Applications/Muse.app", "../Muse", "Muse\n", None):
            self.assertIsNone(icons._match(idx, bad), bad)

    def test_companion_executables_require_one_installed_parent(self):
        chatter = self.app("Chatterfly", "com.tencent.inputmethod.chatterfly")
        wps = self.app("wpsoffice", "com.kingsoft.wpsoffice.mac")
        remote = self.app("UURemote", "com.netease.uuremote")
        ego = self.app("ego lite", "com.citrolabs.ego.lite")
        index = icons._index((self.root,))
        for name, app in {
            "ChatterflyServices": chatter, "chatterflytaskmanager": chatter,
            "wpscloudsvr": wps, "promecefpluginhost": wps,
            "UURemoteServer": remote, "UURemoteUpdater": remote, "EgoUpdater": ego,
        }.items():
            self.assertEqual(icons._match(index, name), app)
        for name in ("EgoUpdaterBackup", "Updater", "ChatterflyService", "wecom-agent", "uv"):
            self.assertIsNone(icons._match(index, name))
        self.app("Other WPS", "com.kingsoft.wpsoffice.mac")
        self.assertIsNone(icons._match(icons._index((self.root,)), "wpscloudsvr"))

    def test_skip_broken_bundles_and_links_outside_install_roots(self):
        self.app("Good", "com.good")
        self.app("Bad", "com.bad").joinpath("Contents/Info.plist").write_bytes(b"not a plist")
        self.app("Truncated", "com.partial").joinpath("Contents/Info.plist").write_bytes(b"<plist><dict>")
        other = self.app("Other", "com.other")
        outside = self.root.parent / other.name
        other.rename(outside)
        other.symlink_to(outside)
        idx = icons._index((self.root,))
        self.assertEqual(set(idx), {"good", "com.good"})

    def test_deduplicate_and_expire_after_application_update(self):
        app = self.app("Magpie", "com.yetone.magpie")
        cache = icons.AppIcons()
        with patch.object(icons, "_render", side_effect=[{app: "one"}, {app: "two"}]) as draw:
            self.assertEqual(cache.lookup(["magpie", "magpie-bun"]), {"magpie": "one", "magpie-bun": "one"})
            self.assertEqual(cache.lookup(["Magpie", "Other"]), {"Magpie": "one"})
            draw.assert_called_once_with([app])
            cache.expires = 0
            self.assertEqual(cache.lookup(["magpie"]), {"magpie": "two"})
            self.assertEqual(draw.call_count, 2)

    def test_lru_limit_timeout_and_platform_fallback(self):
        a, b = self.app("Alpha", "a"), self.app("Beta", "b")
        cache = icons.AppIcons()
        with patch.object(icons, "MAX_BYTES", 5), patch.object(icons, "_render", side_effect=[
            {a: "abc"}, {b: "def"}, subprocess.TimeoutExpired("osascript", 4)
        ]) as draw:
            cache.lookup(["Alpha"])
            cache.lookup(["Beta"])
            self.assertEqual((list(cache.images), cache.size), ([b], 3))
            self.assertEqual(cache.lookup(["Alpha", "Beta"]), {"Beta": "def"})
            self.assertEqual(cache.lookup(["Alpha"]), {})
            self.assertEqual(draw.call_count, 3)
        with patch.object(icons, "sys", platform="linux"), patch.object(icons, "_index") as scan:
            self.assertEqual(icons.AppIcons().lookup(["Beta"]), {})
            scan.assert_not_called()

    def test_renderer_only_accepts_small_png_and_uses_fixed_program(self):
        a, b = self.app("A", "a"), self.app("B", "b")
        invalid = base64.b64encode(b"<svg/>").decode()
        with patch.object(icons.subprocess, "run") as run:
            run.return_value.stdout = json.dumps([invalid, "!" * 66000])
            self.assertEqual(icons._render([a, b]), {})
            self.assertEqual(run.call_args.args[0], ["/usr/bin/osascript", "-l", "JavaScript", str(icons.SCRIPT)])
            self.assertEqual(json.loads(run.call_args.kwargs["input"]), [str(a), str(b)])
            self.assertFalse(run.call_args.kwargs.get("shell"))
