from contextlib import closing
import sqlite3,tempfile,unittest
from pathlib import Path
from docx import Document
from core import Report
from export_1c import make_text,qr_pages,daily_export

D='2026-12-29'
E='2026-12-30'
class WorkFieldsTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory()
  self.path=Path(self.tmp.name)/'test.cncr'
  self.r=Report(self.path,('Сотрудник 1',12,2026,'183'))
 def tearDown(self):
  self.r.db.close();self.tmp.cleanup()
 def test_3d_template_after_period(self):
  r=self.r
  model='3D модель для ЧПУ обработки'
  start='Подбор инструмента'
  sizes='Контроль Ø12,5 мм M12×1,5 Т00-000.01А по рис. 2'
  for description in (f'{start}. {model}.',f'{model}.\n{sizes}.'):
   r.add('1','Ось',0,12,0,1,description,D,description)
  expected=f'{start}, {model}, {sizes}'
  self.assertEqual(r.rows()[0]['extra'],expected)
  text=make_text(r,D,D)
  self.assertEqual(text.count(model),1)
  self.assertIn(f'{start}. {model}. {sizes}.',text)
  self.assertEqual(''.join(qr_pages(text,55)),text)
  dest=self.path.with_suffix('.docx')
  r.export('template.docx',dest)
  self.assertEqual(Document(dest).tables[0].cell(1,6).text,expected)
  self.assertEqual(r.actual(),2)
 def test_outputs_independent(self):
  r=self.r
  p=r.add('111.1','Ролик',0,12,'2','5','Очистка резервуара СОЖ',D,'Написание УП. Наладка.')
  r.add('111.1','Ролик',0,12,'0','3','Очистка резервуара СОЖ',D,'Наладка. Обработка.')
  r.add('111.1','Ролик',0,12,'1','4','Установка дополнительной оснастки',E,'Обработка.')
  self.assertEqual(r.rows()[0]['extra'],'Очистка резервуара СОЖ, Установка дополнительной оснастки')
  tx=make_text(r,D,E)
  self.assertIn('Написание УП. Наладка. Обработка.',tx)
  self.assertNotIn('Очистка резервуара СОЖ',tx)
  self.assertNotIn('Установка дополнительной оснастки',tx)
  self.assertEqual(''.join(qr_pages(tx)),tx)
  early=make_text(r,D,D)
  self.assertIn('Написание УП. Наладка. Обработка.',early)
  self.assertNotIn('Написание УП',make_text(r,E,E))
  dest=self.path.with_suffix('.docx');r.export('template.docx',dest)
  doc=Document(dest)
  self.assertEqual(doc.tables[0].rows[1].cells[6].text,r.rows()[0]['extra'])
  all_cells='\n'.join(c.text for t in doc.tables for row in t.rows for c in row.cells)
  self.assertNotIn('Написание УП',all_cells);self.assertNotIn('Обработка.',all_cells)
  self.assertEqual(r.actual(),12)
  self.assertEqual(r.day_total(D),8)
  # Clear either field without clearing the other.
  first=r.history(p)[0]
  r.edit_work(first['id'],'2','5','',D,operations_1c='Написание УП')
  self.assertEqual(r.history(p)[0]['extra'],'')
  self.assertEqual(r.history(p)[0]['operations_1c'],'Написание УП')
  r.edit_work(first['id'],'2','5','Изготовление оснастки',D,operations_1c='')
  self.assertEqual(r.history(p)[0]['operations_1c'],'')
  self.assertNotIn('Написание УП',make_text(r,D,D))
  self.assertIn('Изготовление оснастки',r.rows()[0]['extra'])
 def test_blank_fields_and_persistence(self):
  p=self.r.add('2.1','Втулка',0,1,'0','2','',D,'Обработка')
  q=self.r.add('3.1','Кольцо',1,1,'1','2','Очистка СОЖ',D)
  self.r.db.close();self.r=Report(self.path)
  self.assertEqual(self.r.history(p)[0]['operations_1c'],'Обработка')
  self.assertEqual(self.r.history(q)[0]['operations_1c'],'')
  self.assertEqual(self.r.rows()[0]['extra'],'')
  self.assertNotIn('Очистка СОЖ',make_text(self.r,D,D))
 def test_v14_upgrade_preserves_both(self):
  r=self.r
  mixed='Написание УП. Наладка. Очистка СОЖ'
  r.set_shift_duration(D,'10.5')
  p=r.add('3.1','Кольцо',0,1,'2','7',mixed,D)
  with r.db:r.db.execute('ALTER TABLE work DROP COLUMN operations_1c')
  r.db.close();self.r=Report(self.path);r=self.r
  self.assertTrue(r.migrated_operations)
  w=r.history(p)[0];self.assertEqual(w['extra'],mixed);self.assertEqual(w['operations_1c'],mixed)
  self.assertEqual(r.actual(),7);self.assertEqual(r.day_total(D),7)
  self.assertEqual(str(r.shift_duration(D)),'10.5')
  backups=list((self.path.parent/'Backup').glob('*.cncr'))
  self.assertEqual(len(backups),1)
  with closing(sqlite3.connect(backups[0])) as old:
   self.assertNotIn('operations_1c',[x[1] for x in old.execute('PRAGMA table_info(work)')])
   self.assertEqual(old.execute('SELECT extra FROM work').fetchone()[0],mixed)
  r.edit_work(w['id'],'2','7','Очистка СОЖ',D,operations_1c='Написание УП. Наладка.')
  r.db.close();self.r=Report(self.path)
  self.assertFalse(self.r.migrated_operations)
  self.assertEqual(self.r.rows()[0]['extra'],'Очистка СОЖ')
  self.assertNotIn('Очистка СОЖ',make_text(self.r,D,D))
  self.assertIn('Написание УП. Наладка.',make_text(self.r,D,D))
  self.assertEqual(len(list((self.path.parent/'Backup').glob('*.cncr'))),1)

if __name__=='__main__':unittest.main(verbosity=2)
