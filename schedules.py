"""Offline schedules, validated portable JSON and per-report monthly snapshots."""
import datetime,calendar,json,os,tempfile
from decimal import Decimal
from pathlib import Path

PEOPLE = ('Сотрудник 1', 'Сотрудник 2', 'Сотрудник 3', 'Сотрудник 4')

def dates_between(start,end):
    return [start+datetime.timedelta(days=i) for i in range((end-start).days+1)]
def month_dates(year,month):
    return dates_between(datetime.date(year,month,1),datetime.date(year,month,calendar.monthrange(year,month)[1]))
def parse_date(value):
    try:return datetime.date.fromisoformat(str(value))
    except (TypeError,ValueError):raise ValueError('Укажите корректную дату.')
def validate_schedule(data):
    if not isinstance(data,dict) or data.get('format')!='ProductionReport.schedule' or data.get('version')!=1:
        raise ValueError('Неверный формат графика. Используйте JSON графика Производственного отчёта.')
    y=data.get('year')
    if type(y) is not int or not 2000<=y<=2100:raise ValueError('Неверный год графика.')
    people=data.get('people')
    if not isinstance(people,dict) or set(people)!=set(PEOPLE):raise ValueError('В графике нужны данные всех четырёх сотрудников.')
    result={}
    for person,days in people.items():
        if not isinstance(days,dict):raise ValueError('Ожидается список рабочих дат и часов.')
        result[person]={}
        for k,v in days.items():
            d=parse_date(k)
            if str(d)!=k or d.year!=y:raise ValueError('Дата не соответствует году графика.')
            if str(v) not in ('11.5','10.5','11,5','10,5'):raise ValueError('В графике смена должна быть 11,5 или 10,5 часа.')
            result[person][k]=str(v).replace(',','.')
    return {'format':'ProductionReport.schedule','version':1,'year':y,'people':result}
def load_schedules(raw):
    result = {}
    try:
        saved = json.loads(str(raw))
    except ValueError:
        return result
    if not isinstance(saved, dict):
        return result
    for data in saved.values():
        try:
            schedule = validate_schedule(data)
        except (ValueError, TypeError):
            continue
        result[str(schedule['year'])] = schedule
    return result
def read_schedule(path):
    try:return validate_schedule(json.loads(Path(path).read_text(encoding='utf-8-sig')))
    except (OSError,ValueError) as e:raise ValueError('Не удалось загрузить график: '+str(e)) from e
def write_schedule(path,data):
    data=validate_schedule(data);p=Path(path)
    fd,tmp=tempfile.mkstemp(dir=p.parent,prefix='.schedule-',suffix='.tmp')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:json.dump(data,f,ensure_ascii=False,indent=2)
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def monthly_plan(schedules,person,year,month):
    data=schedules.get(str(year))
    if data is None or person not in data['people']:return None
    days=data['people'][person]
    return {str(d):days[str(d)] for d in month_dates(year,month) if str(d) in days}
def plan_total(plan):
    return sum((Decimal(v) for v in (plan or {}).values()),Decimal(0))
