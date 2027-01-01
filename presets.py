"""Portable, separately editable work templates."""
import json,re,os,tempfile
from glass_options import validate as validate_glass
from pathlib import Path

DEFAULTS={
    'setup':['Создание чертежа детали.','Проектирование оснастки.','3D модель для ЧПУ обработки.','Подбор инструмента.'],
    'onec':['Написание УП.','Наладка.','Токарная обработка.','Фрезерная обработка.'],
}
APPEARANCES={'liquid_dark','liquid_light','glass_dark','glass_light','fluent_dark','fluent_light'}
def defaults():return {k:list(v) for k,v in DEFAULTS.items()}
def clean_phrase(value):
    if not isinstance(value,str):raise ValueError('Шаблон должен быть текстом.')
    value=' '.join(value.split()).strip()
    if not value.rstrip('.').strip():raise ValueError('Введите текст шаблона.')
    return value
def phrase_key(value):return clean_phrase(value).rstrip('.').strip().casefold()
def validate_lists(data):
    if not isinstance(data,dict) or set(data)!=set(DEFAULTS):raise ValueError('Ожидаются два списка шаблонов.')
    result={}
    for k in DEFAULTS:
        if not isinstance(data[k],list):raise ValueError('Шаблоны должны быть списками.')
        seen=set(); result[k]=[]
        for value in data[k]:
            value=clean_phrase(value); key=phrase_key(value)
            if key in seen:raise ValueError('В списке есть одинаковые шаблоны: '+value)
            seen.add(key);result[k].append(value)
    return result
def load_lists(raw):
    if raw is None:return defaults()
    try:return validate_lists(json.loads(str(raw)))
    except (ValueError,TypeError):return defaults()
def save_lists(data):return json.dumps(validate_lists(data),ensure_ascii=False)
def portable_data(lists,appearance):
    if appearance not in APPEARANCES:raise ValueError('Неизвестная тема оформления.')
    return {'format':'ProductionReport.settings','version':1,'appearance':appearance,'templates':validate_lists(lists)}
def read_portable(path):
    try:data=json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError,ValueError) as e:raise ValueError('Не удалось прочитать файл настроек JSON.') from e
    if not isinstance(data,dict) or data.get('format')!='ProductionReport.settings' or data.get('version')!=1:
        raise ValueError('Это не поддерживаемый файл настроек Производственного отчёта.')
    result=portable_data(data.get('templates'),data.get('appearance'))
    if 'liquid' in data:result['liquid']=validate_glass(data['liquid'])
    return result
def write_portable(path,lists,appearance,liquid=None):
    p=Path(path); data=portable_data(lists,appearance)
    if liquid is not None:data['liquid']=validate_glass(liquid)
    fd,tmp=tempfile.mkstemp(dir=p.parent,prefix='.settings-',suffix='.tmp')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:json.dump(data,f,ensure_ascii=False,indent=2)
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def _match(text,phrase):
    # Recognize a whole phrase between operation separators, not a substring.
    plain=clean_phrase(phrase).rstrip('.').strip()
    parts=re.split(r'\s+',plain)
    for m in re.finditer(r'\s+'.join(map(re.escape,parts)),text,flags=re.I):
        before=text[:m.start()].rstrip();after=text[m.end():].lstrip()
        left=(not before or before[-1] in '.,;' or '\n' in text[len(before):m.start()])
        right=(not after or after[0] in '.,;' or '\n' in text[m.end():len(text)-len(after)])
        # A template "Ø12" must not select or remove part of "Ø12,5" or "Ø12.5".
        for pos in (m.start()-1,m.end()):
            if 0<pos<len(text)-1 and text[pos] in '.,' and text[pos-1].isdigit() and text[pos+1].isdigit():
                left=False
        if left and right:return m
    return None
def contains(text,phrase):return _match(text,phrase) is not None
def append_template(text,phrase):
    if contains(text,phrase):return text
    value=clean_phrase(phrase)
    if not value.endswith('.'):value+='.'
    return text.rstrip()+('\n' if text.strip() else '')+value if text.strip() else value
def remove_template(text,phrase):
    m=_match(text,phrase)
    if not m:return text
    a,b=m.span()
    # Remove the exact template and its own delimiter, not other manual text.
    if b<len(text) and text[b] in '.,;':b+=1
    if b<len(text) and text[b]=='\n':b+=1
    elif b<len(text) and text[b]==' ':b+=1
    elif a>0 and text[a-1]=='\n':a-=1
    return (text[:a]+text[b:]).strip()
