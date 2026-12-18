"""One private, authenticated Mihomo process per operation, with explicit destinations."""
from __future__ import annotations

import base64
import contextlib
import http.client
import secrets
import socket
import subprocess
import tempfile
import time

import yaml

from . import local, resources


class IsolationError(RuntimeError):
    pass


def free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def wait_port(port: int, proc: subprocess.Popen, timeout: float = 15.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            err = ""
            try:
                err = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", "replace")[-1000:]
            except Exception:
                pass
            raise RuntimeError(f"临时 mihomo 提前退出: {err.strip() or proc.returncode}")
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(0.3)
        try:
            sock.connect(("127.0.0.1", port))
            return
        except OSError:
            time.sleep(0.1)
        finally:
            sock.close()
    raise RuntimeError("临时 mihomo 启动超时")


def _runtime(config):
    volume = config.get("local", {}).get("external_volume")
    if not volume:
        return None  # TemporaryDirectory uses the system temporary directory.
    try:
        mount = local.checked_volume(volume, 16 * 1024**2)
        root = mount / volume.get("runtime", "signalloft/runtime")
        if not root.resolve().is_relative_to(mount):
            raise IsolationError("临时目录不可用")
        root.mkdir(parents=True, mode=0o700, exist_ok=True)
        return root
    except OSError:
        raise IsolationError("指定外置卷不可用，无法启动临时代理") from None


def configuration(raw, port, secret, rules):
    dns = ["https://223.5.5.5/dns-query", "https://223.6.6.6/dns-query"]
    return {
        "port": port, "allow-lan": False, "bind-address": "127.0.0.1",
        "authentication": ["check:" + secret], "mode": "rule", "ipv6": False, "log-level": "silent",
        "geo-auto-update": False, "tun": {"enable": False},
        "dns": {"enable": True, "ipv6": False, "default-nameserver": dns, "nameserver": dns,
                "proxy-server-nameserver": dns},
        "proxies": [{**raw, "name": "CHECK"}],
        "rules": [*rules, "MATCH,REJECT"],
    }


def _ready(proc, port):
    wait_port(port, proc, timeout=6)
    listeners = subprocess.check_output(
        ["/usr/sbin/lsof", "-nP", "-a", "-p", str(proc.pid), "-iTCP:" + str(port),
         "-sTCP:LISTEN", "-Fn"], text=True, stderr=subprocess.DEVNULL, timeout=2).splitlines()
    if proc.poll() is not None or f"n127.0.0.1:{port}" not in listeners:
        raise IsolationError("无法确认临时代理进程")
    # Unauthenticated clients must never be allowed through this listener.
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        conn.request("CONNECT", "probe.invalid:443", headers={"Host": "probe.invalid:443"})
        with conn.getresponse() as response:
            if response.status != 407:
                raise IsolationError("临时代理端口未启用认证")
    finally:
        conn.close()


@contextlib.contextmanager
def session(config, raw, rules, purpose):
    with tempfile.TemporaryDirectory(dir=_runtime(config), prefix=purpose + "-") as tmp:
        port, secret = free_port(), secrets.token_urlsafe(24)
        payload = yaml.safe_dump(configuration(raw, port, secret, rules), allow_unicode=True).encode()
        binary = config["clash"]["binary"]
        proc = subprocess.Popen([binary, "-f", "-", "-d", tmp], cwd=tmp, stdin=subprocess.PIPE,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                env={"HOME": tmp, "TMPDIR": tmp, "PATH": "/usr/bin:/bin"})
        try:
            with proc.stdin:
                proc.stdin.write(payload)
            with resources.tracking(proc, purpose):
                _ready(proc, port)
                yield port, base64.b64encode(("check:" + secret).encode()).decode()
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
