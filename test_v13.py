from contextlib import closing
import sqlite3,tempfile,unittest
from pathlib import Path
from decimal import Decimal
from docx import Document
from core import Report, PEOPLE
from export_1c import daily_export, make_text,qr_pages,qr_matrix

class TestDates(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory()
  self.path=Path(self.tmp.name)/'test.cncr'
  self.r=Report(self.path,('Сотрудник 3',12,2026,'183'))
 def tearDown(self):
  self.r.db.close();self.tmp.cleanup()
 def test_work_by_day(self):
  r=self.r
  p=r.add('11111.1.1','Деталь.01',0,12,'4','7,5','','2026-12-29',operations_1c='Написание УП. Наладка.')
  r.add('22222.2.1','Втулка.02',0,4,'2','2,5','','2026-12-29',operations_1c='Написание УП')
  r.add('11111.1.1','Деталь.01',0,99,'0','1,25','','2026-12-29',operations_1c='Наладка, Обработка')
  r.add('11111.1.1','Деталь.01',0,12,'0','5','','2026-12-30',operations_1c='Обработка')
  r.add('11111.1.1','Деталь.01',1,12,'1','2','','2026-12-30',operations_1c='Наладка')
  self.assertEqual(r.actual(),Decimal('18.25'))
  d=daily_export(r,'2026-12-29','2026-12-30')
  self.assertEqual(d['2026-12-29'][p]['total'],Decimal('8.75'))
  self.assertEqual(d['2026-12-29'][p]['qty'],12)
  self.assertEqual(d['2026-12-30'][p]['total'],Decimal('5'))
  self.assertEqual(len(d['2026-12-30']),2)
  text=make_text(r,'2026-12-29','2026-12-30')
  self.assertIn('Написание УП. Наладка. Обработка.',text)
  self.assertIn('ИТОГО ЗА ПЕРИОД:\nНаладка: 7 ч.\nОбщее время: 18,25 ч.',text)
  pages=qr_pages(text)
  self.assertEqual(''.join(pages),text)
  for page in pages:
   self.assertLessEqual(len(page.encode()),530)
   self.assertTrue(qr_matrix(page))
  w=r.history(p)[1];r.edit_work(w['id'],'0','1,25','Наладка','2026-12-30')
  self.assertEqual(r.actual(),Decimal('18.25'))
  self.assertEqual(daily_export(r,'2026-12-30','2026-12-30')['2026-12-30'][p]['total'],Decimal('6.25'))
  r.export('template.docx',self.path.with_suffix('.docx'))
  self.assertIn('Сотрудник 3',Document(self.path.with_suffix('.docx')).paragraphs[1].text)
  self.assertEqual(len(r.rows()),3)
 def test_legacy_and_quantity(self):
  # Simulate the original schema, as shipped in 1.2.
  self.r.add('123.1','Деталь',0,1,'1','2','Наладка')
  self.r.db.execute('DROP TABLE shifts');self.r.db.execute('ALTER TABLE work DROP COLUMN operations_1c');self.r.db.execute('ALTER TABLE work DROP COLUMN work_date');self.r.db.commit();self.r.db.close()
  self.r=Report(self.path)
  self.assertEqual(self.r.actual(),2);self.assertEqual(self.r.undated_count(),1)
  backups=list((self.path.parent/'Backup').glob('*.cncr'));self.assertEqual(len(backups),1)
  with closing(sqlite3.connect(backups[0])) as old:
   self.assertNotIn('work_date',[x[1] for x in old.execute('PRAGMA table_info(work)')])
  with self.assertRaises(ValueError): make_text(self.r,'2026-12-01','2026-12-31')
  w=self.r.history(self.r.parts()[0]['id'])[0]
  self.r.edit_work(w['id'],'1','2','Наладка','2026-12-30')
  self.assertEqual(self.r.undated_count(),0)
  self.assertIn('Общее время: 2 ч.',make_text(self.r,'2026-12-30','2026-12-30'))
 def test_leap_and_long_text(self):
  other=Report(Path(self.tmp.name)/'feb.cncr',('Сотрудник 4',2,2028,'183'))
  self.assertEqual(other.month_bounds()[1].day,29)
  with self.assertRaises(ValueError):other.add('123.1','A',0,1,'0','1','','2028-03-01')
  other.add('123.1','А',0,1,'0','1','Очень длинный текст. '*200,'2028-02-29')
  other.db.close()
  text='А'*900+'\n\n'+'Б'*251
  self.assertEqual(''.join(qr_pages(text)),text)
  with self.assertRaises(ValueError):make_text(self.r,'2026-12-30','2026-12-29')
  self.assertEqual(len(PEOPLE),4)
if __name__=='__main__':unittest.main(verbosity=2)
