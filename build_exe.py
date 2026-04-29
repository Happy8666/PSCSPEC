"""Сборка SpecMatch в одиночный .exe через PyInstaller.

Запуск (требуется Windows):
    pip install pyinstaller
    python build_exe.py

Результат: dist/SpecMatch.exe
"""
import os
import subprocess
import sys
import shutil
from pathlib import Path

ROOT = Path(__file__).parent
APP_NAME = 'SpecMatch'


def build():
    # Очистка предыдущей сборки
    for d in ('dist', 'build'):
        p = ROOT / d
        if p.exists():
            shutil.rmtree(p)
    spec_file = ROOT / f'{APP_NAME}.spec'
    if spec_file.exists():
        spec_file.unlink()

    # Разделитель для --add-data в PyInstaller
    sep = ';' if os.name == 'nt' else ':'

    args = [
        sys.executable, '-m', 'PyInstaller',
        '--onefile',
        '--name', APP_NAME,
        '--noconfirm',
        '--clean',
        '--console',  # консоль полезна для просмотра логов
        '--add-data', f'templates{sep}templates',
        '--add-data', f'static{sep}static',
        '--add-data', f'data{sep}data',
        # Pdfplumber и его зависимости
        '--hidden-import', 'pdfplumber',
        '--hidden-import', 'pdfminer',
        '--hidden-import', 'pdfminer.high_level',
        '--hidden-import', 'openpyxl',
        '--hidden-import', 'flask',
        'app.py',
    ]
    print('Сборка:', ' '.join(args))
    subprocess.check_call(args, cwd=str(ROOT))
    print('\n✓ Готово! Исполняемый файл: dist/' + APP_NAME + ('.exe' if os.name == 'nt' else ''))
    print('\nВАЖНО: для OCR сканированных PDF на Windows установите Tesseract с русским языком.')


if __name__ == '__main__':
    build()
