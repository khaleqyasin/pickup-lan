"""Windows-only helpers for the packaged app."""

import asyncio
import ctypes
import subprocess
import sys
import webbrowser
import winreg
from ctypes import wintypes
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
    except OSError:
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


class DashboardEvent:
    """One local Windows session per receiver. No dashboard tokens in IPC."""

    def __init__(self, name=r"Local\PickupLAN.OpenDashboard.v2"):
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.create = kernel.CreateEventW
        self.create.argtypes = [
            ctypes.c_void_p,
            wintypes.BOOL,
            wintypes.BOOL,
            wintypes.LPCWSTR,
        ]
        self.create.restype = wintypes.HANDLE
        self.signal = kernel.SetEvent
        self.signal.argtypes = [wintypes.HANDLE]
        self.signal.restype = wintypes.BOOL
        self.wait = kernel.WaitForSingleObject
        self.wait.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self.wait.restype = wintypes.DWORD
        self.release = kernel.CloseHandle
        self.release.argtypes = [wintypes.HANDLE]
        self.release.restype = wintypes.BOOL
        ctypes.set_last_error(0)
        self.handle = self.create(None, False, False, name)
        self.existing = bool(self.handle) and ctypes.get_last_error() == 183

    def close(self):
        if self.handle:
            self.release(self.handle)
            self.handle = None

    async def watch(self, url):
        while self.handle:
            if self.wait(self.handle, 0) == 0:
                await asyncio.to_thread(webbrowser.open, url)
            await asyncio.sleep(0.5)
