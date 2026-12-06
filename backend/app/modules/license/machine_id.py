import hashlib
import platform
import socket
import uuid


def _read_windows_machine_guid() -> str:
    if platform.system().lower() != "windows":
        return ""
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Cryptography",
            0,
            winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0),
        ) as key:
            value, _ = winreg.QueryValueEx(key, "MachineGuid")
            return str(value or "").strip()
    except Exception:
        return ""


def get_machine_identity() -> tuple[str, str]:
    """Return a stable, human-readable (machine_id, device_name) for this PC."""
    device_name = (socket.gethostname() or platform.node() or "Windows-PC").strip()
    machine_guid = _read_windows_machine_guid()
    if machine_guid:
        raw_seed = f"win-guid:{machine_guid.lower()}"
    else:
        raw_seed = f"node:{uuid.getnode()}:{platform.system().lower()}:{device_name.lower()}"

    digest = hashlib.sha256(raw_seed.encode("utf-8")).hexdigest().upper()
    machine_id = f"ART-{digest[0:4]}-{digest[4:8]}-{digest[8:12]}"
    return machine_id, device_name
