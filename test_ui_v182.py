"""Regression cases for the 1.8.2 UI changes. All reports and settings are temporary."""
import os
import tempfile
import traceback
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QByteArray, QDate, QEvent, QSettings, QTimer
from PySide6.QtWidgets import QApplication, QListWidget, QPushButton, QTabWidget
from shiboken6 import isValid

import app
from core import Report, PEOPLE, TimeLimitError
from ui_helpers import JournalPreferences as Prefs, run_dialog

DAY = '2026-12-30'
OTHER = '2026-12-31'
qt = QApplication.instance() or QApplication([])
qt.setStyle('Fusion')
qt.setQuitOnLastWindowClosed(False)


class WindowTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.path = self.root / 'Декабрь.cncr'
        settings = QSettings(str(self.root / 'ui.ini'), QSettings.Format.IniFormat)
        with patch.object(app, 'QSettings', return_value=settings):
            self.w = app.Window()
        self.addCleanup(self.close_window)

    def close_window(self):
        self.w.confirm = lambda *_: True
        self.w.close()
        self.w.deleteLater()
        qt.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def journal(self, plan=None, norm='23'):
        w = self.w
        w.r = Report(self.path, (PEOPLE[0], 12, 2026, norm), planned=plan)
        w.journal()
        w.work_day.setDate(QDate(2026, 12, 30))
        qt.processEvents()
        return w

    def fill(self):
        w = self.w
        w.st.setText('7.1')
        w.name.setEditText('Вал')
        w.qty.setText('12')
        w.t.setText('2')
        w.ops.setPlainText('Токарная обработка Вал Т00-000.01А')

    def test_cancel_manual_shift_leaves_part_ready_to_add(self):
        w = self.journal()
        w.confirm = lambda *_: False
        self.fill()
        for apply in (w.shift_apply.click, w.shift_manual.returnPressed.emit):
            w.shift_manual.setText('10,5')
            apply()
            self.assertIn('не изменена', w.statusBar().currentMessage())
            self.assertFalse(w.shift_manual.text())
            self.assertIsNone(w.r.manual_shift(DAY))
            self.assertEqual(w.r.shift_duration(DAY), Decimal('11.5'))
            self.assertEqual(w.name.currentText(), 'Вал')
        with patch.object(w, 'notice') as notices:
            w.addbtn.click()
            notices.assert_not_called()
        self.assertEqual(w.r.actual(), 2)
        self.assertEqual(w.r.day_records(DAY)[0]['operations_1c'], 'Токарная обработка Вал Т00-000.01А')

    def test_preset_decline_keeps_independent_input(self):
        w = self.journal()
        w.confirm = lambda *_: False
        w.shift_manual.setText('6,25')
        w.shift_short.click()
        self.assertEqual(w.shift_manual.text(), '6,25')
        w.shift_apply.click()
        self.assertEqual(w.r.shift_duration(DAY), Decimal('6.25'))
        w.shift_short.click()
        self.assertFalse(w.has_draft())
        self.assertEqual(w.r.shift_duration(DAY), Decimal('6.25'))
        w.confirm = lambda *_: True
        w.shift_short.click()
        self.assertEqual(w.r.shift_duration(DAY), Decimal('10.5'))

    def test_only_time_limit_errors_focus_total(self):
        w = self.journal(norm='14')
        self.fill()
        with patch.object(w, 'notice'), patch.object(w.t, 'setFocus') as focus:
            for exc in (OSError('Ошибка чтения папки «нормы»'), ValueError('Норма должна быть положительной.')):
                w.safe(lambda: (_ for _ in ()).throw(exc))
            focus.assert_not_called()
            for hours in ('12', '15'):
                w.t.setText(hours)
                w.addbtn.click()
            self.assertEqual(focus.call_count, 2)
            self.assertEqual(w.r.actual(), 0)
            with self.assertRaises(TimeLimitError):
                w.r.check_day(DAY, '12')
            with self.assertRaises(TimeLimitError):
                w.r.check('0', '15')
            self.assertTrue(issubclass(TimeLimitError, ValueError))

    def test_mixed_good_and_broken_preferences(self):
        w = self.w
        w.settings.setValue(Prefs.WIDTHS, [248, 'broken', 311, 120, 110, 75, 265])
        w.settings.setValue(Prefs.PINNED, 'wrong')
        w.settings.setValue(Prefs.SPLITTER, 'wrong')
        w.settings.setValue(Prefs.MACHINE, 'wrong')
        self.journal()
        self.assertTrue(w.journal_active)
        self.assertEqual(w.table._base, [248, 185, 311, 120, 110, 75, 265])
        self.assertEqual(w.machine.currentIndex(), 0)
        self.assertFalse(w.table._pinned)
        self.assertIn('Восстановлены', w.statusBar().currentMessage())
        timer = w.layout_timer
        w.defer_layout()
        self.assertTrue(timer.isActive())
        w.home()
        self.assertFalse(timer.isActive())
        before = self.path.read_bytes()
        w.r = Report(self.path)
        w.journal()
        self.assertIs(w.layout_timer, timer)
        self.assertEqual(w.table.columnWidth(0), 248)
        self.assertEqual(w.statusBar().currentMessage(), 'Отчёт открыт')
        self.assertEqual(before, self.path.read_bytes())

    def test_damaged_binary_settings_and_old_header(self):
        w = self.w
        w.settings.setValue(Prefs.OLD_HEADER, QByteArray(b'bad'))
        w.settings.setValue(Prefs.SPLITTER, QByteArray(b'bad'))
        w.settings.setValue(Prefs.MACHINE, '2')
        self.journal()
        self.assertTrue(w.journal_active)
        self.assertEqual(w.machine.currentIndex(), 2)
        self.assertIn('заголовки', w.statusBar().currentMessage())
        self.assertIn('разделителя', w.statusBar().currentMessage())
        self.assertEqual(w.table.columnWidth(0), 190)
        w.table.setColumnWidth(0, 257)
        header = w.table.horizontalHeader().saveState()
        w.home()
        w.settings.remove(Prefs.WIDTHS)
        w.settings.setValue(Prefs.OLD_HEADER, header)
        w.r = Report(self.path)
        w.journal()
        self.assertEqual(w.table.columnWidth(0), 257)

    def test_norm_button_does_not_depend_on_selected_day(self):
        w = self.journal(plan={DAY:'11.5'}, norm='14')
        for d in (30, 31):
            w.work_day.setDate(QDate(2026, 12, d))
            self.assertEqual(w.norm_button.text(), 'Сверить норму')
            self.assertFalse(w.norm_button.isHidden())
            self.assertTrue(w.shift_controls.isHidden())
        w.confirm = lambda *_: True
        w.norm_button.click()
        self.assertTrue(w.norm_button.isHidden())
        self.assertEqual(Decimal(w.r.meta['norm']), Decimal('11.5'))
        self.assertEqual(w.r.planned_hours(OTHER), 0)

    def test_migration_reminder_does_not_change_records(self):
        r = Report(self.path, (PEOPLE[0], 12, 2026, '23'))
        r.add('7', 'Вал', 0, 1, 0, 2, 'Контроль', DAY)
        with r.db:
            r.db.execute('ALTER TABLE work DROP COLUMN operations_1c')
        r.db.close()
        self.w.r = r = Report(self.path)
        before = list(r.db.iterdump())
        self.assertTrue(r.migrated_operations)
        with patch.object(self.w, 'notice') as notice:
            self.w.journal()
            notice.assert_called_once()
        self.assertFalse(r.take_migration_notice())
        self.assertEqual(before, list(r.db.iterdump()))

    def test_results_survive_immediate_dialog_cleanup(self):
        w = self.journal()
        self.fill()
        w.addbtn.click()
        callbacks = []
        actions = []
        errors = []

        def rapid_cleanup(dialog, read_result=None):
            result = run_dialog(dialog, read_result)
            qt.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            self.assertFalse(isValid(dialog))
            callbacks.append(True)
            return result

        def respond(text, add=False):
            def click():
                modal = qt.activeModalWidget()
                try:
                    if add:
                        page = modal.findChild(QTabWidget).widget(1)
                        page.findChild(QListWidget).addItem('Проверка.')
                    next(b for b in modal.findChildren(QPushButton) if b.text() == text and b.isVisible()).click()
                except BaseException:
                    errors.append(traceback.format_exc())
                    modal.reject()
            QTimer.singleShot(20, click)

        w.review_report = lambda: True
        w.open_document = lambda p: actions.append(('open',p.is_file()))
        w.reveal = lambda p: actions.append(('folder',p.is_file()))
        with patch.object(app, 'run_dialog', rapid_cleanup):
            respond('Сохранить', True)
            w.open_settings()
            self.assertEqual(w.templates['setup'][-1], 'Проверка.')
            respond('Отмена', True)
            w.open_settings()
            self.assertEqual(w.templates['setup'].count('Проверка.'), 1)
            for title, expected in (('Да', True), ('Нет', False)):
                respond(title)
                self.assertEqual(w.confirm('Тест', 'Подтверждение'), expected)
            for title in ('Открыть', 'Открыть папку', 'Закрыть'):
                self.path.with_suffix('.docx').unlink(missing_ok=True)
                respond(title)
                w.export()
        self.assertFalse(errors, errors)
        self.assertEqual(len(callbacks), 7)
        self.assertEqual(actions, [('open',True), ('folder',True)])


if __name__ == '__main__':
    unittest.main(verbosity=2)
