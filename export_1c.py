"""Offline, day-based 1C copy sheet and lossless plain-text QR pagination."""
import datetime
import os
import tempfile
from pathlib import Path
import re
from work_text import phrases
from decimal import Decimal
import qrcode
from core import MACHINES, fmt, key

def write_txt(path, text):
    dest = Path(path)
    tmp = tempfile.NamedTemporaryFile(mode='w', encoding='utf-8-sig',
                                      dir=dest.parent, delete=False)
    try:
        with tmp:
            tmp.write(text)
        os.replace(tmp.name, dest)
    finally:
        Path(tmp.name).unlink(missing_ok=True)

def daily_export(report, start, end):
    report.assert_current()
    start, end = report.validate_date(start), report.validate_date(end)
    if start > end:
        raise ValueError('Начало периода не может быть позже окончания.')
    rows = report.db.execute(
        'SELECT w.*, p.stage, p.name, p.machine, p.qty '
        'FROM work w JOIN parts p ON p.id=w.part '
        'WHERE w.work_date BETWEEN ? AND ? ORDER BY w.work_date, w.id', (start,end))
    days = {}
    for w in rows:
        day=days.setdefault(w['work_date'], {})
        item=day.setdefault(w['part'], {
            'stage':w['stage'], 'name':w['name'],'machine':w['machine'],'qty':w['qty'],
            'setup':Decimal(0),'total':Decimal(0),'extra':{}})
        item['setup']+=Decimal(w['setup'])
        item['total']+=Decimal(w['total'])
        for operation in phrases(w['operations_1c']):
            item['extra'].setdefault(key(operation),operation)
    report.assert_current()
    return days

def make_text(report, start, end):
    days=daily_export(report,start,end)
    if not days:raise ValueError('За выбранный период нет работ с указанной датой.')
    date_fmt=lambda d:datetime.date.fromisoformat(d).strftime('%d.%m.%Y')
    start_text=date_fmt(report.validate_date(start)); end_text=date_fmt(report.validate_date(end))
    blocks=[f"Выгрузка для 1С\n{report.meta['person']}\nПериод: {start_text} — {end_text}\n\n"]
    total_setup=total_time=Decimal(0)
    for date,items in days.items():
        blocks.append(date_fmt(date)+'\n\n')
        day_setup=day_time=Decimal(0)
        for r in items.values():
            extra='. '.join(r['extra'].values())
            lines=[r['stage'],f"{r['name']} ({r['qty']} шт.)",MACHINES[r['machine']]]
            if extra:lines.append(extra+'.')
            lines+= [f"Наладка: {fmt(r['setup'])} ч.",f"Общее время: {fmt(r['total'])} ч."]
            blocks.append('\n'.join(lines)+'\n\n')
            day_setup+=r['setup'];day_time+=r['total']
        blocks.append(f"Итого за {date_fmt(date)}:\nНаладка: {fmt(day_setup)} ч.\nОбщее время: {fmt(day_time)} ч.\n\n")
        total_setup+=day_setup;total_time+=day_time
    blocks.append(f"ИТОГО ЗА ПЕРИОД:\nНаладка: {fmt(total_setup)} ч.\nОбщее время: {fmt(total_time)} ч.\n")
    return ''.join(blocks)

def qr_pages(text, max_bytes=530):
    """Split at blocks then line breaks wherever possible, preserving all characters."""
    if max_bytes<4:raise ValueError('Недостаточная ёмкость QR.')
    pages=[]
    current=''
    # Keep paragraph separators; don't split a record unless a single block exceeds limit.
    for block in re.findall(r'.*?(?:\n\n|\Z)',text,re.S):
        if not block:continue
        if len((current+block).encode('utf-8'))<=max_bytes:
            current+=block;continue
        if current:pages.append(current);current=''
        if len(block.encode('utf-8'))<=max_bytes:
            current=block;continue
        for line in block.splitlines(keepends=True):
            if len((current+line).encode('utf-8'))<=max_bytes:
                current+=line;continue
            if current:pages.append(current);current=''
            for char in line:
                if len((current+char).encode('utf-8'))>max_bytes:
                    pages.append(current);current=''
                current+=char
    if current:pages.append(current)
    assert ''.join(pages)==text
    return pages

def qr_matrix(text):
    qr=qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,border=4)
    qr.add_data(text.encode('utf-8'));qr.make(fit=True)
    return qr.get_matrix()
