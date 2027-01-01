"""Calendar logic stored inside each monthly report, independent of global settings."""
import datetime,json,hashlib
from decimal import Decimal
from work_text import has_operations
from schedules import month_dates,parse_date,plan_total

DEFAULT=Decimal('11.5')
ABSENCE_NAMES={'vacation':'Отпуск','sick':'Больничный','leave':'Отгул'}
ABSENCE_ICONS={'vacation':'🏖️','sick':'🤒','leave':'🏃'}
SCHEMA={
 'report_plan':"CREATE TABLE report_plan(id INTEGER PRIMARY KEY CHECK(id=1), days TEXT NOT NULL)",
 'absences':"CREATE TABLE absences(id INTEGER PRIMARY KEY, kind TEXT NOT NULL, start TEXT NOT NULL, end TEXT, hours TEXT)",
 'transfers':"CREATE TABLE transfers(work_date TEXT PRIMARY KEY, signature TEXT NOT NULL)"
}
def f(n):
    if n is None:return '—'
    s=format(Decimal(n),'f');return (s.rstrip('0').rstrip('.') if '.' in s else s).replace('.',',')
def parse_hours(value):
    from core import hours
    if not str(value).strip():raise ValueError('Укажите часы.')
    return hours(value)
def date_label(value):return parse_date(value).strftime('%d.%m.%Y')
class CalendarMixin:
    def calendar_schema(self):
        existing={r['name'] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return [sql for name,sql in SCHEMA.items() if name not in existing]
    def plan(self):
        row=self.db.execute('SELECT days FROM report_plan WHERE id=1').fetchone()
        return json.loads(row[0]) if row else None
    def attach_plan(self,plan):
        if not isinstance(plan,dict):raise ValueError('Нет графика на выбранный месяц.')
        checked={}
        for d,v in plan.items():
            d=self.validate_date(d)
            if str(v) not in ('11.5','10.5','11,5','10,5'):raise ValueError('Некорректная продолжительность по графику.')
            checked[d]=str(v).replace(',','.')
        with self.writing():
            saved=self.plan()
            if saved is not None:
                if saved!=checked:raise ValueError('График этого отчёта уже закреплён. Отсутствия задаются в календаре.')
                return
            self.db.execute('INSERT INTO report_plan(id,days) VALUES(1,?)',(json.dumps(checked),))
    def days(self):
        return [d.isoformat() for d in month_dates(int(self.meta['year']),int(self.meta['month']))]
    def planned_hours(self,date):
        date=self.validate_date(date);plan=self.plan()
        return Decimal(plan.get(date,'0')) if plan is not None else None
    def manual_shift(self,date):
        row=self.db.execute('SELECT duration FROM shifts WHERE work_date=?',(self.validate_date(date),)).fetchone()
        return Decimal(row[0]) if row else None
    def baseline(self,date):
        planned=self.planned_hours(date)
        if planned is not None:
            return planned
        return Decimal('10.5') if self.manual_shift(date)==Decimal('10.5') else DEFAULT

    def inactive_overrides(self):
        plan=self.plan()
        if plan is None:return []
        return [r['work_date'] for r in self.db.execute('SELECT * FROM shifts ORDER BY work_date')
                if Decimal(r['duration'])!=Decimal(plan.get(r['work_date'],'0'))]

    def absence(self,date):
        date=self.validate_date(date)
        return self.db.execute("SELECT * FROM absences WHERE start<=? AND (end IS NULL OR end>=?) ORDER BY id LIMIT 1",(date,date)).fetchone()
    def absences(self):
        return list(self.db.execute('SELECT * FROM absences ORDER BY start,id'))
    def absent_hours(self,date,row=None):
        base=self.baseline(date)
        a=row if row is not None else self.absence(date)
        if a is None:return Decimal(0)
        return min(base,Decimal(a['hours'])) if a['hours'] is not None else base
    def available(self,date,absence=None,use_existing=True):
        # The saved schedule is authoritative, including scheduled days off.
        plan=self.planned_hours(date)
        cap=self.manual_shift(date) if plan is None else None
        base=self.baseline(date)
        a=self.absence(date) if use_existing else absence
        absent=self.absent_hours(date,a) if a is not None else Decimal(0)
        return min(base if cap is None else cap,base-absent)

    def shift_duration(self,date):
        return self.available(self.validate_date(date))

    def shift_locked(self,date):
        return (self.plan() is not None or self.absence(date) is not None
                or bool(self.day_records(date)))

    def validate_shift_duration(self,date,value):
        date=self.validate_date(date)
        duration=parse_hours(value)
        if self.planned_hours(date) is not None:
            raise ValueError('Продолжительность смены задана графиком. Отсутствия задаются в календаре.')
        if self.absence(date) is not None:
            raise ValueError('На этот день оформлено отсутствие. Проверьте его в календаре.')
        if self.day_records(date):
            raise ValueError(f'На {date_label(date)} уже учтено {f(self.day_total(date))} ч. Менять длину смены после внесения работ нельзя.')
        if duration>DEFAULT:
            raise ValueError('Смена не может превышать 11,5 ч.')
        return duration

    def set_shift_duration(self,date,value):
        date=self.validate_date(date)
        with self.writing('изменение смены'):
            duration=self.validate_shift_duration(date,value)
            self.db.execute('INSERT INTO shifts(work_date,duration) VALUES(?,?) ON CONFLICT(work_date) DO UPDATE SET duration=excluded.duration',(date,str(duration)))

    def validate_absence(self,kind,start,end=None,amount=None,exclude=None):
        if kind not in ABSENCE_NAMES:raise ValueError('Неизвестный вид отсутствия.')
        s=parse_date(start);e=parse_date(end) if end else None
        if e is None and kind!='sick':raise ValueError('Укажите последний день отсутствия.')
        if e is not None and e<s:raise ValueError('Начало периода не может быть позже окончания.')
        first,last=self.month_bounds()
        if s>last or (e is not None and e<first):raise ValueError('Период не пересекается с отчётным месяцем.')
        a={'kind':kind,'start':s.isoformat(),'end':e.isoformat() if e else None,'hours':None}
        if amount is not None:
            if kind!='leave' or e!=s:raise ValueError('Часы отгула задаются только на один день.')
            day=self.validate_date(s);n=parse_hours(amount);base=self.baseline(day)
            if n<=0 or n>base:raise ValueError(f'Отгул должен быть больше 0 и не больше {f(base)} ч для этой смены.')
            a['hours']=str(n)
        selected=[d for d in self.days() if d>=a['start'] and (not a['end'] or d<=a['end'])]
        for d in selected:
            old=self.absence(d)
            if old is not None and old['id']!=exclude:
                raise ValueError(f'{date_label(d)} уже входит в период «{ABSENCE_NAMES[old["kind"]]}». Сначала исправьте этот период.')
            used=self.day_total(d)
            if used>self.available(d,absence=a,use_existing=False):
                raise ValueError(f'На {date_label(d)} уже внесено {f(used)} ч. После отсутствия доступно {f(self.available(d,absence=a,use_existing=False))} ч. Сначала исправьте записи.')
        return a
    def save_absence(self,kind,start,end=None,amount=None,absence_id=None):
        a=self.validate_absence(kind,start,end,amount,absence_id)
        with self.writing('сохранение отсутствия'):
            if absence_id is None:
                cur=self.db.execute('INSERT INTO absences(kind,start,end,hours) VALUES(?,?,?,?)',(a['kind'],a['start'],a['end'],a['hours']))
                return cur.lastrowid
            self.db.execute('UPDATE absences SET kind=?,start=?,end=?,hours=? WHERE id=?',(a['kind'],a['start'],a['end'],a['hours'],absence_id))
            return absence_id
    def delete_absence(self,id):
        with self.writing('удаление отсутствия'):self.db.execute('DELETE FROM absences WHERE id=?',(id,))
    def day_records(self,date):
        return list(self.db.execute('SELECT w.*,p.stage,p.name,p.machine,p.qty FROM work w JOIN parts p ON p.id=w.part WHERE w.work_date=? ORDER BY w.id',(self.validate_date(date),)))
    def signature(self,date):
        rows=self.day_records(date)
        result=[(r['stage'],r['name'],r['machine'],r['qty'],f(r['setup']),f(r['total']),r['operations_1c']) for r in rows]
        return hashlib.sha256(json.dumps(result,ensure_ascii=False).encode()).hexdigest() if rows else None
    @staticmethod
    def ready_for_transfer(records):
        return bool(records) and all(has_operations(r['operations_1c']) and Decimal(r['total'])>0 for r in records)

    def transferred(self,date):
        date=self.validate_date(date)
        row=self.db.execute('SELECT signature FROM transfers WHERE work_date=?',(date,)).fetchone()
        # A pre-1.8.1 confirmation may exist even though a description is missing.
        return bool(row and self.ready_for_transfer(self.day_records(date)) and row[0]==self.signature(date))

    def mark_transfer(self,date,checked):
        date=self.validate_date(date)
        with self.writing('изменение отметки 1С'):
            if checked:
                rows=self.day_records(date)
                if not rows:raise ValueError('Нет записей для переноса в 1С.')
                if not self.ready_for_transfer(rows):
                    return False
                self.db.execute('INSERT INTO transfers(work_date,signature) VALUES(?,?) ON CONFLICT(work_date) DO UPDATE SET signature=excluded.signature',(date,self.signature(date)))
            else:
                self.db.execute('DELETE FROM transfers WHERE work_date=?',(date,))
        return True

    def invalidate_days(self,dates):
        self.db.executemany('DELETE FROM transfers WHERE work_date=?',[(d,) for d in set(dates) if d])
    def day_state(self,date,today=None):
        date=self.validate_date(date);today=today or datetime.date.today()
        if isinstance(today,str):today=parse_date(today)
        plan=self.planned_hours(date);a=self.absence(date)
        used=self.day_total(date);limit=self.shift_duration(date);transfer=self.transferred(date)
        records=self.day_records(date)
        missing_ops=any(not has_operations(r['operations_1c']) for r in records)
        invalid_time=any(Decimal(r['total'])<=0 for r in records)
        absence_icon=ABSENCE_ICONS[a['kind']] if a and (self.baseline(date)>0 or plan is None) else ''
        known=plan is not None or self.manual_shift(date) is not None or bool(records) or a is not None
        reason=[]
        if invalid_time:
            icon='❗';reason.append('Исправьте нулевое время в истории детали')
        elif used>limit:
            icon='❗';reason.append('Превышено доступное время')
        elif limit==0:
            icon=absence_icon or '🏠'
            reason.append(ABSENCE_NAMES[a['kind']] if absence_icon else 'Выходной / нет доступных часов')
        elif not known:
            icon='—';reason.append('Нет графика на эту дату')
        elif date>today.isoformat() and not used:
            icon='📅';reason.append('Предстоящая смена')
        elif used==limit and transfer:
            icon='✅✅';reason.append('Смена заполнена, данные перенесены в 1С')
        else:
            icon='❗'
            if used<limit:reason.append('Нет записей' if not used else 'Смена заполнена частично')
            if not transfer:reason.append('Нет отметки о переносе в 1С')
        if absence_icon and icon!=absence_icon:icon=absence_icon+icon
        if missing_ops:reason.append('Есть записи без описания работ для 1С')
        return dict(date=date,planned=plan,limit=limit,used=used,transferred=transfer,absence=a,icon=icon,reason='; '.join(reason),known=known,missing_ops=missing_ops)
    def calendar_totals(self):
        plan=self.plan()
        if plan is None:return None
        return {'planned':plan_total(plan),'available':sum((self.shift_duration(d) for d in self.days()),Decimal(0)),
                'absent':sum((self.absent_hours(d) for d in self.days()),Decimal(0))}
    def report_checks(self,today=None):
        today=today or datetime.date.today()
        if isinstance(today,str):today=parse_date(today)
        self.assert_current()
        errors=[];warnings=[];notes=[]
        for w in self.db.execute('SELECT name,stage,total,work_date FROM work JOIN parts ON parts.id=work.part'):
            if Decimal(w['total'])<=0:
                day=date_label(w['work_date']) if w['work_date'] else 'Без даты'
                errors.append(f"{day} · {w['stage']} · {w['name']}: общее время должно быть больше нуля. Исправьте запись в истории.")
        ignored=self.inactive_overrides()
        if ignored:
            notes.append('Используется график. Старые ручные значения не применяются: '+', '.join(map(date_label,ignored))+'.')
        norm=Decimal(self.meta['norm']);actual=self.actual()
        if actual>norm:errors.append(f'Превышение месячной нормы: {f(actual-norm)} ч.')
        if self.undated_count():warnings.append(f'Записей без фактической даты: {self.undated_count()}.')
        totals=self.calendar_totals()
        if totals is None:warnings.append('График на этот отчёт не загружен: невозможно проверить все пропущенные смены.')
        elif totals['planned']!=norm:
            errors.append(f'Норма отчёта {f(norm)} ч отличается от графика {f(totals["planned"])} ч. Нажмите «Сверить норму» в журнале.')
        incomplete=[];untransferred=[];blank=[]
        for d in self.days():
            st=self.day_state(d,today)
            if st['used']>st['limit']:errors.append(f'{date_label(d)}: превышение доступного времени на {f(st["used"]-st["limit"])} ч.')
            a=st['absence']
            if a and a['hours'] is not None and Decimal(a['hours'])>self.baseline(d):errors.append(f'{date_label(d)}: отгул превышает продолжительность смены.')
            if d<=today.isoformat() and st['known'] and st['used']<st['limit']:incomplete.append(f'{date_label(d)} ({f(st["limit"]-st["used"])} ч)')
            if self.day_records(d) and not st['transferred']:untransferred.append(date_label(d))
            if st['missing_ops']:blank.append(date_label(d))
        if incomplete:warnings.append('Не учтены доступные часы: '+', '.join(incomplete)+'.')
        if untransferred:warnings.append('Без отметки 1С: '+', '.join(untransferred)+'.')
        if blank:warnings.append('Без описания работ для 1С: '+', '.join(blank)+'.')
        if totals:notes.append(f'По графику: {f(totals["planned"])} ч · Доступно: {f(totals["available"])} ч · Отсутствия: {f(totals["absent"])} ч.')
        notes.append(f'Норма отчёта: {f(norm)} ч · Фактически: {f(actual)} ч · % от нормы: {f((actual/norm*100).quantize(Decimal("0.01")))}%.')
        return errors,warnings,notes
