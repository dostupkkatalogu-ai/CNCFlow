"""Контур, кнопки и сохранность черновика при смене обрамления."""
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QPoint, QSettings, QTimer, Qt
from PySide6.QtWidgets import QApplication, QCheckBox
from app import Window, Report, PEOPLE, THEMES
from window_frame import CaptionButton


def check_mask(widget):
    rect = widget.rect()
    mask = widget.mask()
    assert mask.boundingRect() == rect
    assert mask.contains(rect.center())
    for point in (rect.topLeft(), rect.topRight(), rect.bottomLeft(), rect.bottomRight()):
        assert not mask.contains(point)


def check_corners(w):
    # Внутри маски фон должен совпадать с тем же рисунком без обрезки.
    page = w.centralWidget()
    actual = page.grab().toImage()
    with patch.object(w, 'corner_radius', 0):
        reference = page.grab().toImage()
    mask = w.mask()
    scale = actual.devicePixelRatio()
    radius = round(w.corner_radius * scale)
    differences = []
    for left in (0, actual.width()-radius):
        for top in (0, actual.height()-radius):
            differences.append(sum(
                actual.pixel(x, y) != reference.pixel(x, y)
                for x in range(left, left+radius) for y in range(top, top+radius)
                if mask.contains(QPoint(int(x/scale), int(y/scale)))))
    assert not any(differences), differences


def main():
    app = QApplication([])
    app.setStyle('Fusion')
    with tempfile.TemporaryDirectory() as folder:
        settings = QSettings(str(Path(folder)/'ui.ini'), QSettings.IniFormat)
        settings.setValue('folder', folder)
        with patch('app.QSettings', return_value=settings):
            w = Window()
            w.show()
            app.processEvents()
            assert not w.max_button.isVisible()
            check_mask(w)
            for theme in ('liquid_dark', 'liquid_light'):
                w.set_appearance(theme)
                app.processEvents()
                check_corners(w)
                # Объём кнопок не должен добавлять светлую линию по краю окна.
                original = w.effects
                edges = []
                for volume in (0, 100):
                    w.effects = dict(original, volume=volume)
                    edges.append(w.centralWidget().grab().toImage().copy(40, 0, 80, 6))
                w.effects = original
                assert edges[0] == edges[1], theme
            w.r = Report(Path(folder)/'test.cncr', (PEOPLE[0], 12, 2026, '160'))
            w.journal()
            app.processEvents()
            assert w.isMaximized()
            check_mask(w)
            w.max_button.click()
            w.resize(w.minimumSize())
            w.st.setText('123.4')
            try:
                for theme in THEMES:
                    w.set_appearance(theme)
                    app.processEvents()
                    check_mask(w)
                    assert not w.isMaximized()
                    assert w.max_button.isVisible()
                    home = w.nav.itemAt(1).widget()
                    assert w.nav_icon.height() == home.height(), theme
                    assert w.nav_icon.geometry().right() < home.x()
                    assert w.caption.geometry().bottom() < home.y()
                    assert w.hit_test(home.geometry().center()) == 1
                    assert w.hit_test(QPoint(120, 18)) == 2
                    assert w.hit_test(QPoint(2, 100)) == 10
                def toggle():
                    dialog = app.activeModalWidget()
                    option = dialog.findChild(QCheckBox, 'frameless')
                    option.toggle()
                    dialog.accept()
                for enabled in (False, True):
                    QTimer.singleShot(30, toggle)
                    w.open_settings()
                    app.processEvents()
                    assert w.caption.isVisible() == enabled
                    assert w.statusBar().isVisible() != enabled
                    assert bool(w.windowFlags() & Qt.FramelessWindowHint) == enabled
                    assert w.mask().isEmpty() != enabled
                    assert w.st.text() == '123.4'
                w.statusBar().showMessage('Проверка')
                assert w.toast.isVisible()
                def cancel():
                    dialog = app.activeModalWidget()
                    dialog.findChild(CaptionButton, 'close').click()
                QTimer.singleShot(30, cancel)
                assert not w.close()
                assert w.st.text() == '123.4'
            finally:
                w.clear()
                w.close()


if __name__ == '__main__':
    main()
