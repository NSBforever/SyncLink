"""'Start with Windows' via the per-user Run key (HKCU, no admin rights).

    python -m windows.autostart on|off|status
"""
import sys
import winreg
from pathlib import Path

KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
# Task Manager > Startup apps keeps its own on/off switch here (first byte 02 = on, 03 = off).
APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
NAME = "SyncLink"


def command() -> str:
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")  # GUI subsystem: no console window at sign-in
    launcher = Path(__file__).resolve().parent / "launcher.py"
    return f'"{pythonw if pythonw.exists() else exe}" "{launcher}" --no-browser'


def _value(key: str):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            return winreg.QueryValueEx(k, NAME)[0]
    except FileNotFoundError:
        return None


def is_enabled() -> bool:
    approved = _value(APPROVED)
    disabled_in_task_manager = isinstance(approved, bytes) and approved[:1] and approved[0] & 1
    return _value(KEY) is not None and not disabled_in_task_manager


def set_enabled(on: bool) -> None:
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as k:
        if on:
            winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, command())
        elif _value(KEY) is not None:
            winreg.DeleteValue(k, NAME)
    if _value(APPROVED) is not None:  # an explicit choice here overrides an old Task Manager toggle
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, NAME)


if __name__ == "__main__":
    arg = (sys.argv[1:] or ["status"])[0]
    if arg in ("on", "off"):
        set_enabled(arg == "on")
    print(f"Start with Windows: {'on' if is_enabled() else 'off'}")
    if is_enabled():
        print(f"Command: {_value(KEY)}")
