"""Локальный предпросмотр, без записи в профиль до принятия настроек."""
from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtWidgets import (QWidget, QLabel, QComboBox, QPushButton, QCheckBox, QHBoxLayout,
                               QSlider, QGridLayout, QVBoxLayout, QFileDialog, QMessageBox)
from glass_options import BACKGROUNDS, DEFAULT, PROFILES, encode_image, validate
from liquid import GlassButton, surface


class Preview(QWidget):
    liquid=True
    dark=True
    effects=DEFAULT

    def __init__(self):
        super().__init__()
        layout=QVBoxLayout(self)
        layout.setContentsMargins(24,26,24,26)
        layout.setSpacing(12)
        self.title=QLabel('CNC Flow')
        self.title.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.title)
        self.sample=GlassButton('Наведи и нажми')
        self.sample.preview=self
        self.sample.setAutoDefault(False)
        layout.addWidget(self.sample)

    def paintEvent(self,event):
        surface(self,self.dark,self.effects,preview=True)


class GlassEditor(QWidget):
    def __init__(self, values, preview, picker):
        super().__init__()
        self.data=validate(values)
        self.preview=preview
        self.setStyleSheet("""
          QSlider:horizontal {min-height:22px;}
          QSlider::groove:horizontal {height:5px; border-radius:2px; background:rgba(130,146,185,95);}
          QSlider::sub-page:horizontal {border-radius:2px; background:#358af1;}
          QSlider::handle:horizontal {width:16px; margin:-6px 0; border-radius:8px;
                                     border:1px solid #88abd6; background:#f8fbff;}
          QSlider::sub-page:horizontal:disabled {background:#8997ac;}
        """)
        self.theme=None
        grid=QGridLayout(self)
        grid.setContentsMargins(0,0,0,0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        self.profile=QComboBox()
        self.profile.addItems([*PROFILES,'Пользовательский'])
        self.profile.activated.connect(self.apply_profile)
        grid.addWidget(QLabel('Профиль'),0,0)
        profile_row=QHBoxLayout()
        picker(profile_row,self.profile,'Выбрать профиль')
        grid.addLayout(profile_row,0,1,1,2)
        self.bg=QComboBox()
        self.bg.addItems(BACKGROUNDS)
        self.bg.activated.connect(self.change_background)
        grid.addWidget(QLabel('Фон'),1,0)
        background_row=QHBoxLayout()
        picker(background_row,self.bg,'Выбрать фон')
        grid.addLayout(background_row,1,1)
        browse=QPushButton('…')
        browse.setToolTip('Выбрать изображение PNG или JPEG')
        browse.setAccessibleName(browse.toolTip())
        browse.setAutoDefault(False)
        browse.clicked.connect(lambda:self.change_background(len(BACKGROUNDS)-1))
        grid.addWidget(browse,1,2)
        self.controls={}
        self.labels={}
        names={'transparency':'Прозрачность','blur':'Размытие','refraction':'Преломление',
               'volume':'Объём','shine':'Блики','saturation':'Насыщенность','speed':'Скорость'}
        for row,(key,name) in enumerate(names.items(),2):
            slider=QSlider(Qt.Horizontal)
            slider.setAccessibleName(name)
            slider.setMinimumWidth(118)
            slider.setRange(*((5,20) if key=='speed' else (0,100)))
            slider.valueChanged.connect(lambda value,k=key:self.change(k,value))
            self.controls[key]=slider
            self.labels[key]=QLabel()
            self.labels[key].setMinimumWidth(50)
            grid.addWidget(QLabel(name),row,0)
            grid.addWidget(slider,row,1)
            grid.addWidget(self.labels[key],row,2)
        for row,(key,name) in enumerate((('dynamic','Динамические блики'),('hover','Анимация наведения'),
                                         ('press','Анимация нажатия')),9):
            check=QCheckBox(name)
            check.toggled.connect(lambda value,k=key:self.change(k,value))
            self.controls[key]=check
            grid.addWidget(check,row,0,1,3)
        reset=QPushButton('По умолчанию')
        reset.setAutoDefault(False)
        reset.setToolTip('Сбросить фон и эффекты только выбранной темы')
        reset.clicked.connect(self.reset)
        grid.addWidget(reset,12,0,1,3)
        grid.setRowStretch(13,1)

    def select(self,theme):
        self.theme=theme if theme in self.data else None
        self.setVisible(bool(self.theme))
        self.preview.setVisible(bool(self.theme))
        if self.theme:
            self.preview.dark=theme.endswith('dark')
            color='#ffffff' if self.preview.dark else '#172652'
            self.preview.title.setStyleSheet(f'font-size:18pt;font-weight:600;color:{color};')
            fill='rgba(180,202,255,42)' if self.preview.dark else 'rgba(255,255,255,165)'
            self.preview.sample.setStyleSheet(f'color:{color}; background:{fill}; border-radius:18px; border:1px solid rgba(255,255,255,145);')
            self.refresh()

    def apply_profile(self,index):
        name=self.profile.itemText(index)
        if name in PROFILES:
            self.data[self.theme].update({k:v for k,v in PROFILES[name].items() if k not in ('background','image')})
        self.refresh()

    def reset(self):
        self.data[self.theme]=DEFAULT.copy()
        self.refresh()

    def change_background(self,index):
        name=BACKGROUNDS[index]
        image=''
        if name==BACKGROUNDS[-1]:
            filename,_=QFileDialog.getOpenFileName(self,'Выберите фон','','Изображения (*.png *.jpg *.jpeg)')
            if not filename:
                self.refresh()
                return
            try:
                image=encode_image(filename)
            except ValueError as exc:
                QMessageBox.warning(self,'Фон',str(exc))
                self.refresh()
                return
        self.data[self.theme].update(background=name,image=image)
        self.refresh()

    def change(self,key,value):
        self.data[self.theme][key]=value
        self.refresh()

    def refresh(self):
        cfg=self.data[self.theme]
        for key,ctrl in self.controls.items():
            with QSignalBlocker(ctrl):
                value=cfg[key]
                if key in self.labels:
                    ctrl.setValue(value)
                    self.labels[key].setText(f'{value/10:.1f}×'.replace('.',',') if key=='speed' else f'{value}%')
                else:
                    ctrl.setChecked(value)
        self.controls['shine'].setEnabled(cfg['dynamic'])
        self.controls['saturation'].setEnabled(cfg['background']!='Graphite')
        self.bg.setCurrentText(cfg['background'])
        self.profile.setCurrentText(next((name for name,profile in PROFILES.items()
            if all(cfg[k]==v for k,v in profile.items() if k not in ('background','image'))),'Пользовательский'))
        self.preview.effects=cfg
        self.preview.update()
        self.preview.sample.update()
