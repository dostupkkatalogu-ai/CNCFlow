"""Parse individual actions consistently in the journal and the 1C export."""
import re

# Preserve decimal commas, drawing codes (Т00-000.01А) and internal periods.
# Шаблоны «3D модель…» тоже начинают операцию. Число в «рис. 2» её не начинает.
_SEPARATOR = re.compile(r'[;\r\n]+|(?<!\d),|,(?!\d)|\.(?=\s+(?:[А-ЯЁA-Z]|[23][DdДд]\b))')


def phrases(value):
    for item in _SEPARATOR.split(value or ''):
        item = item.strip().rstrip('.').rstrip()
        if item:
            yield item


def has_operations(text):
    return any(ch.isalnum() for ch in text or '')
