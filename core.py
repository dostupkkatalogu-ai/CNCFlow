import sqlite3, re, datetime, tempfile, os, calendar
from decimal import Decimal
from contextlib import contextmanager, closing
from work_text import phrases
from pathlib import Path
from copy import deepcopy
from docx import Document
from docx.table import _Row
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.shared import Cm
from docx.oxml import OxmlElement
from calendar_core import CalendarMixin,SCHEMA
from recovery import check_database, check_working_path, database_uri, new_report_file, snapshot, restore_snapshot, copies
from schedules import PEOPLE

MACHINES=['Токарный центр №1','Фрезерный центр №2','Пятиосевой обрабатывающий центр №3']
DEFAULT_SHIFT=Decimal('11.5')
MONTHS='Январь Февраль Март Апрель Май Июнь Июль Август Сентябрь Октябрь Ноябрь Декабрь'.split()
MAX_QUANTITY = 10_000_000


class TimeLimitError(ValueError):
    """The entered work time exceeds the daily or monthly allowance."""


def validate_machine(index: int) -> None:
    # bool — подкласс int, но в базе True превратился бы в индекс 1.
    if type(index) is not int or not 0 <= index < len(MACHINES):
        raise ValueError('Выберите рабочий центр из списка.')


def hours(s):
 s=str(s).strip().replace(',','.') or '0'
 if not re.fullmatch(r'\d+(?:\.\d{1,4})?',s): raise ValueError('Введите десятичные часы (до 4 знаков после запятой).')
 return Decimal(s)
def fmt(n):
 s=format(Decimal(n),'f'); return (s.rstrip('0').rstrip('.') if '.' in s else s).replace('.',',')
def key(s): return ' '.join(s.split()).casefold()
def stage(s):
 s=re.sub(r'^ВТБХ-','',s.strip(),flags=re.I).strip()
 if not re.fullmatch(r'[0-9]+(?:\.[0-9]+)*',s): raise ValueError('Номер этапа должен содержать только цифры и точки между группами цифр.')
 return 'ВТБХ-'+s
class Report(CalendarMixin):
 undo_action=None
 track_changes=False
 def __init__(self, path, meta=None, planned=None, *, vacations=()):
  self.path = Path(path)
  self._migration_notice_pending = False
  if str(path) == ':memory:' and meta is not None:
   self.db = sqlite3.connect(':memory:')
   try:
    self._initialize(meta, planned, vacations)
   except Exception:
    self.db.close()
    raise
   return

  if meta is not None:
   with new_report_file(self.path) as tmp:
    with closing(sqlite3.connect(tmp)) as self.db:
     self._initialize(meta, planned, vacations)
     check_database(self.db, full=True)
  else:
   check_working_path(self.path)

  # Открытие существующего отчёта не должно создавать пустой файл.
  try:
   self.db = sqlite3.connect(database_uri(self.path) + '?mode=rw', uri=True)
  except sqlite3.OperationalError as exc:
   raise ValueError('Не удалось открыть отчёт. Проверьте наличие файла и доступ к нему.') from exc
  try:
   try:
    self._configure()
    check_database(self.db, legacy=True)
   except Exception as exc:
    raise ValueError(f'Не удалось проверить отчёт. {exc}\nОткройте «Настройки» → «Состояние и восстановление» на главной.') from exc
   self.meta = dict(self.db.execute('SELECT * FROM meta').fetchone())
   self._migrate()
  except Exception:
   self.db.close()
   raise

 def _configure(self):
  self.db.row_factory = sqlite3.Row
  self.db.execute('PRAGMA foreign_keys=ON')
  self._version = self.db.execute('PRAGMA data_version').fetchone()[0]

 def _initialize(self, meta, planned, vacations):
  self._configure()
  self.db.executescript('CREATE TABLE meta(person TEXT, month INTEGER, year INTEGER, norm TEXT); CREATE TABLE parts(id INTEGER PRIMARY KEY, stage TEXT, name TEXT, machine INTEGER, qty INTEGER, sk TEXT, nk TEXT, UNIQUE(sk,nk,machine)); CREATE TABLE work(id INTEGER PRIMARY KEY, part INTEGER REFERENCES parts(id) ON DELETE CASCADE, stamp TEXT, setup TEXT, total TEXT, extra TEXT, work_date TEXT, operations_1c TEXT NOT NULL DEFAULT \'\'); CREATE TABLE shifts(work_date TEXT PRIMARY KEY, duration TEXT NOT NULL);')
  self.db.execute('INSERT INTO meta VALUES(?,?,?,?)', meta)
  for sql in SCHEMA.values():
   self.db.execute(sql)
  self.db.commit()
  self.meta = dict(self.db.execute('SELECT * FROM meta').fetchone())
  if planned is not None:
   self.attach_plan(planned)
  for start, end in vacations:
   self.save_absence('vacation', start, end)

 def _migrate(self):
  columns = {r['name'] for r in self.db.execute('PRAGMA table_info(work)')}
  missing_shifts = self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='shifts'").fetchone() is None
  missing_calendar = self.calendar_schema()
  if not missing_shifts and not missing_calendar and {'work_date', 'operations_1c'} <= columns:
   return

  self.backup()
  # Повторная проверка версии уже под блокировкой, как при обычной записи.
  with self.writing():
   for sql in missing_calendar:
    self.db.execute(sql)
   if 'work_date' not in columns:
    self.db.execute('ALTER TABLE work ADD COLUMN work_date TEXT')
   if missing_shifts:
    self.db.execute('CREATE TABLE shifts(work_date TEXT PRIMARY KEY, duration TEXT NOT NULL)')
   if 'operations_1c' not in columns:
    self.db.execute("ALTER TABLE work ADD COLUMN operations_1c TEXT NOT NULL DEFAULT ''")
    self.db.execute("UPDATE work SET operations_1c=COALESCE(extra,'')")
    self._migration_notice_pending = self.db.execute(
        "SELECT 1 FROM work WHERE TRIM(operations_1c)<>'' LIMIT 1").fetchone() is not None

 @property
 def migrated_operations(self):
  return self._migration_notice_pending
 def take_migration_notice(self):
  """Consume the one-time reminder without changing the report file."""
  pending=self._migration_notice_pending
  self._migration_notice_pending=False
  return pending
 def assert_current(self):
  if self.db.execute('PRAGMA data_version').fetchone()[0]!=self._version:
   raise ValueError('Файл изменён в другой программе. Откройте отчёт заново, чтобы увидеть актуальные данные.')
 @contextmanager
 def writing(self,action=None):
  # Detect stale IDs or a changed norm before any write, while holding the writer lock.
  with self.db:
   self.db.execute('BEGIN IMMEDIATE')
   self.assert_current()
   before=snapshot(self.db) if self.track_changes and action else None
   changes=self.db.total_changes
   yield
   changed=self.db.total_changes!=changes and (before is None or snapshot(self.db)!=before)
  if changed:
   self.undo_action=(action,before) if before is not None else None
 def undo(self):
  if not self.undo_action:raise ValueError('В этом сеансе нет действия для отмены.')
  _,previous=self.undo_action
  self.backup()
  with self.writing():
   restore_snapshot(self.db,previous)
  self.undo_action=None
  self.meta=dict(self.db.execute('SELECT * FROM meta').fetchone())
 def set_norm(self,value):
  from schedules import plan_total
  n=hours(value)
  with self.writing('изменение нормы'):
   plan=self.plan()
   if plan is not None and n!=plan_total(plan):
    raise ValueError('Норма определяется графиком сотрудника.')
   if n<=0 or n<self.actual():
    raise ValueError('Норма должна быть положительной и не ниже отработанного времени.')
   self.db.execute('UPDATE meta SET norm=?',(str(n),))
  self.meta['norm']=str(n)
 def month_bounds(self):
  y,m=int(self.meta['year']),int(self.meta['month'])
  return datetime.date(y,m,1),datetime.date(y,m,calendar.monthrange(y,m)[1])
 def validate_date(self,value):
  if isinstance(value,datetime.datetime):value=value.date()
  if isinstance(value,datetime.date):value=value.isoformat()
  try:d=datetime.date.fromisoformat(str(value))
  except (TypeError,ValueError):raise ValueError('Укажите корректную дату выполнения работ.')
  start,end=self.month_bounds()
  if not start<=d<=end:raise ValueError('Дата выполнения должна находиться в отчётном месяце.')
  return d.isoformat()
 def undated_count(self):
  return self.db.execute("SELECT COUNT(*) FROM work WHERE work_date IS NULL OR work_date=''").fetchone()[0]
 def day_total(self,date,exclude_work=None):
  date=self.validate_date(date)
  return sum((Decimal(r['total']) for r in self.db.execute('SELECT id,total FROM work WHERE work_date=?',(date,)) if r['id']!=exclude_work),Decimal(0))
 def check_day(self,date,total,exclude_work=None,previous=None):
  if date is None:return
  date=self.validate_date(date)
  total=Decimal(total)
  used=self.day_total(date,exclude_work)
  limit=self.shift_duration(date)
  # A v1.3 report may already exceed the daily limit. Allow a correction that
  # reduces or leaves unchanged the excess on the same day, never a new excess.
  if (used+total>limit or (limit==0 and previous is None)) and not (previous is not None and total<=Decimal(previous)):
   raise TimeLimitError(f'Превышена продолжительность смены за {datetime.date.fromisoformat(date):%d.%m.%Y}.\n\nСмена: {fmt(limit)} ч\nУже учтено: {fmt(used)} ч\nВводимое время: {fmt(total)} ч\nПревышение: {fmt(used+total-limit)} ч\nМаксимально допустимый ввод: {fmt(max(Decimal(0),limit-used))} ч')
 def parts(self): return list(self.db.execute('SELECT * FROM parts ORDER BY id'))
 def history(self,p): return list(self.db.execute('SELECT * FROM work WHERE part=? ORDER BY id',(p,)))
 def actual(self): return sum((Decimal(r[0]) for r in self.db.execute('SELECT total FROM work')),Decimal(0))
 def check(self,s,t,old=0):
  s,t=hours(s),hours(t)
  if t<=0:raise ValueError('Общее время должно быть больше нуля. Наладка может быть равна нулю.')
  if s>t: raise ValueError('Наладка превышает общее время.')
  self.assert_current()
  used=self.actual()-Decimal(old); norm=Decimal(self.meta['norm'])
  if used+t>norm: raise TimeLimitError(f'Превышена месячная норма часов.\n\nНорма: {fmt(norm)} ч\nУже учтено: {fmt(used)} ч\nВводимое время: {fmt(t)} ч\nПревышение: {fmt(used+t-norm)} ч\nМаксимально допустимый ввод: {fmt(norm-used)} ч')
  return str(s),str(t)
 def add(self,st,name,m,q,s,t,e,work_date=None,operations_1c=''):
  validate_machine(m)
  work_date=self.validate_date(work_date) if work_date is not None else None
  st=stage(st); name=name.strip(); s,t=self.check(s,t); self.check_day(work_date,t)
  if not name or not re.fullmatch(r'[0-9]+',str(q)) or int(q)<=0 or int(q)>MAX_QUANTITY: raise ValueError('Укажите деталь и целое положительное количество.')
  with self.writing('добавление операции'):
   self.db.execute('INSERT OR IGNORE INTO parts(stage,name,machine,qty,sk,nk) VALUES(?,?,?,?,?,?)',(st,name,m,int(q),key(st),key(name)))
   p=self.db.execute('SELECT id FROM parts WHERE sk=? AND nk=? AND machine=?',(key(st),key(name),m)).fetchone()[0]
   self.db.execute('INSERT INTO work(part,stamp,setup,total,extra,work_date,operations_1c) VALUES(?,?,?,?,?,?,?)',(p,datetime.datetime.now().isoformat(timespec='seconds'),s,t,e.strip(),work_date,operations_1c.strip()))
   self.invalidate_days([work_date])
  return p
 def edit_work(self,w,s,t,e,work_date=None,operations_1c=None,*,backup=False):
  self.assert_current()
  if work_date is not None:work_date=self.validate_date(work_date)
  old=self.db.execute('SELECT total,setup,work_date,operations_1c FROM work WHERE id=?',(w,)).fetchone()
  if old is None:raise ValueError('Эта запись уже удалена. Откройте историю заново.')
  s,t=self.check(s,t,old['total'])
  target=work_date if work_date is not None else old['work_date']
  self.check_day(target,t,exclude_work=w,previous=old['total'] if target==old['work_date'] else None)
  if backup:
   self.backup()
  with self.writing('изменение операции'):
   self.db.execute('UPDATE work SET setup=?,total=?,extra=?,work_date=COALESCE(?,work_date),operations_1c=COALESCE(?,operations_1c) WHERE id=?',(s,t,e.strip(),work_date,operations_1c.strip() if operations_1c is not None else None,w))
   if target!=old['work_date'] or Decimal(s)!=Decimal(old['setup']) or Decimal(t)!=Decimal(old['total']) or (operations_1c is not None and operations_1c.strip()!=old['operations_1c']):
    self.invalidate_days([target,old['work_date']])
 def delete_work(self,w):
  with self.writing('удаление операции'):
   old=self.db.execute('SELECT work_date FROM work WHERE id=?',(w,)).fetchone()
   if old:self.invalidate_days([old['work_date']])
   self.db.execute('DELETE FROM work WHERE id=?',(w,)); self.db.execute('DELETE FROM parts WHERE NOT EXISTS(SELECT 1 FROM work WHERE part=parts.id)')
 def edit_part(self,p,st,name,m,q,*,backup=False):
  self.assert_current()
  validate_machine(m)
  if not name.strip() or not re.fullmatch(r'[0-9]+',str(q)) or int(q)<=0 or int(q)>MAX_QUANTITY: raise ValueError('Проверьте название и количество.')
  st=stage(st)
  if self.db.execute('SELECT 1 FROM parts WHERE sk=? AND nk=? AND machine=? AND id<>?',
                     (key(st), key(name), m, p)).fetchone():
   raise ValueError('Такая позиция уже существует. Выберите другую комбинацию этапа, детали и рабочего центра.')
  old=self.db.execute('SELECT * FROM parts WHERE id=?',(p,)).fetchone()
  if old is None:
   raise ValueError('Эта позиция уже удалена. Откройте отчёт заново.')
  if backup:
   self.backup()
  with self.writing('изменение позиции'):
   self.db.execute('UPDATE parts SET stage=?,name=?,machine=?,qty=?,sk=?,nk=? WHERE id=?',(st,name.strip(),m,int(q),key(st),key(name),p))
   if (old['stage'],old['name'],old['machine'],old['qty'])!=(st,name.strip(),m,int(q)):
    self.invalidate_days([r['work_date'] for r in self.history(p)])
 def delete_part(self,p):
  with self.writing('удаление позиции'):
   self.invalidate_days([r['work_date'] for r in self.history(p)])
   # В старом файле может отсутствовать ON DELETE CASCADE. Не оставляем
   # операции, которые получит следующая позиция с тем же id.
   self.db.execute('DELETE FROM work WHERE part=?',(p,))
   self.db.execute('DELETE FROM parts WHERE id=?',(p,))
 def rows(self):
  """Все операции одним запросом. Порядок позиций и описаний задают их id."""
  histories = {}
  for work in self.db.execute('SELECT part, setup, total, extra FROM work ORDER BY id'):
   histories.setdefault(work['part'], []).append(work)

  groups = {}
  for part in self.parts():
   history = histories.get(part['id'], ())
   extras = {}
   for work in history:
    for phrase in phrases(work['extra']):
     extras.setdefault(key(phrase), phrase)
   row = dict(part)
   row.update(
    setup=sum((Decimal(work['setup']) for work in history), Decimal(0)),
    total=sum((Decimal(work['total']) for work in history), Decimal(0)),
    extra=', '.join(extras.values()),
   )
   by_name = groups.setdefault(part['sk'], {})
   by_name.setdefault(part['nk'], []).append(row)
  return [row for names in groups.values() for centers in names.values() for row in centers]
 def summary(self):
  rows=self.rows(); actual=self.actual(); norm=Decimal(self.meta['norm']); out=[]
  for i,m in enumerate(MACHINES):
   a=[r for r in rows if r['machine']==i]; s=sum((r['setup'] for r in a),Decimal(0)); t=sum((r['total'] for r in a),Decimal(0)); q=sum(r['qty'] for r in a)
   out.append([m,fmt(s),fmt(t),str(q),fmt(norm),f'{t/norm*100:.2f}'.replace('.',','),f'{s/actual*100:.2f}'.replace('.',',') if actual else '—'] if a else [m,'—','—','—',fmt(norm),'—','—'])
  return out
 def backup(self):
  self.assert_current()
  folder=self.path.parent/'Backup'
  folder.mkdir(exist_ok=True)
  prefix=self.path.stem+'_'
  stamp=datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
  target=folder/(prefix+stamp+'.cncr')
  fd,temp=tempfile.mkstemp(prefix='.copy-',suffix='.tmp',dir=folder)
  os.close(fd)
  try:
   with closing(sqlite3.connect(temp)) as dest:
    self.db.backup(dest)
   self.assert_current()
   os.replace(temp,target)
  finally:
   Path(temp).unlink(missing_ok=True)
  # Match the entire generated basename, never a user-supplied glob or a prefix.
  for p in copies(self.path)[10:]:p.unlink(missing_ok=True)
 def export(self,template,dest):
  self.assert_current()
  doc=Document(template); p=doc.paragraphs[1]; p.runs[0].text=self.meta['person']; p.runs[2].text=MONTHS[self.meta['month']-1]; p.runs[3].text=' '+str(self.meta['year'])
  t,cont,summary=doc.tables; sample=deepcopy(t.rows[1]._tr)
  for r in list(t.rows)[1:]: t._tbl.remove(r._tr)
  cont._tbl.getparent().remove(cont._tbl)
  for p in doc.paragraphs:
   if p.text=='Продолжение таблицы': p._p.getparent().remove(p._p)
  def put(c,v):
   p=c.paragraphs[0]
   if p.runs:
    p.runs[0].text=str(v)
    for r in p.runs[1:]: r.text=''
   else: p.add_run(str(v))
   for p2 in c.paragraphs[1:]: p2._p.getparent().remove(p2._p)
  t.rows[0]._tr.get_or_add_trPr().append(OxmlElement('w:tblHeader'))
  for r in self.rows():
   tr=deepcopy(sample); t._tbl.append(tr); row=_Row(tr,t)
   for c,v in zip(row.cells,[r['stage'],r['name'],MACHINES[r['machine']],fmt(r['setup']) if r['setup'] else '',fmt(r['total']),r['qty'],r['extra']]): put(c,v)
  # Keep the original overall width; make room for the two long time headings.
  widths=[3.12,4.65,5.15,2.35,3.05,1.75,5.75]
  t.autofit=False
  for col,w in zip(t.columns,widths): col.width=Cm(w)
  for row in t.rows:
   for c,w in zip(row.cells,widths): c.width=Cm(w)
   trpr=row._tr.get_or_add_trPr()
   if trpr.find('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}cantSplit') is None: trpr.append(OxmlElement('w:cantSplit'))
  put(t.cell(0,3),'Время\nналадки, ч')
  put(t.cell(0,4),'Общее время\nизготовления, ч')
  for i,vals in enumerate(self.summary(),1):
   for j,v in enumerate(vals): put(summary.cell(i,j),v)
  c=summary.cell(1,4).merge(summary.cell(3,4)); put(c,fmt(self.meta['norm'])); c.vertical_alignment=WD_CELL_VERTICAL_ALIGNMENT.CENTER
  dest=Path(dest)
  fd,tmp=tempfile.mkstemp(suffix='.docx',dir=dest.parent); os.close(fd)
  try:
   doc.save(tmp)
   self.assert_current()
   os.replace(tmp, dest)
  finally:
   if os.path.exists(tmp): os.unlink(tmp)
