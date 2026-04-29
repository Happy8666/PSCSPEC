"""Алгоритм сопоставления Спецификация ↔ ПСЦ (3 уровня)."""
from .parser import parse_name
from .normalize import uc, norm_code, norm_name_tokens


def match_spec_to_psc(spec_rows, psc_rows):
    """Сопоставляет позиции спецификации с позициями ПСЦ.

    Возвращает список словарей с результатами сопоставления.
    Каждая запись ПСЦ получает поле '_p' (parse_name результат).
    """
    for r in psc_rows:
        if '_p' not in r:
            r['_p'] = parse_name(r['name'])

    results = []
    for sp in spec_rows:
        p = parse_name(sp['name'])
        match, reason = _find_match(p, sp, psc_rows)
        status, diff = evaluate_match_with_fuzzy(p, sp, match, reason)
        results.append({
            'pos': sp['pos'],
            'spec_name': sp['name'],
            'unit': sp.get('unit', 'шт'),
            'qty': sp.get('qty'),
            'spec_price': sp.get('price'),
            'amount': sp.get('amount'),
            'psc_name': match['name'] if match else None,
            'psc_price': match['price'] if match else None,
            'psc_pos': match['pos'] if match else None,
            'psc_source': match.get('source') if match else None,
            'diff': diff,
            'status': status,
            'reason': reason,
            'parsed': p,
        })
    return results


def _find_match(p, sp, psc_rows):
    match = None
    reason = ''

    # --- Уровень 1: по main_code ---
    if p['main_code']:
        pc = norm_code(p['main_code'])
        candidates = [r for r in psc_rows
                      if r['_p']['main_code']
                      and norm_code(r['_p']['main_code']) == pc]
        if len(candidates) == 1:
            match = candidates[0]
            reason = 'L1: main_code'
        elif len(candidates) > 1:
            if p['mod_suffix']:
                cand2 = [c for c in candidates
                         if c['_p']['mod_suffix'] == p['mod_suffix']]
                if len(cand2) == 1:
                    match = cand2[0]
                    reason = 'L1: main_code+mod_suffix'
                elif len(cand2) > 1:
                    candidates = cand2
            if not match and len(candidates) > 1:
                prices = {c['price'] for c in candidates}
                names = {c['name'] for c in candidates}
                if len(prices) == 1 and len(names) == 1:
                    match = candidates[0]
                    reason = 'L1: main_code (дубли в ПСЦ)'
            if not match and len(candidates) > 1 and sp.get('price') is not None:
                same_price = [c for c in candidates
                              if abs(c['price'] - sp['price']) < 0.01]
                if same_price:
                    match = same_price[0]
                    reason = 'L1: main_code (выбор по цене)'

    # --- Уровень 2: item_type + execution + standard ---
    if not match and p['item_type'] and p['execution'] and p['standard_number']:
        candidates = [r for r in psc_rows
                      if r['_p']['item_type'] == p['item_type']
                      and r['_p']['execution'] == p['execution']
                      and r['_p']['standard_number'] == p['standard_number']]
        if len(candidates) == 1:
            match = candidates[0]
            reason = 'L2: item_type+execution+standard'

    # --- Уровень 3: item_type + size + standard ---
    if not match and p['item_type'] and p['size'] and p['standard_number']:
        candidates = [r for r in psc_rows
                      if r['_p']['item_type'] == p['item_type']
                      and r['_p']['size'] == p['size']
                      and r['_p']['standard_number'] == p['standard_number']]
        if len(candidates) == 1:
            match = candidates[0]
            reason = 'L3: item_type+size+standard'

    # --- Стоп-проверки ---
    if match:
        m_p = match['_p']
        hard_stop = False
        if p['main_code'] and m_p['main_code'] and \
                norm_code(p['main_code']) != norm_code(m_p['main_code']):
            hard_stop = True
            reason += ' [STOP: main_code]'
        if p['mod_suffix'] != m_p['mod_suffix']:
            if p['main_code'] and m_p['main_code'] and \
                    norm_code(p['main_code']) == norm_code(m_p['main_code']):
                hard_stop = True
                reason += ' [STOP: mod_suffix]'
        if p['standard_type'] and m_p['standard_type']:
            if p['standard_type'] != m_p['standard_type'] or \
                    p['standard_number'] != m_p['standard_number']:
                hard_stop = True
                reason += ' [STOP: standard]'
        if hard_stop:
            match = None

    # --- Уровень 4: fuzzy match по токенам имени (для "Нужна ручная проверка") ---
    if not match:
        match, reason = _fuzzy_match(p, sp, psc_rows)

    return match, reason


def _fuzzy_match(p, sp, psc_rows):
    """Ищет частичное совпадение по токенам имени или коду.
    Возвращает лучший кандидат с overlap >= 30% токенов.
    """
    spec_tokens = norm_name_tokens(sp['name'])
    if not spec_tokens:
        return None, ''

    best_score = 0
    best_candidate = None

    for r in psc_rows:
        psc_tokens = norm_name_tokens(r['name'])
        if not psc_tokens:
            continue

        overlap = spec_tokens & psc_tokens
        if not overlap:
            continue

        score = len(overlap) / len(spec_tokens)

        if p['main_code'] and r['_p']['main_code']:
            spec_code = norm_code(p['main_code'])
            psc_code = norm_code(r['_p']['main_code'])
            if spec_code and psc_code:
                if spec_code in psc_code or psc_code in spec_code:
                    score += 0.3

        if score > best_score:
            best_score = score
            best_candidate = r

    if best_score >= 0.3 and best_candidate:
        return best_candidate, f'Fuzzy: {best_score:.0%} токенов'

    return None, ''


def _evaluate_match(p, sp, match):
    if not match:
        return 'Нет в ПСЦ', None
    diff = None
    if sp.get('price') is not None and match.get('price') is not None:
        diff = sp['price'] - match['price']
    price_ok = diff is not None and abs(diff) < 0.01
    m_p = match['_p']
    exec_diff = (p['execution'] and m_p['execution']
                 and p['execution'] != m_p['execution'])
    if price_ok and exec_diff:
        return 'Без расхождений, но нужна проверка вручную', diff
    if price_ok:
        return 'Без расхождений', diff
    if exec_diff:
        return 'Нет в ПСЦ', None
    return 'Расхождение цены', diff


def evaluate_match_with_fuzzy(p, sp, match, reason):
    """Оценивает совпадение с учётом fuzzy-матчинга.
    Если матч найден через fuzzy — статус 'Нужна ручная проверка'.
    """
    if not match:
        return 'Нет в ПСЦ', None
    # Fuzzy match → всегда ручная проверка
    if reason.startswith('Fuzzy:'):
        diff = None
        if sp.get('price') is not None and match.get('price') is not None:
            diff = sp['price'] - match['price']
        return 'Нужна ручная проверка', diff
    # Обычная оценка
    return _evaluate_match(p, sp, match)


def merge_psc_results(results_by_source):
    """Объединяет результаты сопоставления от нескольких ПСЦ."""
    if not results_by_source:
        return []
    sources = list(results_by_source.keys())
    n = len(results_by_source[sources[0]])
    merged = []
    for i in range(n):
        per_source = []
        for src in sources:
            r = results_by_source[src][i]
            per_source.append({'source': src, **r})
        sp_info = per_source[0]
        priced = [x for x in per_source if x['psc_price'] is not None]
        best = min(priced, key=lambda x: x['psc_price']) if priced else None
        merged.append({
            'pos': sp_info['pos'],
            'spec_name': sp_info['spec_name'],
            'unit': sp_info['unit'],
            'qty': sp_info['qty'],
            'spec_price': sp_info['spec_price'],
            'amount': sp_info['amount'],
            'psc_matches': {x['source']: {
                'psc_pos': x['psc_pos'],
                'psc_name': x['psc_name'],
                'psc_price': x['psc_price'],
                'status': x['status'],
                'reason': x['reason'],
                'diff': x['diff'],
            } for x in per_source},
            'best_psc_source': best['source'] if best else None,
            'best_psc_price': best['psc_price'] if best else None,
            'best_psc_name': best['psc_name'] if best else None,
            'status': _aggregate_status(per_source),
            'parsed': sp_info['parsed'],
        })
    return merged


def _aggregate_status(per_source):
    """Определяет общий статус по результатам от нескольких ПСЦ."""
    statuses = [x['status'] for x in per_source]
    if all(s == 'Нет в ПСЦ' for s in statuses):
        return 'Нет в ПСЦ'
    if 'Нужна ручная проверка' in statuses:
        return 'Нужна ручная проверка'
    if 'Без расхождений' in statuses:
        if 'Расхождение цены' in statuses:
            return 'Расхождение по некоторым ПСЦ'
        return 'Без расхождений'
    if 'Расхождение цены' in statuses:
        return 'Расхождение цены'
    if 'Без расхождений, но нужна проверка вручную' in statuses:
        return 'Без расхождений, но нужна проверка вручную'
    return statuses[0] if statuses else 'Нет в ПСЦ'
