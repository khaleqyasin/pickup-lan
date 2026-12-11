"""Windows-only helpers for the packaged app."""

import asyncio
import subprocess
import sys
import webbrowser
import winreg
from pathlib import Path

import pystray
from PIL import Image

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "Pickup LAN"


def startup_command():
    return subprocess.list2cmdline([sys.executable, "--tray"])


def starts_at_login():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, NAME)[0] == startup_command()
    except FileNotFoundError:
        return False


def set_startup(enabled):
    with winreg.CreateKeyEx(
        winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
    ) as key:
        if enabled:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, startup_command())
        elif starts_at_login():
            winreg.DeleteValue(key, NAME)


def start_tray(url, stop):
    loop = asyncio.get_running_loop()
    menu = pystray.Menu(
        pystray.MenuItem("Open Pickup LAN", lambda: webbrowser.open(url), default=True),
        pystray.MenuItem(
            "Quit Pickup LAN", lambda: loop.call_soon_threadsafe(stop.set)
        ),
    )
    image = Image.open(Path(__file__).parent / "web" / "pickup.png").convert("RGBA")
    icon = pystray.Icon("pickup", image, NAME, menu)
    icon.run_detached()
    return icon
