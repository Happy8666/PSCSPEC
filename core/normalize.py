"""Нормализация строк и кодов для сопоставления."""
import re

# Кириллические буквы, визуально идентичные латинским
LAT_FROM_CYR = str.maketrans({
    'А': 'A', 'В': 'B', 'Е': 'E', 'К': 'K', 'М': 'M', 'Н': 'H', 'О': 'O',
    'Р': 'P', 'С': 'C', 'Т': 'T', 'Х': 'X', 'У': 'Y',
    'а': 'a', 'в': 'b', 'е': 'e', 'к': 'k', 'м': 'm', 'н': 'h', 'о': 'o',
    'р': 'p', 'с': 'c', 'т': 't', 'х': 'x', 'у': 'y',
})


def uc(s):
    """Upper-case с нормализацией Ё → Е."""
    if s is None:
        return ''
    return str(s).upper().replace('Ё', 'Е')


def norm_code(s):
    """Нормализация кода: upper + кир→лат + убираем пробелы."""
    if s is None:
        return None
    return uc(s).translate(LAT_FROM_CYR).replace(' ', '')


def num(s):
    """Парсинг числа из строки (поддерживает '1 234,56', '1\xa0234.56', '55737.70')."""
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    t = str(s).replace(' ', '').replace('\xa0', '')
    # Если есть и запятая и точка — запятая десятичная, точку убираем (тысячи)
    if ',' in t and '.' in t:
        t = t.replace('.', '')
        t = t.replace(',', '.')
    elif ',' in t:
        t = t.replace(',', '.')
    # Если только точка и есть 2 знака после — это десятичный разделитель (OCR)
    elif '.' in t:
        parts = t.split('.')
        if len(parts) == 2 and len(parts[1]) == 2:
            pass  # already in correct format
        elif len(parts) == 2 and len(parts[1]) == 3:
            # "55737.70" → already correct
            pass
        else:
            # Could be thousands separator — unlikely with period in Russian docs
            pass
    try:
        return float(t)
    except ValueError:
        return None


def norm_name_tokens(s):
    """Нормализованный набор токенов для текстового поиска."""
    if not s:
        return set()
    u = uc(s).translate(LAT_FROM_CYR)
    u = re.sub(r'[^A-Z0-9А-ЯЁ]+', ' ', u)
    return {t for t in u.split() if len(t) >= 2}
