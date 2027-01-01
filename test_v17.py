from contextlib import closing
import sqlite3,tempfile,unittest,datetime
from decimal import Decimal
from pathlib import Path
from sample_schedule import sample
from core import Report
from schedules import monthly_plan,plan_total,write_schedule,read_schedule,load_schedules
from export_1c import make_text
D=Decimal
class CalendarTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'test.cncr'
  self.plan=monthly_plan(sample(),'Сотрудник 4',2031,2)
  self.r=Report(self.path,('Сотрудник 4',2,2031,'160'),planned=self.plan)
 def tearDown(self):
  self.r.db.close();self.tmp.cleanup()
 def add(self,day,time='1',setup='0',stage='1.1',extra='',ops='Наладка'):
  return self.r.add(stage,'Деталь',0,12,setup,time,extra,day,operations_1c=ops)
 def test_schedule(self):
  a=monthly_plan(sample(),'Сотрудник 1',2031,1)
  self.assertEqual(list(a),['2031-01-05','2031-01-06'])
  self.assertEqual(plan_total(a),D('23'))
  self.assertEqual(plan_total(self.plan),160)
  self.assertEqual(self.r.shift_duration('2031-02-12'),D('10.5'))
  self.assertEqual(self.r.shift_duration('2031-02-13'),0)
  with self.assertRaises(ValueError):self.r.set_shift_duration('2031-02-12','11.5')
  with self.assertRaises(ValueError):self.add('2031-02-13')
  with self.assertRaises(ValueError):self.r.set_shift_duration('2031-02-13','7')
  with self.assertRaises(ValueError):self.add('2031-02-13','7')
  self.assertEqual(self.r.shift_duration('2031-02-13'),0)
 def test_absence_ranges(self):
  r=self.r
  # Shortened day 12, day off 13, regular 14.
  with self.assertRaises(ValueError):r.save_absence('leave','2031-02-12','2031-02-12','11')
  ident=r.save_absence('leave','2031-02-12','2031-02-12','4')
  self.assertEqual(r.shift_duration('2031-02-12'),D('6.5'))
  self.add('2031-02-12','6.5')
  with self.assertRaises(ValueError):self.add('2031-02-12','0.01')
  with self.assertRaises(ValueError):r.save_absence('leave','2031-02-12','2031-02-12','5',ident)
  with self.assertRaises(ValueError):r.save_absence('sick','2031-02-12','2031-02-14')
  self.assertEqual(r.absence('2031-02-12')['hours'],'4')
  sick=r.save_absence('sick','2031-02-13','2031-02-14')
  self.assertEqual(r.absent_hours('2031-02-13'),0)
  self.assertEqual(r.absent_hours('2031-02-14'),D('11.5'))
  with self.assertRaises(ValueError):self.add('2031-02-14')
  with self.assertRaises(ValueError):r.set_shift_duration('2031-02-14','1')
  r.save_absence('sick','2031-02-13','2031-02-13',absence_id=sick)
  self.assertEqual(r.shift_duration('2031-02-14'),D('11.5'))
  r.delete_absence(sick)
  vacation=r.save_absence('vacation','2031-02-27','2031-03-05')
  self.assertEqual(r.absent_hours('2031-02-27'),D('11.5'))
  self.assertEqual(r.absent_hours('2031-02-28'),D('11.5'))
  self.assertEqual(r.calendar_totals()['absent'],27)
  self.assertEqual(r.calendar_totals()['available'],133)
  self.assertEqual(r.meta['norm'],'160')
  self.assertEqual(r.summary()[0][5],'4,06')
  r.db.close();self.r=Report(self.path)
  self.assertEqual(self.r.plan(),self.plan);self.assertEqual(self.r.absence('2031-02-28')['id'],vacation)
 def test_old_manual_and_leave_not_double_subtracted(self):
  r=self.r;day='2031-02-02'
  with r.db:r.db.execute('INSERT INTO shifts VALUES(?,?)',(day,'7.5'))  # v1.8 legacy override
  self.assertEqual(r.shift_duration(day),D('11.5'))
  r.save_absence('leave',day,day,'4')
  self.assertEqual(r.shift_duration(day),D('7.5'))
  with self.assertRaises(ValueError):r.set_shift_duration(day,'11.5')
 def test_unknown_schedule_short_shift(self):
  self.r.db.close();self.path.unlink();self.r=Report(self.path,('Сотрудник 4',2,2031,'160'))
  day='2031-02-12';self.r.set_shift_duration(day,'10.5')
  with self.assertRaises(ValueError):self.r.save_absence('leave',day,day,'11.5')
  self.r.save_absence('leave',day,day,'4')
  self.assertEqual(self.r.shift_duration(day),D('6.5'))
 def test_sick_open_and_full_leave(self):
  r=self.r
  id=r.save_absence('sick','2031-02-27',None)
  self.assertEqual(r.shift_duration('2031-02-28'),0)
  r.save_absence('sick','2031-02-27','2031-02-27',absence_id=id)
  self.assertEqual(r.shift_duration('2031-02-28'),D('11.5'))
  r.save_absence('leave','2031-02-02','2031-02-03')
  self.assertEqual(r.shift_duration('2031-02-02'),0);self.assertEqual(r.absent_hours('2031-02-03'),D('11.5'))
 def test_status_transfer_invalidation(self):
  r=self.r;d='2031-02-02';e='2031-02-03';today='2031-02-28'
  self.assertEqual(r.day_state(d,'2031-02-01')['icon'],'📅')
  self.assertEqual(r.day_state(d,today)['icon'],'❗')
  p=self.add(d,'11.5','2');w=r.history(p)[0]['id']
  self.assertEqual(r.day_state(d,today)['icon'],'❗')
  r.mark_transfer(d,True);self.assertEqual(r.day_state(d,today)['icon'],'✅✅')
  r.edit_work(w,'2','11.5','Месячный текст',d)
  self.assertTrue(r.transferred(d))
  r.edit_work(w,'2','11.5','Месячный текст',d,operations_1c='Обработка')
  self.assertFalse(r.transferred(d))
  r.mark_transfer(d,True);r.edit_part(p,'1.1','Деталь',0,15);self.assertFalse(r.transferred(d))
  r.mark_transfer(d,True);r.edit_work(w,'2','11.5','',e)
  self.assertFalse(r.transferred(d));self.assertFalse(r.transferred(e))
  r.mark_transfer(e,True);self.assertEqual(r.day_state(e,today)['icon'],'✅✅')
  r.delete_part(p);self.assertFalse(r.transferred(e))
  r.save_absence('leave',d,d,'4');self.add(d,'7.5');self.assertEqual(r.day_state(d,today)['icon'],'🏃❗')
  r.mark_transfer(d,True);self.assertEqual(r.day_state(d,today)['icon'],'🏃✅✅')
  self.assertEqual(r.day_state('2031-02-13',today)['icon'],'🏠')
  self.assertIn('Общее время: 7,5 ч.',make_text(r,d,d))
 def test_migration_and_checks(self):
  self.r.db.close();self.path.unlink();self.r=Report(self.path,('Сотрудник 4',2,2031,'150'))
  self.add('2031-02-13','5')
  with self.r.db:
   for name in ('report_plan','absences','transfers'):self.r.db.execute('DROP TABLE '+name)
  self.r.db.close();self.r=Report(self.path)
  self.assertIsNone(self.r.plan());self.assertEqual(self.r.actual(),5)
  backups=list((self.path.parent/'Backup').glob('*.cncr'));self.assertEqual(len(backups),1)
  with closing(sqlite3.connect(backups[0])) as old:self.assertIsNone(old.execute("SELECT 1 FROM sqlite_master WHERE name='absences'").fetchone())
  self.r.attach_plan(self.plan)
  errors,warnings,notes=self.r.report_checks('2031-02-14')
  self.assertTrue(any('13.02.2031' in e for e in errors))
  self.assertEqual(self.r.meta['norm'],'150')
  with self.assertRaises(ValueError):self.r.set_shift_duration('2031-02-13','5')
  self.r.edit_work(self.r.day_records('2031-02-13')[0]['id'],'0','5','','2031-02-14')
  errors,warnings,notes=self.r.report_checks('2031-02-14')
  self.assertEqual(len(errors),1)
  self.assertIn('Сверить норму',errors[0])
  with self.assertRaises(ValueError):self.r.set_norm('155')
  self.r.set_norm(plan_total(self.plan))
  self.assertEqual(self.r.actual(),5)
  errors,warnings,notes=self.r.report_checks('2031-02-14')
  self.assertFalse(errors)
 def test_json(self):
  p=Path(self.tmp.name)/'schedule.json'
  write_schedule(p,sample()['2031']);self.assertEqual(read_schedule(p),sample()['2031'])
  self.assertIsNone(monthly_plan(load_schedules(''), 'Сотрудник 1',2028,1))
if __name__=='__main__':unittest.main(verbosity=2)
