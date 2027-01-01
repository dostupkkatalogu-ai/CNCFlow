"""Branding regression: old settings, same icon, centered header in every theme."""
import os, tempfile
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from pathlib import Path
from unittest.mock import patch
from PySide6.QtWidgets import QApplication, QLabel, QDialog
from PySide6.QtCore import QSettings
from app import Window, TITLE, VERSION, THEMES, BASE
from app_version import windows_resource
from PySide6.QtGui import QIcon

def main():
    app=QApplication([])
    app.setStyle('Fusion')
    app.setWindowIcon(QIcon(str(BASE/'app.ico')))
    with tempfile.TemporaryDirectory() as folder, patch('app.QSettings',side_effect=lambda *_:QSettings(str(Path(folder)/'ui.ini'),QSettings.Format.IniFormat)):
        old=QSettings(str(Path(folder)/'ui.ini'),QSettings.Format.IniFormat)
        long_folder=Path(folder)/('Длинное имя папки для отчётов '*8).strip()
        old.setValue('folder',str(long_folder))
        old.sync()
        w=Window(); w.show()
        assert w.folder==long_folder
        assert w.path_label.toolTip()==str(long_folder)
        assert '…' in w.path_label.text() and w.path_label.text().endswith('отчётов')
        assert w.windowTitle()==TITLE=='CNC Flow'
        assert (BASE/'version_info.txt').read_text(encoding='utf-8') == windows_resource()
        assert VERSION in (BASE/'README.txt').read_text(encoding='utf-8').splitlines()[0]
        assert not w.windowIcon().isNull()
        for theme in THEMES:
            w.set_appearance(theme); app.processEvents()
            logo=w.findChild(QLabel,'brandIcon')
            cnc=w.findChild(QLabel,'brandCNC')
            flow=w.findChild(QLabel,'brandFlow')
            version=w.findChild(QLabel,'brandVersion')
            assert not logo.pixmap().isNull()
            assert cnc.text()+' '+flow.text()==TITLE
            assert version.text()=='Версия '+VERSION
            center=(logo.geometry().left()+flow.geometry().right())/2
            assert abs(center-w.centralWidget().width()/2)<2,(theme,center)
            assert abs(cnc.geometry().center().y()-flow.geometry().center().y())<=1
            assert version.geometry().top()>logo.geometry().bottom()
            assert not QDialog(w).windowIcon().isNull()
            assert w.size().width()==510 and w.size().height()==365
            if os.environ.get('BRAND_SCREENSHOTS'):
                w.grab().save(str(Path(os.environ['BRAND_SCREENSHOTS'])/('cncflow_'+theme+'.png')))
        w.close()
    print(f'Brand UI regression passed ({len(THEMES)} themes)')
if __name__=='__main__':main()
