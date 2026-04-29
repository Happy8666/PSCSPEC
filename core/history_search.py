"""Поиск минимальных цен по истории закупок 1С."""
import re
from collections import Counter, defaultdict
from .parser import parse_name
from .normalize import uc, norm_code, LAT_FROM_CYR


def _norm_record_name(name):
    """Нормализует имя записи истории для поиска подстрок."""
    return uc(name).translate(LAT_FROM_CYR)


def _get_search_keys(spec_name):
    """Возвращает ключевые признаки для поиска в истории."""
    p = parse_name(spec_name)
    keys = []
    if p['main_code']:
        mc = norm_code(p['main_code'])
        keys.append(('code', mc, 3))
        if p['mod_suffix']:
            base = mc[:-len(p['mod_suffix'])]
            keys.append(('code_base', base, 2))
    if p['standard_number']:
        keys.append(('std', p['standard_number'], 2))
    if p['size']:
        keys.append(('size', p['size'].upper(), 2))
    return p, keys


def find_mins_for_spec(spec_name, history):
    """Ищет все цены по годам и контрагентам для позиции спецификации.

    Возвращает (by_year_dict, name_in_1c), где by_year_dict[year] —
    список всех найденных цен (по одному на контрагента), отсортированный
    по цене. Каждый элемент: {price, name, counterparty, date}.
    """
    p, keys = _get_search_keys(spec_name)
    item_type = p['item_type']
    if not keys:
        return {}, None

    matches = []
    for r in history:
        r_norm = _norm_record_name(r['name'])
        if item_type:
            first = re.split(r'\s+', uc(r['name']))[0].rstrip(',.;')
            if first != item_type and item_type not in re.split(r'\s+', uc(r['name'])):
                continue
        score = 0
        for kt, kv, w in keys:
            if not kv:
                continue
            pattern = r'(?<![A-Z0-9])' + re.escape(kv) + r'(?![A-Z0-9])'
            if re.search(pattern, r_norm):
                score += w
        if score > 0:
            matches.append((score, r))

    if not matches:
        return {}, None

    matches.sort(key=lambda x: -x[0])
    best_score = matches[0][0]

    # Группируем по годам, для каждого года — список уникальных цен по контрагентам
    by_year = defaultdict(list)
    seen = set()
    for score, r in matches:
        if score < best_score:
            continue
        y = r['year']
        if y is None:
            continue
        # Убираем дубликаты: один контрагент + одна цена = одна запись
        cp = r.get('counterparty')
        key = (y, cp, r['price'])
        if key in seen:
            continue
        seen.add(key)
        by_year[y].append({
            'price': r['price'],
            'name': r['name'],
            'counterparty': cp,
            'date': r['date'],
        })

    # Сортируем внутри каждого года по цене (от меньшей к большей)
    for y in by_year:
        by_year[y].sort(key=lambda x: x['price'])

    # Конвертируем в обычный dict с сортировкой по годам
    by_year = dict(sorted(by_year.items()))

    names_counter = Counter(r['name'] for score, r in matches if score == best_score)
    name_1c = names_counter.most_common(1)[0][0] if names_counter else None
    return by_year, name_1c
