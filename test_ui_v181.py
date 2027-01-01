"""Re-launch from a separate process, strict schedules, transfer checkbox and time edits."""
import gc
import os
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from sample_schedule import sample
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtCore import QDate,QEvent,QSettings,QTimer
from PySide6.QtWidgets import QApplication,QCheckBox,QDialog,QLineEdit,QMenu,QPushButton
from PySide6.QtTest import QTest
import app as desktop
from instance import SingleInstance
from core import PEOPLE,Report
from schedules import monthly_plan
DAY='2031-02-12'


def relaunch(directory):
    cmd="""from PySide6.QtCore import QCoreApplication
from instance import SingleInstance
import sys
app=QCoreApplication([])
other=SingleInstance(sys.argv[1])
sys.exit(1 if other.start() else 0)
"""
    p=subprocess.run([sys.executable,'-c',cmd,str(directory)],cwd=Path(__file__).parent,timeout=10)
    assert p.returncode==0
    for _ in range(60):
        QTest.qWait(30)
        if not (directory/'activate.request').exists():break
    assert not (directory/'activate.request').exists()


def main():
    qt=QApplication.instance() or QApplication([])
    qt.setStyle('Fusion')
    with tempfile.TemporaryDirectory() as temp:
        folder=Path(temp)
        gate=SingleInstance(folder)
        assert gate.start()
        with patch.object(desktop,'QSettings',side_effect=lambda *_:QSettings(str(folder/'ui.ini'),QSettings.Format.IniFormat)):
            w=desktop.Window()
        gate.bind(w)
        w.show()
        qt.processEvents()
        w.showMinimized()
        qt.processEvents()
        assert w.isMinimized()
        relaunch(folder)
        assert w.isVisible() and not w.isMinimized()
        notices=[]
        w.confirm=lambda *_:True
        w.notice=lambda *x:notices.append(x)
        plan=monthly_plan(sample(),PEOPLE[3],2031,2)
        w.r=r=Report(folder/'test.cncr',(PEOPLE[3],2,2031,'160'),planned=plan)
        w.journal()
        qt.processEvents()
        w.st.setText('1111.1');w.t.setText('2,75')
        w.showMinimized();qt.processEvents()
        relaunch(folder)
        assert not w.isMinimized() and w.isMaximized()
        assert w.st.text()=='1111.1' and w.t.text()=='2,75'
        w.clear()
        for day,cap in [(12,'10,5'),(13,'Выходной'),(14,'11,5')]:
            w.work_day.setDate(QDate(2031,2,day))
            qt.processEvents()
            assert cap in w.shift_title.text()
            assert not w.shift_controls.isVisible() and not w.shift_short.isEnabled()
            assert not w.norm_button.isVisible()
        w.work_day.setDate(QDate(2031,2,12))
        r.save_absence('leave',DAY,DAY,'1')
        r.add('7.1','Вал',0,12,0,6,'',DAY,'Токарная обработка Вал Т00-000.01А')
        p=r.add('8.2','Ролик',1,12,0,'3.5','',DAY,'')
        w.refresh()
        assert '9,5' in w.shift_title.text()
        errors=[]
        def calendar(enabled,activate=False):
            def check():
                dlg=qt.activeModalWidget()
                try:
                    box=next(b for b in dlg.findChildren(QCheckBox) if 'перенесена' in b.text())
                    assert box.isEnabled()==enabled
                    if activate:
                        relaunch(folder)
                        assert dlg.isVisible() and qt.activeModalWidget() is dlg
                    box.click()
                    assert box.isChecked()==enabled and r.transferred(DAY)==enabled
                except BaseException:errors.append(traceback.format_exc())
                finally:dlg.reject()
            QTimer.singleShot(60,check)
            w.calendar_dialog()
            assert not errors,errors
            qt.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        calendar(False,True)
        rec=r.history(p)[0]['id']
        r.edit_work(rec,0,'3,5','',DAY,'Фрезерная обработка.')
        calendar(True)
        assert r.day_state(DAY,DAY)['icon']=='🏃✅✅'
        r.edit_work(rec,0,'3,5','',DAY,'   ')
        calendar(False)
        assert r.day_state(DAY,DAY)['icon']=='🏃❗'
        assert not w.findChildren(QDialog)
        assert not notices,notices
        if os.environ.get('CHECK_SCREEN'):
            w.showNormal();w.resize(1440,900);QTest.qWait(350);w.grab().save(os.environ['CHECK_SCREEN'])
        w.close()
        gate.close()
        again=SingleInstance(folder)
        assert again.start()
        again.close()
    print('Single launch, restore, modal, draft, shift and transfer checks passed')


if __name__=='__main__':main()
