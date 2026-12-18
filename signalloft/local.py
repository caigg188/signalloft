"""Optional machine settings. No subscription credentials or overrides of server settings."""
from __future__ import annotations

import os
import plistlib
import re
import shutil
import subprocess
from pathlib import Path

import yaml


def load(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError("本机配置链接不可用") from None
        return {}
    if not isinstance(data, dict) or data.keys() - {"proxy_domains", "proxy_ports", "external_volume"}:
        raise ValueError("本机配置字段无效")
    ports = data.get("proxy_ports", [])
    if (not isinstance(ports, list) or any(type(p) is not int or not 1 <= p <= 65535 for p in ports)
            or len(set(ports)) != len(ports)):
        raise ValueError("请填写不重复的独立代理端口")
    domains = data.get("proxy_domains", [])
    if not isinstance(domains, list):
        raise ValueError("订阅域名应为列表")
    for host in domains:
        if (not isinstance(host, str) or len(host) > 253 or "." not in host
                or not all(re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
                           for label in host.split("."))):
            raise ValueError("只填写订阅域名，不含协议、端口、路径或令牌")
    if "external_volume" in data:
        volume = data["external_volume"]
        if (not isinstance(volume, dict) or volume.keys() - {"mount", "uuid", "runtime"}
                or not all(isinstance(v, str) and v.strip() for v in volume.values())
                or not Path(volume.get("mount", "")).is_absolute() or not volume.get("uuid")):
            raise ValueError("外置卷需要绝对挂载路径和 UUID")
        runtime = Path(volume.get("runtime", "signalloft/runtime"))
        if runtime.is_absolute() or ".." in runtime.parts or not runtime.parts:
            raise ValueError("临时目录必须是卷内的相对路径")
    return data


def checked_volume(volume: dict, minimum_bytes: int = 0) -> Path:
    """Recheck the pinned device before use. Never create a missing mount point."""
    mount = Path(volume["mount"])
    try:
        info = plistlib.loads(subprocess.check_output(
            ["/usr/sbin/diskutil", "info", "-plist", str(mount)], stderr=subprocess.DEVNULL, timeout=3))
        if (isinstance(info, dict) and info.get("MountPoint") == str(mount)
                and str(info.get("VolumeUUID", "")).upper() == volume["uuid"].upper()
                and mount.resolve(strict=True) == mount and not info.get("ReadOnlyVolume")
                and info.get("WritableVolume", True) and os.access(mount, os.W_OK)
                and shutil.disk_usage(mount).free >= minimum_bytes):
            return mount
    except (OSError, ValueError, subprocess.SubprocessError, plistlib.InvalidFileException):
        pass
    raise OSError("指定外置卷不可用，请检查挂载、UUID、权限和可用空间")


def extra_app_dirs(volume: dict | None) -> tuple[Path, ...]:
    if volume:
        try:
            directory = checked_volume(volume) / "Applications"
            if not directory.is_symlink():
                return (directory,)
        except OSError:
            pass  # A missing optional volume must not prevent discovery of installed apps.
    return ()
