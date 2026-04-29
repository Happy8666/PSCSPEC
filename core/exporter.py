"""Экспорт отчёта сверки в Excel."""
import os
import openpyxl
from openpyxl.styles import PatternFill, Font, Alignment, Border, Side
from openpyxl.utils import get_column_letter

# ────────── Цвета статусов ──────────
STATUS_FILL = {
    'Без расхождений': PatternFill('solid', fgColor='C6EFCE'),
    'Без расхождений, но нужна проверка вручную': PatternFill('solid', fgColor='FFEB9C'),
    'Расхождение цены': PatternFill('solid', fgColor='FFC7CE'),
    'Расхождение по некоторым ПСЦ': PatternFill('solid', fgColor='FFD699'),
    'Нет в ПСЦ': PatternFill('solid', fgColor='E0E0E0'),
    'Не проверялось в ПСЦ': PatternFill('solid', fgColor='D0E0F0'),
}

# ────────── Универсальные цвета ──────────
GOOD_FILL = PatternFill('solid', fgColor='C6EFCE')   # зелёный
WARN_FILL = PatternFill('solid', fgColor='FFEB9C')   # жёлтый
BAD_FILL = PatternFill('solid', fgColor='FFC7CE')    # красный
ZEBRA_FILL = PatternFill('solid', fgColor='F5F5F5')  # серая зебра
HEADER_FILL = PatternFill('solid', fgColor='4472C4') # синий заголовок
TOTAL_FILL = PatternFill('solid', fgColor='D9E1F2')  # голубой итог

SECTION_BORDER = Border(right=Side(style='medium', color='808080'))
TOTAL_TOP_BORDER = Border(top=Side(style='medium', color='000000'))

THIN_BORDER = Border(
    left=Side(style='thin', color='B4B4B4'),
    right=Side(style='thin', color='B4B4B4'),
    top=Side(style='thin', color='B4B4B4'),
    bottom=Side(style='thin', color='B4B4B4')
)


def export_report(merged_results, output_path, spec_title='',
                  template_path=None, history_data=None):
    """Формирует отчёт по шаблону.

    merged_results — результат merge_psc_results (список словарей).
    history_data — для каждой позиции: {'pos': int, 'mins_by_year': {...}, 'name_1c': str}.
    """
    return _export_plain(merged_results, output_path, spec_title, history_data)


# ═══════════════════════════════════════
#  Лист «Сводка»
# ═══════════════════════════════════════
def _add_summary_sheet(wb, results, hist_by_pos):
    ws = wb.create_sheet('Сводка', 0)
    ws.column_dimensions['A'].width = 55
    ws.column_dimensions['B'].width = 22

    ws['A1'] = 'Сводка по сверке'
    ws['A1'].font = Font(bold=True, size=14)

    stats = {}
    for r in results:
        stats[r['status']] = stats.get(r['status'], 0) + 1

    row = 3
    ws.cell(row, 1, 'Всего позиций в спецификации').font = Font(bold=True)
    ws.cell(row, 2, len(results))
    row += 1
    total = sum((r.get('amount') or 0) for r in results)
    ws.cell(row, 1, 'Общая сумма без НДС').font = Font(bold=True)
    c = ws.cell(row, 2, total)
    c.number_format = '#,##0.00" ₽"'
    row += 2
    ws.cell(row, 1, 'Статусы').font = Font(bold=True, size=12)
    row += 1
    for st, n in stats.items():
        ws.cell(row, 1, st).fill = STATUS_FILL.get(st, PatternFill())
        ws.cell(row, 2, n)
        row += 1
    row += 1
    ws.cell(row, 1, 'Суммы по статусам').font = Font(bold=True, size=12)
    row += 1
    for st in ['Без расхождений', 'Расхождение цены',
               'Нужна ручная проверка', 'Нет в ПСЦ', 'Не проверялось в ПСЦ']:
        amt = sum((r.get('amount') or 0) for r in results if r['status'] == st)
        if amt:
            ws.cell(row, 1, st).fill = STATUS_FILL.get(st, PatternFill())
            c = ws.cell(row, 2, amt)
            c.number_format = '#,##0.00" ₽"'
            row += 1
    row += 1
    found_hist = sum(1 for r in results if hist_by_pos.get(r['pos'], {}).get('mins_by_year'))
    ws.cell(row, 1, 'Найдено мин. цен в истории 1С').font = Font(bold=True)
    ws.cell(row, 2, f'{found_hist} из {len(results)}')

    row += 2
    ws.cell(row, 1, 'Позиции отсутствующие в ПСЦ:').font = Font(bold=True, size=11)
    row += 1
    for r in results:
        if r['status'] == 'Нет в ПСЦ':
            ws.cell(row, 1, f"#{r['pos']} {r['spec_name']}")
            c = ws.cell(row, 2, (r.get('spec_price') or 0))
            c.number_format = '#,##0.00" ₽"'
            row += 1

    ws.freeze_panes = 'A4'


# ═══════════════════════════════════════
#  Лист «Детали сопоставления»
# ═══════════════════════════════════════
def _add_details_sheet(wb, results, hist_by_pos, psc_sources):
    ws = wb.create_sheet('Детали сопоставления')
    headers = ['№', 'Спецификация', 'Кол-во', 'Цена спец.', 'Цена без НДС', 'Сумма']
    for src in psc_sources:
        headers += [f'{src} — поз.', f'{src} — цена', f'{src} — статус']
    headers += ['Мин 2023', 'Мин 2024', 'Мин 2025', 'Мин 2026',
                'Наименование 1С', 'Итоговый статус']

    for ci, h in enumerate(headers, 1):
        c = ws.cell(1, ci, h)
        c.font = Font(bold=True, color='FFFFFF')
        c.fill = HEADER_FILL
        c.alignment = Alignment(wrap_text=True, vertical='center', horizontal='center')
    ws.row_dimensions[1].height = 40

    last_data_row = 1 + len(results)
    detail_rows = []
    for ri, r in enumerate(results, 2):
        row = [r['pos'], r['spec_name'], r.get('qty'),
               r.get('spec_price'), r.get('price_no_vat'), r.get('amount')]
        for src in psc_sources:
            m = r['psc_matches'].get(src, {})
            row += [m.get('psc_pos'), m.get('psc_price'), m.get('status')]
        hist = hist_by_pos.get(r['pos'], {})
        mins = hist.get('mins_by_year') or {}
        def gm(y):
            entries = mins.get(str(y)) or mins.get(y)
            if not entries:
                return None
            if isinstance(entries, list):
                return entries[0]['price'] if entries else None
            return entries.get('price')
        row += [gm(2023), gm(2024), gm(2025), gm(2026),
                hist.get('name_1c'), r['status']]
        detail_rows.append(row)

        # Зебра
        zebra = (ri - 2) % 2 == 1
        base_fill = ZEBRA_FILL if zebra else None

        for ci, v in enumerate(row, 1):
            c = ws.cell(ri, ci, v)
            c.alignment = Alignment(wrap_text=True, vertical='top')
            c.border = THIN_BORDER
            if base_fill:
                c.fill = base_fill
            if ci in (4, 5, 6):  # Цены
                c.number_format = '#,##0.00" ₽"'

    _auto_fit_columns(ws, headers, detail_rows, start_row=2)
    ws.auto_filter.ref = f'A1:{get_column_letter(len(headers))}{last_data_row}'
    ws.freeze_panes = 'B2'


# ═══════════════════════════════════════
#  Вспомогательная: история
# ═══════════════════════════════════════
def _auto_fit_columns(ws, headers, data_rows, start_row=1):
    """Простой автоподбор ширины по максимальной длине содержимого."""
    for ci, h in enumerate(headers, 1):
        max_len = len(str(h)) if h else 0
        for row in data_rows:
            val = row[ci - 1] if ci <= len(row) else ''
            txt = str(val) if val is not None else ''
            # для чисел с форматом ₽ — добавим запас
            max_len = max(max_len, len(txt))
        # примерная ширина: 1 символ ≈ 1.1 единицы ширины openpyxl
        width = min(max(max_len * 1.15 + 1.5, 6), 90)
        ws.column_dimensions[get_column_letter(ci)].width = width


def _get_min_entry(mins, year):
    entries = mins.get(str(year)) or mins.get(year)
    if not entries:
        return None, None, None
    if isinstance(entries, list):
        if not entries:
            return None, None, None
        best = min(entries, key=lambda e: e.get('price', float('inf')))
        return best.get('price'), best.get('counterparty'), None
    return entries.get('price'), entries.get('counterparty'), None


# ═══════════════════════════════════════
#  Главный лист «Внутренний анализ цен»
# ═══════════════════════════════════════
def _export_plain(results, output_path, title, history_data):
    """Полноценный отчёт с визуальной наглядностью."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Внутренний анализ цен'
    ws['A1'] = title or 'Отчёт сверки'
    ws['A1'].font = Font(bold=True, size=14)

    # --- Определяем ПСЦ ---
    psc_sources = []
    if results:
        for k in results[0].get('psc_matches', {}).keys():
            psc_sources.append(k)

    # --- Заголовки ---
    headers = ['№', 'Наименование', 'Ед.', 'Кол-во', 'Цена спец.',
               'Цена без НДС', 'Сумма']
    for src in psc_sources[:4]:
        headers.append(f'Цена {src}')
    headers.append('Статус')
    for year in [2026, 2025, 2024, 2023]:
        headers.append(f'Контрагент {year}')
        headers.append(f'Цена {year}')
    headers += ['Откл. 2026, %', 'Откл. 2025-24, %']

    last_col = len(headers)
    psc_end_col = 7 + len(psc_sources[:4])          # последняя колонка ПСЦ
    status_col = psc_end_col + 1                     # L
    history_end_col = status_col + 8                 # T (4 года × 2 колонки)

    section_cols = {7: True, psc_end_col: True, status_col: True, history_end_col: True}

    for ci, h in enumerate(headers, 1):
        c = ws.cell(3, ci, h)
        c.font = Font(bold=True, color='FFFFFF')
        c.fill = HEADER_FILL
        c.alignment = Alignment(wrap_text=True, vertical='center', horizontal='center')
        if ci in section_cols:
            c.border = SECTION_BORDER
    ws.row_dimensions[3].height = 35

    # --- Группировка колонок (сворачиваемые секции) ---
    if psc_sources:
        ws.column_dimensions.group('H', get_column_letter(psc_end_col), hidden=False)
    ws.column_dimensions.group(get_column_letter(status_col + 1),
                               get_column_letter(history_end_col), hidden=False)

    # --- История по позициям ---
    hist_by_pos = {}
    if history_data:
        for h in history_data:
            hist_by_pos[h['pos']] = h

    # --- Заполнение строк ---
    for ri, r in enumerate(results, 4):
        price_no_vat = r.get('price_no_vat') if r.get('price_no_vat') is not None else r.get('spec_price')
        qty = r.get('qty') or 0
        sum_no_vat = qty * (price_no_vat or 0)
        spec_price = r.get('spec_price') or 0

        # Лучшая цена среди ПСЦ
        psc_prices = []
        for src in psc_sources[:4]:
            m = r['psc_matches'].get(src, {})
            price = m.get('psc_price')
            psc_prices.append(price)
        best_psc = min([p for p in psc_prices if p is not None], default=None)
        best_psc_idx = psc_prices.index(best_psc) if best_psc is not None else None

        row = [r['pos'], r['spec_name'], r.get('unit', 'шт'),
               qty, spec_price, price_no_vat, sum_no_vat]

        # Цены ПСЦ
        for src in psc_sources[:4]:
            m = r['psc_matches'].get(src, {})
            row.append(m.get('psc_price'))

        row.append(r['status'])

        # История
        hist = hist_by_pos.get(r['pos'], {})
        mins = hist.get('mins_by_year') or {}
        min_prices = {}
        for year in [2026, 2025, 2024, 2023]:
            price, cp, _ = _get_min_entry(mins, year)
            row.append(cp or '')
            row.append(price)
            if price is not None:
                min_prices[year] = price

        min_2026 = min_prices.get(2026)
        earlier = [v for y, v in min_prices.items() if y in (2025, 2024)]
        min_earlier = min(earlier) if earlier else None

        if min_2026 and spec_price:
            row.append(round(spec_price / min_2026 - 1, 4))
        else:
            row.append(None)
        if min_earlier and spec_price:
            row.append(round(spec_price / min_earlier - 1, 4))
        else:
            row.append(None)

        # Зебра: только данные, шапка не трогается
        zebra = (ri - 4) % 2 == 1
        base_fill = ZEBRA_FILL if zebra else None

        for ci, v in enumerate(row, 1):
            c = ws.cell(ri, ci, v)
            c.alignment = Alignment(wrap_text=True, vertical='top')
            c.border = THIN_BORDER
            if base_fill:
                c.fill = base_fill
            if ci in section_cols:
                c.border = Border(
                    left=THIN_BORDER.left,
                    right=SECTION_BORDER.right,
                    top=THIN_BORDER.top,
                    bottom=THIN_BORDER.bottom
                )

            # Форматы
            if ci in (5, 6, 7):                       # Цена спец / без НДС / Сумма
                c.number_format = '#,##0.00" ₽"'
            elif 8 <= ci <= psc_end_col:              # Цены ПСЦ
                c.number_format = '#,##0.00" ₽"'
            elif ci > status_col and ci <= history_end_col:
                offset = ci - (status_col + 1)
                if offset % 2 == 1:                    # цена (не контрагент)
                    c.number_format = '#,##0.00" ₽"'
            elif ci > history_end_col:                # Отклонения
                c.number_format = '0.0%'

        # --- Подсветка: спец.цена vs лучшая ПСЦ ---
        if best_psc is not None and spec_price:
            diff = spec_price / best_psc - 1
            cell_e = ws.cell(ri, 5)
            if diff > 0.15:
                cell_e.fill = BAD_FILL
                cell_e.font = Font(bold=True, color='9C0006')
            elif diff < -0.15:
                cell_e.fill = GOOD_FILL
                cell_e.font = Font(bold=True, color='006100')

        # --- Подсветка: лучшая цена ПСЦ ---
        if best_psc_idx is not None:
            best_col = 8 + best_psc_idx
            cell_best = ws.cell(ri, best_col)
            cell_best.fill = GOOD_FILL
            cell_best.font = Font(bold=True, color='006100')

        # --- Подсветка: отклонения ---
        dev_2026_col = last_col - 1
        dev_earlier_col = last_col

        val_2026 = row[dev_2026_col - 1]
        if val_2026 is not None:
            cell_dev = ws.cell(ri, dev_2026_col)
            if val_2026 < 0:
                cell_dev.fill = GOOD_FILL
                cell_dev.font = Font(bold=True, color='006100')
            elif val_2026 <= 0.05:
                cell_dev.fill = WARN_FILL
                cell_dev.font = Font(bold=True, color='9C5700')
            else:
                cell_dev.fill = BAD_FILL
                cell_dev.font = Font(bold=True, color='9C0006')

        val_earlier = row[dev_earlier_col - 1]
        if val_earlier is not None:
            cell_dev = ws.cell(ri, dev_earlier_col)
            if val_earlier < 0:
                cell_dev.fill = GOOD_FILL
                cell_dev.font = Font(bold=True, color='006100')
            elif val_earlier <= 0.05:
                cell_dev.fill = WARN_FILL
                cell_dev.font = Font(bold=True, color='9C5700')
            else:
                cell_dev.fill = BAD_FILL
                cell_dev.font = Font(bold=True, color='9C0006')

    # --- ИТОГО ---
    itog_row = 4 + len(results)
    ws.cell(itog_row, 2, 'ИТОГО:').font = Font(bold=True, size=12)
    ws.cell(itog_row, 2).fill = TOTAL_FILL

    for col in [5, 6, 7]:  # E, F, G
        col_l = get_column_letter(col)
        formula = f'=SUM({col_l}4:{col_l}{itog_row - 1})'
        c = ws.cell(itog_row, col, formula)
        c.font = Font(bold=True)
        c.number_format = '#,##0.00" ₽"'
        c.fill = TOTAL_FILL

    for ci in range(1, last_col + 1):
        ws.cell(itog_row, ci).border = TOTAL_TOP_BORDER

    # --- Автоподбор ширины ---
    data_rows = []
    for r in results:
        price_no_vat = r.get('price_no_vat') if r.get('price_no_vat') is not None else r.get('spec_price')
        qty = r.get('qty') or 0
        sum_no_vat = qty * (price_no_vat or 0)
        spec_price = r.get('spec_price') or 0
        row = [r['pos'], r['spec_name'], r.get('unit', 'шт'),
               qty, spec_price, price_no_vat, sum_no_vat]
        for src in psc_sources[:4]:
            m = r['psc_matches'].get(src, {})
            row.append(m.get('psc_price'))
        row.append(r['status'])
        hist = hist_by_pos.get(r['pos'], {})
        mins = hist.get('mins_by_year') or {}
        for year in [2026, 2025, 2024, 2023]:
            price, cp, _ = _get_min_entry(mins, year)
            row.append(cp or '')
            row.append(price)
        min_2026 = None
        earlier = []
        for y in [2026, 2025, 2024, 2023]:
            entries = mins.get(str(y)) or mins.get(y)
            if entries:
                if isinstance(entries, list):
                    p = entries[0]['price'] if entries else None
                else:
                    p = entries.get('price')
                if p is not None:
                    if y == 2026:
                        min_2026 = p
                    else:
                        earlier.append(p)
        min_earlier = min(earlier) if earlier else None
        if min_2026 and spec_price:
            row.append(round(spec_price / min_2026 - 1, 4))
        else:
            row.append(None)
        if min_earlier and spec_price:
            row.append(round(spec_price / min_earlier - 1, 4))
        else:
            row.append(None)
        data_rows.append(row)
    _auto_fit_columns(ws, headers, data_rows, start_row=4)

    # --- Фильтр + freeze ---
    last_col_l = get_column_letter(last_col)
    ws.auto_filter.ref = f'A3:{last_col_l}{itog_row - 1}'
    ws.freeze_panes = 'A4'

    # Настройки печати
    ws.print_title_rows = '3:3'
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0

    # Фиксированная высота строк данных (для читаемости)
    for ri in range(4, itog_row):
        ws.row_dimensions[ri].height = 28

    # --- Доп. листы ---
    _add_details_sheet(wb, results, hist_by_pos, psc_sources)
    _add_summary_sheet(wb, results, hist_by_pos)

    wb.save(output_path)
    return output_path
