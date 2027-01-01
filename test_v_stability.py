"""Границы записи, чтение старых копий и группировка журнала."""
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from docx import Document

from core import MACHINES, Report
from recovery import copies, inspect_copy, snapshot
from app_version import VERSION
from technical_log import record_error, technical_log


class TemplateTests(unittest.TestCase):
    def test_public_template_contains_no_filled_rows_or_author(self):
        template = Document(Path(__file__).with_name('template.docx'))
        self.assertFalse(template.core_properties.author)
        self.assertFalse(template.core_properties.last_modified_by)
        self.assertEqual(template.paragraphs[1].text, 'Сотрудник Месяц Год')
        self.assertEqual(len(template.tables), 3)
        for table in template.tables:
            for row in table.rows[1:]:
                self.assertFalse(any(cell.text.strip() for cell in row.cells))


class TechnicalLogTests(unittest.TestCase):
    def test_local_log_omits_input_paths_messages_and_expected_errors(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(sys, 'excepthook') as original:
            log = Path(folder) / 'errors.log'
            with technical_log(Path(folder)):
                record_error(ValueError('Неверно введены часы'))
                self.assertFalse(log.exists())
                try:
                    raise PermissionError(13, 'Сотрудник, деталь 123', str(Path(folder) / 'Личный.cncr'))
                except OSError as exc:
                    record_error(exc)
                try:
                    raise RuntimeError('ФИО, черновик, операция 42')
                except RuntimeError:
                    sys.excepthook(*sys.exc_info())
                original.assert_called_once()
            self.assertIs(sys.excepthook, original)
            data = log.read_text(encoding='utf-8')
            for expected in (VERSION, 'PermissionError', 'errno=13', 'RuntimeError'):
                self.assertIn(expected, data)
            for private in (folder, 'Сотрудник', 'Личный', '.cncr', 'ФИО', 'черновик', 'операция'):
                self.assertNotIn(private, data)

    def test_rotation(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / 'errors.log'
            with technical_log(Path(folder)):
                for _ in range(4):
                    log.write_bytes(b'x' * (256 * 1024))
                    record_error(OSError('Сбой'))
            self.assertEqual(sorted(p.name for p in Path(folder).iterdir()),
                             ['errors.log', 'errors.log.1', 'errors.log.2'])
            self.assertIn('OSError', log.read_text(encoding='utf-8'))


class StabilityTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'Тест.cncr'
        self.meta = ('Тест', 12, 2026, '160')
        self.day = '2026-12-03'
        self.r = Report(self.path, self.meta)
        self.addCleanup(self.r.db.close)
        self.part = self.r.add('01.2', 'Вал', 0, 12, '0,2', '1', 'Точение', self.day, 'Обработка')

    def test_invalid_machine_never_reaches_storage(self):
        r = self.r
        r.track_changes = True
        r.mark_transfer(self.day, True)
        before, undo = snapshot(r.db), r.undo_action
        for index in (-1, len(MACHINES), 1.5, None, True, '0'):
            with self.subTest(index=index):
                with self.assertRaisesRegex(ValueError, 'рабочий центр'):
                    r.add('2', 'Вал', index, 1, '0', '1', '', self.day)
                with self.assertRaisesRegex(ValueError, 'рабочий центр'):
                    r.edit_part(self.part, '01.2', 'Вал', index, 12)
                self.assertEqual(snapshot(r.db), before)
                self.assertIs(r.undo_action, undo)
                self.assertFalse(r.db.in_transaction)
        with closing(Report(self.path).db) as db:
            self.assertEqual(snapshot(db), before)

    def test_backup_protected_before_connect_or_migration(self):
        self.r.backup()
        backup, = copies(self.path)
        with closing(sqlite3.connect(backup)) as db:
            with db:
                db.execute('ALTER TABLE work DROP COLUMN operations_1c')
        original = backup.read_bytes()
        with patch('core.sqlite3.connect', side_effect=AssertionError('Открыта рабочая база')):
            for path in (backup, backup.parent.with_name('bAcKuP') / backup.name):
                with self.assertRaisesRegex(ValueError, 'Backup'):
                    Report(path)
            with self.assertRaisesRegex(ValueError, 'Backup'):
                Report(backup.parent / 'Новый.cncr', self.meta)
        self.assertIn('Вал', inspect_copy(backup))
        restored = self.path.parent / 'Backup_архив' / backup.name
        restored.parent.mkdir()
        inspect_copy(backup, restored)
        report = Report(restored)
        with closing(report.db):
            self.assertTrue(report.migrated_operations)
            self.assertEqual(report.actual(), 1)
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(list(backup.parent.iterdir()), [backup])

    def test_rows_order_precision_and_query_count(self):
        r = self.r
        for i in range(2, 52):
            r.add(str(i), 'Деталь', 2, 1, '', '0.0001', '', self.day)
        r.add('01.2', 'Кольцо', 0, 2, '0', '1', '', self.day)
        r.add('01.2', 'Вал', 1, 12, '0', '2', '', self.day)
        r.add('01.2', 'вал', 0, 99, '0.0001', '0.1234', 'ТОЧЕНИЕ, Ø12,5 мм', self.day)
        queries = []
        r.db.set_trace_callback(queries.append)
        try:
            rows = r.rows()
        finally:
            r.db.set_trace_callback(None)
        self.assertLessEqual(len(queries), 2)
        self.assertEqual([(x['name'], x['machine']) for x in rows[:3]],
                         [('Вал', 0), ('Вал', 1), ('Кольцо', 0)])
        self.assertEqual(rows[0]['qty'], 12)
        self.assertEqual(rows[0]['total'], Decimal('1.1234'))
        self.assertEqual(rows[0]['setup'], Decimal('0.2001'))
        self.assertEqual(rows[0]['extra'], 'Точение, Ø12,5 мм')
        self.assertEqual(sum(x['total'] for x in rows), r.actual())
