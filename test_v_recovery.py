import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from core import Report, PEOPLE
from recovery import copies, diagnose, inspect_copy, snapshot

D='2026-12-01'
E='2026-12-02'


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)/'Отчёт.cncr'
        r=self.r=Report(self.path,(PEOPLE[0],12,2026,'160'))
        self.addCleanup(r.db.close)
        self.p=r.add('1','Вал',0,12,'2','5','',D,'Наладка')
        r.add('1','Вал',0,12,'0','2','',E,'Контроль')
        r.add('1','Вал',1,12,'0','3','',E,'Фрезерование')
        for day in (D,E):
            r.mark_transfer(day,True)
        r.track_changes=True

    def test_delete_without_cascade_never_reassigns_old_hours(self):
        r = self.r
        # Старая структура с теми же полями, но без ссылки work.part на parts.id.
        with r.db:
            r.db.executescript("""
                ALTER TABLE work RENAME TO old_work;
                CREATE TABLE work(id INTEGER PRIMARY KEY, part INTEGER, stamp TEXT,
                    setup TEXT, total TEXT, extra TEXT, work_date TEXT, operations_1c TEXT);
                INSERT INTO work SELECT * FROM old_work;
                DROP TABLE old_work;
            """)
        r.db.close()
        r = Report(self.path)
        self.addCleanup(r.db.close)
        r.track_changes = True
        before = snapshot(r.db)
        r.delete_part(self.p)
        self.assertEqual(r.history(self.p), [])
        self.assertEqual(r.actual(), 3)
        self.assertFalse(r.transferred(D) or r.transferred(E))
        r.undo()
        self.assertEqual(snapshot(r.db), before)
        self.assertTrue(r.transferred(D) and r.transferred(E))
        # Удаляем и последнюю позицию, чтобы SQLite повторно выдала первый id.
        r.delete_part(self.p)
        r.delete_part(r.parts()[0]['id'])
        self.assertEqual(r.actual(), 0)
        part = r.add('2', 'Кольцо', 1, 2, 0, 1, '', E, 'Контроль')
        self.assertEqual(part, self.p)
        self.assertEqual(r.rows()[0]['total'], 1)
        self.assertEqual(r.actual(), 1)
        errors, warnings, _ = diagnose(r)
        self.assertFalse(errors)
        self.assertTrue(any('каскадн' in w for w in warnings))
        with closing(Report(self.path).db) as reopened:
            self.assertEqual(snapshot(reopened), snapshot(r.db))

    def test_failed_delete_restores_work_and_transfer_marks(self):
        r = self.r
        before = snapshot(r.db)
        r.db.execute("""CREATE TEMP TRIGGER block_delete BEFORE DELETE ON parts BEGIN
                        SELECT RAISE(ABORT, 'Ошибка удаления'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'Ошибка удаления'):
            r.delete_part(self.p)
        self.assertFalse(r.db.in_transaction)
        self.assertEqual(snapshot(r.db), before)
        self.assertTrue(r.transferred(D) and r.transferred(E))

    def test_edits_validate_before_backup_and_stop_if_copy_fails(self):
        r = self.r
        before = snapshot(r.db)
        wid = r.history(self.p)[0]['id']
        with patch.object(r, 'backup', side_effect=PermissionError) as backup:
            with self.assertRaisesRegex(ValueError, 'уже существует'):
                r.edit_part(self.p, '1', '  вАл ', 1, 12, backup=True)
            with self.assertRaises(ValueError):
                r.edit_part(self.p, '1', 'Вал', 0, 0, backup=True)
            with self.assertRaises(ValueError):
                r.edit_work(wid, '2', '1', '', D, backup=True)
            backup.assert_not_called()
            with self.assertRaises(PermissionError):
                r.edit_part(self.p, '1', 'Ось', 0, 12, backup=True)
            with self.assertRaises(PermissionError):
                r.edit_work(wid, '2', '4', '', D, backup=True)
        self.assertEqual(snapshot(r.db), before)
        self.assertFalse(r.db.in_transaction)
        r.edit_part(self.p, '1', 'Ось', 0, 12, backup=True)
        copy, = copies(self.path)
        self.assertIn('Вал', inspect_copy(copy))
        self.assertNotIn('Ось', inspect_copy(copy))
        self.assertFalse(r.transferred(D) or r.transferred(E))
        r.undo()
        self.assertEqual(snapshot(r.db), before)

    def test_undo(self):
        r=self.r
        before=snapshot(r.db)
        wid=r.history(self.p)[0]['id']
        for fn in [lambda:r.delete_part(self.p), lambda:r.delete_work(wid),
                   lambda:r.edit_work(wid,'1','4','',E),
                   lambda:r.edit_part(self.p,'2','Вал',1,22),
                   lambda:r.add('3','Вал',2,5,'1','2','',D),
                   lambda:r.mark_transfer(D,False),lambda:r.set_norm('180'),
                   lambda:r.set_shift_duration('2026-12-03','7'),
                   lambda:r.save_absence('leave',D,D,'1')]:
            fn()
            self.assertNotEqual(snapshot(r.db),before)
            r.undo()
            self.assertEqual(snapshot(r.db),before)
            self.assertEqual(r.meta['norm'],'160')
            self.assertTrue(r.transferred(D) and r.transferred(E))
            with self.assertRaises(ValueError):r.undo()
        r.db.close()
        reopened=Report(self.path)
        with closing(reopened.db):
            self.assertEqual(snapshot(reopened.db),before)

    def test_refuse_stale_and_failed_backup(self):
        r=self.r
        r.delete_part(self.p)
        with patch.object(r,'backup',side_effect=OSError):
            with self.assertRaises(OSError):r.undo()
        self.assertEqual(r.actual(),3)
        with closing(sqlite3.connect(self.path)) as other:
            other.execute("UPDATE meta SET norm='150'")
            other.commit()
        with self.assertRaises(ValueError):r.undo()
        self.assertEqual(r.actual(),3)

    def test_copy_and_corruption(self):
        r=self.r
        r.backup()
        file,=copies(self.path)
        original=file.read_bytes()
        dest=self.path.with_name('Новая.cncr')
        self.assertIn('Вал',inspect_copy(file,dest))
        other=Report(dest)
        with closing(other.db):
            self.assertEqual(snapshot(r.db),snapshot(other.db))
        with self.assertRaises(ValueError):inspect_copy(file,self.path)
        self.assertEqual(file.read_bytes(),original)
        self.assertFalse(diagnose(r)[0])
        file.write_bytes(b'broken')
        self.assertTrue(diagnose(r)[1])
        with self.assertRaises(ValueError):Report(file)
        r.db.execute('UPDATE parts SET machine=42 WHERE machine=0')
        with self.assertRaises(ValueError):diagnose(r)

    def test_legacy_preview(self):
        self.r.db.execute('ALTER TABLE work DROP COLUMN operations_1c')
        self.r.db.commit()
        data=self.path.read_bytes()
        self.assertIn('Вал',inspect_copy(self.path))
        self.assertEqual(data,self.path.read_bytes())
