import os, tempfile, unittest
from pathlib import Path
from decimal import Decimal
from docx import Document
from core import Report, MACHINES, stage
class CoreTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(); self.path=Path(self.temp.name)/'test.cncr'; self.r=Report(self.path,('Сотрудник 1',12,2026,'183'))
 def tearDown(self):
  self.r.db.close(); self.temp.cleanup()
 def test_workflow(self):
  r=self.r
  p=r.add('123.1.1','Ролик',0,12,'7','9','Написание УП. Наладка.')
  r.add('456.1.1','Штуцер',0,4,'1','2','Обработка')
  r.add('123.1.1','Ролик',0,99,'0','12','наладка, Обработка.')
  r.add('123.1.1','Ролик',1,12,'3','8','Обработка')
  r.add('123.1.1','Втулка',0,2,'1','2','')
  rows=r.rows(); self.assertEqual([(x['name'],x['machine']) for x in rows],[('Ролик',0),('Ролик',1),('Втулка',0),('Штуцер',0)])
  self.assertEqual(rows[0]['qty'],12); self.assertEqual(rows[0]['total'],21); self.assertEqual(rows[0]['extra'],'Написание УП, Наладка, Обработка')
  self.assertEqual(r.actual(),33); self.assertEqual(r.summary()[2][1],'—')
  self.assertEqual(r.summary()[0][5],'13,66'); self.assertEqual(r.summary()[0][6],'27,27')
  with self.assertRaisesRegex(ValueError,'Превышена'):r.add('123.1.1','Ролик',0,12,'0','150,01','')
  r.add('123.1.1','Ролик',0,12,'0','150','')
  self.assertEqual(r.actual(),183)
  w=r.history(p)[-1]; r.edit_work(w['id'],'0','149,5','Обработка'); self.assertEqual(r.actual(),Decimal('182.5'))
  r.delete_work(w['id']); self.assertEqual(r.actual(),33)
  r.backup()
  dest=self.path.with_suffix('.docx'); r.export('template.docx',dest)
  doc=Document(dest); self.assertEqual(len(doc.tables),2)
  self.assertEqual(doc.tables[1].cell(1,4).text,'183')
  self.assertEqual(doc.tables[1].cell(3,4).text,'183')
  self.assertEqual(doc.tables[1].cell(3,1).text,'—')
  self.assertEqual(doc.tables[0].rows[1].cells[0].text,'ВТБХ-123.1.1')
  r2=Report(self.path); self.assertEqual(r2.actual(),33); r2.db.close()
 def test_validation(self):
  for s in ['1..2','.1','1.','abc','']:
   with self.assertRaises(ValueError):stage(s)
  self.assertEqual(stage('ВТБХ-123.4'),'ВТБХ-123.4')
  with self.assertRaises(ValueError):self.r.add('123','Деталь',0,1,'4','3','')
if __name__=='__main__':unittest.main(verbosity=2)
