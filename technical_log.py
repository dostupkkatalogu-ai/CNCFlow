"""Локальная диагностика. Текст исключений может содержать данные отчёта."""
import logging
import sys
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path
from traceback import walk_tb

from app_version import VERSION


_logger = logging.Logger('CNCFlow')
_modules = {
    'app', 'core', 'calendar_core', 'calendar_ui', 'export_1c', 'glass_editor',
    'glass_options', 'instance', 'liquid', 'presets', 'recovery', 'recovery_ui',
    'report_tables', 'schedules', 'ui_helpers', 'window_frame', 'work_text',
}


def record_error(error: BaseException, *, unhandled=False):
    if not _logger.handlers:
        return
    # Ввод пользователя, включая превышение лимита, не является сбоем.
    if not unhandled and isinstance(error, ValueError):
        error = error.__cause__
        if error is None or isinstance(error, ValueError):
            return
    try:
        locations = []
        for frame, line in walk_tb(error.__traceback__):
            module = Path(frame.f_code.co_filename).stem
            if module in _modules:
                locations.append(f'{module}:{line}')
        codes = []
        for name in ('winerror', 'errno', 'sqlite_errorcode'):
            code = getattr(error, name, None)
            if type(code) is int:
                codes.append(f'{name}={code}')
        # Передаём только технические поля. Без str(error), путей и локальных переменных.
        _logger.error('%s %s %s', type(error).__name__, ' '.join(codes),
                      ' → '.join(locations[-5:]) or 'внешний модуль')
    except Exception:
        # Сбой диагностики не должен скрыть исходное исключение.
        return


@contextmanager
def technical_log(directory: Path):
    """Работает только внутри основного экземпляра приложения."""
    handler = RotatingFileHandler(directory / 'errors.log', maxBytes=256 * 1024,
                                  backupCount=2, encoding='utf-8', delay=True)
    if sys.platform == 'win32':
        os_version = 'Windows ' + '.'.join(map(str, sys.getwindowsversion()[:3]))
    else:
        os_version = sys.platform
    handler.setFormatter(logging.Formatter(
        f'%(asctime)s CNC Flow {VERSION} | {os_version} | Python {sys.version.split()[0]} | %(message)s'))
    previous = sys.excepthook

    def exception_hook(kind, error, trace):
        record_error(error, unhandled=True)
        previous(kind, error, trace)

    _logger.addHandler(handler)
    sys.excepthook = exception_hook
    try:
        yield
    except Exception as error:
        record_error(error, unhandled=True)
        raise
    finally:
        sys.excepthook = previous
        _logger.removeHandler(handler)
        handler.close()
