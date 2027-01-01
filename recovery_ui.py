"""Черновик относится только к текущему месячному файлу."""
import hashlib
import json
from pathlib import Path

from PySide6.QtCore import QDate, QSettings, QTimer
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QTextEdit,
                               QVBoxLayout, QWidget)

from recovery import copies, diagnose, inspect_copy


class RecoveryUI:
    def restore_to_new_file(self, parent, source: Path, folder: Path, *, open_after=False):
        if open_after and not self.confirm(
                'Резервная копия',
                'Файл в Backup защищён от изменений. Восстановить копию в новый файл и открыть его?'):
            return None
        dest, _ = QFileDialog.getSaveFileName(
            parent, 'Восстановить в новый файл', str(folder / 'Восстановленный.cncr'),
            'Отчёт (*.cncr)', options=QFileDialog.DontConfirmOverwrite)
        if not dest:
            return None
        path = Path(dest).with_suffix('.cncr')
        if not open_after and not self.confirm('Восстановление', f'Создать новый отчёт?\n{path}'):
            return None
        inspect_copy(source, path)
        return path

    def start_recovery(self):
        self.r.track_changes = True
        self.r.undo_action = None
        m = self.r.meta
        identity = [str(self.r.path.resolve()).casefold(), m['person'], m['year'], m['month']]
        self.draft_key = 'drafts/'+hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        self.draft_timer = QTimer(self.st, interval=250, singleShot=True)
        self.draft_timer.timeout.connect(self.save_draft)
        raw = self.settings.value(self.draft_key)
        if raw:
            try:
                self.restore_draft(json.loads(raw))
            except (ValueError, TypeError, KeyError, IndexError):
                self.notice('Черновик', 'Не удалось прочитать черновик. Записи в отчёте не изменены.')
        for field in (self.st,self.qty,self.s,self.t,self.e,self.ops,self.shift_manual):
            field.textChanged.connect(self.schedule_draft)
        self.name.currentTextChanged.connect(self.schedule_draft)
        self.machine.currentIndexChanged.connect(self.schedule_draft)
        self.work_day.dateChanged.connect(self.schedule_draft)

    def schedule_draft(self, *_):
        if self.journal_active:
            self.draft_timer.start()

    def remove_draft(self):
        if not self.journal_active or not hasattr(self,'draft_key'):
            return
        self.draft_timer.stop()
        self.settings.remove(self.draft_key)
        self.settings.sync()

    def save_draft(self):
        if not self.journal_active:
            return
        if not self.has_draft():
            self.remove_draft()
            return
        values = [self.date_value(self.work_day), self.st.text(), self.name.currentText(),
                  self.machine.currentIndex(), self.qty.text(), self.s.text(), self.t.text(),
                  self.e.toPlainText(), self.ops.toPlainText(), self.shift_manual.text()]
        self.settings.setValue(self.draft_key, json.dumps(values, ensure_ascii=False))
        self.settings.sync()
        if self.settings.status()!=QSettings.NoError:
            self.statusBar().showMessage('Не удалось сохранить черновик в профиле Windows.')

    def restore_draft(self, values):
        day, stage, name, machine, qty, setup, total, extra, ops, shift = values
        if (not isinstance(machine,int) or not 0<=machine<self.machine.count()
                or not all(isinstance(v,str) for v in (day,stage,name,qty,setup,total,extra,ops,shift))):
            raise ValueError
        date = QDate.fromString(self.r.validate_date(day), 'yyyy-MM-dd')
        if not self.confirm('Невнесённый черновик',
                f'{date.toString("dd.MM.yyyy")} · {name} · {total} ч\n'
                'Восстановить ввод? Перед внесением проверьте историю.') and self.confirm(
                'Удаление черновика','Удалить черновик? При отмене данные вернутся в поля ввода.'):
            self.remove_draft()
            return
        self.work_day.setDate(date)
        self.st.setText(stage)
        self.name.setEditText(name)
        self.machine.setCurrentIndex(machine)
        self.match()
        if self.qty.isEnabled():
            self.qty.setText(qty)
        self.s.setText(setup)
        self.t.setText(total)
        self.e.setPlainText(extra)
        self.ops.setPlainText(ops)
        if not self.r.shift_locked(day):
            self.shift_manual.setText(shift)
        elif shift:
            self.notice('Черновик', 'Смена уже закреплена. Ручной лимит не применён.')
        self.statusBar().showMessage('Черновик восстановлен. Проверьте данные перед внесением.')

    def undo_report(self):
        if not self.journal_active:
            return
        if not self.r.undo_action:
            self.statusBar().showMessage('Нет действия для отмены в этом сеансе.',5000)
            return
        if self.has_draft():
            raise ValueError('Сначала завершите или очистите ввод, чтобы не потерять черновик.')
        action = self.r.undo_action[0]
        if self.confirm('Отмена действия',f'Отменить {action}? Перед отменой будет создана копия.'):
            self.r.undo()
            self.clear()
            self.refresh()
            self.statusBar().showMessage('Отменено последнее действие. Выгруженные файлы не изменены.',6000)

    def recovery_tab(self, tabs):
        page = QWidget()
        layout = QVBoxLayout(page)
        view = QTextEdit()
        view.setReadOnly(True)
        layout.addWidget(view)
        report = self.r if self.journal_active else None
        view.setPlainText('Проверка не меняет отчёт. Для восстановления выберите копию ниже.'
                          if report else 'Выберите файл из Backup. Рабочий отчёт открывать не требуется.')
        files = QComboBox()
        files.setMinimumWidth(100)
        files.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        file_row = QHBoxLayout()
        self.picker(file_row, files, 'Выбрать резервную копию')
        layout.addLayout(file_row)
        if report:
            try:
                for file in copies(report.path):
                    files.addItem(file.name,str(file))
            except OSError as exc:
                view.setPlainText(f'Не удалось открыть Backup. {exc}')
        row = QHBoxLayout()
        layout.addLayout(row)

        def check():
            view.clear()
            errors,warnings,counts = diagnose(report)
            issues,_,_ = report.report_checks()
            lines = ['Обнаружены ошибки' if errors else 'Структура и связи в порядке', counts,
                     'Проверены база SQLite, позиции, часы, даты, итоги, график и отметки 1С.']
            lines.extend(errors)
            if issues:
                lines.extend(['Замечания по учёту',*issues])
            if warnings:
                lines.extend(['Предупреждения',*warnings])
            view.setPlainText('\n'.join(lines))

        def choose():
            file,_ = QFileDialog.getOpenFileName(page,'Выберите резервную копию',
                str((report.path.parent if report else self.folder)/'Backup'),'Отчёты (*.cncr)')
            if file:
                files.insertItem(0,Path(file).name,file)
                files.setCurrentIndex(0)
                preview()

        def preview():
            view.clear()
            if not files.currentData():
                raise ValueError('Выберите файл резервной копии.')
            source = Path(files.currentData())
            view.setPlainText(str(source)+'\n'+inspect_copy(source))
            return source

        def restore():
            source = preview()
            folder = report.path.parent if report else self.folder
            path = self.restore_to_new_file(page, source, folder)
            if path:
                self.notice('Готово',f'Создан файл {path}\nОткройте его с главной страницы.')

        files.currentIndexChanged.connect(view.clear)
        if report:
            self.button('Диагностика', check, row)
        self.button('Выбрать копию', choose, row)
        self.button('Просмотр', preview, row)
        self.button('Восстановить в новый файл', restore, row)
        tabs.addTab(page,'Состояние и восстановление')
