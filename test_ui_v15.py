"""Offscreen UI test for the separate work fields and history editor."""
import os,tempfile,traceback
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QDate,QSettings,QTimer
from PySide6.QtWidgets import QPushButton,QTextEdit,QTableWidget
from app import QApplication,Window,Report,THEMES
from export_1c import make_text

def main():
 app=QApplication([]);app.setStyle('Fusion')
 with tempfile.TemporaryDirectory() as folder, patch('app.QSettings',side_effect=lambda *_:QSettings(str(Path(folder)/'ui.ini'),QSettings.Format.IniFormat)):
  path=Path(folder)/'test.cncr'
  w=Window();w.r=Report(path,('Сотрудник 1',12,2026,'183'))
  notices=[];w.notice=lambda title,text,*args:notices.append((title,text))
  w.confirm=lambda *_:True
  w.journal();w.showNormal();w.resize(1440,900);app.processEvents()
  w.work_day.setDate(QDate(2026,12,29))
  w.ops.setPlainText('Обработка');assert w.has_draft()
  w.clear();assert not w.has_draft()
  w.st.setText('11111.1.1');w.name.setEditText('Деталь.01')
  w.qty.setText('12');w.s.setText('2');w.t.setText('8.5')
  w.e.setPlainText('Очистка резервуара СОЖ')
  w.ops.setPlainText('Написание УП. Наладка. Обработка.')
  w.addbtn.click();assert not notices,notices
  assert not w.e.toPlainText() and not w.ops.toPlainText()
  assert w.table.item(0,6).text()=='Очистка резервуара СОЖ'
  text=make_text(w.r,'2026-12-29','2026-12-29')
  assert 'Написание УП. Наладка. Обработка.' in text
  assert 'Очистка резервуара СОЖ' not in text
  for theme in THEMES:
   w.set_appearance(theme);app.processEvents()
   assert w.e.width()>100 and w.ops.width()>100
  w.set_appearance('glass_dark')
  app.processEvents()
  if os.environ.get('FIELDS_SCREENSHOT'):w.grab().save(os.environ['FIELDS_SCREENSHOT'])
  w.table.selectRow(0)
  errors=[]
  def button(d,name):
   return next(b for b in d.findChildren(QPushButton) if b.text()==name)
  def edit_dialog():
   d=app.activeModalWidget()
   try:
    edits=d.findChildren(QTextEdit);assert len(edits)==2
    assert edits[0].toPlainText()=='Очистка резервуара СОЖ'
    assert edits[1].toPlainText()=='Написание УП. Наладка. Обработка.'
    edits[0].setPlainText('Установка оснастки')
    edits[1].setPlainText('Обработка')
    if os.environ.get('EDIT_SCREENSHOT'):d.grab().save(os.environ['EDIT_SCREENSHOT'])
    button(d,'Сохранить').click()
   except Exception:
    errors.append(traceback.format_exc());d.reject()
  def history_dialog():
   d=app.activeModalWidget()
   try:
    t=d.findChild(QTableWidget)
    assert t.columnCount()==6 and t.item(0,4).text()=='Очистка резервуара СОЖ'
    assert t.item(0,5).text()=='Написание УП. Наладка. Обработка.'
    t.selectRow(0)
    QTimer.singleShot(0,edit_dialog);button(d,'Редактировать').click()
    assert t.item(0,4).text()=='Установка оснастки'
    assert t.item(0,5).text()=='Обработка'
   except Exception:errors.append(traceback.format_exc())
   finally:d.accept()
  QTimer.singleShot(0,history_dialog);w.history()
  assert not errors,errors
  assert w.table.item(0,6).text()=='Установка оснастки'
  assert 'Обработка.' in make_text(w.r,'2026-12-29','2026-12-29')
  assert 'Установка оснастки' not in make_text(w.r,'2026-12-29','2026-12-29')
  assert w.r.actual()==8.5
  w.close()
 print('Work fields UI smoke test passed')

if __name__=='__main__':main()
