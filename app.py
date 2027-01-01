"""CNC Flow — desktop UI."""
import ctypes
import os
import sqlite3
import subprocess
import sys
import datetime
import json
from pathlib import Path
from decimal import Decimal
from PySide6.QtCore import Qt, QSettings, QRegularExpression, QLocale, QTranslator, QLibraryInfo, QSize, QTimer, QEvent, QPointF, QDate
from PySide6.QtGui import QIcon, QMouseEvent, QKeySequence, QShortcut, QRegularExpressionValidator, QFontMetrics, QDesktopServices, QPainter, QColor, QLinearGradient, QRadialGradient, QImage, QPixmap, QTextCursor
from PySide6.QtCore import QUrl, QRectF
from PySide6.QtGui import QPainterPath, QRegion
from PySide6.QtWidgets import *
from core import Report, PEOPLE, MONTHS, MACHINES, MAX_QUANTITY, TimeLimitError, hours, fmt, key, stage
from app_version import VERSION
from technical_log import record_error, technical_log
from report_tables import AdaptiveTable, JournalTable
from ui_helpers import JournalPreferences, run_dialog
from export_1c import make_text, qr_pages, qr_matrix, write_txt
from schedules import load_schedules, monthly_plan, plan_total, parse_date, month_dates
from calendar_ui import CalendarUI
from recovery_ui import RecoveryUI
from recovery import BackupPathError
from window_frame import MainFrame
from liquid import GlassButton, GlassDialog, Message, stylesheet, surface
from glass_editor import GlassEditor, Preview
from glass_options import DEFAULT, load_options
from instance import SingleInstance
from calendar_core import date_label
from presets import load_lists, save_lists, clean_phrase, phrase_key, read_portable, write_portable, contains, append_template, remove_template
BASE = Path(getattr(sys, '_MEIPASS', Path(__file__).parent))
TITLE = 'CNC Flow'
STAGE_RX = r'[0-9]+(?:\.[0-9]+)*'
HOURS_RX = r'[0-9]*(?:[.,][0-9]{0,4})?'
QUANTITY_RX = r'[0-9]{0,8}'

PROGRESS_SCALE = 10_000  # 100% in hundredths of a percent
LAYOUT_DELAY_MS = 250
TEMPLATE_LIST_WIDTH = 310
TEMPLATE_MAX_HEIGHT = 310
TEMPLATE_MIN_HEIGHT = 46
TEMPLATE_ROW_HEIGHT = 36
TEMPLATE_PADDING = 12

THEMES = {
    'fluent_dark': 'Fluent — тёмная',
    'fluent_light': 'Fluent — светлая',
    'glass_dark': 'Стекло — тёмная',
    'glass_light': 'Стекло — светлая',
    'liquid_dark': 'Liquid Glass — тёмная',
    'liquid_light': 'Liquid Glass — светлая',
}

class Backdrop(QWidget):
    """Original ambient glass-style material, painted behind ordinary Qt widgets."""
    def __init__(self, window):
        super().__init__()
        self.window=window
        self.setObjectName('page')
    def paintEvent(self, event):
        if self.window.liquid:
            surface(self, self.window.dark, self.window.effects)
            return
        if not self.window.glass:
            super().paintEvent(event)
            return
        painter=QPainter(self)
        w,h=self.width(),self.height()
        dark=self.window.dark
        base=QLinearGradient(0,0,w,h)
        for stop,c in ([(0,'#142238'),(.53,'#263b53'),(1,'#122c37')] if dark else [(0,'#ecf5ff'),(.55,'#e1edf6'),(1,'#cfe7eb')]):
            base.setColorAt(stop,QColor(c))
        painter.fillRect(self.rect(),base)
        glows=(
            [(.83,.03,.77,'#477bb2',135),(.04,.92,.72,'#186b76',123),(.38,.22,.52,'#7584c1',46)]
            if dark else
            [(.87,.03,.76,'#85b9eb',140),(.02,.88,.68,'#85c9c6',123),(.40,.16,.50,'#ffffff',205)]
        )
        for x,y,r,color,alpha in glows:
            center=QPointF(x*w,y*h)
            glow=QRadialGradient(center,max(w,h)*r)
            c=QColor(color); c.setAlpha(alpha); glow.setColorAt(0,c)
            c.setAlpha(0); glow.setColorAt(1,c)
            painter.fillRect(self.rect(),glow)
        painter.end()

class ReportMonthCalendar(QCalendarWidget):
    """A date picker for one report. The QDateEdit above shows the full date."""
    def __init__(self, first, last):
        super().__init__()
        self.setDateRange(first, last)
        self.setNavigationBarVisible(False)
        self.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        self.setDateEditEnabled(False)
        self.setGridVisible(True)

    def showEvent(self, event):
        super().showEvent(event)
        # Qt can reserve an entire preceding week when the month starts on Monday.
        grid = self.findChild(QTableView)
        if grid is None:
            return
        dark = grid.palette().text().color().lightness() > 128
        header = self.headerTextFormat()
        header.setBackground(QColor('#334d65' if dark else '#e4effa'))
        header.setForeground(QColor('#f2f7ff' if dark else '#153654'))
        self.setHeaderTextFormat(header)
        for day in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday):
            weekend = self.weekdayTextFormat(day)
            weekend.setForeground(QColor('#ffaaaa' if dark else '#a52635'))
            self.setWeekdayTextFormat(day, weekend)
        model = grid.model()
        first = self.minimumDate()
        offset = (first.dayOfWeek() - self.firstDayOfWeek().value) % 7
        first_row = next((row for row in range(1, model.rowCount())
                          if str(model.index(row, offset).data()) == '1'), None)
        if first_row is not None:
            last_row = first_row + (offset + first.daysInMonth() - 1) // 7
            for row in range(1, model.rowCount()):
                grid.setRowHidden(row, not first_row <= row <= last_row)

    def paintCell(self, painter, rect, date):
        if self.minimumDate() <= date <= self.maximumDate():
            super().paintCell(painter, rect, date)


class TemplateList(QListWidget):
    """Native checkboxes plus click-anywhere selection; popup stays open."""
    def mousePressEvent(self,event):
        self.pressed_item=self.itemAt(event.position().toPoint())
        self.pressed_state=self.pressed_item.checkState() if self.pressed_item else None
        super().mousePressEvent(event)
    def mouseReleaseEvent(self,event):
        item=self.itemAt(event.position().toPoint())
        super().mouseReleaseEvent(event)
        if (item is not None and item is getattr(self,'pressed_item',None)
                and item.flags() & Qt.ItemFlag.ItemIsUserCheckable
                and item.checkState()==self.pressed_state):
            item.setCheckState(Qt.CheckState.Unchecked if item.checkState()==Qt.CheckState.Checked else Qt.CheckState.Checked)
        self.pressed_item=None

class Window(MainFrame,CalendarUI,RecoveryUI):
    def __init__(self):
        super().__init__()
        self._unconstrained_size = self.maximumSize()
        self.layout_timer = QTimer(self)
        self.layout_timer.setSingleShot(True)
        self.layout_timer.setInterval(LAYOUT_DELAY_MS)
        self.layout_timer.timeout.connect(self.remember_layout)
        self.setWindowTitle(TITLE)
        self.setWindowIcon(QIcon(str(BASE/'app.ico')))
        # Keep the legacy settings namespace to preserve existing user data.
        self.settings = QSettings('ProductionReport','ProductionReport')
        self.glass_options=load_options(self.settings.value('liquid_options'))
        self.templates=load_lists(self.settings.value('templates_v16'))
        self.schedules=load_schedules(self.settings.value('schedules_v17_public'))
        self.folder = Path(self.settings.value('folder', str(Path.home()/'Documents'/'Производственные отчёты')))
        old_dark = str(self.settings.value('dark','true')).lower() == 'true'
        self.appearance = str(self.settings.value('appearance_v12','glass_dark' if old_dark else 'glass_light'))
        if self.appearance not in THEMES: self.appearance='glass_dark'
        self.dark=self.appearance.endswith('dark')
        self.glass=self.appearance.startswith('glass')
        self.r = None
        self.journal_active = False
        self.selected_id = None
        self.init_frame()
        self.theme()
        self.home()
        self.shortcuts = []
        for shortcut, fn in [('Ctrl+Z', self.undo_report), ('Ctrl+S', self.save), ('Ctrl+Shift+S', self.export), ('Ctrl+F', lambda: self.search.setFocus())]:
            sc = QShortcut(QKeySequence(shortcut),self)
            sc.activated.connect(lambda action=fn: self.safe(action) if self.journal_active else None)
            self.shortcuts.append(sc)

    def theme(self):
        bg,fg,panel,alt,accent,muted,border,hover,sel = (
            '#202020','#f3f3f3','#2b2b2b','#303030','#60cdff','#a9a9a9','#505050','#393939','#294c63'
        ) if self.dark else (
            '#f3f3f3','#202020','#ffffff','#f1f5f8','#0067c0','#616161','#c9c9c9','#e8eef5','#d1e6fa'
        )
        style=f'''
            QWidget {{font: 11pt "Segoe UI"; color:{fg};}}
            QMainWindow,QDialog,QWidget#page,QWidget#entry,QScrollArea,QScrollArea > QWidget > QWidget {{background:{bg};}}
            QLabel[muted="true"] {{color:{muted};}}
            QLabel[heading="true"] {{font-size:20pt;font-weight:600;}}
            QFrame[card="true"] {{background:{panel};border:1px solid {border};border-radius:8px;}}
            QLineEdit,QComboBox,QTextEdit,QDateEdit {{background:{panel};border:1px solid {border};border-radius:5px;padding:5px 8px;min-height:23px;}}
            QLineEdit:focus,QComboBox:focus,QTextEdit:focus,QDateEdit:focus {{border:1px solid {accent};}}
            QLineEdit:disabled {{color:{muted};background:{alt};}}
            QComboBox {{padding-right:26px;}}
            QComboBox::drop-down,QDateEdit::drop-down {{subcontrol-origin:padding;subcontrol-position:top right;width:24px;border:0;background:transparent;}}
            QComboBox::down-arrow,QDateEdit::down-arrow {{image:url("{(BASE / ('chevron_dark.svg' if self.dark else 'chevron_light.svg')).as_posix()}");width:12px;height:12px;}}
            QComboBox QLineEdit {{border:0;background:transparent;padding:0;}}
            QComboBox QAbstractItemView {{background:{panel};color:{fg};selection-background-color:{sel};selection-color:{fg};padding:4px;}}
            QPushButton {{background:{panel};border:1px solid {border};border-radius:6px;padding:7px 12px;min-height:23px;}}
            QPushButton:hover {{background:{hover};border-color:{accent};}}
            QPushButton:pressed {{background:{alt};}}
            QPushButton[primary="true"] {{background:{accent};color:{"#10212a" if self.dark else "#ffffff"};font-weight:600;border-color:{accent};}}
            QPushButton:disabled {{color:{muted};background:{alt};border-color:{border};}}
            QTableWidget {{background:{panel};alternate-background-color:{alt};border:1px solid {border};border-radius:5px;gridline-color:{border};selection-background-color:{sel};selection-color:{fg};}}
            QTableWidget::item {{padding:5px;border:0;}}
            QTableWidget::item:selected {{background:{sel};color:{fg};border:0;}}
            QHeaderView::section {{background:{alt};padding:7px 6px;border:0;border-bottom:1px solid {border};border-right:1px solid {border};font-weight:600;}}
            QSplitter::handle {{background:{bg};width:9px;}}
            QScrollArea {{border:0;}}
            QScrollBar:vertical {{background:{bg};width:11px;margin:0;}}
            QScrollBar:horizontal {{background:{bg};height:11px;margin:0;}}
            QScrollBar::handle {{background:{border};border-radius:4px;min-width:24px;min-height:24px;}}
            QScrollBar::add-line,QScrollBar::sub-line {{width:0;height:0;}}
            QScrollBar::add-page,QScrollBar::sub-page {{background:transparent;}}
            QStatusBar {{background:{bg};color:{muted};}}
            QProgressBar {{border:0;background:{alt};border-radius:4px;height:8px;text-align:center;}}
            QProgressBar::chunk {{background:{accent};border-radius:4px;}}
        '''
        self.liquid=self.appearance.startswith('liquid_')
        self.effects=self.glass_options.get(self.appearance,DEFAULT)
        if self.glass or self.liquid:
            # Glass-inspired, independent visual language. Semi-transparent surfaces
            # over an app-local painted backdrop; no expensive desktop capture.
            if self.dark:
                bg,fg,panel,alt,accent,muted,border,hover,sel=('#23374b','#f4f8ff','#24384b','#2d4357','#87dbff','#c4d5e5','#5f7890','#395a73','#365d79')
                surface='qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 rgba(244,251,255,48),stop:0.11 rgba(225,243,255,33),stop:0.52 rgba(210,234,255,16),stop:1 rgba(151,213,242,28))'
                field='qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 rgba(9,24,40,143),stop:1 rgba(33,62,81,105))'
                primary='qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #b5ebff,stop:0.14 #8fd8fc,stop:0.64 #61b9e8,stop:1 #4696c5)'
                pressed='#31556e'; edge='#91b6d0'; primary_text='#102c43'
                dialog='qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #263d55,stop:1 #19333f)'
                focus='#a8e7ff'
            else:
                bg,fg,panel,alt,accent,muted,border,hover,sel=('#e3f0f7','#1c3246','#f3f8fc','#e4eef5','#1482bb','#426077','#a4bacc','#f2fbff','#c8e4f6')
                surface='qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 rgba(255,255,255,235),stop:0.13 rgba(255,255,255,185),stop:0.58 rgba(247,253,255,102),stop:1 rgba(182,220,239,130))'
                field='qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 rgba(255,255,255,220),stop:1 rgba(240,250,255,140))'
                primary='qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #a9e3fa,stop:0.20 #7fc9ee,stop:0.72 #55b3de,stop:1 #3191c8)'
                pressed='#c1e0f1'; edge='#fdfefe'; primary_text='#10334d'
                dialog='qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #f1f8ff,stop:1 #d6eaf0)'
                focus='#1685be'
            style+=f"""
                QWidget {{color:{fg};}}
                QMainWindow,QDialog,QMessageBox {{background:{dialog};}}
                QWidget#page,QWidget#entry,QScrollArea,QScrollArea > QWidget > QWidget {{background:transparent;}}
                QLabel[muted="true"] {{color:{muted};}}
                QFrame[card="true"] {{background:{surface};border:1px solid {edge};border-bottom-color:{border};border-radius:16px;}}
                QLineEdit,QComboBox,QTextEdit,QDateEdit {{background:{field};border:1px solid {border};border-top-color:{edge};border-radius:10px;padding:6px 10px;}}
                QComboBox {{padding-right:26px;}}
                QComboBox QLineEdit {{border:0;background:transparent;padding:0;}}
                QLineEdit:focus,QComboBox:focus,QTextEdit:focus,QDateEdit:focus {{border:1px solid {focus};}}
                QLineEdit:disabled {{background:{alt};color:{muted};}}
                QComboBox QAbstractItemView,QMenu {{background:{panel};color:{fg};selection-background-color:{sel};selection-color:{fg};border:1px solid {border};}}
                QPushButton {{background:{surface};border:1px solid {edge};border-right-color:{border};border-bottom-color:{border};border-radius:18px;padding:8px 13px;}}
                QPushButton:hover {{background:{hover};border-color:{focus};}}
                QPushButton:pressed {{background:{pressed};}}
                QPushButton:focus {{border-color:{focus};}}
                QPushButton[primary="true"] {{background:{primary};color:{primary_text};font-weight:600;border:1px solid {edge};border-bottom-color:{border};}}
                QPushButton[primary="true"]:hover {{background:{accent};}}
                QPushButton[primary="true"]:pressed {{background:{pressed};color:{fg};}}
                QPushButton:disabled {{background:{alt};color:{muted};border-color:{border};}}
                QTableWidget {{background:{panel};alternate-background-color:{alt};border:1px solid {border};border-radius:12px;selection-background-color:{sel};selection-color:{fg};}}
                QTableWidget::item:selected {{background:{sel};color:{fg};}}
                QHeaderView::section {{background:{alt};color:{fg};border:0;border-bottom:1px solid {border};border-right:1px solid {border};}}
                QSplitter::handle {{background:transparent;}}
                QScrollBar:vertical,QScrollBar:horizontal {{background:{panel};}}
                QScrollBar::handle {{background:{border};}}
                QStatusBar {{background:{bg};color:{muted};}}
                QProgressBar {{background:{alt};}}
                QProgressBar::chunk {{background:{primary};border-radius:4px;}}
            """
        style+=f'''
            QCalendarWidget QWidget {{background:{panel};color:{fg};}}
            QCalendarWidget QAbstractItemView {{background:{panel};color:{fg};selection-background-color:{sel};selection-color:{fg};}}
            QCalendarWidget QToolButton {{color:{fg};background:{alt};border-radius:4px;padding:4px;}}
            QCalendarWidget QSpinBox {{color:{fg};background:{panel};}}
            QDateEdit:disabled {{background:{alt};color:{muted};}}
            QListWidget,QMenu {{background:{panel};color:{fg};border:1px solid {border};border-radius:6px;}}
            QListWidget::item {{padding:8px 6px;}}
            QListWidget::item:selected {{background:{sel};color:{fg};}}
            QTabWidget::pane {{border:1px solid {border};border-radius:6px;}}
            QTabBar::tab {{background:{panel};color:{fg};padding:10px 15px;border:1px solid {border};border-top-left-radius:7px;border-top-right-radius:7px;}}
            QTabBar::tab:selected {{background:{sel};border-bottom-color:{accent};}}
            QPushButton[calendar_day="true"] {{padding:4px 3px;border-radius:10px;}}
            QPushButton[calendar_day="true"]:checked {{background:{sel};border:2px solid {accent};}}
        '''
        # Brand lettering shares the theme foreground and remains legible in light mode.
        brand_accent = '#86d8f7' if self.dark else '#006da4'
        style += f'''
            QLabel#brandCNC {{font-size:26pt;font-weight:600;color:{fg};}}
            QLabel#brandFlow {{font-size:26pt;font-weight:600;color:{brand_accent};}}
        '''
        if self.liquid:
            style+=stylesheet(self.dark)
        self.setStyleSheet(style)
        if self.centralWidget(): self.centralWidget().update()

    def safe(self, fn):
        try:
            return fn()
        except Exception as exc:
            record_error(exc)
            self.notice('Ошибка',str(exc),QMessageBox.Icon.Warning)
            if self.journal_active and isinstance(exc, TimeLimitError) and QApplication.activeModalWidget() is None:
                self.t.setFocus()
                self.t.selectAll()

    def notice(self, title, text, icon=QMessageBox.Icon.Information):
        box=Message(icon,title,text,QMessageBox.StandardButton.NoButton,self)
        box.addButton('Закрыть',QMessageBox.ButtonRole.AcceptRole)
        run_dialog(box)

    def confirm(self,title,text):
        box=Message(QMessageBox.Icon.Question,title,text,QMessageBox.StandardButton.NoButton,self)
        yes=box.addButton('Да',QMessageBox.ButtonRole.YesRole)
        no=box.addButton('Нет',QMessageBox.ButtonRole.NoRole)
        box.setDefaultButton(no); box.setEscapeButton(no)
        return run_dialog(box, lambda _: box.clickedButton() is yes)

    def button(self,text,fn,layout,primary=False):
        b=GlassButton(text)
        b.setProperty('primary',primary)
        b.clicked.connect(lambda: self.safe(fn))
        layout.addWidget(b)
        return b

    def label(self,text,muted=False,heading=False):
        a=QLabel(text); a.setProperty('muted',muted); a.setProperty('heading',heading); return a

    def edit(self,pattern=None,text=''):
        w=QLineEdit(text)
        if pattern:
            w.setValidator(QRegularExpressionValidator(QRegularExpression(pattern),w))
        return w

    def combo(self,items):
        w=QComboBox(); w.addItems(items)
        return w

    def arrow_button(self, title):
        button=GlassButton('▾')
        button.setFixedSize(27,25)
        button.setStyleSheet('padding:0px;min-height:0px;border-radius:7px;')
        button.setProperty('round_arrow',True)
        button.setToolTip(title)
        button.setAccessibleName(title)
        return button

    def picker(self, row, field, title):
        field.setStyleSheet("""
            QComboBox, QDateEdit {padding-right:8px;}
            QComboBox::drop-down {width:0px;border:none;}
            QDateEdit::drop-down {width:8px;border:none;background:transparent;}
            QComboBox::down-arrow, QDateEdit::down-arrow {image:none;width:0px;}
        """)
        button=self.arrow_button(title)
        button.setAutoDefault(False)
        row.setSpacing(6)
        row.addWidget(field,1)
        row.addWidget(button)
        def show():
            field.setFocus()
            if isinstance(field,QDateEdit):
                # У QDateEdit нет showPopup(). Передаём нажатие штатной области Qt.
                opt=QStyleOptionComboBox()
                opt.initFrom(field)
                rect=field.style().subControlRect(QStyle.CC_ComboBox,opt,QStyle.SC_ComboBoxArrow,field)
                point=QPointF(rect.center())
                for kind,buttons in ((QEvent.MouseButtonPress,Qt.LeftButton),(QEvent.MouseButtonRelease,Qt.NoButton)):
                    QApplication.sendEvent(field,QMouseEvent(kind,point,field.mapToGlobal(point),Qt.LeftButton,buttons,Qt.NoModifier))
            else:
                field.showPopup()
        button.clicked.connect(show)
        return button

    def default_work_date(self):
        start,end=self.r.month_bounds()
        return min(max(datetime.date.today(),start),end)

    def date_field(self,value=None):
        start,end=self.r.month_bounds()
        value=value or self.default_work_date()
        if isinstance(value,str):value=datetime.date.fromisoformat(value)
        qdate=lambda d: QDate(d.year,d.month,d.day)
        field=QDateEdit(qdate(value))
        field.setDateRange(qdate(start),qdate(end))
        field.setDisplayFormat('dd.MM.yyyy')
        field.setCalendarPopup(True)
        field.setKeyboardTracking(False)
        field.setCalendarWidget(ReportMonthCalendar(qdate(start), qdate(end)))
        return field

    @staticmethod
    def date_value(field):
        return field.date().toString('yyyy-MM-dd')

    def page(self,margin=22):
        w=Backdrop(self)
        l=QVBoxLayout(w); l.setContentsMargins(margin,margin,margin,margin); l.setSpacing(12)
        self.setCentralWidget(w)
        return l

    def card(self,layout):
        frame=QFrame(); frame.setProperty('card',True)
        l=QVBoxLayout(frame); l.setContentsMargins(15,15,15,15); l.setSpacing(10)
        layout.addWidget(frame); return l

    def center(self):
        screen=self.screen().availableGeometry()
        self.move(screen.center()-self.rect().center())

    def choose_folder(self):
        p=QFileDialog.getExistingDirectory(self,'Папка отчётов',str(self.folder))
        if p:
            self.folder=Path(p); self.settings.setValue('folder',p)
            self.update_folder_label()

    def update_folder_label(self):
        path=str(self.folder)
        width=self.width()-self.centralWidget().layout().contentsMargins().left()*2
        self.path_label.setText(self.path_label.fontMetrics().elidedText(
            path, Qt.TextElideMode.ElideMiddle, width))
        self.path_label.setToolTip(path)

    def open_settings(self):
        d=GlassDialog(self); d.setWindowTitle('Настройки'); d.resize(820,590)
        outer=QVBoxLayout(d); outer.setContentsMargins(18,18,18,18); outer.setSpacing(12)
        tabs=QTabWidget(); outer.addWidget(tabs,1)
        theme_page=QWidget(); columns=QHBoxLayout(theme_page)
        columns.setContentsMargins(16,16,16,16)
        columns.setSpacing(24)
        theme_layout=QVBoxLayout(); columns.addLayout(theme_layout,2)
        group=QButtonGroup(d); buttons={}
        for value,title in THEMES.items():
            b=QRadioButton(title); group.addButton(b); buttons[value]=b
            b.setChecked(value==self.appearance); theme_layout.addWidget(b)
        preview=Preview()
        frame_option=QCheckBox('Скруглённые окна без рамки Windows')
        frame_option.setObjectName('frameless')
        frame_option.setChecked(self.frameless)
        theme_layout.addWidget(frame_option)
        theme_layout.addWidget(preview)
        editor=GlassEditor(self.glass_options,preview,self.picker)
        columns.addWidget(editor,3)
        for key,button in buttons.items():
            button.toggled.connect(lambda checked,k=key:editor.select(k) if checked else None)
        editor.select(self.appearance)
        theme_layout.addStretch(); tabs.addTab(theme_page,'Оформление')
        lists={}
        def values(kind):return [lists[kind].item(i).text() for i in range(lists[kind].count())]
        def all_values():return {k:values(k) for k in lists}
        def edit_phrase(kind,existing=None):
            view=lists[kind]
            old=existing.text() if existing is not None else ''
            value,ok=QInputDialog.getText(d,'Шаблон','Текст шаблона:',QLineEdit.EchoMode.Normal,old)
            if not ok:return
            value=clean_phrase(value)
            if any(phrase_key(view.item(i).text())==phrase_key(value) and view.item(i) is not existing for i in range(view.count())):
                raise ValueError('Такой шаблон уже существует.')
            if existing is None:view.addItem(value);view.setCurrentRow(view.count()-1)
            else:existing.setText(value)
        def selected(kind):
            item=lists[kind].currentItem()
            if item is None:raise ValueError('Выберите шаблон.')
            return item
        def delete(kind):
            view=lists[kind]; item=selected(kind)
            if self.confirm('Удаление шаблона','Удалить «'+item.text()+'»?'):
                view.takeItem(view.row(item))
        for kind,title in [('setup','Для наладки'),('onec','Для 1С')]:
            page=QWidget(); lay=QVBoxLayout(page); lay.setContentsMargins(12,12,12,12)
            view=QListWidget();view.setWordWrap(True);view.addItems(self.templates[kind])
            lists[kind]=view;lay.addWidget(view,1)
            row=QHBoxLayout();lay.addLayout(row)
            self.button('Добавить',lambda k=kind:edit_phrase(k),row,True)
            self.button('Редактировать',lambda k=kind:edit_phrase(k,selected(k)),row)
            self.button('Удалить',lambda k=kind:delete(k),row)
            row.addStretch()
            view.itemDoubleClicked.connect(lambda item,k=kind:self.safe(lambda:edit_phrase(k,item)))
            tabs.addTab(page,title)
        schedule_draft=self.schedule_settings_tab(tabs)
        self.recovery_tab(tabs)
        def appearance():return next(k for k,b in buttons.items() if b.isChecked())
        def export_settings():
            if any(cfg['image'] for cfg in editor.data.values()) and not self.confirm(
                    'Экспорт настроек','В JSON попадут и собственные фоновые изображения. Продолжить?'):
                return
            name,_=QFileDialog.getSaveFileName(d,'Экспорт настроек','CNCFlow_settings.json','JSON (*.json)',options=QFileDialog.Option.DontConfirmOverwrite)
            if not name:return
            p=Path(name)
            if p.suffix.lower()!='.json':p=p.with_suffix('.json')
            if p.exists() and not self.confirm('Экспорт настроек','Заменить существующий файл?'):return
            write_portable(p,all_values(),appearance(),editor.data)
            self.notice('Готово','Настройки сохранены в JSON.')
        def import_settings():
            name,_=QFileDialog.getOpenFileName(d,'Импорт настроек','','JSON (*.json)')
            if not name:return
            data=read_portable(name)
            if not self.confirm('Импорт настроек','Заменить оба списка шаблонов и оформление данными из файла?'):return
            for kind,view in lists.items():view.clear();view.addItems(data['templates'][kind])
            buttons[data['appearance']].setChecked(True)
            if 'liquid' in data:
                editor.data=data['liquid']
                editor.select(data['appearance'])
            self.notice('Импорт настроек','Данные загружены. Нажмите «Сохранить», чтобы применить.')
        row=QHBoxLayout();outer.addLayout(row)
        self.button('Экспорт настроек',export_settings,row)
        self.button('Импорт настроек',import_settings,row)
        row.addStretch()
        self.button('Отмена',d.reject,row)
        self.button('Сохранить',d.accept,row,True)
        def read_settings(result):
            if result == QDialog.DialogCode.Accepted:
                return all_values(), appearance(), editor.data, frame_option.isChecked()

        chosen = run_dialog(d, read_settings)
        if chosen is None:
            return
        self.templates, theme, self.glass_options, frame_enabled = chosen
        self.set_frame(frame_enabled)
        self.settings.setValue('liquid_options',json.dumps(self.glass_options))
        self.schedules=schedule_draft
        self.settings.setValue('schedules_v17_public',json.dumps(self.schedules,ensure_ascii=False))
        self.settings.setValue('templates_v16',save_lists(self.templates))
        self.set_appearance(theme);self.settings.sync()

    def quick_templates(self,kind,field,anchor):
        menu=QMenu(anchor)
        action=QWidgetAction(menu)
        panel=QWidget();layout=QVBoxLayout(panel);layout.setContentsMargins(9,8,9,8)
        items=TemplateList();items.setWordWrap(True)
        items.setMinimumWidth(TEMPLATE_LIST_WIDTH)
        layout.addWidget(items)
        for phrase in self.templates[kind]:
            item=QListWidgetItem(phrase)
            item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if contains(field.toPlainText(),phrase) else Qt.CheckState.Unchecked)
            items.addItem(item)
        if not items.count():
            item=QListWidgetItem('Нет шаблонов. Добавьте их в настройках.')
            item.setFlags(Qt.ItemFlag.NoItemFlags);items.addItem(item)
        def change(item):
            phrase=item.text();old=field.toPlainText()
            value=append_template(old,phrase) if item.checkState()==Qt.CheckState.Checked else remove_template(old,phrase)
            if value!=old:
                cursor=field.textCursor();cursor.beginEditBlock();cursor.select(QTextCursor.SelectionType.Document)
                cursor.insertText(value);cursor.endEditBlock();field.setTextCursor(cursor)
            items.blockSignals(True);item.setCheckState(Qt.CheckState.Checked if contains(value,phrase) else Qt.CheckState.Unchecked);items.blockSignals(False)
            if self.journal_active:self.statusBar().showMessage('Шаблон добавлен' if item.checkState()==Qt.CheckState.Checked else 'Шаблон убран',2500)
        items.itemChanged.connect(change)
        height = sum(max(TEMPLATE_ROW_HEIGHT, items.sizeHintForRow(i)) for i in range(items.count()))
        items.setFixedHeight(min(TEMPLATE_MAX_HEIGHT, max(TEMPLATE_MIN_HEIGHT, height + TEMPLATE_PADDING)))
        action.setDefaultWidget(panel);menu.addAction(action)
        try:
            menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))
        finally:
            menu.deleteLater()

    def set_appearance(self, value):
        if value not in THEMES:return
        self.appearance=value; self.dark=value.endswith('dark'); self.glass=value.startswith('glass')
        self.settings.setValue('appearance_v12',value)
        self.settings.setValue('dark','true' if self.dark else 'false')
        self.theme()
        if self.journal_active:
            self.update_journal_minimum()
            self.defer_layout()

    def has_draft(self):
        if not self.journal_active:return False
        if any([self.s.text().strip(),self.t.text().strip(),self.e.toPlainText().strip(),self.ops.toPlainText().strip(),self.shift_manual.text().strip()]):return True
        if self.loaded is not None and (self.st.text(),self.name.currentText(),self.machine.currentIndex(),self.qty.text())==self.loaded:return False
        return bool(self.st.text().strip() or self.name.currentText().strip() or self.qty.text().strip())

    def discard_draft(self):
        return not self.has_draft() or self.confirm('Невнесённые данные','В полях ввода есть данные, не добавленные в отчёт. Продолжить без них?')

    def leave(self):
        if not self.discard_draft(): return
        self.remove_draft()
        self.home()

    def home(self):
        self.layout_timer.stop()
        self.remember_layout()
        self.journal_active=False
        if self.r: self.r.db.close(); self.r=None
        self.setMinimumSize(0,0); self.setMaximumSize(self._unconstrained_size)
        self.showNormal()
        self.statusBar().clearMessage()
        l=self.page(24)
        brand=QVBoxLayout(); brand.setSpacing(5); l.addLayout(brand)
        head=QHBoxLayout(); head.setSpacing(8); brand.addLayout(head)
        head.addStretch(1)
        icon=QLabel(); icon.setObjectName('brandIcon')
        icon.setPixmap(self.windowIcon().pixmap(QSize(56,56),self.devicePixelRatioF()))
        icon.setFixedSize(56,56); icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        head.addWidget(icon,0,Qt.AlignmentFlag.AlignVCenter)
        cnc=QLabel('CNC'); cnc.setObjectName('brandCNC')
        flow=QLabel('Flow'); flow.setObjectName('brandFlow')
        head.addWidget(cnc,0,Qt.AlignmentFlag.AlignVCenter)
        head.addWidget(flow,0,Qt.AlignmentFlag.AlignVCenter)
        head.addStretch(1)
        version=self.label('Версия '+VERSION,muted=True)
        version.setObjectName('brandVersion')
        version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand.addWidget(version)
        l.addSpacing(5)
        b=self.button('Создать новый отчёт',self.create,l,True); b.setMinimumHeight(47)
        b=self.button('Дополнить существующий отчёт',self.open,l); b.setMinimumHeight(47)
        l.addStretch()
        l.addWidget(self.label('Папка хранения отчётов',muted=True))
        self.path_label=self.label(''); l.addWidget(self.path_label)
        row=QHBoxLayout(); l.addLayout(row)
        self.button('Изменить папку',self.choose_folder,row)
        self.button('Настройки',self.open_settings,row)
        self.arrange_frame()
        self.setFixedSize(510,365); self.update_folder_label(); self.center()

    def form_dialog(self,title,width=440):
        d=GlassDialog(self); d.setWindowTitle(title); d.setMinimumWidth(width)
        l=QVBoxLayout(d); l.setContentsMargins(22,22,22,22); l.setSpacing(13)
        f=QFormLayout(); f.setHorizontalSpacing(18); f.setVerticalSpacing(12); f.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        l.addLayout(f); return d,l,f

    def create(self):
        d,l,f=self.form_dialog('Создание нового отчёта',520)
        today=datetime.date.today()
        person=self.combo(PEOPLE); month=self.combo(MONTHS); month.setCurrentIndex(today.month-1)
        year=self.edit(r'[0-9]{0,4}',str(today.year)); norm=self.edit(HOURS_RX)
        for label,w in [('ФИО',person),('Месяц',month),('Год',year),('Норма часов',norm)]: f.addRow(label,w)
        plan_info=self.label('',muted=True);plan_info.setWordWrap(True);l.addWidget(plan_info)
        vacations=[]
        view=QListWidget();view.setMaximumHeight(100);view.hide();l.addWidget(view)
        def period():
            y=int(year.text());m=month.currentIndex()+1
            if not 2000<=y<=2100:raise ValueError('Укажите четырёхзначный год.')
            days=month_dates(y,m);return days[0],days[-1]
        def update_norm():
            if len(year.text())!=4:return
            y=int(year.text())
            if not 2000<=y<=2100:return
            plan=monthly_plan(self.schedules,person.currentText(),y,month.currentIndex()+1)
            norm.setReadOnly(plan is not None)
            norm.setText(fmt(plan_total(plan)) if plan is not None else '')
            plan_info.setText('Норма задана индивидуальным графиком. Отсутствия учитываются отдельно.' if plan is not None else 'График на этот год не загружен. Укажите норму вручную.')
        person.currentIndexChanged.connect(update_norm);month.currentIndexChanged.connect(update_norm);year.textChanged.connect(update_norm)
        update_norm()
        def vacation_list():
            view.clear();view.addItems([date_label(a)+' — '+date_label(b) for a,b in vacations]);view.setVisible(bool(vacations))
        def vacation():
            first,last=period()
            def save(kind,a,b,h):
                s0,e0=parse_date(a),parse_date(b)
                if s0>last or e0<first:raise ValueError('Отпуск не пересекается с отчётным месяцем.')
                if any(a<=be and b>=as_ for as_,be in vacations):raise ValueError('Периоды отпуска пересекаются.')
                vacations.append((a,b));vacation_list()
            self.period_editor('vacation',first,save)
        def remove():
            i=view.currentRow()
            if i>=0:vacations.pop(i);vacation_list()
        vacrow=QHBoxLayout();l.addLayout(vacrow)
        self.button('Добавить отпуск',vacation,vacrow);self.button('Удалить период',remove,vacrow);vacrow.addStretch()
        error=self.label(''); error.setWordWrap(True); l.addWidget(error)
        def accept():
            try:
                first,last=period();y=first.year;m=first.month;n=hours(norm.text())
                plan=monthly_plan(self.schedules,person.currentText(),y,m)
                if plan is not None:
                    n=hours(fmt(plan_total(plan)))
                    if n<=0:raise ValueError('В графике нет смен на этот месяц. Проверьте годовой график в настройках.')
                if n<=0:raise ValueError('Норма должна быть больше нуля.')
                if any(parse_date(a)>last or parse_date(b)<first for a,b in vacations):
                    raise ValueError('Проверьте периоды отпуска: один из них не относится к выбранному месяцу.')
                self.folder.mkdir(parents=True,exist_ok=True)
                p=self.folder/f'{person.currentText()} - {month.currentText()} {y}.cncr'
                if p.exists():
                    if not self.confirm('Отчёт существует','Открыть существующий отчёт вместо создания нового? Введённые здесь периоды отпусков не будут добавлены.'):return
                    self.r=Report(p)
                else:
                    self.r = Report(p, (person.currentText(), m, y, str(n)),
                                    planned=plan, vacations=vacations)
                    self.notice('Отчёт создан',f'Отчёт успешно создан:\n{p}')
                d.accept()
            except Exception as exc:
                record_error(exc)
                error.setText(str(exc))
        self.button('Создать',accept,l,True).setDefault(True)
        if run_dialog(d)==QDialog.DialogCode.Accepted:self.journal()

    def open(self):
        self.folder.mkdir(parents=True,exist_ok=True)
        p,_=QFileDialog.getOpenFileName(self,'Дополнить отчёт',str(self.folder),'Рабочие отчёты (*.cncr)')
        if not p:
            return
        try:
            self.r = Report(p)
        except BackupPathError:
            source = Path(p)
            restored = self.restore_to_new_file(self, source, source.parent.parent, open_after=True)
            if not restored:
                return
            self.r = Report(restored)
        self.journal()

    def update_journal_minimum(self):
        # Явный минимум окна Qt имеет приоритет над требованиями компоновки.
        self.centralWidget().ensurePolished()
        header=self.table.horizontalHeader()
        for i in range(header.count()):
            self.table._floor[i]=max(self.table._floor[i],header.sectionSizeHint(i))
        self.table.schedule_fit()
        self.split.refresh()
        # До первого показа журнала подсказка размера главного окна ещё устарела.
        layout=self.centralWidget().layout()
        layout.invalidate()
        margins=layout.contentsMargins()
        # Запас на смену оформления до следующего расчёта размеров кнопок Qt.
        width=self.split.minimumSizeHint().width()+margins.left()+margins.right()+12
        self.setMinimumSize(layout.minimumSize().expandedTo(QSize(max(928,width),620)))

    def journal(self):
        try:
            self._open_journal()
        except Exception:
            # Не оставляем доступ к полям без черновика и механизма отмены.
            # leave() здесь удалил бы ранее сохранённый черновик.
            self.journal_active = False
            self.home()
            raise

    def _open_journal(self):
        prefs = JournalPreferences(self.settings)
        self.setMinimumSize(0,0); self.setMaximumSize(self._unconstrained_size)
        l=self.page(16)
        top=QHBoxLayout(); l.addLayout(top)
        self.nav=top
        self.nav_icon=QLabel()
        top.addWidget(self.nav_icon)
        home=self.button('Главная',self.leave,top); top.addStretch()
        self.home_button=home
        home.installEventFilter(self)
        self.button('Календарь',self.calendar_dialog,top); self.button('Выгрузка для 1С',self.export_1c,top); self.button('Выработка по РЦ',self.summary,top); self.norm_button=self.button('Норма часов',self.change_norm,top); self.button('Настройки',self.open_settings,top); top.addStretch()
        l.addWidget(self.label(f"{self.r.meta['person']}  ·  {MONTHS[self.r.meta['month']-1]} {self.r.meta['year']}",heading=True))
        stats=QHBoxLayout(); l.addLayout(stats)
        self.stat_values=[]
        for title in ['Норма','Отработано','Наладка','Осталось']:
            frame=QFrame(); frame.setProperty('card',True); lay=QVBoxLayout(frame); lay.setContentsMargins(12,9,12,9)
            lay.addWidget(self.label(title,muted=True))
            label=self.label('',heading=True); lay.addWidget(label); self.stat_values.append(label); stats.addWidget(frame,1)
        self.progress=QProgressBar(); self.progress.setRange(0,PROGRESS_SCALE); self.progress.setTextVisible(False); self.progress.setFixedHeight(7); l.addWidget(self.progress)
        self.split=QSplitter(Qt.Orientation.Horizontal)
        self.split.setChildrenCollapsible(False); l.addWidget(self.split,1)
        scroll=QScrollArea(); scroll.setWidgetResizable(True); left=QWidget(); left.setObjectName("entry"); f=QVBoxLayout(left); f.setContentsMargins(4,4,8,4); f.setSpacing(5)
        scroll.setWidget(left)
        left_panel=QWidget(); left_layout=QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0,0,0,0); left_layout.setSpacing(5)
        left_layout.addWidget(scroll,1); self.split.addWidget(left_panel)
        right=QWidget(); v=QVBoxLayout(right); v.setContentsMargins(2,4,0,4); v.setSpacing(8); self.split.addWidget(right)
        f.addWidget(self.label('Ввод данных',heading=True))
        date_row=QHBoxLayout(); f.addLayout(date_row)
        date_row.addWidget(self.label('Дата выполнения работ'))
        self.work_day=self.date_field()
        self.date_arrow=self.picker(date_row,self.work_day,'Открыть календарь')
        self.shift_date=self.date_value(self.work_day)
        self.shift_title=self.label('Продолжительность смены'); f.addWidget(self.shift_title)
        self.shift_controls=QWidget()
        shift_row=QHBoxLayout(self.shift_controls); shift_row.setSpacing(5)
        shift_row.setContentsMargins(0,0,0,0); f.addWidget(self.shift_controls)
        self.shift_regular=self.button('11,5 ч',lambda:self.apply_shift('11.5'),shift_row)
        self.shift_short=self.button('10,5 ч',lambda:self.apply_shift('10.5'),shift_row)
        self.shift_short.setToolTip('Только для предпраздничной сокращённой смены')
        self.shift_manual=self.edit(HOURS_RX); self.shift_manual.setPlaceholderText('Своя, ч')
        self.shift_manual.setToolTip('Без графика задайте смену перед первой записью. Отгул отмечайте в календаре.')
        self.shift_manual.setMinimumWidth(85); shift_row.addWidget(self.shift_manual,1)
        self.shift_apply=self.button('OK',lambda:self.apply_shift(self.shift_manual.text(), manual=True),shift_row)
        self.shift_apply.setEnabled(False)
        self.shift_manual.textChanged.connect(lambda text:self.shift_apply.setEnabled(bool(text.strip())))
        self.shift_manual.returnPressed.connect(lambda:self.safe(lambda:self.apply_shift(self.shift_manual.text(), manual=True)))
        self.shift_stats=self.label(''); self.shift_stats.setWordWrap(True); f.addWidget(self.shift_stats)
        self.shift_progress=QProgressBar(); self.shift_progress.setRange(0,PROGRESS_SCALE)
        self.shift_progress.setTextVisible(False); self.shift_progress.setFixedHeight(7); f.addWidget(self.shift_progress)
        self.work_day.dateChanged.connect(self.change_shift_date)
        self.st=self.edit(STAGE_RX); self.name=self.combo([]); self.name.setEditable(True); self.name.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.machine=self.combo(MACHINES)
        self.machine.setCurrentIndex(prefs.machine(self.machine.count()))
        self.qty=self.edit(QUANTITY_RX); self.s=self.edit(HOURS_RX); self.t=self.edit(HOURS_RX); self.e=QTextEdit(); self.ops=QTextEdit()
        for field in (self.e,self.ops):
            field.setMinimumHeight(68); field.setMaximumHeight(100); field.setTabChangesFocus(True)
        f.addWidget(self.label('№ этапа (ВТБХ-)')); f.addWidget(self.st)
        f.addWidget(self.label('Деталь'))
        parts_row=QHBoxLayout(); f.addLayout(parts_row)
        self.part_arrow=self.picker(parts_row,self.name,'Выбрать деталь')
        f.addWidget(self.label('Рабочий центр'))
        machines_row=QHBoxLayout(); f.addLayout(machines_row)
        self.machine_arrow=self.picker(machines_row,self.machine,'Выбрать рабочий центр')
        times=QHBoxLayout(); f.addLayout(times)
        for label,w in [('Наладка, ч',self.s),('Общее время, ч',self.t),('Деталей, шт.',self.qty)]:
            col=QVBoxLayout(); col.setSpacing(4); col.addWidget(self.label(label)); col.addWidget(w); times.addLayout(col,1)
        work_fields=QHBoxLayout(); work_fields.setSpacing(6); f.addLayout(work_fields)
        for kind,label,field in [('setup','Доп. работы для наладки',self.e),('onec','Работы для 1С',self.ops)]:
            col=QVBoxLayout(); col.setSpacing(4)
            head=QHBoxLayout();head.setSpacing(2); title=self.label(label);title.setWordWrap(True);head.addWidget(title,1)
            quick=self.arrow_button('Быстрый ввод шаблонов')
            quick.clicked.connect(lambda _,k=kind,f=field,b=quick:self.safe(lambda:self.quick_templates(k,f,b)))
            head.addWidget(quick);col.addLayout(head);col.addWidget(field);work_fields.addLayout(col,1)
        self.e.setToolTip('Только для месячного отчёта и Word.')
        self.ops.setToolTip('Только для выгрузки для 1С (QR-код и текст).')
        actions=QHBoxLayout(); actions.setContentsMargins(4,0,8,0); left_layout.addLayout(actions)
        self.addbtn=self.button('Внести данные',self.add,actions,True)
        self.button('Очистить поля',self.clear,actions)
        f.addStretch()
        # Calculate width from the actual control font, not a hard-coded machine abbreviation.
        required=max(QFontMetrics(self.machine.font()).horizontalAdvance(m) for m in MACHINES)+78
        left.setMinimumWidth(max(430,required)); left_panel.setMinimumWidth(max(442,required+12))
        self.split.setStretchFactor(0,0); self.split.setStretchFactor(1,1)
        self.search=QLineEdit(); self.search.setPlaceholderText('Поиск этапа или детали'); v.addWidget(self.search)
        self.table = JournalTable()
        self.table.setHorizontalHeaderLabels(['№ этапа','Деталь','Рабочий центр','Наладка, ч','Всего, ч','Шт.','Доп. работы'])
        self.table.setAlternatingRowColors(True); self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows); self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False); self.table.setWordWrap(True); self.table.verticalHeader().hide()
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        header=self.table.horizontalHeader()
        headers=[header.model().headerData(j,Qt.Orientation.Horizontal) for j in range(7)]
        fm=QFontMetrics(header.font()); floors=[fm.horizontalAdvance(str(x))+26 for x in headers]
        floors[0]=max(floors[0],185)
        defaults=[190,185,265,105,95,65,240]
        flexible = [1, 2, 6]
        widths, pinned = prefs.columns(self.table, defaults, flexible)
        self.table.configure(widths, flexible, pinned, floors)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        def header_menu(point):
            menu=QMenu(header); reset=menu.addAction('Сбросить ширину столбцов')
            try:
                if menu.exec(header.mapToGlobal(point)) is reset:
                    self.table.reset_widths(defaults); self.remember_layout()
            finally:
                menu.deleteLater()
        header.customContextMenuRequested.connect(header_menu)
        v.addWidget(self.table,1)
        self.table.cellDoubleClicked.connect(lambda *_:self.safe(self.load_selected))
        header.sectionResized.connect(lambda *_: self.defer_layout())
        row=QHBoxLayout(); v.addLayout(row)
        for text,fn in [('Дополнить',self.load_selected),('История',self.history),('Редактировать',self.edit_part),('Удалить',self.delete_part)]:
            self.button(text,fn,row)
        row.addStretch()
        bottom=QHBoxLayout(); l.addLayout(bottom)
        self.button('Отменить действие',self.undo_report,bottom).setToolTip('Ctrl+Z · Последнее изменение отчёта')
        bottom.addStretch()
        self.button('Сохранить',self.save,bottom)
        self.button('Сохранить и сформировать DOCX',self.export,bottom,True)
        self.st.textChanged.connect(self.suggest)
        self.name.currentTextChanged.connect(self.match)
        self.machine.currentIndexChanged.connect(self.match)
        self.search.textChanged.connect(self.table.filter_rows)
        self.machine.currentIndexChanged.connect(lambda i:self.settings.setValue(JournalPreferences.MACHINE,i))
        self.split.splitterMoved.connect(lambda *_:self.defer_layout())
        prefs.restore_splitter(self.split, [max(420,required+12),900])
        self.split.setHandleWidth(9)
        self.loaded=None
        self.journal_active=True
        self.arrange_frame()
        self.statusBar().showMessage(prefs.status(), 8000 if prefs.repaired else 0)
        self.refresh(); self.match()
        self.update_journal_minimum()
        # При перетаскивании за заголовок Windows восстанавливает эту геометрию.
        available=self.screen().availableGeometry()
        self.resize(min(1366,int(available.width()*.85)),min(900,int(available.height()*.85)))
        self.center()
        self.showMaximized(); self.table.schedule_fit(); self.st.setFocus()
        if self.r.take_migration_notice():
            self.notice('Обновление отчёта','В старом отчёте было одно поле работ. Его текст сохранён в обоих новых полях без изменений. Проверьте и разделите записи через «История» → «Редактировать». Резервная копия создана.')
        if self.r.inactive_overrides():
            self.notice('Работа по графику','Для части дат в старом отчёте сохранены ручные значения. Теперь применяется график. Часы работ сохранены. Проверьте календарь и оформите отсутствия при необходимости.')
        if self.r.plan() is None:
            plan=monthly_plan(self.schedules,self.r.meta['person'],self.r.meta['year'],self.r.meta['month'])
            if plan and self.confirm('График для существующего отчёта',f'Закрепить график на {fmt(plan_total(plan))} ч за этим отчётом? После этого менять смены вручную нельзя. Работы сохранятся. Если прежняя норма ({fmt(self.r.meta["norm"])} ч) отличается, перед выгрузкой в Word нажмите «Сверить норму».'):
                try:
                    self.r.backup()
                    self.r.attach_plan(plan)
                except (OSError, sqlite3.Error) as exc:
                    raise ValueError('Не удалось закрепить график. Проверьте доступ к отчёту '
                                     'и папке Backup, затем откройте отчёт заново.') from exc
                self.refresh()
        self.start_recovery()

    def defer_layout(self):
        if self.journal_active: self.layout_timer.start()

    def remember_layout(self):
        if self.journal_active:
            self.table.resizeRowsToContents()
            self.settings.setValue(JournalPreferences.WIDTHS,self.table._base)
            self.settings.setValue(JournalPreferences.PINNED,sorted(self.table._pinned))
            self.settings.setValue(JournalPreferences.SPLITTER,self.split.saveState())
            self.settings.sync()

    def suggest(self):
        current=self.name.currentText()
        st=key('ВТБХ-'+self.st.text().strip())
        self.name.blockSignals(True); self.name.clear()
        self.name.addItems(list(dict.fromkeys(p['name'] for p in self.r.parts() if p['sk']==st)))
        self.name.setEditText(current); self.name.blockSignals(False); self.match()

    def match(self):
        st=key('ВТБХ-'+self.st.text().strip()); name=key(self.name.currentText())
        matches=[p for p in self.r.parts() if p['sk']==st and p['nk']==name]
        p=next((p for p in matches if p['machine']==self.machine.currentIndex()),None)
        was_locked=not self.qty.isEnabled()
        self.qty.setEnabled(p is None)
        if p:self.qty.setText(str(p['qty']))
        elif was_locked:self.qty.setText(str(matches[0]['qty']) if matches else '')

    def update_shift(self):
        day=self.date_value(self.work_day)
        limit=self.r.shift_duration(day); used=self.r.day_total(day); left=limit-used
        month_plan = self.r.plan()
        day_plan = self.r.planned_hours(day)
        a = self.r.absence(day)
        locked=self.r.shift_locked(day)
        self.shift_controls.setVisible(not locked)
        self.shift_controls.setEnabled(not locked)
        if locked:self.shift_manual.clear()
        if day_plan is not None:
            label=f'По графику: {fmt(day_plan)} ч' if day_plan else 'Выходной по графику'
            if a and day_plan:
                label+=f'   •   Доступно: {fmt(limit)} ч'
        elif a:
            label=f'Доступно с учётом отсутствия: {fmt(limit)} ч'
        else:
            label=f'Продолжительность смены: {fmt(limit)} ч'
        self.shift_title.setText(label)
        self.norm_button.setVisible(month_plan is None or plan_total(month_plan)!=Decimal(self.r.meta['norm']))
        self.norm_button.setText('Норма часов' if month_plan is None else 'Сверить норму')
        if left<0:
            self.shift_stats.setText(f'Учтено: {fmt(used)} ч   •   Превышение: {fmt(-left)} ч')
        else:
            self.shift_stats.setText(f'Учтено: {fmt(used)} ч   •   Осталось: {fmt(left)} ч')
        self.shift_progress.setValue(min(PROGRESS_SCALE,int(used/limit*PROGRESS_SCALE)) if limit else (PROGRESS_SCALE if used else 0))

    def apply_shift(self,value,*,manual=False):
        if not str(value).strip():raise ValueError('Укажите продолжительность смены.')
        day=self.date_value(self.work_day)
        n=self.r.validate_shift_duration(day,value)
        if self.r.manual_shift(day)!=n:
            if n==Decimal('10.5') and not self.confirm('Предпраздничная смена', 'По графику эта смена сокращена до 10,5 ч? Для отгула выберите «Календарь».'):
                if manual:
                    self.shift_manual.clear()
                self.statusBar().showMessage('Продолжительность смены не изменена', 3500)
                return
            self.r.backup()
            self.r.set_shift_duration(day,value)
        self.shift_manual.clear(); self.update_shift()
        self.statusBar().showMessage('Продолжительность смены сохранена',5000)

    def change_shift_date(self,*_):
        if self.shift_manual.text().strip():
            if not self.confirm('Продолжительность смены','Ручная продолжительность ещё не сохранена. Перейти на другую дату без неё?'):
                self.work_day.blockSignals(True)
                self.work_day.setDate(QDate.fromString(self.shift_date,'yyyy-MM-dd'))
                self.work_day.blockSignals(False)
                return
            self.shift_manual.clear()
        self.shift_date=self.date_value(self.work_day); self.update_shift()

    def clear(self):
        self.shift_manual.clear()
        self.loaded=None; self.st.clear(); self.name.setEditText(''); self.s.clear(); self.t.clear(); self.e.clear(); self.ops.clear(); self.qty.clear(); self.st.setFocus()
        self.remove_draft()

    def add(self):
        if self.shift_manual.text().strip():raise ValueError('Сначала подтвердите ручную продолжительность смены кнопкой OK.')
        if not self.t.text().strip(): self.t.setFocus(); raise ValueError('Укажите общее время.')
        _,total=self.r.check(self.s.text(),self.t.text()); self.r.check_day(self.date_value(self.work_day),total); stage(self.st.text())
        if not self.name.currentText().strip(): self.name.setFocus(); raise ValueError('Укажите наименование детали.')
        if not self.qty.text().isdigit() or not 1<=int(self.qty.text())<=MAX_QUANTITY: self.qty.setFocus(); raise ValueError('Введите целое положительное количество деталей.')
        self.r.backup()
        p=self.r.add(self.st.text(),self.name.currentText(),self.machine.currentIndex(),self.qty.text(),self.s.text(),self.t.text(),self.e.toPlainText(),self.date_value(self.work_day),operations_1c=self.ops.toPlainText())
        self.clear(); self.refresh(); self.statusBar().showMessage('Данные внесены и сохранены',5000)
        for i,r in enumerate(self.table.visible_rows):
            if r['id']==p: self.table.selectRow(i); self.table.scrollToItem(self.table.item(i,0)); break

    def refresh(self):
        self.update_shift()
        rows = self.r.rows()
        actual = self.r.actual()
        norm = Decimal(self.r.meta['norm'])
        setup = sum((row['setup'] for row in rows), Decimal(0))
        for label, value in zip(self.stat_values, (norm, actual, setup, norm-actual)):
            label.setText(fmt(value)+' ч')
        self.progress.setValue(int(actual/norm*PROGRESS_SCALE))
        self.table.load_rows(rows, self.search.text())

    def selected(self):
        index = self.table.currentRow()
        if not 0 <= index < len(self.table.visible_rows):
            raise ValueError('Выберите строку в таблице.')
        return self.table.visible_rows[index]

    def load_selected(self):
        p=self.selected()
        # Don't overwrite a partly entered operation silently.
        if self.has_draft() and not self.discard_draft(): return
        self.remove_draft()
        self.shift_manual.clear()
        self.st.setText(p['stage'].removeprefix('ВТБХ-')); self.name.setEditText(p['name']); self.machine.setCurrentIndex(p['machine'])
        self.s.clear(); self.t.clear(); self.e.clear(); self.ops.clear(); self.match(); self.loaded=(self.st.text(),self.name.currentText(),self.machine.currentIndex(),self.qty.text()); self.s.setFocus()
        self.statusBar().showMessage('Выбрана деталь для дополнения. Введите новые часы и работы.',5000)

    def edit_part(self):
        p=self.selected(); d,l,f=self.form_dialog('Редактирование',600)
        st=self.edit(STAGE_RX,p['stage'].removeprefix('ВТБХ-')); name=self.edit(text=p['name'])
        m=self.combo(MACHINES); m.setCurrentIndex(p['machine']); q=self.edit(QUANTITY_RX,str(p['qty']))
        for label,w in [('№ этапа (ВТБХ-)',st),('Деталь',name),('Рабочий центр',m),('Количество',q)]:f.addRow(label,w)
        def accept():
            try:
                self.r.edit_part(p['id'], st.text(), name.text(), m.currentIndex(), q.text(), backup=True)
                d.accept()
            except Exception as exc:
                record_error(exc)
                self.notice('Ошибка',str(exc),QMessageBox.Icon.Warning)
        self.button('Сохранить',accept,l,True)
        if run_dialog(d)==QDialog.DialogCode.Accepted:self.refresh(); self.match()

    def delete_part(self):
        p=self.selected()
        if self.confirm('Удаление',f"Удалить «{p['name']}» и всю историю этой позиции?\n{p['stage']}\n{MACHINES[p['machine']]}"):
            self.r.backup()
            self.r.delete_part(p['id'])
            self.refresh(); self.match()

    def history(self):
        p=self.selected(); d=GlassDialog(self); d.setWindowTitle('История · '+p['name']); d.resize(1200,440)
        l=QVBoxLayout(d); l.setContentsMargins(18,18,18,18); t=AdaptiveTable(0,6)
        t.setHorizontalHeaderLabels(['Дата работ','Дата внесения','Наладка, ч','Всего, ч','Доп. работы для наладки','Работы для 1С']); t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows); t.setAlternatingRowColors(True)
        t.configure([140,165,105,105,280,280],[4,5],floors=[120,145,90,90,175,125]); l.addWidget(t); rows=[]
        def reload():
            nonlocal rows
            rows=self.r.history(p['id']); t.setRowCount(len(rows))
            for i,r in enumerate(rows):
                for j,k in enumerate(['work_date','stamp','setup','total','extra','operations_1c']):
                    if k=='work_date':x=datetime.date.fromisoformat(r[k]).strftime('%d.%m.%Y') if r[k] else 'Не указана'
                    elif k in ('setup','total'): x=fmt(r[k])
                    elif k=='stamp': x=str(r[k]).replace('T',' ')
                    else:x=r[k]
                    t.setItem(i,j,QTableWidgetItem(x))
            t.resizeRowsToContents()
        def selected():
            if t.currentRow()<0 or t.currentRow()>=len(rows): raise ValueError('Выберите запись.')
            return rows[t.currentRow()]
        def edit():
            r=selected(); e,el,f=self.form_dialog('Редактирование записи',620)
            s=self.edit(HOURS_RX,fmt(r['setup'])); a=self.edit(HOURS_RX,fmt(r['total']))
            x,ops=QTextEdit(),QTextEdit()
            x.setPlainText(r['extra'] or '');ops.setPlainText(r['operations_1c'] or '')
            for field in (x,ops):field.setMinimumHeight(75);field.setMaximumHeight(105);field.setTabChangesFocus(True)
            suggested=r['work_date']
            if not suggested:
                try:suggested=self.r.validate_date(str(r['stamp'])[:10])
                except ValueError:suggested=self.default_work_date()
            work_day=self.date_field(suggested)
            confirm_date=None
            if not r['work_date']:
                confirm_date=QCheckBox('Указать фактическую дату')
                f.addRow(confirm_date); work_day.setEnabled(False)
                confirm_date.toggled.connect(work_day.setEnabled)
            f.addRow('Дата работ',work_day)
            f.addRow('Наладка, ч',s); f.addRow('Всего, ч',a); f.addRow('Доп. работы для наладки',x); f.addRow('Работы для 1С',ops)
            def accept():
                try:
                    if not a.text().strip():raise ValueError('Укажите общее время.')
                    day = self.date_value(work_day) if confirm_date is None or confirm_date.isChecked() else None
                    self.r.edit_work(r['id'], s.text(), a.text(), x.toPlainText(), day,
                                     operations_1c=ops.toPlainText(), backup=True)
                    e.accept()
                except Exception as exc:
                    record_error(exc)
                    self.notice('Ошибка',str(exc),QMessageBox.Icon.Warning)
            self.button('Сохранить',accept,el,True)
            if run_dialog(e)==QDialog.DialogCode.Accepted:reload(); self.refresh()
        def delete():
            r=selected()
            if self.confirm('Удаление','Удалить эту запись?'):
                self.r.backup(); self.r.delete_work(r['id']); reload(); self.refresh()
        reload(); bar=QHBoxLayout(); l.addLayout(bar)
        self.button('Редактировать',edit,bar); self.button('Удалить',delete,bar); bar.addStretch(); self.button('Закрыть',d.accept,bar)
        run_dialog(d); self.match()

    def change_norm(self):
        plan=self.r.plan()
        if plan is not None:
            n=plan_total(plan)
            if n!=Decimal(self.r.meta['norm']) and self.confirm('Сверить норму',f"В старом отчёте указано {fmt(self.r.meta['norm'])} ч. Применить индивидуальную норму {fmt(n)} ч по графику?"):
                self.r.backup();self.r.set_norm(n);self.refresh()
            return
        d,l,f=self.form_dialog('Норма часов')
        w=self.edit(HOURS_RX,fmt(self.r.meta['norm'])); f.addRow('Новая норма, ч',w)
        def accept():
            n=hours(w.text())
            if n<=0 or n<self.r.actual():
                w.setFocus()
                w.selectAll()
                raise ValueError('Норма должна быть положительной и не ниже отработанного времени.')
            self.r.backup()
            self.r.set_norm(n);self.refresh();d.accept()
        self.button('Сохранить',accept,l,True); run_dialog(d)

    def summary(self):
        d=GlassDialog(self); d.setWindowTitle('Выработка по РЦ')
        l=QVBoxLayout(d); l.setContentsMargins(18,18,18,14); l.setSpacing(12)
        t=AdaptiveTable(3,7)
        heads=['Рабочий центр','Наладка, ч','Всего, ч','Детали, шт.','Норма, ч','% нормы РЦ','% времени\nналадки']
        t.setHorizontalHeaderLabels(heads)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setAlternatingRowColors(True); t.setShowGrid(False)
        t.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection); t.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        t.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        l.addWidget(t)
        for i,r in enumerate(self.r.summary()):
            for j,x in enumerate(r):
                item=QTableWidgetItem(x)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter if j else Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft)
                t.setItem(i,j,item)
        t.setSpan(0,4,3,1)
        d.ensurePolished(); t.ensurePolished(); t.horizontalHeader().ensurePolished()
        fm=QFontMetrics(t.font()); hm=QFontMetrics(t.horizontalHeader().font())
        minimum=[max(hm.horizontalAdvance(line) for line in label.splitlines())+28 for label in heads]
        minimum[0]=max(minimum[0],max(fm.horizontalAdvance(m) for m in MACHINES)+28)
        for j in range(1,7): minimum[j]=max(minimum[j],85)
        avail=self.screen().availableGeometry().width()-60
        target=min(max(sum(minimum)+50,1050),avail)
        # When space is scarce, wrap machine names rather than truncate them.
        base=list(minimum)
        if sum(base)+42>target:
            base[0]=max(220,target-42-sum(base[1:]))
        t.configure(base,[0,0,0,1,2,3,4,5,6],floors=base)
        row=QHBoxLayout(); l.addLayout(row); row.addStretch()
        close=self.button('Закрыть',d.accept,row); close.setMinimumWidth(118)
        d.resize(target,240)
        def compact():
            t.fit_columns(); t.fit_height(42)
            # При первом показе Qt ещё не включает собственную шапку в размер окна.
            l.invalidate()
            caption_height=d.caption.sizeHint().height() if d.caption else 0
            d.setFixedSize(target,l.sizeHint().height()+caption_height)
            l.activate()
            # Дочерний заголовок Qt не наследует скругление рамки таблицы.
            header=t.horizontalHeader()
            radius=(12 if self.glass or self.liquid else 5)-t.frameWidth()
            path=QPainterPath()
            path.addRoundedRect(QRectF(header.rect()).adjusted(0,0,0,radius),radius,radius)
            header.setMask(QRegion(path.toFillPolygon().toPolygon()))
        QTimer.singleShot(0,compact)
        run_dialog(d)

    def export_1c(self):
        if self.has_draft():
            self.notice('Данные не внесены','Сначала внесите заполненные поля в журнал.',QMessageBox.Icon.Warning)
            return
        d,l,f=self.form_dialog('Выгрузка для 1С',490)
        end=self.default_work_date(); start=max(self.r.month_bounds()[0],end-datetime.timedelta(days=1))
        first=self.date_field(start); last=self.date_field(end)
        for label,field in [('Начало периода',first),('Конец периода',last)]:
            row=QHBoxLayout()
            self.picker(row,field,'Открыть календарь — '+label.lower())
            f.addRow(label,row)
        n=self.r.undated_count()
        if n:
            warning=self.label(f'Записей без фактической даты: {n}. Они сохранены в отчёте Word, но не попадут в выгрузку для 1С. Укажите даты через «История» → «Редактировать».')
            warning.setWordWrap(True); l.addWidget(warning)
        group=QButtonGroup(d)
        qr=QRadioButton('QR-код'); txt=QRadioButton('Текст'); qr.setChecked(True)
        for b in (qr,txt):group.addButton(b);l.addWidget(b)
        result={}
        def generate():
            start,end=self.date_value(first),self.date_value(last)
            text=make_text(self.r,start,end)
            if n and not self.confirm('Есть записи без даты',f'В этом отчёте {n} записей без даты выполнения. Они не включены в выгрузку. Продолжить?'):return
            result.update(text=text,qr=qr.isChecked(),start=start,end=end); d.accept()
        self.button('Сформировать',generate,l,True)
        if run_dialog(d)!=QDialog.DialogCode.Accepted:return
        if result['qr']:self.show_qr(result['text'])
        else:self.show_text_report(result['text'],result['start'],result['end'])

    def show_text_report(self,text,start,end):
        d=GlassDialog(self); d.setWindowTitle('Выгрузка для 1С · Текст'); d.resize(700,650)
        l=QVBoxLayout(d); l.setContentsMargins(18,18,18,18)
        view=QTextEdit();view.setReadOnly(True);view.setPlainText(text);l.addWidget(view)
        row=QHBoxLayout(); l.addLayout(row)
        def copy_text():
            QApplication.clipboard().setText(text); copy.setText('Скопировано')
        copy=self.button('Копировать',copy_text,row,True)
        def save_txt():
            name=self.r.path.parent/f"{self.r.path.stem} — 1С {start} — {end}.txt"
            path,_=QFileDialog.getSaveFileName(d,'Сохранить текст',str(name),'Текстовые файлы (*.txt)',options=QFileDialog.Option.DontConfirmOverwrite)
            if path:
                p=Path(path)
                if p.suffix.lower()!='.txt':p=p.with_suffix('.txt')
                if p.exists() and not self.confirm('Текст','Заменить существующий файл?'):return
                write_txt(p,text); self.notice('Готово',f'Текст сохранён:\n{p}')
        self.button('Сохранить TXT',save_txt,row)
        row.addStretch();self.button('Закрыть',d.accept,row)
        run_dialog(d)

    def show_qr(self,text):
        pages=qr_pages(text)
        d=GlassDialog(self);d.setWindowTitle('Выгрузка для 1С · QR-код')
        l=QVBoxLayout(d);l.setContentsMargins(18,18,18,18);l.setSpacing(10)
        state=self.label('');state.setAlignment(Qt.AlignmentFlag.AlignCenter);l.addWidget(state)
        picture=QLabel();picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # Keep a generous, white quiet zone in every theme. Render square modules
        # on exact integer pixels rather than resampling the image.
        size=min(600,max(280,self.screen().availableGeometry().height()-190),max(280,self.screen().availableGeometry().width()-70))
        picture.setFixedSize(size,size);picture.setStyleSheet('background:white;border:0;')
        l.addWidget(picture,0,Qt.AlignmentFlag.AlignHCenter)
        row=QHBoxLayout();l.addLayout(row);i=0
        def display():
            matrix=qr_matrix(pages[i]);m=len(matrix);scale=max(1,size//m)
            image=QImage(m*scale,m*scale,QImage.Format.Format_RGB32);image.fill(QColor('white'))
            paint=QPainter(image)
            for y,line in enumerate(matrix):
                for x,dark in enumerate(line):
                    if dark:paint.fillRect(x*scale,y*scale,scale,scale,QColor('black'))
            paint.end();picture.setPixmap(QPixmap.fromImage(image))
            state.setText(f'QR-код {i+1} из {len(pages)}')
            prev.setEnabled(i>0);nxt.setEnabled(i<len(pages)-1)
        def move(delta):
            nonlocal i
            i=max(0,min(i+delta,len(pages)-1));display()
        prev=self.button('Назад',lambda:move(-1),row)
        nxt=self.button('Далее',lambda:move(1),row,True)
        row.addStretch();self.button('Закрыть',d.accept,row)
        if len(pages)==1:prev.hide();nxt.hide()
        display();run_dialog(d)

    def save(self):
        if not self.r:return
        if self.has_draft():
            self.notice('Данные не внесены','Заполненные поля ещё не добавлены в журнал. Нажмите «Внести данные», чтобы сохранить их.',QMessageBox.Icon.Warning); return False
        self.r.db.commit(); self.r.backup(); self.statusBar().showMessage('Отчёт сохранён',5000); return True

    def open_document(self,p):
        try:
            if sys.platform=='win32':os.startfile(str(p))
            elif not QDesktopServices.openUrl(QUrl.fromLocalFile(str(p))):raise OSError('Не удалось открыть файл.')
        except OSError as exc:
            record_error(exc)
            self.notice('Не удалось открыть документ',f'Проверьте, установлено ли приложение для DOCX.\nФайл сохранён: {p}\n{exc}',QMessageBox.Icon.Warning)

    def reveal(self,p):
        if sys.platform=='win32':subprocess.Popen(['explorer.exe','/select,',str(p)])
        elif not QDesktopServices.openUrl(QUrl.fromLocalFile(str(p.parent))):raise OSError('Не удалось открыть папку.')

    def export(self):
        if not self.save():return
        if not self.review_report():return
        p=self.r.path.with_suffix('.docx')
        if p.exists() and not self.confirm('Word','Заменить существующий DOCX?'):return
        self.r.export(BASE/'template.docx',p)
        box=Message(QMessageBox.Icon.Information,'Документ создан',f'Документ успешно создан:\n{p}',QMessageBox.StandardButton.NoButton,self)
        op=box.addButton('Открыть',QMessageBox.ButtonRole.ActionRole)
        folder=box.addButton('Открыть папку',QMessageBox.ButtonRole.ActionRole)
        close=box.addButton('Закрыть',QMessageBox.ButtonRole.AcceptRole); box.setDefaultButton(close)
        def selected_action(_):
            clicked = box.clickedButton()
            if clicked is op:
                return self.open_document
            if clicked is folder:
                return self.reveal
        action = run_dialog(box, selected_action)
        if action is not None:
            action(p)

    def closeEvent(self,event):
        if not self.discard_draft():event.ignore(); return
        self.remove_draft()
        self.layout_timer.stop()
        self.remember_layout()
        if self.r:self.r.db.close(); self.r=None
        self.journal_active=False; event.accept()

def main():
    if sys.platform=='win32':
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('CNCFlow.Desktop')
    app=QApplication(sys.argv); app.setApplicationName(TITLE); app.setWindowIcon(QIcon(str(BASE/'app.ico')))
    app.setApplicationVersion(VERSION)
    app.setStyle('Fusion')
    QLocale.setDefault(QLocale(QLocale.Language.Russian,QLocale.Country.Russia))
    tr=QTranslator(app); tr.load('qtbase_ru',QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)); app.installTranslator(tr)
    try:
        gate=SingleInstance()
        if not gate.start():return 0
    except (OSError, RuntimeError) as exc:
        QMessageBox.warning(None,TITLE,str(exc))
        return 1
    try:
        with technical_log(gate.root):
            win=Window(); gate.bind(win); win.show()
            return app.exec()
    finally:
        gate.close()

if __name__=='__main__':sys.exit(main())
