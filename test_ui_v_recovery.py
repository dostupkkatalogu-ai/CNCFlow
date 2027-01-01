"""Обрыв процесса и восстановление с изолированным профилем Qt."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtCore import QSettings, QDate, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTabWidget, QPushButton, QTextEdit, QFileDialog
from app import Window, Report, PEOPLE


def scenario(root, crash):
    app=QApplication([])
    profile=QSettings(str(root/'settings.ini'),QSettings.IniFormat)
    with patch('app.QSettings',return_value=profile):
        w=Window()
        w.confirm=lambda *args: True
        p=root/'demo.cncr'
        w.r=Report(p,(PEOPLE[0],12,2026,'160') if crash else None)
        w.journal()
        app.processEvents()
        if crash:
            w.work_day.setDate(QDate(2026,12,4))
            w.st.setText('123.4')
            w.name.setEditText('Вал')
            w.machine.setCurrentIndex(2)
            w.qty.setText('12')
            w.s.setText('1,5')
            w.t.setText('3')
            w.e.setPlainText('Наладка')
            w.ops.setPlainText('Точение Ø12,5')
            QTest.qWait(500)
            assert profile.contains(w.draft_key)
            os._exit(0)
        assert w.has_draft() and w.r.actual()==0
        assert w.work_day.date()==QDate(2026,12,4)
        assert w.e.toPlainText()=='Наладка' and w.ops.toPlainText()=='Точение Ø12,5'
        assert w.s.text()=='1,5' and w.machine.currentIndex()==2
        w.add()
        assert w.r.actual()==3 and not profile.contains(w.draft_key)
        w.table.setFocus()
        app.processEvents()
        QTest.keyClick(w.table,Qt.Key_Z,Qt.ControlModifier)
        assert w.r.actual()==0
        tabs=QTabWidget(w)
        w.recovery_tab(tabs)
        def click(label):
            next(b for b in tabs.findChildren(QPushButton) if b.text()==label).click()
        messages=[]
        w.notice=lambda title,text,*_: messages.append((title,text))
        click('Диагностика')
        view=tabs.findChild(QTextEdit)
        assert 'Структура и связи в порядке' in view.toPlainText(), messages
        click('Просмотр')
        assert 'Вал' in view.toPlainText(), messages
        path=root/'restored.cncr'
        with patch.object(QFileDialog,'getSaveFileName',return_value=(str(path),'')):
            click('Восстановить в новый файл')
        assert path.is_file(),messages
        restored=Report(path)
        try:
            assert restored.actual()==3 and w.r.actual()==0
        finally:
            restored.db.close()
        w.close()


if __name__=='__main__':
    if len(sys.argv)>1:
        scenario(Path(sys.argv[1]),True)
    else:
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run([sys.executable,__file__,temp],check=True,timeout=20)
            scenario(Path(temp),False)
