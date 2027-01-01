"""Изолированная проверка настроек стекла, отмены и переноса."""
import os
import tempfile
import json
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QRadioButton, QPushButton
from app import Window, BASE, THEMES
from glass_editor import GlassEditor
from glass_options import DEFAULT, PROFILES, encode_image, load_options
from presets import read_portable, write_portable


def main():
    app=QApplication([])
    app.setStyle('Fusion')
    with tempfile.TemporaryDirectory() as folder:
        path=Path(folder)
        settings=QSettings(str(path/'temp.ini'),QSettings.IniFormat)
        with patch('app.QSettings',return_value=settings):
            w=Window()
            w.set_appearance('liquid_dark')
            w.show()
            app.processEvents()
            def frame():
                w.setFocus()
                QTest.qWait(700)
                return w.grab().toImage()
            original=frame()
            errors=[]

            def change(save,reset=False):
                def edit():
                    dialog=app.activeModalWidget()
                    try:
                        editor=dialog.findChild(GlassEditor)
                        def select(key):
                            next(b for b in dialog.findChildren(QRadioButton) if b.text()==THEMES[key]).click()
                        select('fluent_light')
                        assert editor.isHidden()
                        select('liquid_light')
                        if not reset:
                            editor.change_background(1)
                            editor.controls['speed'].setValue(14)
                        select('liquid_dark')
                        if reset:
                            next(b for b in editor.findChildren(QPushButton) if b.text()=='По умолчанию').click()
                            assert editor.data['liquid_dark']==DEFAULT
                            assert editor.data['liquid_light']['speed']==14
                        else:
                            for i,name in enumerate(PROFILES):
                                editor.apply_profile(i)
                                assert editor.profile.currentText()==name
                                editor.preview.grab()
                            for i in range(5):
                                editor.change_background(i)
                                editor.preview.grab()
                            editor.controls['blur'].setValue(70)
                            assert editor.profile.currentText()=='Пользовательский'
                            assert w.glass_options['liquid_dark']==DEFAULT
                        dialog.accept() if save else dialog.reject()
                    except BaseException as exc:
                        errors.append(exc)
                        dialog.reject()
                QTimer.singleShot(50,edit)
                w.open_settings()
                assert not errors,errors
                app.processEvents()

            change(False)
            assert w.glass_options==load_options(None)
            change(True)
            assert w.effects['blur']==70
            assert load_options(settings.value('liquid_options'))==w.glass_options
            change(True,True)
            assert w.effects==DEFAULT and frame()==original
            config=load_options(settings.value('liquid_options'))
            config['liquid_light'].update(background='Свой фон',image=encode_image(str(BASE/'liquid.png')))
            dest=path/'export.json'
            write_portable(dest,w.templates,w.appearance,config)
            assert read_portable(dest)['liquid']==config
            config['liquid_dark']['speed']=0
            assert load_options(json.dumps(config))==load_options(None)
            w.close()


if __name__=='__main__':
    main()
