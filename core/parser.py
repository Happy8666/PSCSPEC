"""Парсинг наименований товаров: извлечение item_type, main_code, mod_suffix, standard, execution, size."""
import re
from .normalize import uc, norm_code

ITEM_TYPES = [
    'МАСЛЕНКА', 'КОЛЬЦО', 'ПОДШИПНИК', 'БОЛТ', 'ГАЙКА', 'ШАЙБА', 'ШТИФТ',
    'ВТУЛКА', 'ОСЬ', 'ПРУЖИНА', 'МАНОМЕТР', 'ЛЕНТА', 'ШЛАНГ', 'ЧЕЛЮСТЬ',
    'ШПИЛЬКА', 'КЛАПАН', 'УСТРОЙСТВО', 'ТЯГА', 'БЛОК', 'ВАЛ', 'БАРАШЕК',
    'ФИЛЬТР', 'ПРОКЛАДКА', 'САЛЬНИК', 'ТРУБА', 'КАБЕЛЬ', 'ПЛАСТИНА',
    'РУЧКА', 'ПЛАНКА', 'КОРПУС', 'ВИНТ', 'ПЕРЕХОДНИК', 'ФЛАНЕЦ', 'КРЫШКА',
    'ЗАГЛУШКА', 'ВСТАВКА', 'МАНЖЕТА', 'УПЛОТНЕНИЕ', 'РАМА', 'СКОБА',
]

STANDARD_RE = re.compile(r'\b(ГОСТ|ISO|DIN|ОСТ|ТУ)\s*(\d[\d\-.,]*)', re.IGNORECASE)
EXEC_RE = re.compile(r'\b(\d\.\d\.[А-ЯA-Z0-9]+)\b')


def parse_name(name):
    """Разбор наименования на компоненты."""
    if not name:
        return {'item_type': None, 'main_code': None, 'mod_suffix': None,
                'execution': None, 'standard_type': None,
                'standard_number': None, 'size': None}

    n_up = uc(name)

    # item_type: первое слово из словаря
    item_type = None
    words = re.split(r'\s+', n_up)
    for w in words:
        w_clean = w.rstrip(',.;:()"')
        if w_clean in ITEM_TYPES:
            item_type = w_clean
            break
    if not item_type:
        # Fallback: первое слово, состоящее из 3+ букв
        for w in words:
            if re.fullmatch(r'[A-ZА-ЯЁ]{3,}', w.rstrip(',.;:()"')):
                item_type = w.rstrip(',.;:()"')
                break

    # Стандарт
    std = STANDARD_RE.search(name)
    standard_type = std.group(1).upper() if std else None
    standard_number = std.group(2).rstrip('-.,') if std else None

    # Исполнение
    ex = EXEC_RE.search(n_up)
    execution = ex.group(1) if ex else None

    # Размер
    size = None
    m = re.search(r'(\d+[-хxX×]\d+(?:[-хxX×.]\d+)+)', name)
    if m:
        size = m.group(1)
    else:
        m2 = re.search(r'(\d+\s*\d*/\d+")', name)
        if m2:
            size = m2.group(1).replace(' ', '')

    # main_code: ищем коды-токены, приоритизируя информативные
    clean = name
    if std:
        clean = clean.replace(std.group(0), ' ')
    clean = re.sub(r'\d+\s*\d*/\d+"', ' ', clean)

    main_code = None
    mod_suffix = None
    candidates = []
    for tok in re.split(r'\s+', clean):
        tok = tok.strip('.,;:()"»«')
        if not tok or not re.search(r'\d', tok):
            continue
        if re.match(r'(ГОСТ|ISO|DIN|ОСТ|ТУ)', uc(tok)):
            continue
        if EXEC_RE.fullmatch(uc(tok)):
            continue
        has_dots_dash = '.' in tok or '-' in tok
        has_letters = bool(re.search(r'[A-ZА-ЯЁa-zа-яё]', tok))
        is_pure_number = bool(re.fullmatch(r'\d+', tok))
        digit_count = len(re.findall(r'\d', tok))
        if is_pure_number and digit_count < 4:
            continue
        if ',' in tok and re.fullmatch(r'\d+,\d+', tok):
            continue
        if has_dots_dash and has_letters:
            priority = 1
        elif has_dots_dash:
            priority = 2
        elif has_letters:
            priority = 3
        else:
            priority = 4
        candidates.append((priority, tok))
    if candidates:
        candidates.sort(key=lambda x: (x[0], -len(x[1])))
        main_code = candidates[0][1]
        m2 = re.search(r'-(\d+|[A-ZА-Я])$', main_code)
        if m2:
            mod_suffix = m2.group(0)

    return {
        'item_type': item_type,
        'main_code': main_code,
        'mod_suffix': mod_suffix,
        'execution': execution,
        'standard_type': standard_type,
        'standard_number': standard_number,
        'size': size,
    }
