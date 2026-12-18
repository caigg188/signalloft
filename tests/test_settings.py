import json
import logging
import os
import sqlite3
import stat
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from signalloft import ip_keys, ip_quality, ip_sources, resources, service_log


class SettingsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = {"paths": {"state_dir": tmp.name, "log": str(self.root / "main.log")}}
        self.logs = service_log.ServiceLog(self.cfg)
        self.addCleanup(self.logs.close)
        self.keys = self.start_lookup()

    def start_lookup(self):
        service = ip_quality.ManualLookup(self.cfg)
        service.key_store.initialize()
        return service

    def test_fixed_names_revisions_and_no_echo(self):
        for source, filename in ip_keys.FILES.items():
            payload = {"source": source, "key": "isolated-fixture", "revision": "absent"}
            saved = self.keys.change_key(payload)
            self.assertNotIn(payload["key"], json.dumps(saved))
            self.assertEqual(saved[source]["state"], "configured")
            self.assertNotIn("last", saved[source])
            self.assertFalse((self.root / filename).exists())
            self.assertEqual(stat.S_IMODE((self.root / ip_keys.DATABASE).stat().st_mode), 0o600)
            with self.assertRaises(ip_quality.QualityError):
                self.keys.change_key(payload)
            with patch.object(ip_keys.sqlite3, "connect", side_effect=sqlite3.OperationalError):
                with self.assertRaises(sqlite3.Error):
                    self.keys.change_key(dict(payload, key="replacement", revision=saved[source]["revision"]))
            self.assertEqual(ip_keys.read(self.root, source)[2], payload["key"])
            self.keys.change_key({"source": source, "remove": True, "revision": saved[source]["revision"]})
            self.assertFalse(ip_keys.read(self.root, source)[2])
            with self.assertRaises(ip_quality.QualityError):
                self.keys.change_key(payload)
        with self.keys.busy, self.assertRaises(ip_quality.QualityError):
            self.keys.change_key(payload)

    def test_unsafe_files_and_unknown_fields_are_never_replaced(self):
        original = self.root / "old"
        original.write_text("untouched")
        original.chmod(0o600)
        dest = self.root / ip_keys.FILES["radar"]
        body = {"source": "radar", "key": "isolated-fixture", "revision": "absent"}
        for patch_values in ({"source": "../old"}, {"key": ["bad"]}, {"key": "bad\nheader"},
                             {"path": str(original)}, {"remove": True}):
            with self.assertRaises(ValueError):
                self.keys.change_key({**body, **patch_values})
        for create in (lambda: dest.symlink_to(original), lambda: os.link(original, dest),
                       lambda: dest.write_text("not private")):
            create()
            self.keys = self.start_lookup()
            self.assertEqual(self.keys.key_status()["radar"]["state"], "unsafe")
            with self.assertRaises(ip_quality.QualityError):
                self.keys.change_key(body)
            dest.unlink()
        self.assertEqual(original.read_text(), "untouched")

    def test_migrate_after_commit_only_and_never_resurrect_a_removed_key(self):
        files = [self.root / ip_keys.FILES[k] for k in ("abuse", "radar")]
        for index, path in enumerate(files):
            path.write_text(f"old-sample-{index}\n")
            path.chmod(0o600)
        with patch.object(ip_keys.sqlite3, "connect", side_effect=sqlite3.OperationalError):
            with self.assertRaises(sqlite3.Error):
                self.start_lookup()
        self.assertTrue(all(path.exists() for path in files))
        with patch.object(Path, "unlink", side_effect=OSError):
            interrupted = self.start_lookup()
        self.assertEqual(interrupted.key_status()["abuse"]["issue"], "legacy")
        recovered = self.start_lookup()
        private, public = recovered.key_store.snapshot()
        self.assertFalse(any(path.exists() for path in files))
        self.assertEqual([private[k][2] for k in ("abuse", "radar")], ["old-sample-0", "old-sample-1"])
        self.assertNotIn("old-sample", json.dumps(public))
        recovered.change_key({"source": "abuse", "remove": True, "revision": public["abuse"]["revision"]})
        for path in files:
            path.write_text("conflict-sample")
            path.chmod(0o600)
        fresh = self.start_lookup()
        for source, path in zip(("abuse", "radar"), files):
            self.assertEqual(fresh.key_status()[source]["state"], "unsafe")
            self.assertEqual(path.read_text(), "conflict-sample")
            path.unlink()
        private, _ = fresh.key_store.snapshot()
        self.assertEqual(private["abuse"][0], "missing")
        self.assertEqual(private["radar"][2], "old-sample-1")

    def test_unsafe_database_never_receives_a_secret(self):
        db = self.root / ip_keys.DATABASE
        db.chmod(0o644)
        body = {"source": "abuse", "key": "isolated-input", "revision": "absent"}
        for attempt in range(2):
            self.assertEqual(self.keys.key_status()["abuse"]["issue"], "database")
            with self.assertRaises(OSError):
                self.keys.change_key(body)
            self.assertNotIn(b"isolated-input", db.read_bytes())
            if not attempt:
                db.chmod(0o600)
                os.link(db, self.root / "linked")

    @patch.object(ip_sources, "lookup")
    def test_replace_drops_one_cache_row_and_radar_but_retains_old_report(self, lookup):
        def result(name, target, key, *, port):
            if name == "ripe":
                return {"state": "ok", "asns": [13335]}
            if name == "radar":
                return {"state": "ok", "bot": 4, "human": 96}
            return {"state": "ok", "asn": 13335}
        lookup.side_effect = result
        def change(**patch_values):
            return self.keys.change_key({"source": "radar", "revision":
                                         self.keys.key_status()["radar"]["revision"], **patch_values})
        ip = "1.1.1.1"
        change(key="fake-radar-first")
        first = self.keys.query(ip)
        self.assertEqual(self.keys.key_status()["radar"]["last"], "ok")
        lookup.reset_mock()
        self.assertNotIn("last", change(key="fake-radar-second")["radar"])
        self.assertFalse(self.keys.radar)
        self.assertFalse(lookup.called)
        self.keys.query(ip)
        lookup.assert_called_once_with("radar", 13335, "fake-radar-second", port=7897)
        lookup.reset_mock()
        self.keys.resume["radar"] = time.monotonic() + 60
        self.assertIn("retry_after", change(remove=True)["radar"])
        self.assertEqual(self.keys.query(ip)["providers"][-1]["state"], "unconfigured")
        self.assertFalse(lookup.called)
        self.assertEqual(first["providers"][-1]["bot"], 4)

    @patch.object(ip_sources, "lookup")
    def test_credentials_and_last_attempt_have_independent_lifetimes(self, lookup):
        saved = self.keys.change_key({"source": "abuse", "key": "sample-only-key", "revision": "absent"})
        revision = saved["abuse"]["revision"]
        verify = {"source": "abuse", "revision": revision, "verify": True}
        lookup.return_value = {"state": "ok", "asns": [13335], "asn": 13335}
        self.keys.query("8.8.8.8")
        fresh = self.start_lookup()
        first = fresh.key_status()["abuse"]
        self.assertEqual(first["verified_at"], first["checked_at"])
        lookup.reset_mock()
        same = fresh.change_key({"source": "abuse", "key": "sample-only-key", "revision": revision})
        self.assertEqual(first, same["abuse"])
        lookup.assert_not_called()
        lookup.return_value = {"state": "timeout"}
        with patch.object(ip_quality.util, "iso", return_value="2026-12-17T18:30:00+08:00"):
            fresh.verify_key(verify)
        after = self.start_lookup().key_status()["abuse"]
        self.assertEqual((after["last"], after["verified_at"]), ("timeout", first["checked_at"]))
        self.assertEqual(after["checked_at"], "2026-12-17T18:30:00+08:00")
        lookup.return_value = {"state": "denied"}
        denied = fresh.verify_key(verify)["abuse"]
        self.assertNotIn("verified_at", denied)
        lookup.return_value = {"state": "offline"}
        fresh.verify_key(verify)
        self.assertEqual(self.start_lookup().key_status()["abuse"]["denied_at"], denied["checked_at"])
        lookup.return_value = {"state": "ok"}
        self.assertNotIn("denied_at", fresh.verify_key(verify)["abuse"])
        fresh.change_key({"source": "abuse", "key": "new-sample-key", "revision": revision})
        restarted = self.start_lookup()
        self.assertNotIn("last", restarted.key_status()["abuse"])
        with self.assertRaises(ip_quality.QualityError):
            restarted.verify_key(verify)
        self.assertNotIn(b"sample-only-key", self.keys.history.path.read_bytes())

    @patch.object(ip_sources, "lookup")
    def test_verification_is_scoped_and_quota_survives_restart_and_rotation(self, lookup):
        def change(**values):
            return self.keys.change_key({"source": "radar", "revision":
                self.keys.key_status()["radar"]["revision"], **values})["radar"]

        def verify():
            return self.keys.verify_key({"source": "radar", "revision":
                self.keys.key_status()["radar"]["revision"], "verify": True})["radar"]

        change(key="test-radar-one")
        lookup.return_value = {"state": "empty", "provider_text": "do-not-save"}
        verified = verify()
        lookup.assert_called_once_with("radar", 13335, "test-radar-one", port=7897)
        self.assertEqual(verified["verified_at"], verified["checked_at"])
        self.assertFalse(self.keys.reports or self.keys.radar or self.keys.history.page()["entries"])
        self.assertNotIn(b"do-not-save", (self.root / ip_keys.DATABASE).read_bytes())
        lookup.return_value = {"state": "limited", "retry_after": 300}
        limit = verify()
        self.assertEqual(limit["verified_at"], verified["verified_at"])
        self.keys = self.start_lookup()
        self.assertGreater(verify()["retry_after"], 290)
        self.assertEqual(verify()["checked_at"], limit["checked_at"])
        change(key="test-radar-two")
        self.keys = self.start_lookup()
        blocked = verify()
        self.assertNotIn("last", blocked)
        self.assertGreater(blocked["retry_after"], 290)
        self.assertEqual(lookup.call_count, 2)
        with patch.object(time, "time", return_value=time.time() + 301):
            self.keys = self.start_lookup()
            self.assertNotIn("retry_after", self.keys.key_status()["radar"])
            lookup.return_value = {"state": "ok"}
            self.assertIn("verified_at", verify())
            change(remove=True)
        removed = self.start_lookup().key_status()["radar"]
        self.assertEqual(removed["state"], "missing")
        self.assertNotIn("verified_at", removed)

    @patch.object(ip_sources, "lookup")
    def test_cached_skipped_and_anonymous_responses_do_not_verify(self, lookup):
        self.keys.change_key({"source": "radar", "key": "test-radar-key", "revision": "absent"})
        lookup.return_value = {"state": "ok", "asns": []}
        self.keys.query("8.8.8.8")
        self.assertNotIn("last", self.keys.key_status()["radar"])
        self.assertNotIn("last", self.keys.key_status()["ipapi"])
        saved = self.keys.change_key({"source": "ipapi", "key": "test-api-key", "revision": "absent"})
        lookup.return_value = {"state": "ok", "basic": True}
        self.keys.query("8.8.8.8")
        self.assertNotIn("verified_at", self.keys.key_status()["ipapi"])
        lookup.return_value = {"state": "denied"}
        self.keys.verify_key({"source": "ipapi", "verify": True, "revision": saved["ipapi"]["revision"]})
        self.keys.query("8.8.8.8")
        self.assertEqual(self.keys.key_status()["ipapi"]["last"], "denied")
        self.keys.change_key({"source": "ipapi", "key": "replacement", "revision": saved["ipapi"]["revision"]})
        self.assertNotIn("last", self.start_lookup().key_status()["ipapi"])

    @patch.object(ip_sources, "lookup", return_value={"state": "ok"})
    def test_storage_failure_and_concurrent_key_change(self, lookup):
        saved = self.keys.change_key({"source": "abuse", "key": "test-abuse-key", "revision": "absent"})
        command = {"source": "abuse", "revision": saved["abuse"]["revision"], "verify": True}
        with self.keys.busy, self.assertRaises(ip_quality.QualityError):
            self.keys.verify_key(command)
        lookup.assert_not_called()
        with patch.object(self.keys.key_store, "_connect", side_effect=OSError):
            self.keys.key_store.record({"abuse": {"state": "ok", "checked_at": "2026-12-17T17:15:00+08:00"}},
                                  {"abuse": ("configured", command["revision"], "test-abuse-key")})
        self.assertTrue(self.keys.key_status()["abuse"]["storage_error"])
        self.assertNotIn("storage_error", self.keys.verify_key(command)["abuse"])

        def replace(*args, **kwargs):
            self.keys.key_store.update({"source": "abuse", "revision": command["revision"], "key": "new-abuse-key"})
            return {"state": "ok"}
        lookup.side_effect = replace
        with self.assertRaises(ip_quality.QualityError):
            self.keys.verify_key(command)
        self.assertNotIn("last", self.start_lookup().key_status()["abuse"])

    @patch.object(ip_sources.sites, "_Tunnel")
    def test_missing_required_key_only_checks_tls(self, make):
        for name, host in (("abuse", "api.abuseipdb.com"), ("radar", "api.cloudflare.com")):
            command = {"source": name, "revision": "absent", "check": True}
            public = self.keys.check_source(command)[name]
            make.return_value.set_tunnel.assert_called_once_with(host, 443)
            make.return_value.connect.assert_called_once_with()
            make.return_value.request.assert_not_called()
            make.return_value.finish.assert_called_once_with()
            self.assertEqual(public["last"], "connected")
            self.assertNotIn("verified_at", public)
            self.assertEqual(public, self.start_lookup().key_status()[name])
            make.reset_mock()

    @patch.object(ip_sources, "lookup")
    def test_sg_status_survives_restart_without_corrupting_authorization(self, lookup):
        saved = self.keys.change_key({"source": "ipapi", "revision": "absent", "key": "example-test-input"})
        cmd = {"source": "ipapi", "revision": saved["ipapi"]["revision"], "verify": True}
        lookup.return_value = {"state": "ok", "basic": True, "primary_error": "tls"}
        anonymous = self.keys.verify_key(cmd)["ipapi"]
        self.assertEqual(anonymous["last"], "unconfirmed")
        self.assertNotIn("verified_at", anonymous)
        lookup.return_value = {"state": "ok", "primary_error": "tls", "other": "not-persisted"}
        saved = self.keys.verify_key(cmd)["ipapi"]
        self.assertEqual(saved["primary_error"], "tls")
        self.assertEqual(saved["verified_at"], saved["checked_at"])
        self.assertNotIn("not-persisted", json.dumps(saved))
        self.assertEqual(saved, self.start_lookup().key_status()["ipapi"])
        for error in ("denied", "timeout", "tls"):
            lookup.return_value = {"state": error, "primary_error": "timeout"}
            failed = self.keys.verify_key(cmd)["ipapi"]
            self.assertEqual(failed["verified_at"], saved["verified_at"])
            self.assertEqual(failed["last"], error)
            self.assertNotIn("denied_at", failed)
        lookup.return_value = {"state": "ok"}
        self.assertNotIn("primary_error", self.keys.verify_key(cmd)["ipapi"])
        lookup.return_value = {"state": "limited", "primary_error": "offline", "retry_after": 240}
        limited = self.keys.verify_key(cmd)["ipapi"]
        self.assertGreater(limited["retry_after"], 230)
        lookup.reset_mock()
        self.start_lookup().verify_key(cmd)
        lookup.assert_not_called()
        removed = self.keys.change_key({"source": "ipapi", "revision": cmd["revision"], "remove": True})
        self.assertNotIn("primary_error", removed["ipapi"])
        self.assertNotIn("elapsed_ms", removed["ipapi"])

    @patch.object(ip_sources, "lookup", return_value={"state": "limited", "retry_after": 300})
    def test_check_builtin_respects_busy_and_cooldown_without_creating_reports(self, lookup):
        command = {"source": "ipquery", "check": True, "revision": "absent"}
        with self.keys.busy, self.assertRaises(ip_quality.QualityError):
            self.keys.check_source(command)
        lookup.assert_not_called()
        limited = self.keys.check_source(command)["ipquery"]
        fresh = self.start_lookup()
        result = fresh.check_source(command)["ipquery"]
        self.assertGreater(result["retry_after"], 290)
        self.assertEqual(result["checked_at"], limited["checked_at"])
        lookup.assert_called_once()
        self.assertFalse(fresh.history.page()["entries"])
        with self.assertRaises(ValueError):
            fresh.change_key({"source": "ipquery", "revision": "absent", "key": "invalid-source"})

    def test_skipping_ipv6_only_preserves_the_last_real_layer3_request(self):
        with patch.object(ip_sources, "lookup", return_value={"state": "ok", "asn": 13335}):
            result = self.keys.check_source({"source": "layer3", "revision": "absent", "check": True})
        credentials = self.keys._credentials()
        with patch.object(ip_sources, "request") as request:
            row = self.keys._fetch("layer3", "2606:4700:4700::1111", "")
            request.assert_not_called()
        self.assertEqual(row["state"], "unsupported")
        self.keys._record_results({"layer3": row}, credentials)
        self.assertEqual(self.keys.key_status()["layer3"], result["layer3"])

    def test_upgrade_existing_ip_key_table_preserves_secrets_and_status(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / ip_keys.DATABASE
            path.touch(mode=0o600)
            db = sqlite3.connect(path)
            try:
                with db:
                    db.execute("""CREATE TABLE ip_keys (provider TEXT PRIMARY KEY,
                        revision TEXT NOT NULL DEFAULT 'absent', secret TEXT, last TEXT, checked_at TEXT,
                        auth TEXT, auth_at TEXT, retry_until REAL NOT NULL DEFAULT 0)""")
                    db.execute("""INSERT INTO ip_keys VALUES
                        ('ipapi', 'old', 'test-only-value', 'tls', 't2', 'verified', 't1', 0)""")
            finally:
                db.close()
            store = ip_keys.Store(root)
            store.initialize()
            store.initialize()
            private, public = store.snapshot()
            self.assertEqual(private["ipapi"], ("configured", "old", "test-only-value"))
            self.assertEqual(public["ipapi"]["verified_at"], "t1")
            self.assertEqual(public["ipapi"]["last"], "tls")
            self.assertNotIn("test-only-value", json.dumps(public))
            self.assertEqual(public["rir"]["state"], "builtin")

    def segment(self, seq, size=service_log.SEGMENT, age=0):
        self.logs.archive.mkdir(mode=0o700, exist_ok=True)
        p = self.logs.archive / ("%032x.log" % seq)
        with p.open("wb") as f:
            f.truncate(size)
        stamp = time.time() - age
        os.utime(p, (stamp, stamp))
        return p

    def change(self, action="save", **values):
        return {"action": action, "policy": {**self.logs.policy, **values}, "revision": self.logs.revision}

    def test_log_shrink_requires_fresh_confirmation_never_removes_active(self):
        old = self.segment(1, age=86400)
        second = self.segment(2, age=100)
        self.logs.path.write_bytes(b"active")
        self.logs.legacy.write_bytes(b"legacy")
        unrelated = self.logs.archive / "user.log"
        unrelated.write_text("keep")
        change = self.change(limit=10)
        preview = self.logs.change(change)["preview"]
        self.assertTrue(old.exists())
        self.assertEqual(preview["count"], 1)
        self.assertEqual(self.logs.policy["limit"], 50)
        self.segment(3)
        with self.assertRaises(service_log.Conflict):
            self.logs.change(dict(change, confirm=preview["confirm"]))
        self.assertTrue(old.exists())
        preview = self.logs.change(change)["preview"]
        self.assertEqual(preview["count"], 2)
        confirm = dict(change, confirm=preview["confirm"])
        applied = self.logs.change(confirm)["logs"]
        self.assertEqual(applied["active"] + applied["archived"], preview["remaining"])
        self.assertFalse(second.exists())
        with self.assertRaises(service_log.Conflict):
            self.logs.change(confirm)
        clean = self.change("clean")
        self.logs.change(dict(clean, confirm=self.logs.change(clean)["preview"]["confirm"]))
        self.assertEqual(self.logs.status()["count"], 0)
        self.assertEqual(self.logs.path.read_bytes(), b"active")
        self.assertEqual(self.logs.legacy.read_bytes(), b"legacy")
        self.assertTrue(unrelated.exists())
        self.assertEqual(service_log.ServiceLog(self.cfg).policy["limit"], 10)

    def test_expiration_and_byte_budget_include_the_next_write(self):
        expired = self.segment(1, age=15*86400)
        self.logs.maintain()
        self.assertFalse(expired.exists())
        with self.logs.path.open("wb") as f:
            f.truncate(service_log.SEGMENT)
        oldest = self.segment(2, age=60)
        self.logs.change(self.change(limit=10))
        self.logs.handle(logging.makeLogRecord({"msg": "示例" * 5000}))
        stats = self.logs.status()
        self.assertFalse(oldest.exists())
        self.assertEqual(stats["archived"], service_log.SEGMENT)
        self.assertLessEqual(stats["active"], 8193)
        self.logs.path.read_text()
        self.assertEqual(stat.S_IMODE(self.logs.path.stat().st_mode), 0o600)
        for bad in ({"limit": True}, {"days": 0}, {"level": "debug"}):
            with self.assertRaises(ValueError):
                self.logs.change(self.change(**bad))

    def test_legacy_retained_and_archive_symlink_refused(self):
        with self.logs.path.open("wb") as f:
            f.truncate(service_log.SEGMENT + 1)
        self.logs.maintain()
        self.assertEqual(self.logs.status()["legacy"], service_log.SEGMENT + 1)
        self.logs.archive.symlink_to(self.root)
        self.logs.maintain()
        self.assertTrue(self.logs.error)
        self.assertTrue(self.logs.legacy.exists())

    def test_private_exception_details_not_logged_and_write_errors_surfaced(self):
        try:
            raise ValueError("private-fixture")
        except ValueError as error:
            self.logs.handle(logging.makeLogRecord({"msg": "failure", "exc_info": (type(error), error, None)}))
        self.assertNotIn("private-fixture", self.logs.path.read_text())
        with patch.object(os, "write", side_effect=OSError):
            self.logs.handle(logging.makeLogRecord({"msg": "failure"}))
        self.assertTrue(self.logs.status()["error"])

    def test_storage_deduplicates_and_ignores_links_and_unrelated_environment(self):
        db = self.root / "history.db"
        db.write_bytes(b"db")
        (self.root / "history.db-wal").write_bytes(b"wal")
        os.link(db, self.root / "duplicate")
        (self.root / "do-not-follow").symlink_to(self.root)
        (self.root / "cache").mkdir()
        (self.root / "cache" / "entry").write_bytes(b"123")
        self.logs.path.write_bytes(b"active")
        self.segment(1, 123)
        with tempfile.TemporaryDirectory() as directory, patch.object(resources, "PROJECT_DIR", Path(directory)):
            (Path(directory) / ".venv").symlink_to(self.root)
            disk = resources.Storage(self.cfg, self.logs)
            self.assertEqual(disk.snapshot(), {"program": None, "history": 5,
                             "other": (self.root / ip_keys.DATABASE).stat().st_size, "cache": 3, "logs": 129})
            (self.root / "history.db-shm").write_bytes(b"shm")
            self.assertEqual(disk.snapshot()["history"], 5)
            self.assertEqual(disk.snapshot(refresh=True)["history"], 8)

    @patch.object(subprocess, "run")
    def test_samples_only_live_children_and_handles_missing_process(self, run):
        pid = os.getpid()
        proc = Mock(pid=1234567)
        proc.poll.return_value = None
        run.return_value.stdout = f"{pid} 1 18 1-01:00:00.25\n1234567 {pid} 4 00:00.25\n31337 1 10 1.2\n"
        with resources.tracking(proc, "ip"):
            row, child = resources.sample()["processes"]
            self.assertEqual(row["seconds"], 90000.25)
            self.assertEqual(child["rss"], 4096)
            proc.poll.return_value = 0
            self.assertTrue(resources.sample()["partial"])
        self.assertEqual(len(resources.sample()["processes"]), 1)
        run.side_effect = subprocess.TimeoutExpired("ps", 2)
        self.assertTrue(resources.sample()["partial"])
