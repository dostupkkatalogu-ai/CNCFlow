"""Таблицы Qt, ручные ширины столбцов и поиск по уже загруженному журналу."""
from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem

from core import MACHINES, fmt, key


class AdaptiveTable(QTableWidget):
    """Распределяет свободное место с учётом заданных вручную ширин."""
    def __init__(self, rows, columns, parent=None):
        super().__init__(rows, columns, parent)
        self._base = []
        self._floor = []
        self._flex = []
        self._pinned = set()
        self._fitting = False
        self._configured = False
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.timeout.connect(self.fit_columns)
        self.viewport().installEventFilter(self)
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(35)
        header.sectionResized.connect(self._manual_resize)
        header.sectionHandleDoubleClicked.connect(self._auto_one)
        self.setWordWrap(True)
        self.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalHeader().hide()

    def configure(self, widths, flex, pinned=(), floors=None):
        self._base = list(widths)
        self._floor = list(floors or [35] * len(widths))
        self._flex = list(flex)
        self._pinned = {int(index) for index in pinned if int(index) in self._flex}
        self._configured = True
        self.fit_columns()

    def eventFilter(self, obj, event):
        if obj is self.viewport() and event.type() == QEvent.Type.Resize:
            self.schedule_fit()
        return super().eventFilter(obj, event)

    def schedule_fit(self):
        if self._configured and not self._fitting:
            self._fit_timer.start(70)

    def _auto_one(self, index):
        if self._configured:
            self.resizeColumnToContents(index)
            self.schedule_fit()

    def _manual_resize(self, index, old, new):
        if not self._configured or self._fitting:
            return
        self._base[index] = max(new, self._floor[index])
        if index in self._flex:
            self._pinned.add(index)
        self._fit_timer.start(160)

    def _column_widths(self, available):
        widths = [max(base, floor) for base, floor in zip(self._base, self._floor)]
        elastic = [i for i in self._flex if i not in self._pinned] or self._flex[-1:]
        # Повторы индексов задают вес при расширении. При сжатии каждый
        # столбец участвует один раз за проход, пока не достигнет минимума.
        deficit = max(0, sum(widths) - available)
        shrinkable = list(dict.fromkeys(elastic))
        while deficit and shrinkable:
            step = (deficit + len(shrinkable) - 1) // len(shrinkable)
            for index in shrinkable:
                cut = min(step, deficit, widths[index] - self._floor[index])
                widths[index] -= cut
                deficit -= cut
            shrinkable = [i for i in shrinkable if widths[i] > self._floor[i]]
        if elastic:
            spare = max(0, available - sum(widths))
            share, remainder = divmod(spare, len(elastic))
            for order, index in enumerate(elastic):
                widths[index] += share + (order < remainder)
        return widths

    def fit_columns(self):
        if not self._configured or self._fitting:
            return
        self._fitting = True
        try:
            changed = False
            for index, width in enumerate(self._column_widths(self.viewport().width())):
                if self.columnWidth(index) != width:
                    self.setColumnWidth(index, width)
                    changed = True
            if changed:
                self.resizeRowsToContents()
        finally:
            self._fitting = False

    def reset_widths(self, widths):
        self._base = list(widths)
        self._pinned.clear()
        self.fit_columns()

    def fit_height(self, min_row=35):
        self.resizeRowsToContents()
        for index in range(self.rowCount()):
            self.setRowHeight(index, max(min_row, self.rowHeight(index)))
        rows_height = sum(self.rowHeight(i) for i in range(self.rowCount()))
        height = self.horizontalHeader().height() + rows_height + 2 * self.frameWidth() + 4
        if self.horizontalHeader().length() > self.viewport().width():
            height += self.horizontalScrollBar().sizeHint().height()
        self.setFixedHeight(height)
        return height


class JournalTable(AdaptiveTable):
    """Один снимок строк на обновление журнала, без запросов при наборе текста."""

    def __init__(self):
        super().__init__(0, 7)
        self._entries = []
        self.visible_rows = []

    def load_rows(self, rows, search_text: str):
        self._entries = [(key(row['stage'] + ' ' + row['name']), row) for row in rows]
        metrics = self.fontMetrics()
        longest = max((metrics.horizontalAdvance(row['stage']) for row in rows), default=0)
        self._floor[0] = max(185, longest + 24)
        self.filter_rows(search_text, reload=True)

    def filter_rows(self, text: str, *, reload=False):
        query = key(text)
        matches = [row for search_key, row in self._entries if query in search_key]
        if not reload and matches == self.visible_rows:
            self.setCurrentCell(-1, -1)
            return
        self.visible_rows = matches
        self.clearContents()
        self.setRowCount(len(matches))
        for i, row in enumerate(matches):
            values = (row['stage'], row['name'], MACHINES[row['machine']], fmt(row['setup']),
                      fmt(row['total']), str(row['qty']), row['extra'])
            for j, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                alignment = Qt.AlignCenter if j in (3, 4, 5) else Qt.AlignVCenter | Qt.AlignLeft
                item.setTextAlignment(alignment)
                self.setItem(i, j, item)
        self.fit_columns()
        self.resizeRowsToContents()
