"""Общая кромка окон и управление окном CNC Flow."""
import ctypes
from ctypes import wintypes
import sys

from PySide6.QtCore import Qt, QEvent, QPoint, QRectF, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import (QAbstractButton, QApplication, QHBoxLayout, QLabel,
                               QMainWindow, QSizePolicy, QWidget)


class CaptionButton(QAbstractButton):
    def __init__(self, owner, action):
        super().__init__(owner)
        self.owner = owner
        self.action = action
        self.setObjectName(action)
        self.setFixedSize(28, 28)
        self.setFocusPolicy(Qt.ClickFocus)
        self.clicked.connect({'minimize': owner.showMinimized, 'maximize': owner.toggle_size,
                              'close': owner.close}[action])
        self.refresh()

    def refresh(self):
        caption = {'minimize': 'Свернуть', 'close': 'Закрыть',
                   'maximize': 'Восстановить' if self.owner.isMaximized() else 'Развернуть'}
        self.setAccessibleName(caption[self.action])
        self.setToolTip(self.accessibleName())
        self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        highlight = self.underMouse() or self.isDown() or getattr(self, 'native_hover', False)
        base = QColor('#da324a' if self.action == 'close' else '#007da5') if highlight else QColor('#344566')
        shade = QLinearGradient(0, 1, 0, 27)
        for stop, factor, alpha in [(0, 210, 225), (.48, 100, 180), (1, 125, 215)]:
            color = base.lighter(factor)
            color.setAlpha(250 if highlight else alpha)
            shade.setColorAt(stop, color)
        p.setBrush(shade)
        p.setPen(QColor(255, 255, 255, 200))
        p.drawEllipse(QRectF(1, 1, 26, 26))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(Qt.white, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if self.isDown():
            p.translate(0, 1)
        if self.action == 'close':
            p.drawLine(10, 10, 18, 18)
            p.drawLine(10, 18, 18, 10)
        elif self.action == 'minimize':
            p.drawLine(9, 16, 19, 16)
        elif self.owner.isMaximized():
            p.drawRect(QRectF(9, 12, 7, 7))
            p.drawPolyline([QPoint(12, 11), QPoint(12, 9), QPoint(19, 9),
                            QPoint(19, 16), QPoint(17, 16)])
        else:
            p.drawRect(QRectF(10, 10, 8, 8))


class RoundedFrame:
    frameless = False
    corner_radius = 20
    caption = None

    def toggle_size(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def update_mask(self):
        if self.frameless:
            path = QPainterPath()
            path.addRoundedRect(QRectF(self.rect()), self.corner_radius, self.corner_radius)
            self.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_mask()

    def showEvent(self, event):
        if self.frameless and self.isWindow() and self.caption is None and self.layout():
            self.caption = QWidget(self)
            row = QHBoxLayout(self.caption)
            row.setContentsMargins(16, 7, 10, 1)
            label = QLabel(self.windowTitle())
            label.setTextFormat(Qt.PlainText)
            label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            self.windowTitleChanged.connect(label.setText)
            row.addWidget(label, 1)
            row.addWidget(CaptionButton(self, 'close'))
            self.layout().setMenuBar(self.caption)
        super().showEvent(event)
        self.update_mask()

    def hit_test(self, pos):
        x, y = pos.x(), pos.y()
        dx, dy = min(x, self.width()-1-x), min(y, self.height()-1-y)
        if not self.isMaximized() and self.minimumSize() != self.maximumSize():
            # Windows HTLEFT ... HTBOTTOMRIGHT. У скруглений расширяем зону захвата.
            right, bottom = x > self.width()/2, y > self.height()/2
            if dx < 13 and dy < 13:
                return (16 if bottom else 13) + right
            if dx < 6:
                return 11 if right else 10
            if dy < 6:
                return 15 if bottom else 12
        if y < (72 if isinstance(self, QMainWindow) else 36):
            child = self.childAt(pos)
            if not isinstance(child, QAbstractButton):
                return 2  # HTCAPTION — перемещение и системная привязка окна
        return 1  # HTCLIENT

    def nativeEvent(self, kind, message):
        if self.frameless and sys.platform == 'win32' and kind == b'windows_generic_MSG':
            msg = wintypes.MSG.from_address(int(message))
            journal = isinstance(self, QMainWindow) and getattr(self, 'journal_active', False)
            if journal and msg.message == 0x83:  # WM_NCCALCSIZE — рамку рисуем сами
                return True, 0
            if msg.message == 0x84:  # WM_NCHITTEST, экранные координаты в физических пикселях
                pt = wintypes.POINT(ctypes.c_short(msg.lParam).value,
                                    ctypes.c_short(msg.lParam >> 16).value)
                ctypes.windll.user32.ScreenToClient(wintypes.HWND(msg.hWnd), ctypes.byref(pt))
                scale = self.devicePixelRatioF()
                pos = QPoint(int(pt.x/scale), int(pt.y/scale))
                if journal:
                    over = self.childAt(pos) is self.max_button
                    if over != getattr(self.max_button, 'native_hover', False):
                        self.max_button.native_hover = over
                        self.max_button.update()
                    if over:
                        return True, 9  # HTMAXBUTTON для меню привязки Windows 11
                return True, self.hit_test(pos)
            if journal and msg.message == 0xA1 and msg.wParam == 9:  # WM_NCLBUTTONDOWN
                self.max_button.native_hover = False
                self.max_button.click()
                return True, 0
            if journal and msg.message == 0x2A2:  # WM_NCMOUSELEAVE
                self.max_button.native_hover = False
                self.max_button.update()
            if msg.message == 0xA3 and msg.wParam == 2:  # WM_NCLBUTTONDBLCLK
                if isinstance(self, QMainWindow) and self.journal_active:
                    self.toggle_size()
                return True, 0
        return super().nativeEvent(kind, message)


class RoundedDialog(RoundedFrame):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.frameless = getattr(self.parentWidget(), 'frameless', False)
        if self.frameless:
            self.setWindowFlag(Qt.FramelessWindowHint)


class MainFrame(RoundedFrame, QMainWindow):
    corner_radius = 24

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize and obj is getattr(self, 'home_button', None):
            size = event.size().height()
            self.nav_icon.setFixedSize(size, size)
            self.nav_icon.setPixmap(self.windowIcon().pixmap(self.nav_icon.size(), self.devicePixelRatioF()))
        return super().eventFilter(obj, event)

    def init_frame(self):
        self.caption = QWidget(self)
        row = QHBoxLayout(self.caption)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.max_button = CaptionButton(self, 'maximize')
        row.addWidget(CaptionButton(self, 'minimize'))
        row.addWidget(self.max_button)
        row.addWidget(CaptionButton(self, 'close'))
        self.toast = QLabel(self)
        self.toast.setTextFormat(Qt.PlainText)
        self.toast.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.toast.setStyleSheet('background:rgba(22,37,69,230);color:white;'
                                 'border:1px solid #98badb;border-radius:16px;padding:7px 16px;')
        self.toast.hide()
        self.dismiss = QTimer(self, singleShot=True)
        self.dismiss.timeout.connect(self.toast.hide)
        self.statusBar().messageChanged.connect(self.show_toast)
        self.frameless = str(self.settings.value('frameless', 'true')).lower() == 'true'
        self.setWindowFlag(Qt.FramelessWindowHint, self.frameless)

    def set_frame(self, enabled):
        if self.frameless == enabled:
            return
        visible, state = self.isVisible(), self.windowState()
        self.frameless = enabled
        self.settings.setValue('frameless', enabled)
        self.clearMask()
        self.setWindowFlag(Qt.FramelessWindowHint, enabled)
        self.arrange_frame()
        self.setWindowState(state)
        if visible:
            self.show()

    def arrange_frame(self):
        self.toast.hide()
        self.statusBar().setVisible(self.journal_active and not self.frameless)
        if self.journal_active:
            self.nav_icon.setVisible(self.frameless)
            self.nav.setContentsMargins(0, 24 if self.frameless else 0, 0, 0)
            self.nav.setStretch(2, 0 if self.frameless else 1)
            self.nav.setStretch(self.nav.count()-1, 1 if self.frameless else 0)
            self.update_journal_minimum()
        self.max_button.setVisible(self.journal_active)
        self.caption.setVisible(self.frameless)
        self.caption.adjustSize()
        self.caption.raise_()
        self.place_overlays()
        self.sync_resize_style()

    def sync_resize_style(self):
        # Для привязки Windows требуется WS_THICKFRAME вместе с WS_MAXIMIZEBOX.
        if self.frameless and QApplication.platformName() == 'windows' and self.isVisible():
            user = ctypes.windll.user32
            hwnd = wintypes.HWND(int(self.winId()))
            style = user.GetWindowLongW(hwnd, -16)
            flags = 0x40000 | 0x10000
            new = style | flags if self.journal_active else style & ~flags
            if new != style:
                user.SetWindowLongW(hwnd, -16, new)
                user.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x37)  # SWP_FRAMECHANGED

    def showEvent(self, event):
        super().showEvent(event)
        self.sync_resize_style()

    def show_toast(self, text):
        if text and self.frameless and self.journal_active:
            self.toast.setText(text)
            self.toast.adjustSize()
            self.place_overlays()
            self.toast.show()
            self.toast.raise_()
            self.dismiss.start(4000)
        else:
            self.toast.hide()

    def place_overlays(self):
        self.caption.move(self.width()-self.caption.width()-13, 8)
        self.toast.move((self.width()-self.toast.width())//2, self.height()-self.toast.height()-17)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.caption is not None:
            self.place_overlays()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange and hasattr(self, 'max_button'):
            self.max_button.refresh()
