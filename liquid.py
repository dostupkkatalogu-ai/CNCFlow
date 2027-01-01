"""Оформление Qt Widgets. Фон заранее отрисован из paper() в glass/glass.frag."""
from math import exp
from pathlib import Path
from functools import lru_cache
from window_frame import RoundedDialog
from glass_options import DEFAULT, decode_image

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, QElapsedTimer
from PySide6.QtGui import (QColor, QLinearGradient, QPainter, QImage,
                           QPainterPath, QPen, QPixmap, QPixmapCache, QRadialGradient)
from PySide6.QtWidgets import QDialog, QMessageBox, QPushButton, QStyle, QStyleOptionButton


def wallpaper():
    key = 'CNCFlow.wallpaper'
    image = QPixmapCache.find(key)
    if image is None:
        image = QPixmap(str(Path(__file__).with_name('liquid.png')))
        QPixmapCache.insert(key, image)
    return image


@lru_cache(maxsize=3)
def background(name, encoded, saturation, blur):
    if name=='Classic' and saturation==100 and not blur:
        return wallpaper()
    if name=='Свой фон':
        image=QPixmap.fromImage(decode_image(encoded))
    else:
        image=wallpaper().scaledToWidth(1280,Qt.SmoothTransformation)
        colors={
            'Ocean':('#00205e','#008de0','#23e3dc'),
            'Aurora':('#13205e','#1eeaa0','#9c4de8'),
            'Magma':('#751042','#ff4329','#ffbf40'),
            'Graphite':('#121621','#424b60','#959dab'),
        }
        if name in colors:
            gradient=QLinearGradient(0,image.height(),image.width(),0)
            for stop,color in zip((0,.5,1),colors[name]):
                gradient.setColorAt(stop,QColor(color))
            p=QPainter(image)
            p.setOpacity(.78)
            p.fillRect(image.rect(),gradient)
            p.end()
    if name=='Graphite':
        saturation=0
    if saturation<100:
        grey=image.toImage().convertToFormat(QImage.Format_Grayscale8)
        p=QPainter(image)
        p.setOpacity(1-saturation/100)
        p.drawImage(0,0,grey)
        p.end()
    if blur:
        image=image.scaledToWidth(max(16,image.width()//(1+blur)),Qt.SmoothTransformation)
    return image


def options(root):
    return getattr(root,'effects',DEFAULT)


def lens(p, box, radius, root, origin, depth, power, cfg):
    """Рисуем узкие кольца с растущим к краю смещением выборки фона."""
    if not cfg['refraction']:
        return
    image=background(cfg['background'],cfg['image'],cfg['saturation'],0)
    sx, sy = image.width()/root.width(), image.height()/root.height()
    p.save()
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    outer = QPainterPath()
    outer.addRoundedRect(box, radius, radius)
    for i in range(depth):
        weight = (1-i/depth)**2
        k = i+1
        inner = QPainterPath()
        inner.addRoundedRect(box.adjusted(k,k,-k,-k), radius-k, radius-k)
        p.setClipPath(outer.subtracted(inner))
        shift = min(depth*2.7, min(box.width(),box.height())*.37)*weight*cfg['refraction']/50
        shift = min(shift,min(box.width(),box.height())*.48)
        src = box.translated(origin).adjusted(shift,shift,-shift,-shift)
        p.setOpacity(power*weight)
        p.drawPixmap(box, image, QRectF(src.x()*sx,src.y()*sy,src.width()*sx,src.height()*sy))
        outer = inner
    p.restore()


def surface(widget, dark, cfg=None, preview=False):
    if cfg is None:
        cfg=options(widget.window())
    p = QPainter(widget)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    area = QRectF(widget.rect())
    image=background(cfg['background'],cfg['image'],cfg['saturation'],0)
    root = widget.topLevelWidget()
    flush = getattr(root, 'frameless', False) and (preview or widget is root or widget.objectName() == 'page')
    if not flush:
        p.drawPixmap(area, image, QRectF(image.rect()))
        if dark:
            p.fillRect(area, QColor(9, 10, 52, 126))
    radius = root.corner_radius if flush else 24
    box = area if flush else area.adjusted(8, 8, -8, -8)
    path = QPainterPath()
    if flush and not preview:
        # Скругление уже задаёт маска окна. Повторное сглаживание оставляет ореол.
        path.addRect(box)
    else:
        path.addRoundedRect(box, radius, radius)
        p.setClipPath(path)
    # Слегка увеличиваем рисунок за стеклом относительно внешней кромки.
    if cfg['blur']:
        image=background(cfg['background'],cfg['image'],cfg['saturation'],cfg['blur'])
    offset=cfg['refraction']/50
    p.drawPixmap(area.adjusted(-16*offset,-12*offset,16*offset,12*offset), image, QRectF(image.rect()))
    tint = QLinearGradient(box.topLeft(), box.bottomRight())
    if dark:
        tint.setColorAt(0, QColor(23, 18, 60, 184))
        tint.setColorAt(1, QColor(5, 16, 48, 203))
    else:
        tint.setColorAt(0, QColor(255, 249, 255, 201))
        tint.setColorAt(1, QColor(225, 246, 255, 192))
    for stop,color in tint.stops():
        color.setAlpha(min(255,round(color.alpha()+(50-cfg['transparency'])*.65)))
        tint.setColorAt(stop,color)
    p.fillPath(path, tint)
    if not flush:
        lens(p, box, radius, widget, QPointF(), 9, .65, cfg)
        edge = QLinearGradient(box.topLeft(), box.bottomRight())
        for stop, alpha in ((0,245),(.28,65),(.61,175),(.8,35),(1,235)):
            edge.setColorAt(stop, QColor(255,255,255,alpha))
        p.setPen(QPen(edge, 1+cfg['volume']*.04))
        p.drawPath(path)
    p.end()


class GlassSurface(RoundedDialog):
    @property
    def dark(self):
        return self.parentWidget().dark

    @property
    def effects(self):
        return options(self.parentWidget())

    @property
    def liquid(self):
        return self.parentWidget().liquid

    def paintEvent(self, event):
        super().paintEvent(event)
        owner = self.parentWidget()
        if getattr(owner, 'liquid', False):
            surface(self, owner.dark)


class GlassDialog(GlassSurface, QDialog):
    pass


class Message(GlassSurface, QMessageBox):
    pass


class GlassButton(QPushButton):
    """Локальный блик. В покое нет таймера и перерисовки окна."""
    def __init__(self, *args):
        super().__init__(*args)
        self.setMouseTracking(True)
        self.glow = self.press = 0.
        self.point = self.target = QPointF()
        self.timer = None
        self.pressed.connect(self.wake)
        self.released.connect(self.release_glass)

    def effect_root(self):
        return getattr(self,'preview',None) or self.window()

    def release_glass(self):
        if getattr(self.effect_root(), 'liquid', False) and options(self.effect_root())['press']:
            # Даже короткий щелчок между кадрами даёт видимый отклик.
            self.press = max(.4, self.press)
            self.wake()

    def wake(self):
        root=self.effect_root()
        if not getattr(root, 'liquid', False):
            return
        cfg=options(root)
        if not any(cfg[k] for k in ('press','hover','dynamic')):
            return
        if self.timer is None:
            self.clock = QElapsedTimer()
            self.timer = QTimer(self, interval=16, timerType=Qt.PreciseTimer)
            self.timer.timeout.connect(self.step)
        if not self.timer.isActive():
            self.clock.start()
            self.timer.start()

    def step(self):
        cfg=options(self.effect_root())
        dt = max(1, self.clock.restart())*cfg['speed']/10
        moving = False

        def approach(value, target, duration):
            nonlocal moving
            if abs(target-value) < .003:
                return target
            moving = True
            return target + (value-target)*exp(-dt/duration)

        self.glow = approach(self.glow, float(self.underMouse()), 81)
        self.press = approach(self.press, float(self.isDown() and cfg['press']), 42 if self.isDown() else 85)
        self.point = QPointF(approach(self.point.x(), self.target.x(), 60),
                             approach(self.point.y(), self.target.y(), 60))
        if not moving or not self.isVisible():
            self.timer.stop()
        self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.target = event.position()
        if not self.glow:
            self.point = self.target
        self.wake()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.wake()

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if not options(self.effect_root())['dynamic']:
            return
        self.target = event.position()
        self.wake()

    def paintEvent(self, event):
        root=self.effect_root()
        if not getattr(root, 'liquid', False) or not self.isEnabled() or self.isChecked():
            return super().paintEvent(event)
        cfg=options(root)
        glow=self.glow if cfg['hover'] else 0.
        press=self.press if cfg['press'] else 0.
        p = QPainter(self)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.state &= ~(QStyle.State_MouseOver | QStyle.State_Sunken)
        center = QRectF(self.rect()).center()
        p.translate(center)
        p.scale(1-.024*press, 1-.065*press)
        p.translate(-center)
        arrow = self.property('round_arrow')
        if not arrow:
            self.style().drawControl(QStyle.CE_PushButton, option, p, self)
        p.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        radius = min(18, box.height()/2, box.width()/2)
        if self.property('calendar_day'):
            radius = min(radius, 10)
        path = QPainterPath()
        if arrow:
            # Один круг внутри прежней области нажатия, без прямоугольной рамки Qt.
            box = QRectF(0, 0, 2*radius, 2*radius)
            box.moveCenter(center)
            path.addEllipse(box)
            p.fillPath(path, QColor(255,255,255,42 if root.dark else 150))
        else:
            path.addRoundedRect(box, radius, radius)
        p.setClipPath(path)
        if min(box.height(),box.width()) > 25:
            origin = QPointF(self.mapTo(root, self.rect().topLeft()))
            lens(p, box, radius, root, origin, 6, .59+.12*glow-.21*press,cfg)
        volume = QLinearGradient(box.topLeft(), box.bottomLeft())
        volume.setColorAt(0, QColor(255,255,255,94))
        volume.setColorAt(.19, QColor(255,255,255,20))
        volume.setColorAt(.51, QColor(255,255,255,int(17*glow)))
        volume.setColorAt(.87, QColor(10,22,82,34))
        volume.setColorAt(1, QColor(213,247,255,68))
        for stop,color in volume.stops():
            color.setAlpha(round(color.alpha()*cfg['volume']/50))
            volume.setColorAt(stop,color)
        p.fillPath(path, volume)
        if self.glow and cfg['dynamic'] and cfg['shine']:
            intensity=self.glow*cfg['shine']/50
            point = self.point
            light = QRadialGradient(point, 85)
            light.setColorAt(0, QColor(255, 255, 255, int(31*intensity)))
            light.setColorAt(1, QColor(255, 255, 255, 0))
            p.fillPath(path, light)
            glint = QRadialGradient(QPointF(point.x(), box.top()), 56)
            glint.setColorAt(0, QColor(255, 255, 255, int(125*intensity)))
            glint.setColorAt(1, QColor(255, 255, 255, 0))
            p.setPen(QPen(glint, 4))
            p.drawPath(path)
        rim = QLinearGradient(box.topLeft(), box.bottomLeft())
        rim.setColorAt(0, QColor(255, 255, 255, 210))
        rim.setColorAt(.5, QColor(255, 255, 255, 30))
        rim.setColorAt(1, QColor(255, 255, 255, 110))
        if arrow:
            p.setClipping(False)
            ink = QColor('#ffffff' if root.dark else '#173568')
            rim.setColorAt(.5, QColor(126,160,230,155))
            p.setPen(QPen(ink, 1.8) if self.hasFocus() else QPen(rim, 1))
            p.drawPath(path)
            p.translate(center)
            p.setPen(QPen(ink, 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            chevron = QPainterPath(QPointF(-4,-2))
            chevron.lineTo(0,2)
            chevron.lineTo(4,-2)
            p.drawPath(chevron)
        else:
            p.setPen(QPen(rim, 2))
            p.drawPath(path)
        p.end()


def stylesheet(dark):
    field, panel, alt, muted, accent = (
        ('rgba(11,19,53,172)', '#172142', '#212e56', '#e1eaff', '#a8e9ff')
        if dark else
        ('rgba(255,255,255,196)', '#f8faff', '#e9efff', '#30436a', '#1555bc'))
    top, bottom, hover, pressed = (
        ('rgba(224,237,255,65)', 'rgba(107,121,227,54)', '#485e9b', '#243564')
        if dark else
        ('rgba(255,255,255,230)', 'rgba(225,237,255,144)', '#ffffff', '#b9d1ff'))
    return f"""
        QLabel[muted="true"] {{ color:{muted}; }}
        QPushButton, QFrame[card="true"] {{
            background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 {top},stop:1 {bottom});
            border:1px solid rgba(255,255,255,135); border-bottom-color:rgba(107,140,225,172);
        }}
        QPushButton:hover {{background:{hover};}}
        QPushButton:pressed {{background:{pressed};}}
        QPushButton:focus {{border-color:{accent};}}
        QPushButton[primary="true"] {{background:#2459d7;color:white;}}
        QPushButton[primary="true"]:hover {{background:#1947bf;color:white;}}
        QPushButton[primary="true"]:pressed {{background:#123588;color:white;}}
        QPushButton:disabled {{background:{alt};color:{muted};}}
        QLineEdit,QComboBox,QTextEdit,QDateEdit {{background:{field};border-radius:12px;}}
        QComboBox QLineEdit {{background:transparent;}}
        QTableWidget,QListWidget,QMenu,QTabWidget::pane {{background:{panel};alternate-background-color:{alt};}}
        QHeaderView::section,QTabBar::tab {{background:{alt};}}
        QTabBar::tab:selected {{background:{panel};border-bottom:2px solid {accent};}}
        QProgressBar::chunk {{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #806aff,stop:1 #17bce6);}}
    """
