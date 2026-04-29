"""Мост для интеграции opendataloader-pdf."""
import os
import sys
import json
import tempfile
import re
import shutil
import contextlib

# ── Путь к встроенному JDK ──
_ProjDir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_JAVA_BIN = os.path.join(_ProjDir, 'jdk', 'jdk-17.0.14+7', 'bin')
if os.path.exists(os.path.join(_JAVA_BIN, 'java.exe')):
    os.environ['PATH'] = _JAVA_BIN + os.pathsep + os.environ.get('PATH', '')

# ── Подавление native stderr (Java CLI) ──
import threading

@contextlib.contextmanager
def _silence_stderr():
    """Перенаправляет native stderr в /dev/null на время выполнения блока."""
    try:
        import fcntl
    except ImportError:
        fcntl = None
    if fcntl is None:
        # Windows — используем os.dup + os.dup2
        old_stderr = os.dup(2)
        with open(os.devnull, 'w') as devnull:
            try:
                os.dup2(devnull.fileno(), 2)
                yield
            finally:
                os.dup2(old_stderr, 2)
                os.close(old_stderr)
    else:
        # Unix
        old_stderr = os.dup(2)
        with open(os.devnull, 'w') as devnull:
            try:
                os.dup2(devnull.fileno(), 2)
                yield
            finally:
                os.dup2(old_stderr, 2)
                os.close(old_stderr)

# Ленивый импорт opendataloader — модуль может быть не установлен
_opendataloader = None

def _odl():
    global _opendataloader
    if _opendataloader is None:
        # Убедимся что Java в PATH перед импортом
        if os.path.exists(os.path.join(_JAVA_BIN, 'java.exe')):
            os.environ['PATH'] = _JAVA_BIN + os.pathsep + os.environ.get('PATH', '')
        import opendataloader_pdf as _mod
        _opendataloader = _mod
    return _opendataloader


# ═══════════════════════════════════════
#  Утилиты
# ═══════════════════════════════════════
def _get_cell_text(cell):
    """Извлекает текст из ячейки таблицы opendataloader."""
    texts = []
    for kid in cell.get('kids', []):
        t = kid.get('type')
        if t in ('paragraph', 'heading'):
            texts.append(kid.get('content', ''))
    return ' '.join(texts).strip()


def _is_header_row(row_cells):
    """Определяет, является ли строка заголовком таблицы."""
    text = ' '.join(row_cells).lower()
    keywords = ['наименование', 'цена', 'сумма', 'кол', 'количество',
                'ед.', 'единица', '№', 'номер', 'позиция', 'стоимость']
    return any(kw in text for kw in keywords)


def _extract_tables(data):
    """Извлекает таблицы из JSON opendataloader."""
    tables = []
    for kid in data.get('kids', []):
        if kid.get('type') != 'table':
            continue
        rows_data = []
        for row in kid.get('rows', []):
            cells = [_get_cell_text(c) for c in row.get('cells', [])]
            rows_data.append(cells)
        if not rows_data:
            continue

        header_idx = None
        for i, cells in enumerate(rows_data):
            if _is_header_row(cells):
                header_idx = i
                break

        data_start = header_idx + 1 if header_idx is not None else 0
        tables.append({
            'header': rows_data[header_idx] if header_idx is not None else None,
            'rows': rows_data[data_start:]
        })
    return tables


# Денежное значение — с запятой как десятичным ИЛИ целые числа с разрядами
_MONEY_RE = re.compile(
    r'(?:^|(?<=[\s\xa0]))'
    r'(\d{1,3}(?:[\s\xa0]\d{3})+,\d{2}'  # 1 234,56
    r'|\d{1,3}(?:[\s\xa0]\d{3})+'         # 1 327 000
    r'|\d{4,})'                            # 57750
    r'(?=\s|$)'
)


def _money_vals(text):
    """Возвращает список чисел из текста."""
    from core.normalize import num as _num
    vals = []
    for m in _MONEY_RE.finditer(text):
        raw = m.group(1).replace('\xa0', ' ').replace('.', ',')
        # Если нет запятой — это целое число
        if ',' not in raw:
            raw = raw.replace(' ', '')
            try:
                v = float(raw)
                vals.append(v)
            except ValueError:
                pass
            continue
        v = _num(raw)
        if v is not None:
            vals.append(v)
    return vals


def _row_to_spec(cells, row_idx=0):
    """Превращает сырую строку таблицы в наш формат spec_row."""
    full_text = ' '.join(cells)

    # Позиция
    pos = None
    for cell in cells[:3]:
        m = re.match(r'^(?:№\s*)?(\d{1,4})\s*[\.\)\|]?', cell)
        if m:
            p = int(m.group(1))
            if 1 <= p <= 9999:
                pos = p
                break
    if pos is None:
        pos = row_idx + 1

    # Деньги
    money = []
    for cell in cells:
        money.extend(_money_vals(cell))
    money = sorted(set(money), reverse=True)

    # Наименование — самая длинная текстовая ячейка
    name = ''
    for cell in cells:
        txt = cell.strip()
        if len(txt) > len(name):
            if re.match(r'^\d+(?:[.,]\d+)?$', txt.replace(' ', '')):
                continue
            if _MONEY_RE.fullmatch(txt):
                continue
            name = txt

    # Фильтр: строки-итоги (НДС, Всего, Итого)
    lower_name = name.lower()
    if any(k in lower_name for k in ['ндс', 'итого', 'всего', 'в т.ч.', 'в том числе']) and not re.search(r'[а-яё]{3,}', lower_name.replace('ндс', '').replace('итого', '').replace('всего', '')):
        return {'pos': pos, 'name': name, 'unit': '', 'qty': 0, 'price': 0, 'amount': 0, 'price_no_vat': None, '_skip': True}

    # Единица измерения
    unit = 'шт'
    unit_m = re.search(r'\b(шт|компл\.?|кг|м[,.]?\s|пара|уп\.?|л\.?|т\.?|к-т|комплект)\b', name, re.I)
    if unit_m:
        ur = unit_m.group(1).strip('., ').lower()
        if ur.startswith('м') and len(ur) <= 2:
            unit = 'м'
        elif ur.startswith('шт'):
            unit = 'шт'
        elif ur.startswith('компл') or ur.startswith('к-т') or ur.startswith('комплект'):
            unit = 'компл.'
        elif ur.startswith('кг'):
            unit = 'кг'
        elif ur.startswith('пара'):
            unit = 'пара'
        elif ur.startswith('уп'):
            unit = 'уп.'
        elif ur.startswith('л'):
            unit = 'л'
        elif ur.startswith('т'):
            unit = 'т'
        name = name[:unit_m.start()].strip()
    name = re.sub(r'\s*(шт|компл\.?|кг|м|пара|уп\.?|л|т|к-т|комплект)\s*$', '', name, flags=re.I).strip()

    # qty / price / amount
    qty = 1
    price = None
    amount = None

    # Ищем явное количество в ячейках (целое число 1-99999)
    for cell in cells:
        m = re.match(r'^(\d{1,5})$', cell.strip().replace(' ', ''))
        if m:
            qv = int(m.group(1))
            if 1 <= qv <= 99999:
                qty = qv
                break

    if len(money) >= 2:
        amount = max(money)
        price = min(money)
        if price and price > 0:
            derived = round(amount / price)
            if abs(derived * price - amount) < 0.01:
                qty = derived
    elif len(money) == 1:
        price = amount = money[0]

    return {
        'pos': pos,
        'name': name,
        'unit': unit,
        'qty': qty,
        'price': price,
        'amount': amount,
        'price_no_vat': None
    }


# ═══════════════════════════════════════
#  OCR fallback для сканов (pytesseract + opencv)
# ═══════════════════════════════════════
def _ocr_fallback(pdf_path):
    """Пытается распознать скан через pytesseract + opencv."""
    try:
        import pdfplumber
        import io
        from PIL import Image
        import pytesseract
        import cv2
        import numpy as np
    except ImportError:
        return []

    pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'
    rows = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            if not page.images:
                continue
            try:
                img_data = page.images[0]['stream'].get_rawdata()
                pil_img = Image.open(io.BytesIO(img_data))
            except Exception:
                continue

            img = np.array(pil_img)
            if len(img.shape) == 3:
                gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
            else:
                gray = img
            upscaled = cv2.resize(gray, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
            denoised = cv2.fastNlMeansDenoising(upscaled, None, 30, 7, 21)
            _, binary = cv2.threshold(denoised, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

            text = pytesseract.image_to_string(binary, lang='rus+eng', config='--psm 6')
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                row = _row_to_spec([line])
                if row.pop('_skip', False):
                    continue
                if row['name'] and row['price'] is not None:
                    rows.append(row)
    return rows


# ═══════════════════════════════════════
#  Публичный API
# ═══════════════════════════════════════
def parse_with_opendataloader(pdf_path, use_hybrid=False):
    """
    Парсит PDF через opendataloader-pdf и возвращает строки спецификации.

    Returns:
        dict: {'rows': [...], 'tables_found': int, 'is_scanned': bool,
               'error': str|None}
    """
    try:
        mod = _odl()
    except ImportError:
        return {'error': 'opendataloader-pdf не установлен. Установите: pip install opendataloader-pdf',
                'rows': []}

    with tempfile.TemporaryDirectory() as tmpdir:
        try:
            kwargs = {
                'input_path': [pdf_path],
                'output_dir': tmpdir,
                'format': 'json'
            }
            if use_hybrid:
                kwargs['hybrid'] = 'docling-fast'
            # Подавляем шум из Java CLI в stderr
            with _silence_stderr():
                mod.convert(**kwargs)
        except Exception as e:
            return {'error': str(e), 'rows': []}

        json_files = [f for f in os.listdir(tmpdir) if f.endswith('.json')]
        if not json_files:
            return {'error': 'Не создан выходной JSON', 'rows': []}

        with open(os.path.join(tmpdir, json_files[0]), encoding='utf-8') as f:
            data = json.load(f)

        kids = data.get('kids', [])
        has_text = any(k.get('type') in ('paragraph', 'heading', 'table') for k in kids)
        is_image_only = not has_text and any(k.get('type') == 'image' for k in kids)

        # ── Для сканов (image-only) пробуем OCR fallback ──
        if is_image_only:
            # 1) Пробуем hybrid если явно запрошено
            if use_hybrid:
                hybrid_rows = []
                try:
                    h_kwargs = {
                        'input_path': [pdf_path],
                        'output_dir': tmpdir,
                        'format': 'json',
                        'hybrid': 'docling-fast',
                        'hybrid_mode': 'full',
                        'hybrid_url': 'http://localhost:5002',
                        'hybrid_fallback': True
                    }
                    with _silence_stderr():
                        mod.convert(**h_kwargs)
                    h_json = [f for f in os.listdir(tmpdir) if f.endswith('.json')]
                    if h_json:
                        with open(os.path.join(tmpdir, h_json[0]), encoding='utf-8') as f2:
                            h_data = json.load(f2)
                        h_kids = h_data.get('kids', [])
                        h_has_text = any(k.get('type') in ('paragraph', 'heading', 'table') for k in h_kids)
                        if h_has_text:
                            tables = _extract_tables(h_data)
                            for table in tables:
                                for ri, cells in enumerate(table['rows']):
                                    row = _row_to_spec(cells, row_idx=ri)
                                    if row.pop('_skip', False):
                                        continue
                                    if row['name'] and row['price'] is not None:
                                        hybrid_rows.append(row)
                            if hybrid_rows:
                                return {
                                    'rows': hybrid_rows,
                                    'tables_found': len(tables),
                                    'is_scanned': True,
                                    'error': None
                                }
                except Exception:
                    pass

            # 2) Fallback: pytesseract OCR (всегда для сканов)
            ocr_rows = _ocr_fallback(pdf_path)
            if ocr_rows:
                return {
                    'rows': ocr_rows,
                    'tables_found': 0,
                    'is_scanned': True,
                    'error': None
                }

            return {
                'error': 'PDF состоит только из изображения (скан) и не удалось распознать OCR. '
                         'Попробуйте: 1) Запустить гибридный сервер вручную '
                         '(opendataloader-pdf-hybrid --port 5002 --force-ocr), '
                         '2) Использовать ручной ввод данных.',
                'is_scanned': True,
                'rows': []
            }

        tables = _extract_tables(data)
        rows = []
        for table in tables:
            for ri, cells in enumerate(table['rows']):
                row = _row_to_spec(cells, row_idx=ri)
                if row.pop('_skip', False):
                    continue
                if row['name'] and row['price'] is not None:
                    rows.append(row)

        # Если таблиц не нашли, но есть текст — попробуем найти список/параграфы
        if not rows and not tables:
            for kid in kids:
                if kid.get('type') in ('paragraph', 'heading'):
                    content = kid.get('content', '')
                    row = _row_to_spec([content])
                    if row['name'] and row['price'] is not None:
                        rows.append(row)

        return {
            'rows': rows,
            'tables_found': len(tables),
            'is_scanned': False,
            'error': None
        }
