"""Локальное Flask-приложение: сверка спецификаций с ПСЦ."""
import os
import sys
import uuid
import json
import webbrowser
import threading
import logging
from datetime import datetime
from pathlib import Path

from flask import Flask, request, jsonify, send_file, render_template, abort

# Если мы в PyInstaller-бандле — ищем статику внутри него
if getattr(sys, 'frozen', False):
    BASE_DIR = Path(sys._MEIPASS)
    APP_DIR = Path(sys.executable).parent
else:
    BASE_DIR = Path(__file__).parent
    APP_DIR = BASE_DIR

# Пути
TEMPLATE_DIR = BASE_DIR / 'templates'
STATIC_DIR = BASE_DIR / 'static'
DATA_DIR = BASE_DIR / 'data'
# Пользовательские данные всегда рядом с .exe/скриптом
USER_DATA = APP_DIR / 'user_data'
UPLOADS_DIR = USER_DATA / 'uploads'
REPORTS_DIR = USER_DATA / 'reports'
DEFAULT_HISTORY = BASE_DIR / 'data' / 'default_history.xlsx'
DB_PATH = str(USER_DATA / 'spec_app.db')
for d in (UPLOADS_DIR, REPORTS_DIR):
    d.mkdir(parents=True, exist_ok=True)

# Добавим корень в путь импортов для работы в exe
sys.path.insert(0, str(BASE_DIR))

from core.extractors import parse_spec, parse_psc, load_history
from core.matcher import match_spec_to_psc, merge_psc_results
from core.history_search import find_mins_for_spec
from core.exporter import export_report
from core.storage import Storage
from core.opendataloader_bridge import parse_with_opendataloader

app = Flask(__name__,
            template_folder=str(TEMPLATE_DIR),
            static_folder=str(STATIC_DIR))
app.config['MAX_CONTENT_LENGTH'] = 100 * 1024 * 1024  # 100 MB

storage = Storage(DB_PATH)
logging.basicConfig(level=logging.INFO,
                    format='%(asctime)s %(levelname)s %(message)s')
log = logging.getLogger('spec_app')


def _save_upload(file_storage, prefix):
    """Сохраняет загруженный файл с уникальным именем."""
    # Sanitize filename to avoid encoding issues
    orig_name = file_storage.filename or 'file'
    safe_suffix = ''.join(c if c.isalnum() or c in '.-_' else '_' for c in orig_name)
    safe_name = f"{prefix}_{uuid.uuid4().hex[:8]}_{safe_suffix}"
    path = UPLOADS_DIR / safe_name
    file_storage.save(str(path))
    return str(path), orig_name


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/sessions', methods=['GET'])
def list_sessions():
    return jsonify(storage.list())


@app.route('/api/sessions/<int:sid>', methods=['GET'])
def get_session(sid):
    s = storage.get(sid)
    if not s:
        abort(404)
    return jsonify(s)


@app.route('/api/sessions/<int:sid>', methods=['DELETE'])
def delete_session(sid):
    storage.delete(sid)
    return jsonify({'ok': True})


@app.route('/api/sessions/<int:sid>', methods=['PATCH'])
def update_session(sid):
    s = storage.get(sid)
    if not s:
        abort(404)
    payload = request.get_json() or {}
    data = s['data']
    title = s['title']
    if 'results' in payload:
        data['results'] = payload['results']
    if 'title' in payload:
        title = payload['title']
    storage.update(sid, data, title=title)
    return jsonify({'ok': True})


@app.route('/api/analyze', methods=['POST'])
def analyze():
    """Принимает спецификацию, 1..N ПСЦ. История берётся из встроенного файла."""
    if 'spec' not in request.files:
        return jsonify({'error': 'Файл спецификации не передан'}), 400
    spec_file = request.files['spec']
    psc_files = request.files.getlist('psc')
    if not psc_files:
        return jsonify({'error': 'Ни один файл ПСЦ не передан'}), 400
    history_file = request.files.get('history')

    spec_path, spec_orig = _save_upload(spec_file, 'spec')
    psc_saved = []
    for pf in psc_files:
        path, orig = _save_upload(pf, 'psc')
        source_name = os.path.splitext(orig)[0]
        psc_saved.append({'path': path, 'orig': orig, 'source': source_name})

    hist_path, hist_orig = (None, None)
    if history_file and history_file.filename:
        hist_path, hist_orig = _save_upload(history_file, 'hist')
    elif DEFAULT_HISTORY.exists():
        hist_path = str(DEFAULT_HISTORY)
        hist_orig = DEFAULT_HISTORY.name

    try:
        spec_rows = parse_spec(spec_path)
    except Exception as e:
        log.exception('parse_spec failed')
        return jsonify({'error': f'Ошибка разбора спецификации: {e}'}), 400
    if not spec_rows:
        return jsonify({'error': 'В спецификации не удалось распознать ни одной строки. '
                                 'Проверьте, что PDF содержит таблицу с колонками: '
                                 '№, наименование, кол-во, цена, сумма.'}), 400

    psc_data = {}
    for p in psc_saved:
        try:
            rows = parse_psc(p['path'])
        except Exception as e:
            log.exception('parse_psc failed')
            return jsonify({'error': f"Ошибка разбора ПСЦ '{p['orig']}': {e}"}), 400
        if not rows:
            return jsonify({'error': f"В файле '{p['orig']}' не распознано ни одной позиции ПСЦ"}), 400
        psc_data[p['source']] = rows
        # Сохраняем в каталог (если ещё нет)
        storage.psc_catalog_add(p['source'], rows)

    results_by_source = {}
    for src, rows in psc_data.items():
        results_by_source[src] = match_spec_to_psc(spec_rows, rows)
    merged = merge_psc_results(results_by_source)

    history_info = []
    if hist_path:
        try:
            history = load_history(hist_path)
        except Exception as e:
            log.exception('load_history failed')
            return jsonify({'error': f'Ошибка разбора истории 1С: {e}'}), 400
        for r in merged:
            mins, name_1c = find_mins_for_spec(r['spec_name'], history)
            history_info.append({
                'pos': r['pos'],
                'mins_by_year': {str(k): v for k, v in mins.items()},
                'name_1c': name_1c,
            })

    for r in merged:
        if 'parsed' in r and r['parsed'] is None:
            r['parsed'] = {}

    title = f'Сверка {os.path.splitext(spec_orig)[0]}'
    session_data = {
        'spec_path': spec_path,
        'spec_filename': spec_orig,
        'psc_files': [{'path': p['path'], 'source': p['source'], 'orig': p['orig']}
                      for p in psc_saved],
        'history_path': hist_path,
        'history_filename': hist_orig,
        'results': merged,
        'history_info': history_info,
        'created_at': datetime.now().isoformat(timespec='seconds'),
    }
    sid = storage.create(
        title=title,
        spec_filename=spec_orig,
        psc_sources=[p['source'] for p in psc_saved],
        history_filename=hist_orig,
        data=session_data,
    )
    session_data['id'] = sid
    session_data['title'] = title
    return jsonify(session_data)


@app.route('/api/parse-spec-only', methods=['POST'])
def parse_spec_only():
    """Парсит только спецификацию и возвращает строки для ручного редактирования."""
    if 'spec' not in request.files:
        return jsonify({'error': 'Файл спецификации не передан'}), 400
    spec_file = request.files['spec']
    spec_path, spec_orig = _save_upload(spec_file, 'spec')

    try:
        spec_rows = parse_spec(spec_path)
    except Exception as e:
        log.exception('parse_spec failed')
        return jsonify({'error': f'Ошибка разбора спецификации: {e}'}), 400
    if not spec_rows:
        return jsonify({'error': 'В спецификации не удалось распознать ни одной строки. '
                                 'Проверьте, что PDF содержит таблицу с колонками: '
                                 '№, наименование, кол-во, цена, сумма.'}), 400

    return jsonify({
        'filename': spec_orig,
        'rows': spec_rows,
    })


@app.route('/api/parse-advanced', methods=['POST'])
def parse_advanced():
    """Парсит PDF через opendataloader-pdf (альтернативный движок)."""
    if 'spec' not in request.files:
        return jsonify({'error': 'Файл не передан'}), 400
    spec_file = request.files['spec']
    spec_path, spec_orig = _save_upload(spec_file, 'spec')

    use_hybrid = request.form.get('hybrid', 'false').lower() == 'true'

    try:
        result = parse_with_opendataloader(spec_path, use_hybrid=use_hybrid)
    except Exception as e:
        log.exception('parse_with_opendataloader failed')
        return jsonify({'error': f'Ошибка разбора: {e}'}), 400

    if result.get('error') and not result.get('rows'):
        return jsonify({'error': result['error'],
                        'is_scanned': result.get('is_scanned', False)}), 400

    return jsonify({
        'filename': spec_orig,
        'rows': result['rows'],
        'tables_found': result.get('tables_found', 0),
        'is_scanned': result.get('is_scanned', False),
        'warning': result.get('error')
    })


@app.route('/api/ocr-pdf', methods=['POST'])
def ocr_pdf():
    """Превращает сканированный PDF в текстовый (searchable) через ocrmypdf."""
    if 'spec' not in request.files:
        return jsonify({'error': 'Файл не передан'}), 400
    spec_file = request.files['spec']
    spec_path, spec_orig = _save_upload(spec_file, 'spec')

    output_path = str(UPLOADS_DIR / ('ocr_' + os.path.basename(spec_path)))

    try:
        import ocrmypdf
        ocrmypdf.ocr(
            spec_path,
            output_path,
            language='rus+eng',
            force_ocr=True,
            optimize=0,
            progress_bar=False
        )
    except Exception as e:
        log.exception('ocrmypdf failed')
        return jsonify({'error': f'Ошибка OCR: {str(e)}'}), 400

    # Пытаемся извлечь текст из полученного PDF
    try:
        import pdfplumber
        with pdfplumber.open(output_path) as pdf:
            text = ''
            for p in pdf.pages:
                t = p.extract_text()
                if t:
                    text += t + '\n'
    except Exception:
        text = None

    return jsonify({
        'filename': spec_orig,
        'ocr_filename': os.path.basename(output_path),
        'text': text,
        'download_url': f'/api/download-ocr/{os.path.basename(output_path)}'
    })


@app.route('/api/download-ocr/<filename>')
def download_ocr(filename):
    """Скачать OCR'd PDF."""
    path = UPLOADS_DIR / filename
    if not path.exists():
        abort(404)
    return send_file(str(path), as_attachment=True, download_name=filename)


@app.route('/api/history-only-analyze', methods=['POST'])
def history_only_analyze():
    """Режим «Сверка с минимальными ценами закупки» — JSON спецификация + история, без ПСЦ."""
    payload = request.get_json() or {}
    spec_rows = payload.get('spec')
    if not spec_rows:
        return jsonify({'error': 'Нужны позиции спецификации'}), 400

    # Валидация
    for r in spec_rows:
        if not r.get('name'):
            return jsonify({'error': 'Каждая позиция спецификации должна иметь наименование'}), 400

    # Без ПСЦ — создаём результаты со статусом «Не проверялось в ПСЦ»
    merged = []
    for sp in spec_rows:
        qty = sp.get('qty', 0)
        price = sp.get('price', 0)
        merged.append({
            'pos': sp.get('pos', 0),
            'spec_name': sp['name'],
            'unit': sp.get('unit', 'шт'),
            'qty': qty,
            'spec_price': price,
            'amount': qty * price,
            'psc_matches': {},
            'best_psc_source': None,
            'best_psc_price': None,
            'best_psc_name': None,
            'status': 'Не проверялось в ПСЦ',
            'parsed': {},
        })

    # История
    history_info = []
    hist_path = str(DEFAULT_HISTORY) if DEFAULT_HISTORY.exists() else None
    hist_orig = DEFAULT_HISTORY.name if DEFAULT_HISTORY.exists() else None
    if hist_path:
        try:
            history = load_history(hist_path)
        except Exception as e:
            log.exception('load_history failed')
            return jsonify({'error': f'Ошибка разбора истории 1С: {e}'}), 400
        for r in merged:
            mins, name_1c = find_mins_for_spec(r['spec_name'], history)
            history_info.append({
                'pos': r['pos'],
                'mins_by_year': {str(k): v for k, v in mins.items()},
                'name_1c': name_1c,
            })

    for r in merged:
        if 'parsed' in r and r['parsed'] is None:
            r['parsed'] = {}

    title = 'Проверка мин. цен (ручной ввод)'
    session_data = {
        'spec_path': None,
        'spec_filename': 'ручной ввод',
        'psc_files': [],
        'history_path': hist_path,
        'history_filename': hist_orig,
        'results': merged,
        'history_info': history_info,
        'created_at': datetime.now().isoformat(timespec='seconds'),
    }
    sid = storage.create(
        title=title,
        spec_filename='ручной ввод',
        psc_sources=[],
        history_filename=hist_orig,
        data=session_data,
    )
    session_data['id'] = sid
    session_data['title'] = title
    return jsonify(session_data)


@app.route('/api/parse-only', methods=['POST'])
def parse_only():
    """Парсит спецификацию и ПСЦ без сравнения — для предварительного просмотра."""
    if 'spec' not in request.files:
        return jsonify({'error': 'Файл спецификации не передан'}), 400
    spec_file = request.files['spec']
    psc_files = request.files.getlist('psc')

    spec_path, spec_orig = _save_upload(spec_file, 'spec')

    try:
        spec_rows = parse_spec(spec_path)
    except Exception as e:
        log.exception('parse_spec failed')
        return jsonify({'error': f'Ошибка разбора спецификации: {e}'}), 400

    psc_sources = []
    for pf in psc_files:
        path, orig = _save_upload(pf, 'psc')
        source_name = os.path.splitext(orig)[0]
        try:
            rows = parse_psc(path)
        except Exception as e:
            log.exception('parse_psc failed')
            return jsonify({'error': f"Ошибка разбора ПСЦ '{orig}': {e}"}), 400
        psc_sources.append({
            'name': source_name,
            'orig': orig,
            'rows': rows or []
        })

    return jsonify({
        'spec_filename': spec_orig,
        'spec_rows': spec_rows or [],
        'psc_sources': psc_sources,
    })


@app.route('/api/manual-analyze', methods=['POST'])
def manual_analyze():
    """Принимает вручную введённые позиции спецификации и опционально ПСЦ (один или несколько)."""
    payload = request.get_json() or {}
    spec_rows = payload.get('spec')
    psc_sources = payload.get('psc_sources', [])
    if not spec_rows:
        return jsonify({'error': 'Нужны позиции спецификации'}), 400

    # Валидация
    for r in spec_rows:
        if not r.get('name'):
            return jsonify({'error': 'Каждая позиция спецификации должна иметь наименование'}), 400

    # Сверка с ПСЦ (если есть)
    merged = []
    psc_files_info = []
    if psc_sources:
        results_by_source = {}
        for psc_src in psc_sources:
            psc_rows = psc_src.get('rows', [])
            psc_name = psc_src.get('name', 'ПСЦ')
            if not psc_rows:
                continue
            for r in psc_rows:
                if not r.get('name'):
                    return jsonify({'error': f"Каждая позиция ПСЦ '{psc_name}' должна иметь наименование"}), 400
            results_by_source[psc_name] = match_spec_to_psc(spec_rows, psc_rows)
            psc_files_info.append({'path': None, 'source': psc_name, 'orig': psc_name})
            storage.psc_catalog_add(psc_name, psc_rows)
        if results_by_source:
            merged = merge_psc_results(results_by_source)
        else:
            # Без ПСЦ — все позиции "Не проверялось в ПСЦ"
            merged = []
            for sp in spec_rows:
                qty = sp.get('qty', 0)
                price = sp.get('price', 0)
                merged.append({
                    'pos': sp.get('pos', 0),
                    'spec_name': sp['name'],
                    'unit': sp.get('unit', 'шт'),
                    'qty': qty,
                    'spec_price': price,
                    'amount': qty * price,
                    'psc_matches': {},
                    'best_psc_source': None,
                    'best_psc_price': None,
                    'best_psc_name': None,
                    'status': 'Не проверялось в ПСЦ',
                    'parsed': {},
                })

    # История
    history_info = []
    if DEFAULT_HISTORY.exists():
        try:
            history = load_history(str(DEFAULT_HISTORY))
        except Exception:
            history = []
        for r in merged:
            mins, name_1c = find_mins_for_spec(r['spec_name'], history)
            history_info.append({
                'pos': r['pos'],
                'mins_by_year': {str(k): v for k, v in mins.items()},
                'name_1c': name_1c,
            })

    for r in merged:
        if 'parsed' in r and r['parsed'] is None:
            r['parsed'] = {}

    title = f'Ручная сверка {datetime.now().strftime("%d.%m.%Y %H:%M")}'
    session_data = {
        'spec_path': None,
        'spec_filename': 'ручной ввод',
        'psc_files': psc_files_info,
        'history_path': str(DEFAULT_HISTORY) if DEFAULT_HISTORY.exists() else None,
        'history_filename': DEFAULT_HISTORY.name if DEFAULT_HISTORY.exists() else None,
        'results': merged,
        'history_info': history_info,
        'created_at': datetime.now().isoformat(timespec='seconds'),
    }
    sid = storage.create(
        title=title,
        spec_filename='ручной ввод',
        psc_sources=[p['source'] for p in psc_files_info],
        history_filename=DEFAULT_HISTORY.name if DEFAULT_HISTORY.exists() else None,
        data=session_data,
    )
    session_data['id'] = sid
    session_data['title'] = title
    return jsonify(session_data)


@app.route('/api/manual-analyze-catalog', methods=['POST'])
def manual_analyze_catalog():
    """Ручной ввод спецификации + сверка со ВСЕМИ ПСЦ из каталога."""
    payload = request.get_json() or {}
    spec_rows = payload.get('spec')
    if not spec_rows:
        return jsonify({'error': 'Нужны позиции спецификации'}), 400

    for r in spec_rows:
        if not r.get('name'):
            return jsonify({'error': 'Каждая позиция спецификации должна иметь наименование'}), 400

    # Загружаем все ПСЦ из каталога
    catalog = storage.psc_catalog_list()
    if not catalog:
        return jsonify({'error': 'Каталог ПСЦ пуст. Сначала загрузите ПСЦ через вкладку «Сверка с ПСЦ» или «Умный парсер».'}), 400

    psc_sources = []
    for item in catalog:
        psc = storage.psc_catalog_get(psc_id=item['id'])
        if psc and psc.get('rows'):
            psc_sources.append(psc)

    if not psc_sources:
        return jsonify({'error': 'В каталоге нет ПСЦ с данными'}), 400

    # Сверка со всеми ПСЦ
    results_by_source = {}
    psc_files_info = []
    for psc in psc_sources:
        psc_rows = psc['rows']
        psc_name = psc['name']
        for r in psc_rows:
            if not r.get('name'):
                continue
        results_by_source[psc_name] = match_spec_to_psc(spec_rows, psc_rows)
        psc_files_info.append({'path': None, 'source': psc_name, 'orig': psc_name})

    merged = merge_psc_results(results_by_source)

    # История
    history_info = []
    if DEFAULT_HISTORY.exists():
        try:
            history = load_history(str(DEFAULT_HISTORY))
        except Exception:
            history = []
        for r in merged:
            mins, name_1c = find_mins_for_spec(r['spec_name'], history)
            history_info.append({
                'pos': r['pos'],
                'mins_by_year': {str(k): v for k, v in mins.items()},
                'name_1c': name_1c,
            })

    for r in merged:
        if 'parsed' in r and r['parsed'] is None:
            r['parsed'] = {}

    title = f'Сверка со всеми ПСЦ ({len(psc_sources)} источников)'
    session_data = {
        'spec_path': None,
        'spec_filename': 'ручной ввод',
        'psc_files': psc_files_info,
        'history_path': str(DEFAULT_HISTORY) if DEFAULT_HISTORY.exists() else None,
        'history_filename': DEFAULT_HISTORY.name if DEFAULT_HISTORY.exists() else None,
        'results': merged,
        'history_info': history_info,
        'created_at': datetime.now().isoformat(timespec='seconds'),
    }
    sid = storage.create(
        title=title,
        spec_filename='ручной ввод',
        psc_sources=[p['source'] for p in psc_files_info],
        history_filename=DEFAULT_HISTORY.name if DEFAULT_HISTORY.exists() else None,
        data=session_data,
    )
    session_data['id'] = sid
    session_data['title'] = title
    return jsonify(session_data)


# ============ КАТАЛОГ ПСЦ ============

@app.route('/api/psc-catalog', methods=['GET'])
def psc_catalog_list():
    """Возвращает список сохранённых ПСЦ."""
    return jsonify(storage.psc_catalog_list())


@app.route('/api/psc-catalog', methods=['POST'])
def psc_catalog_save():
    """Сохраняет ПСЦ из JSON данных."""
    payload = request.get_json() or {}
    name = payload.get('name', '').strip()
    rows = payload.get('rows', [])
    if not name:
        return jsonify({'error': 'Нужно название ПСЦ'}), 400
    if not rows:
        return jsonify({'error': 'Нужны позиции ПСЦ'}), 400

    psc_id, error = storage.psc_catalog_add(name, rows)
    if error:
        return jsonify({'error': error}), 409
    return jsonify({'id': psc_id, 'name': name, 'row_count': len(rows)})


@app.route('/api/psc-catalog/<int:psc_id>', methods=['GET'])
def psc_catalog_get(psc_id):
    """Возвращает данные ПСЦ по id."""
    psc = storage.psc_catalog_get(psc_id=psc_id)
    if not psc:
        abort(404)
    return jsonify(psc)


@app.route('/api/psc-catalog/<int:psc_id>', methods=['DELETE'])
def psc_catalog_delete(psc_id):
    """Удаляет ПСЦ из каталога."""
    storage.psc_catalog_delete(psc_id)
    return jsonify({'ok': True})


@app.route('/api/psc-catalog/upload', methods=['POST'])
def psc_catalog_upload():
    """Загружает PDF ПСЦ, парсит и сохраняет в каталог."""
    if 'psc' not in request.files:
        return jsonify({'error': 'Файл ПСЦ не передан'}), 400
    psc_file = request.files['psc']
    name = request.form.get('name', '') or os.path.splitext(psc_file.filename)[0]

    # Проверяем дубликат
    existing = storage.psc_catalog_get(name=name)
    if existing:
        return jsonify({'error': f'ПСЦ "{name}" уже существует в каталоге'}), 409

    # Сохраняем и парсим
    spec_path, _ = _save_upload(psc_file, 'psc')
    try:
        rows = parse_psc(spec_path)
    except Exception as e:
        log.exception('parse_psc failed')
        return jsonify({'error': f'Ошибка разбора ПСЦ: {e}'}), 400
    if not rows:
        return jsonify({'error': 'В файле не распознано ни одной позиции'}), 400

    psc_id, error = storage.psc_catalog_add(name, rows)
    if error:
        return jsonify({'error': error}), 409

    return jsonify({'id': psc_id, 'name': name, 'row_count': len(rows)})


@app.route('/api/sessions/<int:sid>/export', methods=['GET'])
def export_session(sid):
    s = storage.get(sid)
    if not s:
        abort(404)
    data = s['data']
    title = s['title']
    # Имя выходного файла
    safe_title = ''.join(c if c.isalnum() or c in ' _-.' else '_' for c in title)[:80]
    out_path = REPORTS_DIR / f'{safe_title}_{sid}.xlsx'
    export_report(
        merged_results=data['results'],
        output_path=str(out_path),
        spec_title=title,
        history_data=data.get('history_info') or [],
    )
    return send_file(str(out_path), as_attachment=True,
                     download_name=out_path.name)


def open_browser(url):
    try:
        webbrowser.open(url)
    except Exception:
        pass


def main():
    port = int(os.environ.get('SPEC_APP_PORT', '5000'))
    host = os.environ.get('SPEC_APP_HOST', '0.0.0.0')
    url = f'http://{host}:{port}/'
    log.info('Starting SpecMatch at %s', url)
    # Открываем браузер в отдельном потоке с небольшой задержкой
    if os.environ.get('SPEC_APP_NO_BROWSER') != '1':
        threading.Timer(1.2, open_browser, args=[url]).start()
    app.run(host=host, port=port, debug=False, use_reloader=False)


if __name__ == '__main__':
    main()
