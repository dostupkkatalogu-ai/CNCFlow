"""Проверки и восстановление SQLite без изменения исходного файла."""
from contextlib import closing, contextmanager
from pathlib import Path
from decimal import Decimal
import datetime
import os
import re
import sqlite3
import tempfile

from calendar_core import ABSENCE_NAMES
from schedules import plan_total

TABLES = ('meta', 'parts', 'work', 'shifts', 'absences', 'transfers')
FIELDS = {
    'meta': 'person month year norm',
    'parts': 'id stage name machine qty sk nk',
    'work': 'id part stamp setup total extra work_date operations_1c',
    'shifts': 'work_date duration',
    'absences': 'id kind start end hours',
    'transfers': 'work_date signature',
    'report_plan': 'id days',
}


def check_database(db, *, full=False, legacy=False):
    pragma = 'integrity_check' if full else 'quick_check'
    for row in db.execute('PRAGMA '+pragma):
        if row[0] != 'ok':
            raise ValueError('Повреждена база SQLite. '+row[0])
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table, fields in FIELDS.items():
        if legacy and table not in tables and table not in ('meta','parts','work'):
            continue
        required = set(fields.split())
        if legacy and table == 'work':
            required -= {'work_date','operations_1c'}
        columns = {r[1] for r in db.execute(f'PRAGMA table_info({table})')}
        if table not in tables or not required <= columns:
            raise ValueError(f'Нарушена структура отчёта. Проверьте таблицу {table}.')
    meta = db.execute('SELECT person,month,year,norm FROM meta').fetchall()
    if len(meta) != 1:
        raise ValueError('Не удалось определить сотрудника и период отчёта.')
    person, month, year, norm = meta[0]
    if not person or not re.fullmatch(r'\d+(?:\.\d{1,4})?', str(norm)) or Decimal(norm)<=0:
        raise ValueError('Проверьте сотрудника и норму отчёта.')
    datetime.date(year,month,1)
    from core import MACHINES
    if db.execute("SELECT 1 FROM parts WHERE typeof(machine)!='integer' OR machine<0 OR machine>=?",
                  (len(MACHINES),)).fetchone():
        raise ValueError('В отчёте есть неизвестный рабочий центр.')
    if db.execute('PRAGMA foreign_key_check').fetchone() or db.execute(
            'SELECT 1 FROM work w LEFT JOIN parts p ON w.part=p.id WHERE p.id IS NULL').fetchone():
        raise ValueError('Обнаружена операция без соответствующей позиции.')
    return person, month, year


class BackupPathError(ValueError):
    """Обычное открытие через Report разрешает запись и миграции."""


def check_working_path(path: Path) -> None:
    # Проверяем и выбранный путь, и цель ссылки. Рядом с Backup ограничений нет.
    if path.parent.name.casefold() == 'backup' or path.resolve().parent.name.casefold() == 'backup':
        raise BackupPathError(
            'В папке Backup нельзя вести отчёт. Выберите другую папку или восстановите '
            'копию в новый файл через «Настройки» → «Состояние и восстановление».')


def database_uri(path: Path) -> str:
    uri = path.absolute().as_uri()
    # Для UNC SQLite принимает //сервер/ресурс в пути, а не в имени хоста URI.
    if os.name == 'nt' and not uri.startswith('file:///'):
        return 'file:////' + uri.removeprefix('file://')
    return uri


def copies(path):
    folder = path.parent/'Backup'
    if not folder.exists():
        return []
    pattern = re.compile(re.escape(path.stem)+r'_[0-9]{8}_[0-9]{6}_[0-9]{6}\.cncr')
    return sorted((p for p in folder.iterdir() if pattern.fullmatch(p.name)
                   and not p.is_symlink() and p.is_file()), reverse=True)


@contextmanager
def new_report_file(destination: Path):
    """Подготовить базу рядом с целью. Даже при гонке не заменять чужой файл."""
    check_working_path(destination)
    if destination.exists():
        raise ValueError('Файл уже существует. Укажите другое имя.')
    fd, tmp = tempfile.mkstemp(dir=destination.parent, suffix='.tmp')
    os.close(fd)
    try:
        yield tmp
        try:
            if os.name == 'nt':
                os.rename(tmp, destination)
            else:
                os.link(tmp, destination)
        except FileExistsError:
            raise ValueError('Файл уже существует. Укажите другое имя.') from None
    finally:
        Path(tmp).unlink(missing_ok=True)


def inspect_copy(path, destination=None):
    path = Path(path).resolve(strict=True)
    with closing(sqlite3.connect(database_uri(path)+'?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        person, month, year = check_database(db, full=True, legacy=True)
        rows = db.execute('SELECT id,stage,name,qty,machine FROM parts ORDER BY id').fetchall()
        columns = {r[1] for r in db.execute('PRAGMA table_info(work)')}
        day = 'work_date' if 'work_date' in columns else 'NULL'
        jobs = db.execute(f'SELECT part,{day},total FROM work ORDER BY id').fetchall()
        n = len(jobs)
        info = [f'{person} · {month:02}.{year} · Позиций {len(rows)} · Операций {n}']
        details = {}
        for part,date,total in jobs:
            details.setdefault(part,[]).append(f'    {date or "Без даты"} · {total} ч')
        from core import MACHINES
        for part,stage,name,qty,machine in rows:
            if not isinstance(machine,int) or not 0<=machine<len(MACHINES):
                raise ValueError(f'Неизвестный РЦ у позиции №{part}.')
            info.append(f'{stage} · {name} · {qty} шт. · {MACHINES[machine]}')
            info.extend(details.get(part,[]))
        if destination is not None:
            dest = Path(destination)
            if dest.suffix.lower() != '.cncr':
                raise ValueError('Выберите новый файл .cncr вне папки Backup.')
            with new_report_file(dest) as tmp:
                with closing(sqlite3.connect(tmp)) as target:
                    db.backup(target)
                    check_database(target, full=True, legacy=True)
        return '\n'.join(info)


def snapshot(db):
    return {t: {row[0]:tuple(row[1:]) for row in db.execute(
                f"SELECT rowid,{','.join(FIELDS[t].split())} FROM {t}")}
            for t in TABLES}


def restore_snapshot(db, previous):
    """Дочерние строки удаляем первыми, позиции восстанавливаем до операций."""
    current = snapshot(db)
    for table in reversed(TABLES):
        extra = current[table].keys() - previous[table].keys()
        if extra:
            db.executemany(f'DELETE FROM {table} WHERE rowid=?', [(i,) for i in extra])
    for table in TABLES:
        fields = FIELDS[table].split()
        assignments = ','.join(f'{f}=?' for f in fields)
        for rid,values in previous[table].items():
            if rid not in current[table]:
                # id INTEGER PRIMARY KEY уже является псевдонимом rowid.
                columns = fields if 'id' in fields else ['rowid',*fields]
                args = values if 'id' in fields else (rid,*values)
                marks = ','.join('?' for _ in args)
                db.execute(f"INSERT INTO {table} ({','.join(columns)}) VALUES ({marks})",args)
            elif values != current[table][rid]:
                db.execute(f'UPDATE {table} SET {assignments} WHERE rowid=?',(*values,rid))
    if snapshot(db)!=previous or db.execute('PRAGMA foreign_key_check').fetchone():
        raise ValueError('Отмена не прошла проверку. Изменения не применены.')


def diagnose(report):
    from core import MACHINES, MAX_QUANTITY, hours, key, stage
    report.assert_current()
    db = report.db
    check_database(db, full=True)
    parts = report.parts()
    errors, warnings = [], []
    if not any(row['table'].lower() == 'parts' and row['from'].lower() == 'part'
               and (row['to'] or 'id').lower() == 'id' and row['on_delete'] == 'CASCADE'
               for row in db.execute('PRAGMA foreign_key_list(work)')):
        warnings.append('В файле нет каскадного удаления операций. При удалении позиции '
                        'эта версия CNC Flow сама удаляет её операции.')
    for p in parts:
        if (not isinstance(p['machine'], int) or not 0<=p['machine']<len(MACHINES)
                or not isinstance(p['qty'], int) or not 1<=p['qty']<=MAX_QUANTITY
                or not p['name'].strip() or key(p['name'])!=p['nk']
                or key(stage(p['stage']))!=p['sk']):
            errors.append(f"Позиция №{p['id']} — проверьте РЦ, количество и название.")
    count = 0
    for w in db.execute('SELECT * FROM work'):
        count += 1
        if w['work_date']:
            report.validate_date(w['work_date'])
        total = hours(w['total'])
        if total <= 0 or hours(w['setup']) > total:
            errors.append(f"Операция №{w['id']} — проверьте часы.")
    for day, value in db.execute('SELECT work_date,duration FROM shifts'):
        report.validate_date(day)
        if not value or hours(value)>Decimal('11.5'):
            errors.append('Недопустимая смена '+day)
    plan = report.plan()
    if plan is not None:
        if not isinstance(plan,dict) or not plan or any(
                report.validate_date(d)!=d or str(v) not in ('11.5','10.5') for d,v in plan.items()):
            errors.append('Нарушен формат закреплённого графика.')
        elif plan_total(plan)!=Decimal(report.meta['norm']):
            warnings.append('Сверьте норму с графиком.')
    for a in report.absences():
        if a['kind'] not in ABSENCE_NAMES:
            errors.append('Неизвестный вид отсутствия.')
        else:
            try:
                report.validate_absence(a['kind'],a['start'],a['end'],a['hours'],a['id'])
            except ValueError as exc:
                warnings.append(str(exc))
    for day, in db.execute('SELECT work_date FROM transfers'):
        if not report.transferred(report.validate_date(day)):
            warnings.append('Устарела отметка 1С за '+day)
    if sum(row['total'] for row in report.rows()) != report.actual():
        errors.append('Сумма часов позиций отличается от итога операций.')
    checked = 0
    try:
        files = copies(report.path)
        if not files:
            warnings.append('Автоматических копий пока нет.')
        for file in files:
            try:
                inspect_copy(file)
                checked += 1
            except (OSError, sqlite3.Error, ValueError, TypeError) as exc:
                warnings.append(f'{file.name} — {exc}')
    except OSError as exc:
        warnings.append(f'Папка Backup недоступна. {exc}')
    report.assert_current()
    return errors, warnings, f'Позиций {len(parts)} · Операций {count} · Читаемых копий {checked}'
