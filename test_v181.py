"""Regression tests for the 1.8 audit, independent of production files and settings."""
from decimal import Decimal as D
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

from docx import Document
from core import Report, PEOPLE
from export_1c import make_text,qr_pages
from presets import contains,remove_template
from schedules import load_schedules

DAY='2026-12-30'
OTHER='2026-12-31'
TEMPLATE=Path(__file__).with_name('template.docx')


class RegressionTests(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.folder=Path(td.name)

    def report(self,stem='Тест',plan=None,norm='23'):
        rep=Report(self.folder/(stem+'.cncr'),(PEOPLE[0],12,2026,norm),planned=plan)
        self.addCleanup(rep.db.close)
        return rep

    def stale_copy(self,rep):
        copy=Report(rep.path)
        self.addCleanup(copy.db.close)
        return copy

    def test_one_hour_off_does_not_change_base_or_percentage_divisor(self):
        r=self.report(plan={DAY:'11.5',OTHER:'11.5'})
        r.save_absence('leave',DAY,DAY,'1')
        r.save_absence('vacation',OTHER,OTHER)
        r.add('7','Вал',0,12,0,'10,5','',DAY,'Токарная обработка.')
        self.assertEqual(r.calendar_totals(),dict(planned=D('23'),available=D('10.5'),absent=D('12.5')))
        self.assertEqual(r.baseline(DAY),D('11.5'))
        self.assertEqual(r.summary()[0][4:],['23','45,65','0,00'])
        with self.assertRaises(ValueError):r.set_norm('10.5')
        with self.assertRaises(ValueError):r.attach_plan({DAY:'10.5'})
        with self.assertRaises(ValueError):r.set_shift_duration(DAY,'10.5')
        with self.assertRaises(ValueError):r.add('7','Вал',1,12,0,'0,0001','',DAY)
        self.assertFalse(r.report_checks(OTHER)[0])
        out=self.folder/'Итог.docx'
        r.export(TEMPLATE,out)
        t=Document(out).tables[-1]
        self.assertEqual([t.cell(i,4).text for i in range(1,4)],['23']*3)
        self.assertEqual(t.cell(1,5).text,'45,65')

    def test_existing_schedule_takes_precedence_over_manual_overrides(self):
        r=self.report(plan={DAY:'10.5'},norm='10.5')
        with r.db:r.db.executemany('INSERT INTO shifts VALUES(?,?)',[(DAY,'11.5'),(OTHER,'7')])
        self.assertEqual(r.inactive_overrides(),[DAY,OTHER])
        for day,cap in [(DAY,'10.5'),(OTHER,'0')]:
            self.assertTrue(r.shift_locked(day))
            self.assertEqual(r.shift_duration(day),D(cap))
            with self.assertRaises(ValueError):r.set_shift_duration(day,'11.5')
        with self.assertRaises(ValueError):r.save_absence('leave',DAY,DAY,'10.5001')
        r.save_absence('leave',DAY,DAY,'1')
        self.assertEqual(r.shift_duration(DAY),D('9.5'))
        self.assertEqual(r.manual_shift(DAY),D('11.5'))

    def test_empty_defaults_and_imported_years(self):
        self.assertEqual(load_schedules(''), {})
        self.assertEqual(load_schedules('{}'), {})
        schedules = {}
        for year, day in [(2027, '2027-04-01'), (2028, '2028-02-29')]:
            schedules[str(year)] = dict(
                format='ProductionReport.schedule', version=1, year=year,
                people={p: {day: '11.5'} for p in PEOPLE})
        self.assertEqual(load_schedules(json.dumps(schedules)), schedules)

    def test_unknown_schedule_lock_after_leave_or_entry(self):
        r=self.report()
        r.set_shift_duration(DAY,'11.5')
        r.save_absence('leave',DAY,DAY,'1')
        with self.assertRaises(ValueError):r.set_shift_duration(DAY,'10.5')
        r.add('12','Вал',0,1,0,'10,5','',DAY)
        with self.assertRaises(ValueError):r.set_shift_duration(DAY,'10.5')
        self.assertEqual(r.shift_duration(DAY),r.day_total(DAY))
        r.add('12','Вал',0,1,0,1,'',OTHER)
        with self.assertRaises(ValueError):r.set_shift_duration(OTHER,'11')
        self.assertFalse(r.report_checks(OTHER)[0])

    def test_total_must_be_positive_setup_can_be_zero(self):
        r=self.report()
        for bad in ['0','0,00','-1','',None]:
            with self.assertRaises(ValueError):r.add('7','Вал',0,12,0,bad,'',DAY)
        self.assertFalse(r.parts())
        part=r.add('7','Вал',0,12,'2','2','',DAY)
        r.add('7','Вал',0,12,0,'1','',OTHER)
        work=r.history(part)[1]['id']
        for bad in ['0','0,0000','-0.1','']:
            with self.assertRaises(ValueError):r.edit_work(work,0,bad,'',OTHER)
        self.assertEqual(r.rows()[0]['qty'],12)
        self.assertEqual(r.rows()[0]['setup'],2)
        self.assertEqual(r.actual(),3)
        r.edit_work(work,'','0.0001','',OTHER)
        self.assertEqual(r.actual(),D('2.0001'))

    def test_legacy_zero_and_false_confirmation(self):
        r=self.report()
        p=r.add('7','Вал',0,1,0,'1','',DAY,'Обработка')
        with r.db:
            r.db.execute("UPDATE work SET total='0'")
            r.db.execute('INSERT INTO transfers VALUES(?,?)',(DAY,r.signature(DAY)))
        self.assertFalse(r.transferred(DAY))
        self.assertFalse(r.mark_transfer(DAY,True))
        self.assertIn('❗',r.day_state(DAY,DAY)['icon'])
        self.assertTrue(r.report_checks(DAY)[0])
        r.edit_work(r.history(p)[0]['id'],0,'1','',DAY)
        self.assertFalse(r.report_checks(DAY)[0])
        self.assertFalse(r.transferred(DAY))

    def test_no_confirmation_if_any_description_is_blank(self):
        r=self.report()
        r.add('8','Шкив',0,2,1,'5','',DAY,'Обработка')
        p=r.add('7','Вал',1,2,0,'6.5','',DAY,'')
        w=r.history(p)[0]['id']
        for text in ['',' \t\n','.,;','—']:
            r.edit_work(w,0,'6.5','',DAY,text)
            with r.db:r.db.execute('INSERT OR REPLACE INTO transfers VALUES(?,?)',(DAY,r.signature(DAY)))
            self.assertFalse(r.transferred(DAY))
            self.assertFalse(r.mark_transfer(DAY,True))
            self.assertEqual(r.day_state(DAY,DAY)['icon'],'❗')
        r.edit_work(w,0,'6.5','',DAY,'Фрезерная обработка.')
        self.assertFalse(r.transferred(DAY))
        self.assertTrue(r.mark_transfer(DAY,True))
        self.assertEqual(r.day_state(DAY,DAY)['icon'],'✅✅')
        r.edit_work(w,0,'6.5','Меняем только месячный текст',DAY)
        self.assertTrue(r.transferred(DAY))
        r.edit_work(w,0,'6.5','',DAY,'')
        self.assertFalse(self.stale_copy(r).transferred(DAY))

    def test_preserve_codes_and_measurements_in_both_exports(self):
        r=self.report()
        draw='Токарная обработка Вал Т00-000.01А'
        for thread in ['M10×1,5','M12×1,5','M10×1,5']:
            r.add('11111.1.1','Вал',0,12,0,'1','Расточка Ø12,5 мм. Контроль Ø12,5 мм. '+draw,DAY,draw+'. Резьба '+thread+'.')
        text=make_text(r,DAY,DAY)
        self.assertIn('ВТБХ-11111.1.1',text)
        for part in [draw,'Резьба M10×1,5','Резьба M12×1,5']:
            self.assertEqual(text.count(part),1)
        self.assertEqual(''.join(qr_pages(text,55)),text)
        out=self.folder/'Вал.docx'
        r.export(TEMPLATE,out)
        cell=Document(out).tables[0].cell(1,6).text
        for part in ['Расточка Ø12,5 мм','Контроль Ø12,5 мм',draw]:
            self.assertEqual(cell.count(part),1)
        for desc,template in [('Контроль Ø12,5 мм','Контроль Ø12'),(draw,draw.split('.')[0])]:
            self.assertFalse(contains(desc,template))
            self.assertEqual(remove_template(desc,template),desc)

    def test_stale_id_cannot_delete_or_edit_replacement(self):
        r=self.report()
        part=r.add('7','Вал',0,12,0,1,'',DAY)
        old=self.stale_copy(r)
        r.delete_part(part)
        self.assertEqual(r.add('8','Шкив',1,4,0,1,'',DAY),part)
        with self.assertRaisesRegex(ValueError,'изменён'):old.delete_part(part)
        with self.assertRaisesRegex(ValueError,'изменён'):old.edit_part(part,'7','Вал',0,2)
        with self.assertRaises(ValueError):old.mark_transfer(DAY,True)
        with self.assertRaises(ValueError):old.export(TEMPLATE,self.folder/'old.docx')
        self.assertEqual(r.rows()[0]['name'],'Шкив')

    def test_second_check_inside_write_transaction(self):
        r=self.report()
        other=self.stale_copy(r)
        original=r.check_day
        def simultaneous_change(*args,**kwargs):
            original(*args,**kwargs)
            other.set_norm('1')
        with patch.object(r,'check_day',side_effect=simultaneous_change):
            with self.assertRaisesRegex(ValueError,'изменён'):r.add('7','Вал',0,1,0,2,'',DAY)
        self.assertFalse(r.db.in_transaction)
        self.assertEqual(other.actual(),0)
        self.assertEqual(self.stale_copy(r).meta['norm'],'1')

    def test_retention_and_failed_copy(self):
        folder=self.folder/'Backup'
        folder.mkdir()
        manual=folder/'Отчёт_ручная.cncr'
        manual.write_bytes(b'copy')
        reps=[self.report(name) for name in ('Отчёт_1','Отчёт[1]','Отчёт1','Отчёт')]
        for r in reps:
            for _ in range(12):r.backup()
        before=set(folder.iterdir())
        self.assertEqual(len(before),41)
        self.assertEqual(manual.read_bytes(),b'copy')
        with patch('core.os.replace',side_effect=PermissionError()):
            with self.assertRaises(PermissionError):reps[0].backup()
        self.assertEqual(before,set(folder.iterdir()))


if __name__=='__main__':unittest.main(verbosity=2)
