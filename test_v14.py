from contextlib import closing
import sqlite3,tempfile,unittest
from pathlib import Path
from decimal import Decimal
from core import Report
from export_1c import make_text
D='2026-12-29'
E='2026-12-30'

class ShiftTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory()
  self.path=Path(self.tmp.name)/'test.cncr'
  self.r=Report(self.path,('Сотрудник 1',12,2026,'29.5'))
 def tearDown(self):
  self.r.db.close();self.tmp.cleanup()
 def add(self,total,date=D,machine=0,stage='1.1'):
  return self.r.add(stage,'Деталь',machine,2,'0',total,'Обработка',date)
 def test_daily_cap_all_parts_and_centers(self):
  self.add('6.25');self.add('5.25',machine=1,stage='2.1')
  self.assertEqual(self.r.day_total(D),Decimal('11.5'))
  with self.assertRaisesRegex(ValueError,'Превышена продолжительность'):self.add('0.1',machine=2)
  self.assertEqual(self.r.actual(),Decimal('11.5'))
  self.add('10.5',E)
  self.assertEqual(self.r.day_total(E),Decimal('10.5'))
  self.assertIn('Общее время: 22 ч.',make_text(self.r,D,E))
 def test_short_manual_persistence_and_zero(self):
  r=self.r
  r.set_shift_duration(D,'10,5');r.set_shift_duration(E,'7,25')
  self.add('10.5')
  with self.assertRaises(ValueError):self.add('0.01')
  self.add('7.25',E)
  with self.assertRaises(ValueError):self.add('0.01',E)
  for value in ['11.5001','13','-2','', 'abc']:
   with self.assertRaises(ValueError):r.set_shift_duration('2026-12-28',value)
  with self.assertRaises(ValueError):r.set_shift_duration(E,'7')
  self.assertEqual(r.shift_duration(E),Decimal('7.25'))
  r.db.close();self.r=Report(self.path)
  self.assertEqual(self.r.shift_duration(D),Decimal('10.5'))
  self.assertEqual(self.r.shift_duration(E),Decimal('7.25'))
  self.assertEqual(self.r.shift_duration('2026-12-31'),Decimal('11.5'))
  self.r.set_shift_duration('2026-12-31','0')
  with self.assertRaises(ValueError):self.add('1','2026-12-31')
 def test_edit_move_delete_month(self):
  r=self.r
  p=self.add('6');self.add('5',machine=1);q=self.add('9',E)
  w=r.history(p)[0]['id'];z=r.history(q)[-1]['id']
  with self.assertRaises(ValueError):r.edit_work(w,'0','7','Обработка',D)
  self.assertEqual(r.day_total(D),Decimal('11'))
  with self.assertRaises(ValueError):r.edit_work(w,'0','6','Обработка',E)
  r.edit_work(w,'0','6.5','Обработка',D)
  self.assertEqual(r.day_total(D),Decimal('11.5'))
  r.edit_work(z,'0','2','Обработка',E)
  r.edit_work(w,'0','6.5','Обработка',E)
  self.assertEqual(r.day_total(D),5);self.assertEqual(r.day_total(E),Decimal('8.5'))
  r.delete_work(w);self.assertEqual(r.day_total(E),2)
  self.add('11.5','2026-12-28')
  with self.assertRaisesRegex(ValueError,'месячная норма'):self.add('11.5','2026-12-27')
 def test_legacy_overlimit_and_migration(self):
  r=self.r
  p=self.add('11');self.add('0.5',machine=1)
  # Simulate the old v1.3, which could save 14 hours on a single date.
  w=r.history(p)[0]['id']
  with r.db:
   r.db.execute("UPDATE work SET total='13.5' WHERE id=?",(w,))
   r.db.execute('DROP TABLE shifts')
  r.db.close();self.r=Report(self.path);r=self.r
  self.assertEqual(r.day_total(D),14)
  backups=list((self.path.parent/'Backup').glob('*.cncr'))
  self.assertEqual(len(backups),1)
  with closing(sqlite3.connect(backups[0])) as db:
   self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='shifts'").fetchone())
  with self.assertRaises(ValueError):self.add('0.1')
  with self.assertRaises(ValueError):r.edit_work(w,'0','14','',D)
  r.edit_work(w,'0','12','',D) # stepwise repair, still over
  r.edit_work(w,'0','11','',D)
  self.assertEqual(r.day_total(D),Decimal('11.5'))
  r.edit_work(w,'0','10','',D)
  with self.assertRaises(ValueError):r.set_shift_duration(D,'10.5')
  self.assertEqual(r.shift_duration(D),Decimal('11.5'))
  self.assertEqual(r.day_total(D),Decimal('10.5'))
 def test_assign_undated_work(self):
  p=self.r.add('2.1','Старая',0,1,'0','6','')
  w=self.r.history(p)[0]['id'];self.add('6')
  with self.assertRaises(ValueError):self.r.edit_work(w,'0','6','',D)
  self.assertEqual(self.r.undated_count(),1)
  self.r.edit_work(w,'0','6','',E)
  self.assertEqual(self.r.day_total(E),6)

if __name__=='__main__':unittest.main(verbosity=2)
