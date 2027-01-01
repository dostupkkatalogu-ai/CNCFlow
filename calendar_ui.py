"""Calendar and schedule dialogs for the existing Qt window."""
import datetime,json
from decimal import Decimal
from pathlib import Path
from PySide6.QtCore import Qt,QDate
from PySide6.QtWidgets import *
from core import MONTHS,MACHINES,PEOPLE,fmt
from schedules import monthly_plan,plan_total,parse_date,read_schedule,write_schedule
from calendar_core import ABSENCE_NAMES,date_label
from ui_helpers import run_dialog
from recovery import diagnose
from technical_log import record_error
from liquid import GlassDialog, GlassButton

class CalendarUI:
    def period_field(self,value):
        field=QDateEdit(QDate.fromString(str(value),'yyyy-MM-dd'))
        field.setDateRange(QDate(2000,1,1),QDate(2100,12,31))
        field.setDisplayFormat('dd.MM.yyyy');field.setCalendarPopup(True);field.setKeyboardTracking(False)
        return field
    def period_editor(self,kind,day,on_save,old=None):
        d,l,f=self.form_dialog(ABSENCE_NAMES[kind],490)
        start=self.period_field(old['start'] if old else day)
        end=self.period_field((old['end'] or day) if old else day)
        f.addRow('Начало',start);f.addRow('Последний день',end)
        partial=QCheckBox('Часть смены (на один день)')
        amount=self.edit(r'[0-9]*(?:[.,][0-9]{0,4})?',fmt(old['hours']) if old and old['hours'] is not None else '')
        indefinite=QCheckBox('Дата окончания пока неизвестна')
        if kind=='leave':
            f.addRow(partial);f.addRow('Часов отгула',amount)
            partial.setChecked(bool(old and old['hours'] is not None))
        if kind=='sick':
            f.addRow(indefinite);indefinite.setChecked(bool(old and old['end'] is None))
        def sync(*_):
            end.setEnabled(not partial.isChecked() and not indefinite.isChecked())
            amount.setEnabled(partial.isChecked())
            if partial.isChecked():end.setDate(start.date())
        partial.toggled.connect(sync);indefinite.toggled.connect(sync);start.dateChanged.connect(sync);sync()
        hint=self.label('Период включительно. Учитывается только в этом месячном файле; при переходе на другой месяц укажите период и там.',muted=True)
        hint.setWordWrap(True);l.addWidget(hint)
        error=self.label('');error.setWordWrap(True);l.addWidget(error)
        def accept():
            try:
                first=self.date_value(start);last=None if indefinite.isChecked() else self.date_value(end)
                if last and last<first:raise ValueError('Начало не может быть позже окончания.')
                on_save(kind,first,last,amount.text() if partial.isChecked() else None)
                d.accept()
            except Exception as exc:
                record_error(exc)
                error.setText(str(exc))
        row=QHBoxLayout();l.addLayout(row);row.addStretch()
        self.button('Отмена',d.reject,row);self.button('Сохранить',accept,row,True)
        return run_dialog(d)==QDialog.DialogCode.Accepted

    def schedule_settings_tab(self,tabs):
        """Changes are staged alongside the other settings until Save."""
        draft=dict(self.schedules)
        page=QWidget();lay=QVBoxLayout(page);lay.setContentsMargins(15,15,15,15);lay.setSpacing(10)
        desc=self.label('Импортируйте годовой график в формате JSON или укажите норму вручную при создании отчёта. В отчёте график закрепляется один раз.',muted=True)
        desc.setWordWrap(True);lay.addWidget(desc)
        yr=self.edit(r'[0-9]{0,4}',str(max(map(int, draft), default=datetime.date.today().year)));r=QHBoxLayout();lay.addLayout(r);r.addWidget(self.label('Год'));r.addWidget(yr,1)
        info=self.label('');info.setWordWrap(True);lay.addWidget(info)
        def refresh():
            data=draft.get(yr.text())
            if data:
                info.setText('\n'.join(f'{p}: {len(days)} смен, {fmt(plan_total(days))} ч' for p,days in data['people'].items()))
            else:info.setText('График на этот год отсутствует. Можно импортировать JSON или экспортировать пустую заготовку.')
        yr.textChanged.connect(refresh);refresh()
        def load():
            name,_=QFileDialog.getOpenFileName(page,'Импорт годового графика','','JSON (*.json)')
            if not name:return
            data=read_schedule(name);y=str(data['year'])
            if not self.confirm('Импорт графика',f'Загрузить график на {y} год? Он будет применяться к новым отчётам после сохранения настроек.'):return
            draft[y]=data;yr.setText(y);refresh()
        def save():
            y=int(yr.text())
            if not 2000<=y<=2100:raise ValueError('Укажите год от 2000 до 2100.')
            data=draft.get(str(y),{'format':'ProductionReport.schedule','version':1,'year':y,'people':{p:{} for p in PEOPLE}})
            name,_=QFileDialog.getSaveFileName(page,'Экспорт графика',f'График_{y}.json','JSON (*.json)',options=QFileDialog.Option.DontConfirmOverwrite)
            if not name:return
            path=Path(name)
            if path.suffix.lower()!='.json':path=path.with_suffix('.json')
            if path.exists() and not self.confirm('Экспорт графика','Заменить существующий файл?'):return
            write_schedule(path,data);self.notice('Готово','График сохранён.')
        row=QHBoxLayout();lay.addLayout(row);self.button('Импорт графика',load,row,True);self.button('Экспорт графика',save,row);row.addStretch()
        lay.addStretch();tabs.addTab(page,'График')
        return draft

    def calendar_dialog(self):
        r=self.r
        d=GlassDialog(self);d.setWindowTitle('Календарь');d.resize(1080,680)
        outer=QVBoxLayout(d);outer.setContentsMargins(16,16,16,16);outer.setSpacing(9)
        top=QHBoxLayout();outer.addLayout(top)
        top.addWidget(self.label(f"{MONTHS[r.meta['month']-1]} {r.meta['year']} · {r.meta['person']}",heading=True))
        top.addStretch()
        source=self.label('');source.setWordWrap(True);outer.addWidget(source)
        row=QHBoxLayout();outer.addLayout(row)
        grid=QGridLayout();grid.setSpacing(4);row.addLayout(grid,3)
        for j,name in enumerate(('Пн','Вт','Ср','Чт','Пт','Сб','Вс')):
            x=self.label(name,muted=True);x.setAlignment(Qt.AlignmentFlag.AlignCenter);grid.addWidget(x,0,j)
            grid.setColumnStretch(j,1)
        selected=self.date_value(self.work_day)
        buttons={}
        group=QButtonGroup(d);group.setExclusive(True)
        side=QVBoxLayout();side.setSpacing(8);row.addLayout(side,2)
        title=self.label('',heading=True);side.addWidget(title)
        info=self.label('');info.setWordWrap(True);side.addWidget(info)
        transfer=QCheckBox('Смена перенесена в 1С');side.addWidget(transfer)
        planning=self.label('');planning.setWordWrap(True);side.addWidget(planning)
        actionrow=QHBoxLayout();side.addLayout(actionrow)
        self.button('Отгул',lambda:add_absence('leave'),actionrow)
        self.button('Больничный',lambda:add_absence('sick'),actionrow)
        self.button('Отпуск',lambda:add_absence('vacation'),actionrow)
        editrow=QHBoxLayout();side.addLayout(editrow)
        edit_btn=self.button('Изменить отсутствие',lambda:edit_absence(),editrow)
        del_btn=self.button('Удалить',lambda:delete_absence(),editrow)
        side.addStretch()
        plan_btn=self.button('Применить график',lambda:apply_plan(),side)
        table=QTableWidget(0,7);table.setHorizontalHeaderLabels(['№ этапа','Деталь','РЦ','Наладка, ч','Всего, ч','Доп. работы','Для 1С'])
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        table.setAlternatingRowColors(True);table.setWordWrap(True);table.verticalHeader().hide()
        header=table.horizontalHeader()
        for j in (0,2,3,4):header.setSectionResizeMode(j,QHeaderView.ResizeMode.ResizeToContents)
        for j in (1,5,6):header.setSectionResizeMode(j,QHeaderView.ResizeMode.Stretch)
        table.setMinimumHeight(120);outer.addWidget(table,1)
        text=self.label('✅✅ — готово · ❗ — требует внимания · 📅 — предстоящая · 🏠 — выходной · 🏖️ — отпуск · 🤒 — больничный · 🏃 — отгул',muted=True)
        text.setWordWrap(True);outer.addWidget(text)
        foot=QHBoxLayout();outer.addLayout(foot);foot.addStretch()
        self.button('К вводу этой даты',lambda:go_to_date(),foot,True)
        self.button('Закрыть',d.accept,foot)
        def refresh():
            totals=r.calendar_totals()
            if totals is None:source.setText('График для этого отчёта не задан. Пустые даты не считаются пропущенными сменами.')
            else:source.setText(f'По графику: {fmt(totals["planned"])} ч   •   Доступно: {fmt(totals["available"])} ч   •   Отсутствия: {fmt(totals["absent"])} ч   •   Фактически: {fmt(r.actual())} ч')
            if totals and totals['planned']!=Decimal(r.meta['norm']):
                source.setText(source.text()+f'   •   Норма отчёта: {fmt(r.meta["norm"])} ч')
            available_plan=monthly_plan(self.schedules,r.meta['person'],r.meta['year'],r.meta['month'])
            plan_btn.setVisible(bool(available_plan) and r.plan() is None)
            for day,b in buttons.items():
                st=r.day_state(day)
                date=parse_date(day)
                h=f'\n{fmt(st["used"])}/{fmt(st["limit"])} ч' if (st['known'] and (st['limit']>0 or st['used']>0)) else ''
                b.setText(f'{date.day}\n{st["icon"]}{h}')
                b.setToolTip(date_label(day)+' · '+st['reason'])
                b.setChecked(day==selected)
            st=r.day_state(selected);a=st['absence']
            title.setText(date_label(selected));plan='Не задано' if st['planned'] is None else fmt(st['planned'])+' ч'
            info.setText(f'По графику: {plan}\nДоступно: {fmt(st["limit"])} ч\nУчтено: {fmt(st["used"])} ч\nОсталось: {fmt(max(Decimal(0),st["limit"]-st["used"]))} ч\n\n{st["reason"]}')
            if a:
                end=date_label(a['end']) if a['end'] else 'окончание не указано'
                planning.setText(f'{ABSENCE_NAMES[a["kind"]]}: {date_label(a["start"])} — {end}'+(f' · {fmt(a["hours"])} ч' if a['hours'] is not None else ''))
            else:planning.setText('')
            edit_btn.setEnabled(a is not None);del_btn.setEnabled(a is not None)
            rows=r.day_records(selected)
            transfer.blockSignals(True)
            transfer.setChecked(st['transferred'])
            transfer.setEnabled(r.ready_for_transfer(rows))
            transfer.setToolTip('Заполните «Работы для 1С» в каждой записи смены через историю детали.' if st['missing_ops'] else '')
            transfer.blockSignals(False)
            table.setRowCount(len(rows))
            for i,rec in enumerate(rows):
                for j,val in enumerate([rec['stage'],f"{rec['name']} ({rec['qty']} шт.)",MACHINES[rec['machine']].split()[-1],fmt(rec['setup']),fmt(rec['total']),rec['extra'],rec['operations_1c']]):
                    table.setItem(i,j,QTableWidgetItem(str(val)))
            table.resizeRowsToContents()
        def select(day):
            nonlocal selected
            selected=day;refresh()
        def save_absence(kind,start,end,amount,id=None):
            r.validate_absence(kind,start,end,amount,id);r.backup();r.save_absence(kind,start,end,amount,id)
        def add_absence(kind):
            if self.period_editor(kind,selected,save_absence):refresh();self.refresh()
        def edit_absence():
            a=r.absence(selected)
            if a and self.period_editor(a['kind'],selected,lambda k,s,e,h:save_absence(k,s,e,h,a['id']),a):refresh();self.refresh()
        def delete_absence():
            a=r.absence(selected)
            if a and self.confirm('Удалить отсутствие','Удалить весь этот период отсутствия из текущего отчёта?'):
                r.backup();r.delete_absence(a['id']);refresh();self.refresh()
        def apply_plan():
            plan=monthly_plan(self.schedules,r.meta['person'],r.meta['year'],r.meta['month'])
            if plan and self.confirm('Применить график',f'Закрепить график на {fmt(plan_total(plan))} ч за этим отчётом? После этого менять смены вручную нельзя. Работы сохранятся. Если прежняя норма отличается, перед выгрузкой в Word нажмите «Сверить норму».'):
                r.backup();r.attach_plan(plan);refresh();self.refresh()
        def mark():
            desired=transfer.isChecked()
            # Do not show a change as persisted while a backup/write is in progress.
            transfer.setChecked(not desired)
            try:
                r.backup()
                if not r.mark_transfer(selected,desired):
                    raise ValueError('Проверьте время и заполните «Работы для 1С» во всех записях за этот день.')
            finally:
                refresh()
        transfer.clicked.connect(lambda:self.safe(mark))
        def go_to_date():
            self.work_day.setDate(QDate.fromString(selected,'yyyy-MM-dd'));d.accept()
        first=parse_date(r.days()[0])
        for i,day in enumerate(r.days()):
            n=i+first.weekday();b=GlassButton();b.setCheckable(True);b.setProperty('calendar_day',True)
            b.setMinimumHeight(54);b.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
            b.clicked.connect(lambda _,day=day:select(day));group.addButton(b)
            grid.addWidget(b,1+n//7,n%7);buttons[day]=b
        refresh();run_dialog(d)

    def review_report(self):
        faults,alerts,counts=diagnose(self.r)
        errors,warnings,notes=self.r.report_checks()
        errors.extend(faults)
        warnings.extend(alerts)
        notes.append(counts)
        d=GlassDialog(self);d.setWindowTitle('Проверка отчёта');d.resize(700,470)
        l=QVBoxLayout(d);l.setContentsMargins(18,18,18,18)
        title='Обнаружены ошибки' if errors else ('Есть замечания' if warnings else 'Отчёт проверен')
        l.addWidget(self.label(title,heading=True))
        view=QTextEdit();view.setReadOnly(True)
        parts=[]
        if errors:parts.append('ОШИБКИ\n'+'\n'.join('• '+x for x in errors))
        if warnings:parts.append('ЗАМЕЧАНИЯ\n'+'\n'.join('• '+x for x in warnings))
        if not errors and not warnings:parts.append('Превышений и незаполненных доступных смен не обнаружено.')
        parts.append('ИТОГИ\n'+'\n'.join(notes))
        if errors:parts.append('Исправьте ошибки перед формированием DOCX.')
        elif warnings:parts.append('Замечания не препятствуют формированию DOCX.')
        view.setPlainText('\n\n'.join(parts));l.addWidget(view)
        row=QHBoxLayout();l.addLayout(row);row.addStretch()
        self.button('Закрыть' if errors else 'Отмена',d.reject,row)
        if not errors:self.button('Сформировать DOCX',d.accept,row,True)
        return run_dialog(d)==QDialog.DialogCode.Accepted
