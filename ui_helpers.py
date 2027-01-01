"""Dialog lifetime and defensive loading of the per-user journal layout."""
from PySide6.QtCore import QByteArray, Qt


def run_dialog(dialog, read_result=None):
    """Return only plain results. Read controls before scheduling their deletion."""
    try:
        result = dialog.exec()
        return result if read_result is None else read_result(result)
    finally:
        dialog.deleteLater()


class JournalPreferences:
    """Keep good preferences and reset only invalid values in QSettings."""
    WIDTHS = 'journal_widths_v12'
    PINNED = 'journal_pinned_v12'
    OLD_HEADER = 'journal_header_v11'
    SPLITTER = 'journal_split_v11'
    MACHINE = 'machine'

    def __init__(self, settings):
        self.settings = settings
        self.repaired = []

    def _reset(self, key, label):
        self.settings.remove(key)
        self.repaired.append(label)

    def machine(self, count):
        try:
            index = int(self.settings.value(self.MACHINE, 0))
            if 0 <= index < count:
                return index
        except (TypeError, ValueError, OverflowError):
            pass
        self._reset(self.MACHINE, 'рабочий центр')
        return 0

    def _restore_state(self, widget, key, label, valid):
        if not self.settings.contains(key):
            return False
        saved = self.settings.value(key)
        # Native settings normally return QByteArray. Never pass arbitrary values
        # (in particular large integers) to the Qt binary-state parser.
        if isinstance(saved, (QByteArray, bytes)) and saved:
            previous = widget.saveState()
            try:
                if widget.restoreState(QByteArray(saved)) and valid():
                    return True
            except (TypeError, ValueError, OverflowError):
                pass
            widget.restoreState(previous)
        self._reset(key, label)
        return False

    def columns(self, table, defaults, flexible):
        header = table.horizontalHeader()
        count = len(defaults)
        widths = list(defaults)
        if self.settings.contains(self.WIDTHS):
            saved = self.settings.value(self.WIDTHS)
            if not isinstance(saved, (list, tuple)) or len(saved) != count:
                self._reset(self.WIDTHS, 'ширина столбцов')
            else:
                # One damaged width need not reset all other custom columns.
                repaired = False
                for i, raw_width in enumerate(saved):
                    try:
                        width = int(raw_width)
                        if not 0 < width <= header.maximumSectionSize():
                            raise ValueError
                        widths[i] = max(header.minimumSectionSize(), width)
                    except (TypeError, ValueError, OverflowError):
                        repaired = True
                if repaired:
                    self.settings.setValue(self.WIDTHS, widths)
                    self.repaired.append('ширина столбцов')
        elif self._restore_state(
            header, self.OLD_HEADER, 'заголовки таблицы',
            lambda: header.count() == count and header.orientation() == Qt.Orientation.Horizontal
                    and all(table.columnWidth(i) > 0 for i in range(count)),
        ):
            widths = [table.columnWidth(i) for i in range(count)]

        raw = self.settings.value(self.PINNED, [])
        if not isinstance(raw, (tuple, list)):
            raw = [] if raw is None or raw == '' else [raw]
        try:
            pinned = {int(x) for x in raw}
            if not pinned.issubset(flexible):
                raise ValueError
        except (TypeError, ValueError, OverflowError):
            self._reset(self.PINNED, 'закрепление столбцов')
            pinned = set()
        return widths, pinned

    def restore_splitter(self, splitter, defaults):
        restored = self._restore_state(
            splitter, self.SPLITTER, 'положение разделителя',
            lambda: splitter.orientation() == Qt.Orientation.Horizontal
                    and len(splitter.sizes()) == len(defaults),
        )
        if not restored:
            splitter.setSizes(defaults)

    def status(self):
        if not self.repaired:
            return 'Отчёт открыт'
        self.settings.sync()
        return 'Восстановлены стандартные настройки — ' + ', '.join(self.repaired) + '.'
