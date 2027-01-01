"""Искусственные даты исключительно для автотестов календаря."""
from schedules import PEOPLE


def sample():
    days = {'2031-01-05': '11.5', '2031-01-06': '11.5'}
    for day in (*range(2, 13), 14, 27, 28):
        days[f'2031-02-{day:02d}'] = '10.5' if day == 12 else '11.5'
    return {'2031': {
        'format': 'ProductionReport.schedule',
        'version': 1,
        'year': 2031,
        'people': {name: days.copy() for name in PEOPLE},
    }}
