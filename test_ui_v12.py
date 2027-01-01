"""Offscreen interface smoke test. Run with Python + PySide6 installed."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import tempfile
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QRect, QSettings, QTimer
from app import QApplication, Window, Report, THEMES, AdaptiveTable

def main():
    app=QApplication([])
    app.setStyle('Fusion')
    with tempfile.TemporaryDirectory() as folder, patch('app.QSettings',side_effect=lambda *_:QSettings(str(Path(folder)/'ui.ini'),QSettings.Format.IniFormat)):
        w=Window()
        path=Path(folder)/'test.cncr'
        w.r=Report(path,('Сотрудник 1',12,2026,'183'))
        w.journal(); app.processEvents()
        assert w.normalGeometry().width()>=928 and w.normalGeometry().height()>=620
        w.showNormal(); app.processEvents()
        for i in range(3):
            w.r.add('12345.1.1','Образец.01',i,12,'2','5','Написание УП, Наладка')
        w.refresh()
        for theme in THEMES:
            w.set_appearance(theme); w.resize(760,560); app.processEvents()
            left,right=w.split.widget(0),w.split.widget(1)
            assert w.width()>=928 and w.height()>=620
            assert left.geometry().right()<w.split.handle(1).x()
            assert w.split.handle(1).geometry().right()<right.x()
            assert right.width()>=right.minimumSizeHint().width()
            w.resize(1920,1080); app.processEvents(); w.table.fit_columns()
            assert w.table.horizontalHeader().length()==w.table.viewport().width()
        for width,height in ((1024,768),(1280,720),(1366,768),(1440,900),(1920,1080)):
            w.resize(width,height); app.processEvents(); w.table.fit_columns()
            minimum=sum(floor if j in (1,2,6) else max(base,floor)
                        for j,(base,floor) in enumerate(zip(w.table._base,w.table._floor)))
            assert w.table.horizontalHeader().length()==max(minimum,w.table.viewport().width())
        w.table.setColumnWidth(0,245); w.table.fit_columns(); w.remember_layout()
        w.home(); w.r=Report(path); w.journal(); w.showNormal(); w.resize(1440,900)
        app.processEvents(); w.table.fit_columns()
        assert w.table.columnWidth(0)==245
        assert w.r.actual()==15
        w.table.selectRow(0); w.load_selected()
        assert w.qty.text()=='12' and not w.qty.isEnabled()
        w.t.setText('2'); w.e.setPlainText('Обработка'); w.add()
        assert w.r.actual()==17
        assert w.r.rows()[0]['qty']==12
        w.close()
    print('UI smoke test passed')

if __name__=='__main__':main()
