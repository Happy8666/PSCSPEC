"""Извлечение данных из PDF (спецификация/ПСЦ) и Excel (1С история)."""
import os
import re
import tempfile
import subprocess
import pdfplumber
import openpyxl
from .normalize import num, norm_name_tokens


# ---------- ПСЦ (текстовый PDF) ----------

UNIT_RE = r'(?:шт|компл\.?|компл|кг|м|пара|уп\.?)'
PSC_LINE_RE = re.compile(
    r'^(\d+)\s+(.+?)\s+(' + UNIT_RE + r')\s+([\d\s\xa0]+,\d{2})$'
)


def parse_psc(pdf_path):
    """Парсит PDF с прайс-листом/ПСЦ. Сначала текстовый слой, потом OCR."""
    with pdfplumber.open(pdf_path) as pdf:
        all_text = []
        has_text = False
        for p in pdf.pages:
            t = p.extract_text()
            if t and t.strip():
                has_text = True
                all_text.append(t)
    if has_text:
        rows = _parse_psc_text('\n'.join(all_text))
        if rows:
            return rows
    text = _ocr_pdf_to_text(pdf_path)
    return _parse_psc_text(text)


def _parse_psc_text(text):
    """Парсит текст ПСЦ. Поддерживает форматы:
    1. 1 Название шт. 1 234,56
    2. 1. Название 2991,80 3 650,00  (цена без НДС, цена с НДС)
    3. 1 Название 2 295,08  (одна цена)
    """
    rows = []
    for raw_line in text.split('\n'):
        line = raw_line.strip()
        if not line:
            continue
        m_pos = re.match(r'^(\d+)[\.\)\s]\s*(.+)$', line)
        if not m_pos:
            continue
        pos = int(m_pos.group(1))
        if pos < 1 or pos > 99999:
            continue
        rest = m_pos.group(2).strip()

        # Ищем цены ТОЛЬКО с запятой, с границей (пробел/начало строки перед числом)
        # Это исключает коды типа "ГКТ-1,16-01" где запятая внутри кода
        dec_numbers = []
        for m in re.finditer(r'(?:^|(?<=[\s\xa0]))(\d+(?:[\s\xa0]\d{3})*,\d{2})(?=\s|$)', rest):
            dec_numbers.append((m.start(), m.end(), m.group(1)))

        if not dec_numbers:
            continue

        # Цена без НДС = первое десятичное число
        first_dec = dec_numbers[0]
        name = rest[:first_dec[0]].strip()

        # Убираем единицу измерения из имени
        unit_m = re.search(r'\s+(шт|компл\.?|кг|м[,.]?\s|пара|уп\.?)\s*$', name, re.IGNORECASE)
        unit = 'шт'
        if unit_m:
            unit = unit_m.group(1).strip('., ')
            name = name[:unit_m.start()].strip()

        # Чистим имя от OCR-артефактов
        name = name.lstrip('|_').strip()
        name = re.sub(r'\s*\|\s*', ' ', name).strip()

        price = num(first_dec[2])
        if not price or price <= 0:
            continue

        name = _fix_ocr(name)
        if not name or len(name) < 2:
            continue
        if re.match(r'^[\d\s\.,]+$', name):
            continue

        rows.append({
            'pos': pos, 'name': name, 'unit': unit,
            'price': price,
        })
    return rows


# ---------- Спецификация (PDF со сканом или текстовый) ----------

def _find_tool(name):
    """Ищет утилиту в PATH и стандартных путях установки."""
    try:
        subprocess.run([name, '--version'], capture_output=True, check=False)
        return name
    except FileNotFoundError:
        pass
    common_paths = []
    pf = os.environ.get('ProgramFiles', r'C:\Program Files')
    pfx86 = os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)')
    local = os.environ.get('LOCALAPPDATA', '')
    if name == 'pdftoppm':
        common_paths = [
            os.path.join(pf, 'Poppler', 'poppler-25.07.0-0', 'Library', 'bin', 'pdftoppm.exe'),
            os.path.join(pf, 'Poppler', 'Library', 'bin', 'pdftoppm.exe'),
        ]
        for d in os.listdir(pf) if os.path.isdir(pf) else []:
            if d.startswith('poppler'):
                for root, dirs, files in os.walk(os.path.join(pf, d)):
                    if 'pdftoppm.exe' in files:
                        common_paths.append(os.path.join(root, 'pdftoppm.exe'))
    elif name == 'tesseract':
        common_paths = [
            os.path.join(pf, 'Tesseract-OCR', 'tesseract.exe'),
            os.path.join(pfx86, 'Tesseract-OCR', 'tesseract.exe'),
            os.path.join(local, 'Tesseract-OCR', 'tesseract.exe'),
        ]
    for p in common_paths:
        if os.path.isfile(p):
            return p
    return None


def _check_ocr_tools():
    """Проверяет доступность pdftoppm и tesseract."""
    missing = []
    paths = {}
    for tool in ('pdftoppm', 'tesseract'):
        found = _find_tool(tool)
        if found:
            paths[tool] = found
        else:
            missing.append(tool)
    if missing:
        raise RuntimeError(
            f"Не найдены утилиты для OCR: {', '.join(missing)}. "
            "Для работы со сканированными PDF установите:\n"
            "  • poppler (pdftoppm): https://github.com/oschwartz10612/poppler-windows/releases/\n"
            "  • Tesseract OCR: https://github.com/UB-Mannheim/tesseract/wiki\n"
            "Добавьте их в PATH и перезапустите приложение."
        )
    return paths


def _ocr_pdf_to_text(pdf_path, dpi=300):
    """OCR сканированного PDF через pdftoppm + tesseract (rus+eng)."""
    tools = _check_ocr_tools()
    pdftoppm = tools['pdftoppm']
    tesseract = tools['tesseract']
    with tempfile.TemporaryDirectory() as tmp:
        prefix = os.path.join(tmp, 'page')
        subprocess.run([pdftoppm, '-r', str(dpi), pdf_path, prefix, '-png'],
                       check=True, capture_output=True)
        parts = []
        for fname in sorted(os.listdir(tmp)):
            if fname.endswith('.png'):
                img_path = os.path.join(tmp, fname)
                out_path = img_path + '_out'
                subprocess.run(
                    [tesseract, img_path, out_path, '-l', 'rus+eng',
                     '--psm', '4'],
                    check=True, capture_output=True
                )
                with open(out_path + '.txt', encoding='utf-8') as f:
                    parts.append(f.read())
        return '\n'.join(parts)


# Коррекция частых OCR-ошибок в наименовании
# (применяется только к строкам, похожим на OCR)
OCR_FIXES = [
    (re.compile(r'\b1\$0(\d)'), r'ISO\1'),
    (re.compile(r'\bFOCT(?=\d|\b)', re.I), 'ГОСТ'),
    (re.compile(r'\bFK\.'), 'ГК.'),
    (re.compile(r'\bГК\.о(\d{2}\.)'), r'ГК.0\1'),
    (re.compile(r'\bVMP(\d+)\s+ХС-'), r'VMP\1 XG-'),
    (re.compile(r'^у,\s*'), '7 '),
    (re.compile(r'^У,\s*'), '7 '),
]

def _fix_ocr(s):
    for pat, repl in OCR_FIXES:
        s = pat.sub(repl, s)
    # Убираем лидирующие '[' в имени
    s = s.lstrip('[').strip()
    return s


# Денежное значение — только с запятой как десятичным разделителем
# (в PDF/OCR цены всегда в формате '1 234,56').
# Требуем чтобы перед числом был пробел или начало, чтобы не захватить кусок кода типа '0,008'.
# Строгий формат: 1-3 цифры, потом группы разряда «ПРОБЕЛ + 3 цифры»,
# затем запятая и ровно 2 цифры. Так мы не склеим qty и цену в одно число.
# Допускаем два варианта:
#   • с группами разряда: 1-3 цифры + (ПРОБЕЛ+3цифры)+ (напр. "20 862,00", "1 234 567,00")
#   • без групп: любое количество цифр подряд (напр. "2649,00")
# Исключаем: "1,5" (одна цифра после запятой — не деньги).
AMOUNT_RE = re.compile(
    r'(?:^|(?<=[\s\xa0]))'
    r'(\d{1,3}(?:[\s\xa0]\d{3})+,\d{2}'       # с разрядами
    r'|\d+,\d{2})'                              # или простое число
    r'(?=\s|$)'
)


def parse_spec_text(text):
    """Парсит текст спецификации (OCR или текстовый PDF) с мягкими эвристиками.

    Стратегия:
    1. Распознаём строки с номерами позиций (разные форматы)
    2. Объединяем переносы строк
    3. Ищем денежные значения с конца строки
    4. Последнее = сумма (amount)
    5. Ищем цену и количество с разными эвристиками
    6. Fallback: без strict валидации qty*price ≈ amount
    """
    lines = text.split('\n')
    fixed_lines = [_fix_ocr(line) for line in lines]

    # --- Money pattern: comma/period + 2 decimals ---
    MONEY_RE = re.compile(
        r'(?:^|(?<=[\s\xa0]))'
        r'(\d{1,3}(?:[\s\xa0]\d{3})*,\d{2}'   # grouped comma: "1 234,56"
        r'|\d+,\d{2}'                            # simple comma: "1234,56"
        r'|\d{1,3}(?:[\s\xa0]\d{3})+\.\d{2}'    # grouped period (OCR): "1 234.56"
        r'|\d{4,}\.\d{2}'                        # large period (OCR): "55737.70"
        r'|\d{2,}\,\d{2})'                       # simple with comma
        r'(?=[\s\xa0]|$)'
    )

    def parse_money(s):
        return num(s.replace('.', ','))

    # --- Find position lines with various formats ---
    # Supported: "1 Name", "1. Name", "1) Name", "1 | Name", "№1 Name", "1  Name"
    POS_RE = re.compile(
        r'^(?:№\s*)?(\d{1,4})\s*[\.\)\|]?\s+(.+)$'
    )

    pos_line_indices = set()
    for i, line in enumerate(fixed_lines):
        stripped = line.strip()
        if not stripped:
            continue
        m = POS_RE.match(stripped)
        if m:
            pos = int(m.group(1))
            if 1 <= pos <= 9999:
                pos_line_indices.add(i)

    # --- Merge continuation lines ---
    merged = {}
    for idx in sorted(pos_line_indices):
        line = fixed_lines[idx].strip()
        m = POS_RE.match(line)
        if not m:
            continue
        pos = int(m.group(1))
        rest = m.group(2).strip(' |')

        # Merge with next lines if this line has few numbers
        nums = list(MONEY_RE.finditer(rest))
        if len(nums) < 2:
            nxt = idx + 1
            while nxt < len(fixed_lines):
                nl = fixed_lines[nxt].strip()
                if nxt in pos_line_indices:
                    break
                if nl == '':
                    nxt += 1
                    continue
                # Stop if next line looks like a new position or total
                if re.match(r'^(?:ИТОГО|Всего|Итого|Подписи|Договор)', nl, re.I):
                    break
                rest += ' ' + nl
                nxt += 1
        merged[idx] = (pos, rest)

    # --- Name prefix from previous line ---
    def get_prefix(idx):
        for j in range(idx - 1, max(-1, idx - 5), -1):
            pl = fixed_lines[j].strip()
            if not pl or j in pos_line_indices:
                continue
            if re.match(r'^\d+\s', pl) or len(pl) < 4:
                continue
            if re.match(r'^(ИТОГО|Всего|Итого)', pl, re.I):
                continue
            return pl
        return ''

    # --- Helper: find standalone integers (not part of money) ---
    def _find_qty_candidates(text):
        masked = text
        for m in reversed(list(MONEY_RE.finditer(text))):
            masked = masked[:m.start()] + ' ' * (m.end() - m.start()) + masked[m.end():]
        candidates = []
        for m in re.finditer(r'\b(\d{1,4})\b', masked):
            q = int(m.group(1))
            if 1 <= q <= 9999:
                candidates.append((q, m.start()))
        return candidates

    # --- Parse each position ---
    rows = []
    for idx in sorted(merged.keys()):
        pos, rest = merged[idx]

        all_money = list(MONEY_RE.finditer(rest))
        if not all_money:
            continue

        money_values = [parse_money(m.group(1)) for m in all_money]
        money_values = [v for v in money_values if v and v > 0]
        if not money_values:
            continue

        qty = None
        price = None
        amount = None
        name = None
        found = False

        # ===== Strategy 0: Split "qty price" in one money token =====
        # e.g. "20 271,00" → qty=20, price=271
        # e.g. "1 351 639,34" → qty=1, price=351639.34
        for mi in range(len(all_money) - 1, -1, -1):
            token = all_money[mi].group(1)
            # Match: small integer + space + price-with-grouping
            sm = re.match(r'^(\d{1,3})[\s\xa0]+(\d{1,3}(?:[\s\xa0]\d{3})*[,.]\d{2})$', token)
            if sm:
                q = int(sm.group(1))
                p = parse_money(sm.group(2))
                other_amount = parse_money(all_money[-1].group(1))
                if 1 <= q <= 999 and p and p > 0 and other_amount:
                    expected = q * p
                    if abs(expected - other_amount) <= max(10.0, expected * 0.30):
                        qty = float(q)
                        price = p
                        amount = other_amount
                        name = rest[:all_money[mi].start()].strip()
                        found = True
                        break

        # ===== ОПРЕДЕЛЯЕМ ФОРМАТ ДОКУМЕНТА =====

        # Формат 4: price_no_vat | sum_no_vat | vat | sum_with_vat
        price_no_vat = None
        if not found and len(money_values) >= 4:
            p0, s0, v0, a0 = money_values[0], money_values[1], money_values[2], money_values[-1]
            if p0 > 0 and s0 > 0 and v0 >= 0:
                q = round(s0 / p0)
                # Проверяем: qty * price_no_vat ≈ sum_no_vat и sum_no_vat + vat ≈ amount
                ok1 = 1 <= q <= 9999 and abs(q * p0 - s0) <= max(10.0, s0 * 0.15)
                ok2 = abs(s0 + v0 - a0) <= max(10.0, a0 * 0.15)
                if ok1 or ok2:
                    qty = float(q)
                    price = p0          # цена без НДС (для сверки)
                    price_no_vat = p0   # сохраняем отдельно
                    amount = a0         # сумма с НДС
                    name = rest[:all_money[0].start()].strip()
                    found = True

        # Формат 2-3: price | amount (или price | sum | vat)
        if not found and len(money_values) >= 2:
            p0 = money_values[0]
            a0 = money_values[-1]

            # Ищем явное qty
            candidates = _find_qty_candidates(rest)
            for q, qpos in reversed(candidates):
                after = rest[qpos + len(str(q)):]
                decs = list(MONEY_RE.finditer(after))
                if decs:
                    # Проверяем: qty * price ≈ amount?
                    expected = q * p0
                    if abs(expected - a0) <= max(10.0, expected * 0.25):
                        qty = float(q)
                        price = p0
                        amount = a0
                        name = rest[:qpos].strip()
                        found = True
                        break
                    # Проверяем: qty * price * 1.2 ≈ amount? (price без НДС, amount с НДС)
                    expected_vat = q * p0 * 1.2
                    if abs(expected_vat - a0) <= max(10.0, expected_vat * 0.25):
                        qty = float(q)
                        price = p0
                        amount = a0
                        name = rest[:qpos].strip()
                        found = True
                        break

            # Если явного qty нет — пробуем qty=1
            if not found and abs(p0 - a0) < 0.01:
                qty = 1.0
                price = p0
                amount = a0
                name = rest[:all_money[0].start()].strip()
                found = True

            # Если не qty=1 — выводим из amount/price
            if not found and p0 > 0:
                q = round(a0 / p0)
                if 1 <= q <= 9999:
                    qty = float(q)
                    price = p0
                    amount = a0
                    name = rest[:all_money[0].start()].strip()
                    found = True

        # Формат 1: только одна сумма
        if not found and len(money_values) == 1:
            qty = 1.0
            price = money_values[0]
            amount = money_values[0]
            name = rest[:all_money[0].start()].strip()
            found = True

        # Fallback: если round(amount/price) дал 0, но amount ≈ price — qty=1
        if found and qty == 0.0 and price and price > 0:
            if abs(amount - price) <= max(10.0, price * 0.30):
                qty = 1.0

        if not found:
            continue

        # Add name prefix
        prefix = get_prefix(idx)
        if prefix:
            name = (prefix + ' ' + name).strip()

        # Extract unit
        unit = 'шт'
        unit_m = re.search(r'\b(шт|компл\.?|кг|м[,.]?\s|пара|уп\.?)\b', name, re.I)
        if unit_m:
            ur = unit_m.group(1).strip('., ').lower()
            if ur.startswith('м') and len(ur) <= 2:
                unit = 'м'
            elif ur.startswith('шт'):
                unit = 'шт'
            elif ur.startswith('компл'):
                unit = 'компл.'
            elif ur.startswith('кг'):
                unit = 'кг'
            elif ur.startswith('пара'):
                unit = 'пара'
            elif ur.startswith('уп'):
                unit = 'уп.'

        # Clean name
        name = re.sub(r'\s*(шт|компл\.?|кг|м|пара|уп\.?)\s*$', '', name, flags=re.I).strip()
        name = name.lstrip('|_').strip()
        name = re.sub(r'\s*\|\s*', ' ', name).strip()
        name = _fix_ocr(name)

        # Skip garbage
        if not name or len(name) < 3:
            continue
        if re.match(r'^(ИТОГО|Всего|Итого|Договор|Спецификация|Подписи|Поставщик|Покупатель)', name, re.I):
            continue
        # Skip contract text lines that look like positions
        if any(w in name.lower() for w in ['стоимость продукции', 'сумма договора', 'стоимость работ']):
            continue
        if 'рублей' in name.lower() or 'тысяч' in name.lower() or 'миллион' in name.lower():
            continue

        rows.append({
            'pos': pos, 'name': name, 'unit': unit,
            'qty': qty, 'price': price, 'amount': amount,
            'price_no_vat': price_no_vat,
        })

    return rows


def parse_spec(pdf_path):
    """Парсит спецификацию: таблицы pdfplumber → текстовый слой → opendataloader → OCR."""
    with pdfplumber.open(pdf_path) as pdf:
        # Try table extraction first
        for p in pdf.pages:
            tables = p.extract_tables()
            if tables:
                rows = _parse_spec_tables(tables)
                if rows:
                    return rows

    # Fallback: try text layer
    with pdfplumber.open(pdf_path) as pdf:
        all_text = []
        has_text = False
        for p in pdf.pages:
            t = p.extract_text()
            if t and t.strip():
                has_text = True
                all_text.append(t)
    if has_text:
        rows = parse_spec_text('\n'.join(all_text))
        if rows:
            return rows

    # Fallback 2: opendataloader-pdf (Java-only, handles many scanned layouts)
    try:
        from .opendataloader_bridge import parse_with_opendataloader
        odl_result = parse_with_opendataloader(pdf_path, use_hybrid=False)
        odl_rows = odl_result.get('rows', [])
        if odl_rows:
            # Filter out skipped rows
            odl_rows = [r for r in odl_rows if not r.get('_skip')]
            if odl_rows:
                return odl_rows
    except Exception:
        pass

    # Final fallback: OCR
    text = _ocr_pdf_to_text(pdf_path)
    return parse_spec_text(text)


def _parse_spec_tables(tables):
    """Парсит таблицы, извлечённые pdfplumber, с мягкими эвристиками."""
    rows = []
    MONEY_CELL_RE = re.compile(
        r'(\d{1,3}(?:[\s\xa0]\d{3})*,\d{2}'
        r'|\d+,\d{2}'
        r'|\d{1,3}(?:[\s\xa0]\d{3})+\.\d{2}'
        r'|\d{4,}\.\d{2})'
    )

    for table in tables:
        if not table or len(table) < 2:
            continue

        # Find header row (optional — tables without headers work too)
        header_row = None
        for ri, row in enumerate(table):
            if row and any(c and any(kw in str(c).lower() for kw in ['цена', 'сумма', 'кол', 'ндс', 'наименование', 'стоимость']) for c in row if c):
                header_row = ri
                break

        data_start = header_row + 1 if header_row is not None else 0

        for ri in range(data_start, len(table)):
            row = table[ri]
            if not row:
                continue

            cells = [str(c or '').strip() for c in row if c is not None]
            full_text = ' '.join(cells)

            # Position number — look in first cells
            pos = None
            for cell in cells[:3]:
                m = re.match(r'^(?:№\s*)?(\d{1,4})\s*[\.\)\|]?', cell)
                if m:
                    p = int(m.group(1))
                    if 1 <= p <= 9999:
                        pos = p
                        break

            if pos is None:
                continue

            # Collect all money values from all cells
            dec_numbers = []
            for cell in cells:
                for m in MONEY_CELL_RE.finditer(cell):
                    dec_numbers.append(num(m.group(1).replace('.', ',')))
            dec_numbers = [v for v in dec_numbers if v is not None]

            if not dec_numbers:
                continue

            # Name: text cells that don't look like numbers
            name_parts = []
            for cell in cells:
                if not cell:
                    continue
                # Skip cells that are just numbers
                if re.match(r'^\d+(?:[\.\,]\d+)?$', cell.replace(' ', '')):
                    continue
                # Skip cells with only money
                if MONEY_CELL_RE.fullmatch(cell):
                    continue
                name_parts.append(cell)
            name = ' '.join(name_parts).strip()

            # Find unit
            unit = 'шт'
            unit_m = re.search(r'\b(шт|компл\.?|кг|м[,.]?\s|пара|уп\.?)\b', name, re.I)
            if unit_m:
                ur = unit_m.group(1).strip('., ').lower()
                if ur.startswith('м') and len(ur) <= 2:
                    unit = 'м'
                elif ur.startswith('шт'):
                    unit = 'шт'
                elif ur.startswith('компл'):
                    unit = 'компл.'
                elif ur.startswith('кг'):
                    unit = 'кг'
                elif ur.startswith('пара'):
                    unit = 'пара'
                elif ur.startswith('уп'):
                    unit = 'уп.'

            # Clean name
            if unit_m:
                name = name[:unit_m.start()].strip()
            name = re.sub(r'\s*(шт|компл\.?|кг|м|пара|уп\.?)\s*$', '', name, flags=re.I).strip()
            name = _fix_ocr(name)

            if not name or len(name) < 3:
                continue
            if re.match(r'^(ИТОГО|Всего|Итого|Договор|Спецификация|Подписи)', name, re.I):
                continue

            # Find qty: integer in cells
            qty = None
            for cell in cells:
                m = re.match(r'^(\d{1,4})$', cell.strip())
                if m:
                    q = int(m.group(1))
                    if 1 <= q <= 9999:
                        qty = float(q)
                        break

            # Price and amount
            amount = dec_numbers[-1] if dec_numbers else None
            price = None
            price_no_vat = None

            if len(dec_numbers) >= 4:
                price = dec_numbers[0]      # цена без НДС
                price_no_vat = dec_numbers[0]
                amount = dec_numbers[-1]    # сумма с НДС
            elif len(dec_numbers) >= 2:
                price = dec_numbers[0]
                amount = dec_numbers[-1]
            elif len(dec_numbers) == 1:
                price = dec_numbers[0]
                amount = price

            if price is None or amount is None:
                continue

            # Derive qty if not found explicitly
            if qty is None:
                if price > 0:
                    q = round(amount / price)
                    if 1 <= q <= 9999:
                        qty = float(q)
                    else:
                        qty = 1.0
                else:
                    qty = 1.0

            rows.append({
                'pos': pos, 'name': name, 'unit': unit,
                'qty': qty, 'price': price, 'amount': amount,
                'price_no_vat': price_no_vat,
            })

    return rows


# ---------- История 1С (Excel, группировка Контрагент → Год → Товары) ----------

def load_history(xlsx_path, start_row=11):
    """Загружает файл минимальных цен 1С.

    Поддерживаемые форматы:
    1. Иерархический: строка-контрагент (col A), затем строка-год ('2 026'),
       затем строки товаров (колонки: name, ..., unit[5], price[6], date[7]).
    2. Плоский: каждая строка содержит год в col 11 (или другом столбце).
    """
    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    ws = wb.active
    records = []
    cur_counterparty = None
    cur_year = None

    # Сначала проверяем, есть ли год в col 11 (плоский формат)
    has_year_col = False
    for row in ws.iter_rows(min_row=start_row, max_row=start_row + 5, values_only=True):
        if row and len(row) > 11:
            val = row[11]
            if isinstance(val, int) and 2020 <= val <= 2030:
                has_year_col = True
                break

    # Перечитываем заново
    for row in ws.iter_rows(min_row=start_row, values_only=True):
        if not row:
            continue
        a = row[0]
        if a is None:
            continue

        if has_year_col:
            # Плоский формат: год в col 11, контрагент в col 7 (или col 10)
            if isinstance(a, str):
                year_val = row[11] if len(row) > 11 else None
                if isinstance(year_val, int) and 2020 <= year_val <= 2030:
                    cur_year = year_val
                unit = row[5] if len(row) > 5 else None
                price = row[6] if len(row) > 6 else None
                if unit and price is not None:
                    try:
                        p = float(price)
                    except (TypeError, ValueError):
                        continue
                    # Контрагент: col 7, если пусто — col 10
                    counterparty = None
                    for ci in [7, 10]:
                        if len(row) > ci and row[ci]:
                            counterparty = str(row[ci]).strip()
                            break
                    records.append({
                        'name': a,
                        'norm': ' '.join(sorted(norm_name_tokens(a))),
                        'unit': unit,
                        'price': p,
                        'counterparty': counterparty,
                        'year': cur_year,
                        'date': str(row[8]) if len(row) > 8 and row[8] else None,
                    })
                else:
                    cur_counterparty = a
        else:
            # Иерархический формат
            if isinstance(a, str):
                year_clean = a.replace('\xa0', '').replace(' ', '')
                if re.fullmatch(r'20\d\d', year_clean):
                    cur_year = int(year_clean)
                    continue
                unit = row[5] if len(row) > 5 else None
                price = row[6] if len(row) > 6 else None
                if unit and price is not None:
                    try:
                        p = float(price)
                    except (TypeError, ValueError):
                        continue
                    records.append({
                        'name': a,
                        'norm': ' '.join(sorted(norm_name_tokens(a))),
                        'unit': unit,
                        'price': p,
                        'counterparty': cur_counterparty,
                        'year': cur_year,
                        'date': str(row[7]) if len(row) > 7 and row[7] else None,
                    })
                else:
                    cur_counterparty = a
                    cur_year = None
    wb.close()
    return records
