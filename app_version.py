"""Номер сборки для приложения и ресурса Windows."""
from pathlib import Path

VERSION = '1.9.0-beta.3'


def windows_resource() -> str:
    release, _, beta = VERSION.partition('-beta.')
    numbers = (*map(int, release.split('.')), int(beta or 0))
    file_version = '.'.join(map(str, numbers))
    flags = '0x2' if beta else '0x0'  # VS_FF_PRERELEASE
    return f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers},
    mask=0x3f, flags={flags}, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904b0', [
      StringStruct('FileDescription', 'CNC Flow'),
      StringStruct('FileVersion', '{file_version}'),
      StringStruct('InternalName', 'CNCFlow'),
      StringStruct('OriginalFilename', 'CNCFlow.exe'),
      StringStruct('ProductName', 'CNC Flow'),
      StringStruct('ProductVersion', '{VERSION}')
    ])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


if __name__ == '__main__':
    target = Path(__file__).with_name('version_info.txt')
    resource = windows_resource()
    if not target.exists() or target.read_text(encoding='utf-8') != resource:
        target.write_text(resource, encoding='utf-8', newline='\n')
