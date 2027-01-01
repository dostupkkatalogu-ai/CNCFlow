"""Автономный макет. Не открывает отчёты и не использует настройки CNC Flow."""
import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QColor, QFont, QIcon, QPainter, QPainterPath,
                           QPen, QSurfaceFormat, QVector2D, QVector4D)
from PySide6.QtOpenGL import QOpenGLShader, QOpenGLShaderProgram, QOpenGLVertexArrayObject
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import QApplication, QMessageBox

HERE = Path(__file__).resolve().parent
VERTEX = """#version 330 core
void main(){
    vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);
    gl_Position=vec4(p*2.-1.,0.,1.);
}"""
PAGES = {
    'home': ('CNC Flow', 'Создать новый отчёт', 'Открыть отчёт'),
    'create': ('Новый отчёт', 'Создать образец', 'Назад'),
    'open': ('Открыть отчёт', 'Январь 2027.cncr', 'Назад'),
    'sample': ('Январь 2027', 'На главную', 'Назад'),
    'settings': ('Настройки', 'Преломление', 'Назад'),
}


class Preview(QOpenGLWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('CNC Flow  ·  Liquid Glass  ·  Демонстрация')
        self.setWindowIcon(QIcon(str(HERE.parent / 'app.ico')))
        self.setMinimumSize(480, 600)
        self.resize(1100, 720)
        self.setMouseTracking(True)
        self.page = self.previous = 'home'
        self.night = self.dark = 0.
        self.strength = 1.
        self.pointer = QPointF(100, 100)
        self.active = self.down = self.focus = -1
        self.hover = [0.]*4
        self.press = [0.]*4
        self.timer = QTimer(self, interval=16)
        self.timer.timeout.connect(self.animate)

    def initializeGL(self):
        self.program = QOpenGLShaderProgram(self)
        for kind, source in ((QOpenGLShader.Vertex, VERTEX),
                             (QOpenGLShader.Fragment, (HERE/'glass.frag').read_text('utf8'))):
            if not self.program.addShaderFromSourceCode(kind, source):
                raise RuntimeError(self.program.log())
        if not self.program.link():
            raise RuntimeError(self.program.log())
        self.vao = QOpenGLVertexArrayObject(self)
        self.vao.create()

    def boxes(self):
        x, y = self.width()/2, self.height()/2
        return [QRectF(x-175, y+offset-29, 350, 58) for offset in (10, 86)] + [
            QRectF(self.width()-76, 24, 50, 50), QRectF(x+133, y+146, 42, 42)]

    def paintGL(self):
        x, y = self.width()/2, self.height()/2
        panel = QRectF(x-216, y-216, 432, 432)
        boxes = self.boxes()
        gl = self.context().functions()
        gl.glDisable(0x0BE2)  # GL_BLEND
        self.vao.bind()
        self.program.bind()
        def uniform(name,value):
            location=self.program.uniformLocation(name)
            if isinstance(value,float):
                gl.glUniform1f(location,value)
            else:
                self.program.setUniformValue(location,value)
        uniform('size', QVector2D(self.width(), self.height()))
        uniform('scale', float(self.devicePixelRatioF()))
        uniform('cursor', QVector2D(self.pointer))
        uniform('night', self.night)
        uniform('strength', self.strength)
        uniform('hover', QVector4D(*self.hover))
        for i, box in enumerate(boxes):
            amount = .02*self.press[i]-.006*self.hover[i]
            dx, dy = box.width()*amount, box.height()*amount
            box.adjust(dx, dy, -dx, -dy)
        for key, box in zip(('panel','first','second','theme','gear'), [panel]+boxes):
            uniform(key, QVector4D(box.center().x(), box.center().y(),
                                   box.width()/2, box.height()/2))
        gl.glDrawArrays(4, 0, 3)
        self.program.release()
        self.vao.release()
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing)
            self.overlay(painter, x, y, boxes)
        finally:
            painter.end()

    def overlay(self, p, x, y, boxes):
        def text(box, value, pixels, color='white', weight=QFont.DemiBold):
            font = QFont('Segoe UI')
            font.setPixelSize(pixels)
            font.setWeight(weight)
            p.setFont(font)
            p.setPen(QColor(color))
            p.drawText(box, Qt.AlignCenter, value)

        title, a, b = PAGES[self.page]
        caption = {'home':'Демонстрационный режим', 'create':'Январь 2027   ·   160 ч',
                   'open':'Пример без доступа к файлам', 'sample':'Отработано 16 ч   ·   Осталось 144 ч',
                   'settings':'Эффекты стекла'}[self.page]
        if self.page == 'settings':
            a += '   ·   ' + ('Вкл' if self.strength else 'Выкл')
        self.windowIcon().paint(p, QRectF(x-32, y-190, 64, 64).toRect())
        text(QRectF(x-200,y-127,400,60), title, 44 if self.page=='home' else 34)
        text(QRectF(x-200,y-68,400,26), caption, 16, 'white', QFont.Normal)
        for i, value in enumerate((a,b)):
            color = '#14285b' if i==0 else 'white'
            target = boxes[i]
            if self.page=='home':
                self.icon(p, target.center()+QPointF(-105,0), 'plus' if not i else 'folder', color)
                target=target.translated(12,0)
            text(target,value,18,color)
        self.icon(p,boxes[2].center(),'sun' if self.dark else 'moon','white')
        self.icon(p,boxes[3].center(),'gear','white')
        self.icon(p,QPointF(x-159,y+167),'folder','white')
        text(QRectF(x-147,y+151,247,32),'Производственные отчёты',16,'white',QFont.Normal)
        if self.focus>=0:
            p.setPen(QPen(Qt.white,2))
            p.drawRoundedRect(boxes[self.focus].adjusted(-4,-4,4,4),34,34)

    @staticmethod
    def icon(p, center, name, color):
        p.save()
        p.translate(center)
        p.setPen(QPen(QColor(color),1.9,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
        if name=='plus':
            p.drawLine(-8,0,8,0)
            p.drawLine(0,-8,0,8)
        elif name=='folder':
            path=QPainterPath(QPointF(-10,6))
            for pt in [(-10,-8),(-3,-8),(0,-5),(10,-5),(10,7),(-10,7),(-10,6)]:
                path.lineTo(*pt)
            p.drawPath(path)
            p.drawLine(-10,-2,10,-2)
        elif name=='moon':
            path=QPainterPath(QPointF(-2,-10))
            path.cubicTo(-16,-6,-9,16,5,9)
            path.lineTo(10,4)
            path.cubicTo(2,7,-5,-2,-2,-10)
            p.drawPath(path)
        else:
            r=7.6 if name=='gear' else 5
            p.drawEllipse(QPointF(),r,r)
            if name=='gear':
                p.drawEllipse(QPointF(),2.8,2.8)
            for _ in range(8):
                p.drawLine(0,7 if name=='gear' else 8,0,10)
                p.rotate(45)
        p.restore()

    def hit(self, point):
        return next((i for i,b in enumerate(self.boxes()) if b.contains(point)), -1)

    def mouseMoveEvent(self, e):
        self.pointer=e.position()
        self.active=self.hit(self.pointer)
        self.setCursor(Qt.PointingHandCursor if self.active>=0 else Qt.ArrowCursor)
        if not self.timer.isActive():
            self.timer.start()
        self.update()

    def leaveEvent(self, e):
        self.active=-1
        self.timer.start()

    def mousePressEvent(self, e):
        if e.button()==Qt.LeftButton:
            self.focus=-1
            self.down=self.hit(e.position())
            self.timer.start()

    def mouseReleaseEvent(self, e):
        if e.button()==Qt.LeftButton:
            i,self.down=self.down,-1
            if i>=0 and i==self.hit(e.position()):
                self.choose(i)
            self.timer.start()

    def choose(self,i):
        if i==2:
            self.dark=1.-self.dark
        elif i==3:
            self.page='settings' if self.page!='settings' else 'home'
        elif self.page=='home':
            self.page=('create','open')[i]
        elif i==1:
            self.page=self.previous if self.page=='sample' else 'home'
        elif self.page=='settings':
            self.strength=1.-self.strength
        elif self.page=='sample':
            self.page='home'
        else:
            self.previous,self.page=self.page,'sample'
        self.timer.start()
        self.update()

    def keyPressEvent(self,e):
        if e.key()==Qt.Key_Escape:
            self.page='home'
        elif e.key() in (Qt.Key_Tab,Qt.Key_Backtab):
            self.focus=(self.focus+(1 if e.key()==Qt.Key_Tab else -1))%4
        elif e.key() in (Qt.Key_Return,Qt.Key_Space) and self.focus>=0:
            self.choose(self.focus)
        else:
            return super().keyPressEvent(e)
        self.update()

    def animate(self):
        def ease(value,target):
            return float(target) if abs(target-value)<.005 else value+.23*(target-value)
        self.night=ease(self.night,self.dark)
        for i in range(4):
            self.hover[i]=ease(self.hover[i],i==self.active)
            self.press[i]=ease(self.press[i],i==self.down)
        if self.night==self.dark and all(v in (0.,1.) for v in self.hover+self.press):
            self.timer.stop()
        self.update()


if __name__=='__main__':
    fmt=QSurfaceFormat()
    fmt.setVersion(3,3)
    fmt.setProfile(QSurfaceFormat.CoreProfile)
    QSurfaceFormat.setDefaultFormat(fmt)
    app=QApplication(sys.argv)
    window=Preview()
    window.show()
    if not window.isValid():
        QMessageBox.warning(None,'CNC Flow','Для демонстрации требуется OpenGL 3.3.')
        sys.exit(1)
    sys.exit(app.exec())
