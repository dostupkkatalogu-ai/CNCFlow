"""One desktop app per user. Re-launches wake the active window locally."""
import ctypes
import sys
from pathlib import Path
from PySide6.QtCore import QFileSystemWatcher, QLockFile, QStandardPaths, QTimer, Qt
from PySide6.QtWidgets import QApplication


def show_existing(main_window):
    """Preserve maximized state, unsaved input and the active modal dialog."""
    target = QApplication.activeModalWidget() or main_window
    for widget in dict.fromkeys((main_window, target)):
        if widget.isMinimized():
            widget.setWindowState(widget.windowState() & ~Qt.WindowState.WindowMinimized)
        widget.show()
        widget.raise_()
    target.activateWindow()
    if sys.platform == 'win32':
        user = ctypes.windll.user32
        hwnd = ctypes.c_void_p(int(target.winId()))
        # A native file chooser may own the foreground instead of a Qt dialog.
        user.GetLastActivePopup.restype = ctypes.c_void_p
        popup = user.GetLastActivePopup(hwnd)
        if popup and user.IsWindowVisible(ctypes.c_void_p(popup)):
            hwnd = ctypes.c_void_p(popup)
        if not user.SetForegroundWindow(hwnd):
            QApplication.alert(target)


class SingleInstance:
    def __init__(self, directory=None):
        root = Path(directory) if directory else Path(
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
        ) / 'CNCFlow'
        root.mkdir(parents=True, exist_ok=True)
        self.lock = QLockFile(str(root / 'desktop.lock'))
        self.lock.setStaleLockTime(0)
        self.root = root
        self.request = root / 'activate.request'
        self.window = None
        self.watcher = QFileSystemWatcher()
        self.timer = QTimer()
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._receive)

    def start(self):
        # The lock covers startup too. There is no dependency on a port or a network.
        if self.lock.tryLock(0):
            self.watcher.directoryChanged.connect(self._receive)
            if not self.watcher.addPath(str(self.root)):
                self.timer.start()
            return True
        if self.lock.error() != QLockFile.LockError.LockFailedError:
            raise OSError('Нет доступа к файлу блокировки CNC Flow.')
        if sys.platform == 'win32':
            # Passing focus is best-effort. The wake-up request must still be sent
            # if the other process has not finished populating the lock file.
            try:
                info = self.lock.getLockInfo()
                if info and type(info[0]) is int and info[0] > 0:
                    ctypes.windll.user32.AllowSetForegroundWindow(ctypes.c_ulong(info[0]))
            except (AttributeError, OSError, RuntimeError, TypeError):
                pass
        try:
            self.request.touch(exist_ok=False)
        except FileExistsError:
            pass  # Multiple clicks are one activation request.
        return False

    def bind(self, window):
        self.window = window
        self._receive()  # A second launch may have occurred before the UI was ready.

    def _receive(self, *_):
        if self.window is None or not self.request.exists():
            return
        try:
            self.request.unlink()
        except FileNotFoundError:
            return
        except OSError:
            # A Windows file watcher can fire before the creator closes the handle.
            self.timer.start()
            return
        if self.watcher.directories():
            self.timer.stop()
        show_existing(self.window)

    def close(self):
        if self.lock.isLocked():
            self.timer.stop()
            self.window = None
            self.lock.unlock()
