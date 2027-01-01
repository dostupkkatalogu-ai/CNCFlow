"""Offscreen settings and native popup test."""
import os,tempfile,traceback
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QDate,QSettings,QTimer,Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton,QListWidget,QTabWidget,QInputDialog,QFileDialog
from app import QApplication,Window,Report,TemplateList
from presets import defaults,read_portable

def main():
 app=QApplication([]);app.setStyle('Fusion')
 with tempfile.TemporaryDirectory() as folder, patch('app.QSettings',side_effect=lambda *_:QSettings(str(Path(folder)/'ui.ini'),QSettings.Format.IniFormat)):
  path=Path(folder)/'test.cncr';jpath=Path(folder)/'settings.json'
  w=Window();notices=[];w.notice=lambda title,text,*args:notices.append((title,text));w.confirm=lambda *_:True
  w.r=Report(path,('Сотрудник 1',12,2026,'183'));w.journal();w.showNormal();w.resize(1440,900);app.processEvents()
  w.work_day.setDate(QDate(2026,12,29))
  buttons=[b for b in w.findChildren(QPushButton) if b.toolTip()=='Быстрый ввод шаблонов']
  assert len(buttons)==2
  errors=[]
  def popup():
   menu=app.activePopupWidget()
   try:
    view=menu.findChild(TemplateList);assert view.count()==4
    for i in [0,1]:
     r=view.visualItemRect(view.item(i))
     QTest.mouseClick(view.viewport(),Qt.MouseButton.LeftButton,pos=r.center())
     assert view.item(i).checkState()==Qt.CheckState.Checked
    assert 'Написание УП.' in w.ops.toPlainText() and 'Наладка.' in w.ops.toPlainText()
    assert not w.e.toPlainText()
    if os.environ.get('POPUP_SCREENSHOT'):menu.grab().save(os.environ['POPUP_SCREENSHOT'])
    r=view.visualItemRect(view.item(0));QTest.mouseClick(view.viewport(),Qt.MouseButton.LeftButton,pos=r.center())
    assert view.item(0).checkState()==Qt.CheckState.Unchecked
    assert 'Написание УП' not in w.ops.toPlainText()
   except Exception:errors.append(traceback.format_exc())
   finally:menu.close()
  QTimer.singleShot(100,popup);buttons[1].click();assert not errors,errors
  w.clear();assert not w.ops.toPlainText()
  def button(d,name):return next(b for b in d.findChildren(QPushButton) if b.text()==name and b.isVisible())
  orig_get=QInputDialog.getText;orig_save=QFileDialog.getSaveFileName;orig_open=QFileDialog.getOpenFileName
  def settings():
   d=app.activeModalWidget()
   try:
    t=d.findChild(QTabWidget);t.setCurrentIndex(1);app.processEvents()
    view=t.currentWidget().findChild(QListWidget)
    QInputDialog.getText=lambda *_:('Новая работа.',True)
    button(d,'Добавить').click();assert view.count()==5
    QInputDialog.getText=lambda *_:('Исправленный шаблон.',True)
    button(d,'Редактировать').click();assert view.item(4).text()=='Исправленный шаблон.'
    assert not notices,notices
    QFileDialog.getSaveFileName=lambda *a,**k:(str(jpath),'JSON')
    button(d,'Экспорт настроек').click();assert jpath.exists()
    assert read_portable(jpath)['templates']['setup'][-1]=='Исправленный шаблон.'
    button(d,'Удалить').click();assert view.count()==4
    QFileDialog.getOpenFileName=lambda *a,**k:(str(jpath),'JSON')
    button(d,'Импорт настроек').click();assert view.count()==5
    if os.environ.get('SETTINGS_SCREENSHOT'):d.grab().save(os.environ['SETTINGS_SCREENSHOT'])
    button(d,'Сохранить').click()
   except Exception:errors.append(traceback.format_exc());d.reject()
   finally:
    QInputDialog.getText=orig_get;QFileDialog.getSaveFileName=orig_save;QFileDialog.getOpenFileName=orig_open
  QTimer.singleShot(100,settings);w.open_settings();assert not errors,errors
  assert w.templates['setup'][-1]=='Исправленный шаблон.'
  w.close()
  w2=Window();assert w2.templates['setup'][-1]=='Исправленный шаблон.'
  assert w2.templates['onec']==defaults()['onec'];w2.close()
 print('Presets UI smoke test passed')
if __name__=='__main__':main()
