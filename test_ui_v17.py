"""Offscreen calendar, absence editor, creation and check dialog test."""
import os,tempfile,traceback
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from pathlib import Path
from sample_schedule import sample
from unittest.mock import patch
from PySide6.QtCore import QDate,QSettings,QTimer
from PySide6.QtWidgets import QPushButton,QCheckBox,QComboBox,QLineEdit,QDateEdit,QTextEdit
from app import QApplication,Window
from decimal import Decimal
def main():
 app=QApplication([]);app.setStyle('Fusion')
 with tempfile.TemporaryDirectory() as folder, patch('app.QSettings',side_effect=lambda *_:QSettings(str(Path(folder)/'ui.ini'),QSettings.Format.IniFormat)):
  w=Window();w.folder=Path(folder)
  assert not w.schedules
  w.schedules=sample()
  notices=[];errors=[];w.notice=lambda title,text,*args:notices.append((title,text));w.confirm=lambda *_:True
  def button(d,name):return next(b for b in d.findChildren(QPushButton) if b.text()==name and b.isVisible())
  def modal(fn):
   d=app.activeModalWidget()
   try:fn(d)
   except Exception:errors.append(traceback.format_exc());d.reject()
  def vacation(d):
   ds=d.findChildren(QDateEdit);ds[0].setDate(QDate(2031,2,6));ds[1].setDate(QDate(2031,2,7))
   button(d,'Сохранить').click()
  def create(d):
   combos=d.findChildren(QComboBox);combos[0].setCurrentText('Сотрудник 4');combos[1].setCurrentIndex(1)
   edits=d.findChildren(QLineEdit);edits[0].setText('2031');assert edits[1].text()=='160' and edits[1].isReadOnly()
   QTimer.singleShot(100,lambda:modal(vacation));button(d,'Добавить отпуск').click()
   assert not errors,errors
   button(d,'Создать').click()
  QTimer.singleShot(100,lambda:modal(create));w.create()
  assert not errors,errors
  assert w.r.meta['norm']=='160' and w.r.absence('2031-02-06')['kind']=='vacation'
  w.showNormal();w.resize(1440,900);app.processEvents()
  w.work_day.setDate(QDate(2031,2,12))
  assert '10,5 ч' in w.shift_title.text()
  def leave(d):
   cb=next(c for c in d.findChildren(QCheckBox) if 'Часть смены' in c.text());cb.setChecked(True)
   amount=next(e for e in d.findChildren(QLineEdit) if e.isEnabled() and e.parent() not in d.findChildren(QDateEdit))
   amount.setText('4')
   button(d,'Сохранить').click()
   if d.isVisible():raise AssertionError('Отгул не сохранился')
  def calendar(d):
   QTimer.singleShot(100,lambda:modal(leave));button(d,'Отгул').click()
   assert not errors,errors
   assert w.r.shift_duration('2031-02-12')==Decimal('6.5')
   # Mark after manually entering the day's work.
   w.r.add('1.1','Деталь',0,12,'2','6.5','Очистка СОЖ','2031-02-12','Наладка. Обработка.')
   b=next(b for b in d.findChildren(QPushButton) if b.property('calendar_day') and b.text().startswith('12\n'))
   b.click()
   cb=next(c for c in d.findChildren(QCheckBox) if 'перенесена' in c.text());assert cb.isEnabled();cb.click()
   assert w.r.transferred('2031-02-12')
   assert '🏃✅✅' in b.text()
   app.processEvents()
   if os.environ.get('CALENDAR_SCREENSHOT'):d.grab().save(os.environ['CALENDAR_SCREENSHOT'])
   button(d,'Закрыть').click()
  QTimer.singleShot(100,lambda:modal(calendar));w.calendar_dialog()
  assert not errors,errors
  assert w.r.absence('2031-02-12')['hours']=='4'
  def review(d):
   assert 'ИТОГИ' in d.findChild(QTextEdit).toPlainText()
   button(d,'Сформировать DOCX').click()
  QTimer.singleShot(100,lambda:modal(review));assert w.review_report()
  assert not errors,errors
  w.close()
 print('Calendar UI smoke test passed')
if __name__=='__main__':main()
