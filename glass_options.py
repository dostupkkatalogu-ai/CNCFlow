"""Настройки двух тем. Эталон соответствует исходному Liquid Glass."""
import base64
import json

THEMES = ('liquid_dark','liquid_light')
BACKGROUNDS = ('Classic','Ocean','Aurora','Magma','Graphite','Свой фон')
DEFAULT = dict(transparency=50, blur=0, refraction=50, volume=50, shine=50,
               saturation=100, dynamic=True, hover=True, press=True, speed=10,
               background='Classic', image='')
PROFILES = {
    'Экономичный': dict(DEFAULT,refraction=0,volume=25,shine=0,dynamic=False,hover=False,press=False),
    'Сбалансированный': DEFAULT,
    'Качественный': dict(DEFAULT,transparency=62,blur=22,refraction=68,volume=72,shine=60),
    'Максимальный': dict(DEFAULT,transparency=76,blur=42,refraction=100,volume=100,shine=80),
}


def validate(data):
    if not isinstance(data,dict) or set(data)!=set(THEMES):
        raise ValueError('Ожидаются настройки обеих тем Liquid Glass.')
    result = {}
    for theme, values in data.items():
        if not isinstance(values,dict) or set(values)!=set(DEFAULT):
            raise ValueError('Неполные настройки Liquid Glass.')
        for key, value in values.items():
            if type(value) is not type(DEFAULT[key]):
                raise ValueError('Неверный тип параметра Liquid Glass.')
            if type(value) is int and not (5<=value<=20 if key=='speed' else 0<=value<=100):
                raise ValueError('Параметр Liquid Glass выходит за допустимые пределы.')
        if values['background'] not in BACKGROUNDS or bool(values['image'])!=(values['background']==BACKGROUNDS[-1]):
            raise ValueError('Неизвестный фон Liquid Glass.')
        if values['image']:
            decode_image(values['image'])
        result[theme]=values.copy()
    return result


def load_options(raw):
    try:
        return validate(json.loads(raw))
    except (TypeError,ValueError):
        return {t:DEFAULT.copy() for t in THEMES}


def decode_image(encoded):
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImageReader
    if len(encoded)>4000000:
        raise ValueError('Слишком большой фон.')
    buf=QBuffer()
    buf.setData(base64.b64decode(encoded,validate=True))
    buf.open(QIODevice.ReadOnly)
    reader=QImageReader(buf,b'jpeg')
    reader.setAutoDetectImageFormat(False)
    size=reader.size()
    if not 0<size.width()<=1920 or not 0<size.height()<=1080:
        raise ValueError('Недопустимые размеры фона.')
    image=reader.read()
    if image.isNull():
        raise ValueError('Не удалось прочитать фон.')
    return image


def encode_image(path):
    from PySide6.QtCore import QBuffer, QIODevice, QSize, Qt
    from PySide6.QtGui import QImageReader
    reader=QImageReader(path)
    reader.setAutoTransform(True)
    size=reader.size()
    if bytes(reader.format()) not in (b'png',b'jpeg') or size.isEmpty() or size.width()*size.height()>50000000:
        raise ValueError('Выберите PNG или JPEG до 50 мегапикселей.')
    image=reader.read()
    if image.isNull():
        raise ValueError('Не удалось прочитать изображение.')
    buf=QBuffer()
    buf.open(QIODevice.WriteOnly)
    image=image.scaled(QSize(1920,1080),Qt.KeepAspectRatio,Qt.SmoothTransformation)
    if not image.save(buf,'JPEG',88):
        raise ValueError('Не удалось подготовить фон.')
    encoded=base64.b64encode(buf.data()).decode('ascii')
    decode_image(encoded)
    return encoded
