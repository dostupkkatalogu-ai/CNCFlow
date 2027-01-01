"""Сбои файловых операций и параллельные изменения на временных базах."""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from docx.document import Document

from core import Report
from export_1c import make_text
from recovery import copies, diagnose
from schedules import PEOPLE, load_schedules


class ReportFiles(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'Тест #1 %.cncr'
        self.meta = ('Тест', 12, 2026, '23')
        self.day = '2026-12-01'

    def test_open_missing_does_not_create_file(self):
        with self.assertRaises(ValueError):
            Report(self.path)
        self.assertFalse(self.path.exists())

    def test_corrupt_file_kept_with_recovery_hint(self):
        data = b'not a database' * 50
        self.path.write_bytes(data)
        with self.assertRaisesRegex(ValueError, 'Состояние и восстановление'):
            Report(self.path)
        self.assertEqual(self.path.read_bytes(), data)

    def test_invalid_plan_leaves_no_partial_report(self):
        with self.assertRaises(ValueError):
            Report(self.path, self.meta, planned={self.day: '12'})
        self.assertEqual(list(self.path.parent.iterdir()), [])

    def test_existing_file_must_not_be_initialized(self):
        self.path.touch()
        with self.assertRaises(ValueError):
            with closing(Report(self.path, self.meta).db):
                pass
        self.assertEqual(self.path.read_bytes(), b'')

    def test_new_report_does_not_replace_concurrent_file(self):
        attach = Report.attach_plan

        def race(report, plan):
            attach(report, plan)
            self.path.write_bytes(b'created by another process')

        with patch.object(Report, 'attach_plan', race), self.assertRaisesRegex(ValueError, 'уже существует'):
            Report(self.path, self.meta, planned={self.day: '11.5'})
        self.assertEqual(self.path.read_bytes(), b'created by another process')
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_vacations_and_plan_saved_together_or_not_at_all(self):
        plan = {self.day: '11.5', '2026-12-02': '11.5'}
        vacation = (self.day, self.day)
        with self.assertRaisesRegex(ValueError, 'уже входит'):
            Report(self.path, self.meta, planned=plan, vacations=[vacation, vacation])
        self.assertEqual(list(self.path.parent.iterdir()), [])
        with closing(Report(self.path, self.meta, planned=plan, vacations=[vacation]).db):
            pass
        report = Report(self.path)
        with closing(report.db):
            self.assertEqual(report.plan(), plan)
            self.assertEqual(report.absence(self.day)['kind'], 'vacation')
            self.assertEqual(report.available(self.day), 0)
            self.assertEqual(report.meta['norm'], '23')

    def test_change_during_1c_export_does_not_mix_reports(self):
        report = Report(self.path, self.meta)
        self.addCleanup(report.db.close)
        report.add('1', 'Вал', 0, 1, 1, 2, '', self.day)
        validate = report.validate_date

        def race(value):
            with closing(sqlite3.connect(self.path)) as other, other:
                other.execute("UPDATE meta SET person='Другой сотрудник'")
                other.execute("UPDATE work SET total='3'")
            return validate(value)

        with patch.object(report, 'validate_date', race), self.assertRaisesRegex(ValueError, 'изменён'):
            make_text(report, self.day, self.day)

    def test_change_after_migration_backup(self):
        with closing(Report(self.path, self.meta).db) as db:
            db.execute('ALTER TABLE work DROP COLUMN operations_1c')
            db.commit()
        backup = Report.backup

        def race(report):
            backup(report)
            with closing(sqlite3.connect(self.path)) as other, other:
                other.execute("UPDATE meta SET norm='42'")

        with patch.object(Report, 'backup', race), self.assertRaisesRegex(ValueError, 'изменён'):
            with closing(Report(self.path).db):
                pass
        with closing(sqlite3.connect(self.path)) as db:
            self.assertNotIn('operations_1c', [row[1] for row in db.execute('PRAGMA table_info(work)')])
            self.assertEqual(db.execute('SELECT norm FROM meta').fetchone()[0], '42')
        self.assertEqual(len(copies(self.path)), 1)
        with closing(Report(self.path).db) as db:
            self.assertIn('operations_1c', [row[1] for row in db.execute('PRAGMA table_info(work)')])

    def test_change_during_backup_keeps_previous_copy(self):
        report = Report(self.path, self.meta)
        self.addCleanup(report.db.close)
        report.backup()
        previous, = copies(self.path)
        original = previous.read_bytes()
        mkstemp = tempfile.mkstemp

        def race(**kwargs):
            with closing(sqlite3.connect(self.path)) as other, other:
                other.execute("UPDATE meta SET norm='42'")
            return mkstemp(**kwargs)

        with patch('core.tempfile.mkstemp', race), self.assertRaisesRegex(ValueError, 'изменён'):
            report.backup()
        self.assertEqual(list(previous.parent.iterdir()), [previous])
        self.assertEqual(previous.read_bytes(), original)

    def test_diagnostics_recognize_legacy_zero_total(self):
        report = Report(self.path, self.meta)
        self.addCleanup(report.db.close)
        part = report.add('1', 'Вал', 0, 1, 0, 2, '', self.day)
        with report.db:
            report.db.execute("UPDATE work SET total='0.0000'")
        self.assertTrue(report.report_checks(self.day)[0])
        self.assertTrue(diagnose(report)[0])
        report.edit_work(report.history(part)[0]['id'], 0, '0.0001', '', self.day)
        self.assertFalse(diagnose(report)[0])

    def test_change_while_exporting_preserves_previous_word_file(self):
        report = Report(self.path, self.meta)
        self.addCleanup(report.db.close)
        report.add('1', 'Вал', 0, 1, 1, 2, '', self.day)
        dest = self.path.with_suffix('.docx')
        dest.write_bytes(b'previous document')
        save = Document.save

        def race(document, filename):
            save(document, filename)
            with closing(sqlite3.connect(self.path)) as other, other:
                other.execute("UPDATE meta SET norm='42'")

        with patch.object(Document, 'save', race), self.assertRaisesRegex(ValueError, 'изменён'):
            report.export('template.docx', dest)
        self.assertEqual(dest.read_bytes(), b'previous document')
        self.assertEqual(set(self.path.parent.iterdir()), {dest, self.path})

    def test_one_broken_schedule_does_not_hide_later_years(self):
        valid = dict(format='ProductionReport.schedule', version=1, year=2028, people={p: {'2028-02-29': '11.5'} for p in PEOPLE})
        loaded = load_schedules(json.dumps({'2026': {}, '2028': valid}))
        self.assertEqual(loaded, {'2028': valid})
