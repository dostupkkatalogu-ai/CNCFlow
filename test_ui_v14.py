"""Offscreen UI test for the shift controls."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import tempfile
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QDate,QSettings
from app import QApplication,Window,Report,THEMES

def main():
 app=QApplication([]);app.setStyle('Fusion')
 with tempfile.TemporaryDirectory() as folder, patch('app.QSettings',side_effect=lambda *_:QSettings(str(Path(folder)/'ui.ini'),QSettings.Format.IniFormat)):
  path=Path(folder)/'test.cncr'
  w=Window();w.r=Report(path,('Сотрудник 1',12,2026,'183'))
  notices=[];w.notice=lambda title,text,*args:notices.append((title,text))
  w.confirm=lambda *_:True
  w.journal();w.showNormal();w.resize(1440,900);app.processEvents()
  w.work_day.setDate(QDate(2026,12,29))
  assert 'Осталось: 11,5 ч' in w.shift_stats.text()
  w.shift_short.click();assert '10,5 ч' in w.shift_title.text()
  w.st.setText('11111.1.1');w.name.setEditText('Деталь.01')
  w.qty.setText('12');w.s.setText('2');w.t.setText('8.5');w.e.setPlainText('Наладка. Обработка.')
  w.addbtn.click();assert not notices,notices
  assert 'Осталось: 2 ч' in w.shift_stats.text()
  assert not w.shift_controls.isEnabled() and not w.shift_controls.isVisible()
  w.safe(lambda:w.apply_shift('7,5'));assert 'уже учтено' in notices[-1][1]
  assert '10,5 ч' in w.shift_title.text()
  w.safe(lambda:w.apply_shift('9,5'));assert '10,5 ч' in w.shift_title.text()
  assert 'Осталось: 2 ч' in w.shift_stats.text()
  w.st.setText('22222.2.1');w.name.setEditText('Образец.01')
  w.qty.setText('4');w.t.setText('2,0001');w.addbtn.click()
  assert 'Превышена продолжительность' in notices[-1][1]
  w.t.setText('2');w.addbtn.click();assert 'Осталось: 0 ч' in w.shift_stats.text()
  w.work_day.setDate(QDate(2026,12,30));assert '11,5 ч' in w.shift_title.text()
  w.shift_manual.setText('6,25');w.shift_apply.click()
  assert 'Осталось: 6,25 ч' in w.shift_stats.text()
  w.work_day.setDate(QDate(2026,12,29));assert '10,5 ч' in w.shift_title.text()
  w.shift_manual.setText('10')
  w.confirm=lambda *_:False
  w.work_day.setDate(QDate(2026,12,30));assert w.work_day.date()==QDate(2026,12,29)
  assert w.shift_manual.text()=='10'
  w.confirm=lambda *_:True
  w.work_day.setDate(QDate(2026,12,30));assert not w.shift_manual.text()
  assert '6,25 ч' in w.shift_title.text()
  for theme in THEMES:
   w.set_appearance(theme);app.processEvents()
   assert w.shift_manual.width()>=85
  w.set_appearance('glass_dark')
  w.work_day.setDate(QDate(2026,12,29));w.shift_regular.click()
  app.processEvents()
  if os.environ.get('SHIFT_SCREENSHOT'):
   w.grab().save(os.environ['SHIFT_SCREENSHOT'])
  w.home();w.r=Report(path);w.journal();w.showNormal()
  w.work_day.setDate(QDate(2026,12,30));assert '6,25 ч' in w.shift_title.text()
  assert 'Осталось: 6,25 ч' in w.shift_stats.text()
  w.close()
 print('Shift UI smoke test passed')

if __name__=='__main__':main()
