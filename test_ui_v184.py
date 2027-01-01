"""Проверка тем на временном отчёте и изолированных настройках."""
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QPoint, QSettings, QTimer, Qt
from PySide6.QtGui import QPixmap, QRegion
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget, QComboBox, QDateEdit, QTabWidget, QTableWidget
from app import Window, Report, PEOPLE, THEMES
from liquid import GlassButton, GlassDialog, wallpaper
from presets import APPEARANCES, read_portable, write_portable


def main():
    app = QApplication([])
    app.setStyle('Fusion')
    assert set(THEMES) == APPEARANCES
    assert not wallpaper().isNull()
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        settings = QSettings(str(root/'ui.ini'), QSettings.IniFormat)
        settings.setValue('folder', folder)
        with patch('app.QSettings', return_value=settings):
            w = Window()
            w.show()
            w.r = Report(root/'demo.cncr', (PEOPLE[0], 12, 2026, '160'))
            day = '2026-12-01'
            w.r.add('123.4', 'Вал', 0, 12, '2', '8', 'Контроль', day, 'Обработка')
            w.r.backup()
            w.journal()
            w.showNormal()
            w.resize(1366, 768)
            errors = []

            def capture(widget, name):
                pix = widget.grab()
                assert not pix.isNull()
                if os.environ.get('GLASS_SHOTS'):
                    assert pix.save(str(Path(os.environ['GLASS_SHOTS'])/f'{theme}_{name}.png'))

            def check_pickers(dialog, kind, count):
                arrows = [b for b in dialog.findChildren(GlassButton)
                          if b.property('round_arrow') and b.isVisible()]
                assert len(arrows) == count
                for button in arrows:
                    field = next(f for f in dialog.findChildren(kind) if f.isVisible()
                                 and f.parentWidget() is button.parentWidget()
                                 and f.geometry().top() <= button.geometry().center().y() <= f.geometry().bottom())
                    assert button.x() > field.geometry().right()
                    popup = field.view() if kind is QComboBox else field.calendarWidget()
                    QTest.mouseClick(button, Qt.LeftButton)
                    for _ in range(40):
                        if popup.isVisible():
                            break
                        QTest.qWait(25)
                    assert popup.isVisible(), button.toolTip()
                    QTest.keyClick(popup.focusWidget() or popup, Qt.Key_Escape)

            def inspect():
                dialog = app.activeModalWidget()
                try:
                    assert isinstance(dialog, GlassDialog) and dialog.liquid
                    capture(dialog, action.__name__ if action.__name__ != '<lambda>' else 'export_'+str(index))
                    if action == w.open_settings:
                        check_pickers(dialog, QComboBox, 2)
                        tabs = dialog.findChild(QTabWidget)
                        tabs.setCurrentIndex(tabs.count()-1)
                        app.processEvents()
                        check_pickers(dialog, QComboBox, 1)
                    elif action == w.export_1c:
                        check_pickers(dialog, QDateEdit, 2)
                    elif action == w.summary:
                        table = dialog.findChild(QTableWidget)
                        close = dialog.findChild(GlassButton)
                        assert close.y() > table.geometry().bottom() + 8
                        header = table.horizontalHeader()
                        assert header.mask().contains(header.rect().center())
                        for corner in (header.rect().topLeft(), header.rect().topRight()):
                            assert not header.mask().contains(corner)
                except Exception as exc:
                    errors.append(exc)
                finally:
                    if dialog:
                        dialog.reject()

            try:
                for theme in ('liquid_light', 'liquid_dark'):
                    w.set_appearance(theme)
                    app.processEvents()
                    arrows = [button for button in w.findChildren(GlassButton)
                              if button.property('round_arrow')]
                    assert len(arrows) == 5
                    w.st.setText('123.4')
                    for field,button in ((w.name,w.part_arrow),(w.machine,w.machine_arrow)):
                        assert button.x()>field.geometry().right()
                        QTest.mouseClick(button, Qt.LeftButton)
                        for _ in range(40):
                            if field.view().isVisible():
                                break
                            QTest.qWait(25)
                        assert field.view().isVisible(), (theme,button.toolTip())
                        QTest.keyClick(field.view(), Qt.Key_Escape)
                    w.clear()
                    initial_date = w.work_day.date()
                    calendar = w.work_day.calendarWidget()
                    QTest.mouseClick(w.date_arrow, Qt.LeftButton)
                    assert calendar.isVisible()
                    QTest.keyClick(calendar.focusWidget() or calendar, Qt.Key_Escape)
                    assert not calendar.isVisible() and w.work_day.date()==initial_date
                    QTest.mouseClick(w.date_arrow, Qt.LeftButton)
                    QTest.keyClick(calendar.focusWidget() or calendar, Qt.Key_Home)
                    QTest.keyClick(calendar.focusWidget() or calendar, Qt.Key_Return)
                    assert not calendar.isVisible() and w.work_day.date().day()==1
                    for button in arrows:
                        # Снаружи круга должны быть видны пиксели фона, без рамки Qt.
                        pix = QPixmap(button.size())
                        pix.fill(Qt.transparent)
                        button.render(pix, QPoint(), QRegion(), QWidget.DrawChildren)
                        image = pix.toImage()
                        assert image.pixelColor(2, 2).alpha() == 0
                        assert image.pixelColor(13, 12).alpha() > 0
                    write_portable(root/'theme.json', w.templates, theme)
                    assert read_portable(root/'theme.json')['appearance'] == theme
                    w.table.selectRow(0)
                    capture(w, 'journal')
                    for index, action in enumerate((w.open_settings, w.calendar_dialog, w.history, w.summary,
                                   w.edit_part, w.review_report, w.export_1c,
                                   lambda: w.show_text_report('Обработка', day, day),
                                   lambda: w.show_qr('Обработка'))):
                        QTimer.singleShot(40, inspect)
                        action()
                        assert not errors, errors
                    assert w.r.actual() == 8
                w.set_appearance('fluent_light')
                assert not w.liquid
            finally:
                w.clear()
                w.close()


if __name__ == '__main__':
    main()
