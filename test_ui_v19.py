"""Восстановление с главной и поиск по месячному журналу без перезагрузки базы."""
import os
import tempfile
import unittest
from pathlib import Path
from sample_schedule import sample
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QDate, QEvent, QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QLineEdit, QPushButton, QTableWidget, QTabWidget

from app import PEOPLE, Report, Window
from recovery import copies
from schedules import write_schedule
from technical_log import technical_log


class JournalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        cls.qt.setStyle('Fusion')

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / 'Журнал.cncr'
        report = Report(self.path, ('Тест', 12, 2026, '160'))
        try:
            report.add('1', 'Муфта', 0, 1, '0', '1', '', '2026-12-01')
            report.add('2.01', 'Вал 02', 1, 2, '1', '3', '', '2026-12-02')
            report.backup()
        finally:
            report.db.close()
        settings = QSettings(str(self.root / 'test.ini'), QSettings.IniFormat)
        settings.setValue('folder', str(self.root))
        with patch('app.QSettings', return_value=settings):
            self.w = Window()
        self.w.confirm = lambda *_: True
        self.addCleanup(self.w.close)

    def test_schedule_tab_starts_empty_and_can_import(self):
        w = self.w
        self.assertEqual(w.schedules, {})
        tabs = QTabWidget()
        self.addCleanup(tabs.close)
        draft = w.schedule_settings_tab(tabs)
        self.assertEqual(draft, {})
        schedule_file = self.root / 'schedule.json'
        write_schedule(schedule_file, sample()['2031'])
        button = next(b for b in tabs.findChildren(QPushButton) if b.text() == 'Импорт графика')
        with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(schedule_file), '')):
            button.click()
        self.assertEqual(draft, sample())
        self.assertEqual(w.schedules, {})  # Изменения ещё не сохранены.

    def test_backup_cancel_collision_then_restore(self):
        w = self.w
        backup, = copies(self.path)
        existing = (self.path.read_bytes(), backup.read_bytes())
        new_file = self.root / 'Отдельная копия.cncr'
        with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(backup), '')), \
             patch.object(QFileDialog, 'getSaveFileName') as save:
            with patch.object(w, 'confirm', return_value=False):
                w.open()
                save.assert_not_called()
            self.assertIsNone(w.r)
            save.return_value = ('', '')
            w.open()
            self.assertIsNone(w.r)
            for invalid in (self.path, backup.with_name('Внутри.cncr')):
                save.return_value = (str(invalid), '')
                with self.assertRaises(ValueError):
                    w.open()
                self.assertIsNone(w.r)
            save.return_value = (str(new_file), '')
            w.open()
        self.assertEqual(w.r.path, new_file)
        self.assertEqual(w.r.actual(), 4)
        w.r.add('3', 'Ось', 0, 1, '0', '1', '', '2026-12-03')
        self.assertEqual(w.r.actual(), 5)
        self.assertEqual(existing, (self.path.read_bytes(), backup.read_bytes()))
        self.assertEqual(list(backup.parent.iterdir()), [backup])

    def test_search_and_selection_after_updates(self):
        w = self.w
        w.r = Report(self.path)
        w.journal()
        w.work_day.setDate(QDate(2026, 12, 2))
        stats = [label.text() for label in w.stat_values]
        queries = []
        w.r.db.set_trace_callback(queries.append)
        try:
            for query, count in [('В', 2), ('  вАЛ   02 ', 1), ('777', 0), ('2.01', 1)]:
                w.search.setText(query)
                self.assertEqual(w.table.rowCount(), count)
                self.assertEqual([label.text() for label in w.stat_values], stats)
        finally:
            w.r.db.set_trace_callback(None)
        self.assertEqual(len(queries), 0)
        w.table.selectRow(0)
        self.assertEqual(w.selected()['name'], 'Вал 02')
        w.load_selected()
        w.t.setText('0,5')
        w.add()
        self.assertEqual(w.table.item(0, 4).text(), '3,5')
        self.assertEqual(w.selected()['qty'], 2)
        w.undo_report()
        self.assertEqual(w.table.item(0, 4).text(), '3')
        w.table.selectRow(0)
        w.delete_part()
        self.assertEqual(w.table.rowCount(), 0)
        w.search.clear()
        self.assertEqual(w.table.rowCount(), 1)
        self.assertEqual(w.table.item(0, 1).text(), 'Муфта')
        self.assertEqual(w.r.actual(), 1)

    def test_failed_open_keeps_dialog_and_records_only_location(self):
        with technical_log(self.root), patch.object(self.w, 'notice') as notice, \
             patch.object(QFileDialog, 'getOpenFileName', side_effect=OSError('Чужой путь')):
            self.w.safe(self.w.open)
            notice.assert_called_once()
            self.assertIsNone(self.w.r)
        log = (self.root / 'errors.log').read_text(encoding='utf-8')
        self.assertIn('app:', log)
        self.assertNotIn('Чужой путь', log)

    def test_plan_backup_failure_returns_home_and_preserves_draft(self):
        w = self.w
        w.schedules = sample()
        path = self.root / 'Январь.cncr'
        w.r = Report(path, (PEOPLE[0], 1, 2031, '23'))
        with patch.object(w, 'confirm', return_value=False):
            w.journal()
        w.work_day.setDate(QDate(2031, 1, 5))
        w.st.setText('1')
        w.name.setEditText('Вал')
        w.qty.setText('1')
        w.t.setText('2')
        w.save_draft()
        key = w.draft_key
        saved = w.settings.value(key)
        self.assertTrue(saved)
        w.home()  # Имитируем повторный вход с сохранённым черновиком.
        self.qt.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(path), '')), \
             patch.object(w, 'notice') as notice:
            with patch.object(Report, 'backup', side_effect=PermissionError('Нет доступа')):
                w.safe(w.open)
            notice.assert_called_once()
            self.assertFalse(w.journal_active)
            self.assertIsNone(w.r)
            self.assertEqual(w.settings.value(key), saved)
            w.open()
        self.assertTrue(w.r.plan())
        self.assertEqual(w.t.text(), '2')
        w.s.setText('0,5')
        QTest.qWait(400)
        self.assertNotEqual(w.settings.value(key), saved)
        w.addbtn.click()
        self.assertEqual(w.r.actual(), 2)
        self.assertEqual(w.stat_values[1].text(), '2 ч')
        self.assertEqual(w.table.rowCount(), 1)
        w.undo_report()
        self.assertEqual(w.r.actual(), 0)
        w.leave()
        self.assertFalse(w.journal_active)

    def test_rejected_edits_do_not_rotate_backups(self):
        w = self.w
        w.r = Report(self.path)
        w.journal()
        original = copies(self.path)
        w.r.add('3', 'Ось', 1, 1, 0, 1, '', '2026-12-03')
        w.refresh()
        w.table.selectRow(0)
        after_failures = []

        def interact(dialog):
            table = dialog.findChild(QTableWidget)
            buttons = {b.text(): b for b in dialog.findChildren(QPushButton)}
            if table is not None:
                table.selectRow(0)
                buttons['Редактировать'].click()
            else:
                total = next(f for f in dialog.findChildren(QLineEdit) if f.text() == '1')
                total.setText('12')
                for _ in range(10):
                    buttons['Сохранить'].click()
                after_failures.extend(copies(self.path))
                total.setText('2')
                buttons['Сохранить'].click()
            result = dialog.result()
            dialog.deleteLater()
            return result

        with patch('app.run_dialog', side_effect=interact), patch.object(w, 'notice') as notice:
            w.history()
        self.assertEqual(notice.call_count, 10)
        self.assertEqual(after_failures, original)
        self.assertEqual(len(copies(self.path)), len(original) + 1)
        self.assertEqual(w.r.actual(), 6)
        w.undo_report()
        self.assertEqual(w.r.actual(), 5)

    def test_history_save_keeps_plain_text_and_transfer(self):
        w = self.w
        w.r = Report(self.path)
        day = '2026-12-03'
        word, onec = 'Контроль X < 10', 'M3 <B> Z6'
        part = w.r.add('3', 'Ось', 0, 1, 0, 1, word, day, onec)
        w.r.mark_transfer(day, True)
        w.journal()
        w.table.selectRow(2)
        actions = []

        def interact(dialog):
            table = dialog.findChild(QTableWidget)
            if table is not None:
                table.selectRow(0)
            action = 'Редактировать' if table is not None else 'Сохранить'
            actions.append(action)
            next(b for b in dialog.findChildren(QPushButton) if b.text() == action).click()
            result = dialog.result()
            dialog.deleteLater()
            return result

        with patch('app.run_dialog', side_effect=interact), patch.object(w, 'notice') as notice:
            w.history()
            notice.assert_not_called()
        self.assertEqual(actions, ['Редактировать', 'Сохранить'])
        saved, = w.r.history(part)
        self.assertEqual((saved['extra'], saved['operations_1c']), (word, onec))
        self.assertTrue(w.r.transferred(day))


if __name__ == '__main__':
    unittest.main(verbosity=2)
