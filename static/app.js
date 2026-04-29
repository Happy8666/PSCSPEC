let state = {
  currentSession: null,
  files: [],
  manualSpecRows: [],
  manualPscRows: [],
  manualSpecCounter: 0,
  manualPscCounter: 0,
};

const $ = (id) => document.getElementById(id);
const $$ = (sel) => document.querySelectorAll(sel);

// ============ НАВИГАЦИЯ ============
function switchView(name) {
  $$('.view').forEach(v => v.classList.remove('active'));
  $(`view-${name}`).classList.add('active');
  $$('.tab').forEach(t => t.classList.remove('active'));
  const tabMap = {'new': 0, 'history-only': 1, 'advanced-parse': 2, 'manual': 3, 'history': 4};
  const idx = tabMap[name];
  if (idx !== undefined) $$('.tab')[idx].classList.add('active');
  if (name === 'history') loadHistory();
}

$$('.tab').forEach(btn => {
  btn.addEventListener('click', () => switchView(btn.dataset.view));
});

// По умолчанию открываем "Проверка мин. цен"
switchView('history-only');

// ============ ВСТАВКА ИЗ БУФЕРА ОБМЕНА ============
function parsePasteText(rawText) {
  const lines = rawText.trim().split(/\r?\n/);
  const rows = [];
  for (const line of lines) {
    const cells = line.split('\t');
    // Попытка определить колонки: № | Наименование | Ед. | Кол-во | Цена | Сумма
    let pos = '', name = '', unit = 'шт', qty = 1, price = '', amount = '';

    if (cells.length >= 2) {
      // Если первая ячейка — число (позиция)
      const first = cells[0].trim();
      if (/^\d+$/.test(first)) {
        pos = parseInt(first);
        // Ищем числа с запятой/точкой (цены)
        const numbers = [];
        for (let i = 1; i < cells.length; i++) {
          const txt = cells[i].trim().replace(/\s/g, '').replace(',', '.');
          if (/^\d+\.?\d*$/.test(txt)) {
            numbers.push(parseFloat(txt));
          }
        }
        // Наименование — самая длинная текстовая ячейка (не число)
        let longest = '';
        for (let i = 1; i < cells.length; i++) {
          const txt = cells[i].trim();
          if (txt.length > longest.length && !/^\d+([.,]\d+)?$/.test(txt.replace(/\s/g, ''))) {
            longest = txt;
          }
        }
        name = longest;
        // Последние 2-3 числа — цена и сумма
        if (numbers.length >= 2) {
          amount = numbers[numbers.length - 1];
          price = numbers[numbers.length - 2];
          // Если есть третье число перед ценой — возможно количество
          if (numbers.length >= 3) {
            const possibleQty = numbers[numbers.length - 3];
            if (possibleQty < 10000 && Math.abs(possibleQty * price - amount) < 1) {
              qty = possibleQty;
            }
          }
        } else if (numbers.length === 1) {
          price = amount = numbers[0];
        }
      } else {
        // Без позиции — весь текст в наименование
        name = line.trim();
      }
    } else {
      name = line.trim();
    }

    if (name || price) {
      rows.push({ pos, name, unit, qty, price, amount });
    }
  }
  return rows;
}

// ============ DRAG & DROP ============
const dropZone = $('drop-zone');
const fileInput = $('file-input');
const fileList = $('file-list');
const btnParseNew = $('btn-parse-new');

dropZone.addEventListener('click', () => fileInput.click());

dropZone.addEventListener('dragover', (e) => {
  e.preventDefault();
  dropZone.classList.add('drag-over');
});

dropZone.addEventListener('dragleave', () => {
  dropZone.classList.remove('drag-over');
});

dropZone.addEventListener('drop', (e) => {
  e.preventDefault();
  dropZone.classList.remove('drag-over');
  handleFiles(e.dataTransfer.files);
});

fileInput.addEventListener('change', () => {
  handleFiles(fileInput.files);
  fileInput.value = '';
});

function handleFiles(fileListInput) {
  for (const file of fileListInput) {
    const ext = file.name.split('.').pop().toLowerCase();
    if (!['pdf', 'xlsx', 'xls'].includes(ext)) continue;

    // Check for duplicate
    if (state.files.some(f => f.file.name === file.name && f.file.size === file.size)) continue;

    // Auto-detect role
    const lower = file.name.toLowerCase();
    let role = 'psc';
    if (lower.includes('спецификац') || lower.includes('specification')) {
      role = 'spec';
    } else if (lower.includes('псц') || lower.includes('psc') || lower.includes('прайс') || lower.includes('протокол')) {
      role = 'psc';
    } else if (state.files.filter(f => f.role === 'spec').length === 0) {
      role = 'spec';
    }

    state.files.push({ file, role });
  }
  renderFileList();
}

function renderFileList() {
  if (state.files.length === 0) {
    fileList.innerHTML = '';
    btnParseNew.disabled = true;
    return;
  }

  const items = state.files.map((f, i) => {
    const ext = f.file.name.split('.').pop().toUpperCase();
    const size = (f.file.size / 1024).toFixed(0);
    return `<div class="file-item">
      <div class="file-info">
        <span class="file-ext">${ext}</span>
        <span class="file-name">${escapeHtml(f.file.name)}</span>
        <span class="file-size">${size} КБ</span>
      </div>
      <div class="file-role">
        <label class="role-radio ${f.role === 'spec' ? 'active' : ''}">
          <input type="radio" name="role-${i}" value="spec" ${f.role === 'spec' ? 'checked' : ''} data-idx="${i}">
          <span>Спецификация</span>
        </label>
        <label class="role-radio ${f.role === 'psc' ? 'active' : ''}">
          <input type="radio" name="role-${i}" value="psc" ${f.role === 'psc' ? 'checked' : ''} data-idx="${i}">
          <span>ПСЦ</span>
        </label>
        <button type="button" class="btn-remove" data-rm="${i}" title="Удалить">✕</button>
      </div>
    </div>`;
  }).join('');

  fileList.innerHTML = items;

  // Role radio change
  fileList.querySelectorAll('input[type=radio]').forEach(radio => {
    radio.addEventListener('change', () => {
      const idx = parseInt(radio.dataset.idx);
      state.files[idx].role = radio.value;
      renderFileList();
    });
  });

  // Remove button
  fileList.querySelectorAll('[data-rm]').forEach(btn => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      state.files.splice(parseInt(btn.dataset.rm), 1);
      renderFileList();
    });
  });

  // Validate: need exactly 1 spec and >= 1 psc
  const specCount = state.files.filter(f => f.role === 'spec').length;
  const pscCount = state.files.filter(f => f.role === 'psc').length;
  btnParseNew.disabled = !(specCount >= 1 && pscCount >= 1);
}

// ═══════ СВЕРКА С ПСЦ — ДВА ШАГА ═══════
let newSpecRows = [];
let newPscSources = [];  // [{name, rows:[]}]
let newSpecCounter = 0;
let newPscCounters = {}; // name -> counter

const newUploadArea = $('new-upload-area');
const newEditArea = $('new-edit-area');

function renderNewSpecRows() {
  const tbody = $('new-spec-body');
  tbody.innerHTML = newSpecRows.map((r, i) => `
    <tr data-id="${r.id}">
      <td class="auto-num">${i + 1}</td>
      <td><input type="text" value="${escapeHtml(r.name)}" data-id="${r.id}" data-f="name" placeholder="Наименование"></td>
      <td><input type="text" value="${escapeHtml(r.unit)}" data-id="${r.id}" data-f="unit" style="width:50px"></td>
      <td><input type="number" value="${r.qty}" data-id="${r.id}" data-f="qty" style="width:60px" placeholder="0"></td>
      <td><input type="text" value="${r.price}" data-id="${r.id}" data-f="price" style="width:100px" placeholder="0.00"></td>
      <td class="numeric auto-amount">${r.qty && r.price ? fmtNum(parseFloat(r.qty) * parseFloat(r.price)) : ''}</td>
      <td><button type="button" class="btn-remove" data-rm="spec" data-id="${r.id}">✕</button></td>
    </tr>
  `).join('');

  // Inputs
  tbody.querySelectorAll('input').forEach(inp => {
    const handler = () => {
      const id = parseInt(inp.dataset.id);
      const field = inp.dataset.f;
      const row = newSpecRows.find(r => r.id === id);
      if (!row) return;
      row[field] = inp.value;
      if (field === 'qty' || field === 'price') {
        const q = parseFloat(row.qty) || 0;
        const p = parseFloat(row.price) || 0;
        row.amount = q * p;
        const tr = tbody.querySelector(`tr[data-id="${id}"]`);
        if (tr) tr.querySelector('.auto-amount').textContent = row.amount ? fmtNum(row.amount) : '';
      }
    };
    inp.addEventListener('input', handler);
    inp.addEventListener('change', handler);
  });

  // Remove
  tbody.querySelectorAll('[data-rm="spec"]').forEach(btn => {
    btn.addEventListener('click', () => {
      const id = parseInt(btn.dataset.id);
      newSpecRows = newSpecRows.filter(r => r.id !== id);
      renderNewSpecRows();
    });
  });
}

function renderNewPscSection(sourceName, rows, container) {
  const safeId = sourceName.replace(/\\W+/g, '_');
  let section = container.querySelector(`[data-psc="${safeId}"]`);
  if (!section) {
    section = document.createElement('div');
    section.dataset.psc = safeId;
    section.style.marginTop = '24px';
    container.appendChild(section);
  }
  section.innerHTML = `
    <h4>ПСЦ: ${escapeHtml(sourceName)}</h4>
    <div class="table-wrap">
      <table id="new-psc-table-${safeId}">
        <thead>
          <tr>
            <th style="width:40px">№</th>
            <th>Наименование</th>
            <th style="width:60px">Ед.</th>
            <th style="width:110px">Цена</th>
            <th style="width:40px"></th>
          </tr>
        </thead>
        <tbody id="new-psc-body-${safeId}"></tbody>
      </table>
    </div>
    <div style="display:flex;gap:8px;margin-top:8px">
      <button type="button" class="btn-sm" onclick="addNewPscRow('${safeId}')">+ Добавить позицию</button>
      <button type="button" class="btn-sm" onclick="pasteNewPscRows('${safeId}')">📋 Вставить из Excel</button>
    </div>
  `;

  const tbody = $(`new-psc-body-${safeId}`);
  tbody.innerHTML = rows.map((r, i) => `
    <tr data-id="${r.id}">
      <td class="auto-num">${i + 1}</td>
      <td><input type="text" value="${escapeHtml(r.name)}" data-id="${r.id}" data-f="name" placeholder="Наименование"></td>
      <td><input type="text" value="${escapeHtml(r.unit)}" data-id="${r.id}" data-f="unit" style="width:50px"></td>
      <td><input type="text" value="${r.price}" data-id="${r.id}" data-f="price" style="width:100px" placeholder="0.00"></td>
      <td><button type="button" class="btn-remove" data-rm="psc" data-id="${r.id}">✕</button></td>
    </tr>
  `).join('');

  // Inputs
  tbody.querySelectorAll('input').forEach(inp => {
    const handler = () => {
      const id = parseInt(inp.dataset.id);
      const field = inp.dataset.f;
      const src = newPscSources.find(s => s.name === sourceName);
      if (!src) return;
      const row = src.rows.find(r => r.id === id);
      if (!row) return;
      row[field] = inp.value;
    };
    inp.addEventListener('input', handler);
    inp.addEventListener('change', handler);
  });

  // Remove
  tbody.querySelectorAll('[data-rm="psc"]').forEach(btn => {
    btn.addEventListener('click', () => {
      const id = parseInt(btn.dataset.id);
      const src = newPscSources.find(s => s.name === sourceName);
      if (src) src.rows = src.rows.filter(r => r.id !== id);
      renderNewPscSection(sourceName, newPscSources.find(s => s.name === sourceName)?.rows || [], container);
    });
  });
}

function addNewPscRow(safeId) {
  const sourceName = newPscSources.find(s => s.name.replace(/\\W+/g, '_') === safeId)?.name;
  if (!sourceName) return;
  const src = newPscSources.find(s => s.name === sourceName);
  if (!src) return;
  newPscCounters[sourceName] = (newPscCounters[sourceName] || 0) + 1;
  src.rows.push({id: newPscCounters[sourceName], pos: src.rows.length + 1, name: '', unit: 'шт', price: ''});
  renderNewPscSection(sourceName, src.rows, $('new-psc-sections'));
}

function pasteNewPscRows(safeId) {
  const sourceName = newPscSources.find(s => s.name.replace(/\\W+/g, '_') === safeId)?.name;
  if (!sourceName) return;
  navigator.clipboard.readText().then(text => {
    const parsed = parsePasteText(text);
    const src = newPscSources.find(s => s.name === sourceName);
    if (!src) return;
    for (const p of parsed) {
      newPscCounters[sourceName] = (newPscCounters[sourceName] || 0) + 1;
      src.rows.push({
        id: newPscCounters[sourceName],
        pos: p.pos || src.rows.length + 1,
        name: p.name,
        unit: p.unit,
        price: p.price
      });
    }
    renderNewPscSection(sourceName, src.rows, $('new-psc-sections'));
  }).catch(err => alert('Ошибка буфера: ' + err.message));
}

// Шаг 1: Парсим
btnParseNew.addEventListener('click', async () => {
  const specFiles = state.files.filter(f => f.role === 'spec');
  const pscFiles = state.files.filter(f => f.role === 'psc');
  if (specFiles.length < 1 || pscFiles.length < 1) return;

  const fd = new FormData();
  fd.append('spec', specFiles[0].file);
  pscFiles.forEach(f => fd.append('psc', f.file));

  switchView('loading');
  $('loading-msg').textContent = 'Распознаём документы…';

  try {
    const resp = await fetch('/api/parse-only', {method: 'POST', body: fd});
    const data = await resp.json();
    if (!resp.ok) {
      alert('Ошибка: ' + (data.error || 'не удалось распознать'));
      switchView('new');
      return;
    }

    // Заполняем спецификацию
    newSpecCounter = 0;
    newSpecRows = (data.spec_rows || []).map((r, i) => ({
      id: ++newSpecCounter,
      pos: r.pos || (i + 1),
      name: r.name || '',
      unit: r.unit || 'шт',
      qty: r.qty || 1,
      price: r.price || 0,
      amount: r.amount || 0,
    }));

    // Заполняем ПСЦ
    newPscSources = [];
    newPscCounters = {};
    for (const src of (data.psc_sources || [])) {
      const name = src.name;
      newPscCounters[name] = 0;
      const rows = (src.rows || []).map((r, i) => ({
        id: ++newPscCounters[name],
        pos: r.pos || (i + 1),
        name: r.name || '',
        unit: r.unit || 'шт',
        price: r.price || 0,
      }));
      newPscSources.push({name, rows});
    }

    // Рендер
    newUploadArea.style.display = 'none';
    newEditArea.style.display = '';
    renderNewSpecRows();
    const pscContainer = $('new-psc-sections');
    pscContainer.innerHTML = '';
    for (const src of newPscSources) {
      renderNewPscSection(src.name, src.rows, pscContainer);
    }
    switchView('new');
  } catch (err) {
    alert('Ошибка сети: ' + err.message);
    switchView('new');
  }
});

// Добавить строку в спецификацию
$('btn-new-spec-add').addEventListener('click', () => {
  newSpecCounter++;
  newSpecRows.push({id: newSpecCounter, pos: newSpecRows.length + 1, name: '', unit: 'шт', qty: 1, price: '', amount: 0});
  renderNewSpecRows();
});

// Вставить из Excel в спецификацию
$('btn-new-spec-paste').addEventListener('click', () => {
  navigator.clipboard.readText().then(text => {
    const parsed = parsePasteText(text);
    for (const p of parsed) {
      newSpecCounter++;
      newSpecRows.push({
        id: newSpecCounter,
        pos: p.pos || newSpecRows.length + 1,
        name: p.name,
        unit: p.unit,
        qty: p.qty,
        price: p.price,
        amount: (parseFloat(p.qty) || 0) * (parseFloat(p.price) || 0)
      });
    }
    renderNewSpecRows();
  }).catch(err => alert('Ошибка буфера: ' + err.message));
});

// Назад к загрузке
$('btn-new-back-upload').addEventListener('click', () => {
  newUploadArea.style.display = '';
  newEditArea.style.display = 'none';
  state.files = [];
  newSpecRows = [];
  newPscSources = [];
  renderFileList();
});

// Шаг 2: Выполнить сверку
$('btn-new-analyze').addEventListener('click', async () => {
  const payload = {
    spec: newSpecRows.map(r => ({
      pos: r.pos,
      name: r.name.trim(),
      unit: r.unit.trim() || 'шт',
      qty: parseFloat(r.qty) || 0,
      price: parseFloat(r.price) || 0,
      amount: (parseFloat(r.qty) || 0) * (parseFloat(r.price) || 0),
    })),
    psc_sources: newPscSources.map(src => ({
      name: src.name,
      rows: src.rows.map(r => ({
        pos: r.pos,
        name: r.name.trim(),
        unit: r.unit.trim() || 'шт',
        price: parseFloat(r.price) || 0,
      })).filter(r => r.name)
    })).filter(src => src.rows.length > 0)
  };

  switchView('loading');
  $('loading-msg').textContent = 'Выполняем сверку…';

  try {
    const resp = await fetch('/api/manual-analyze', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload)
    });
    const data = await resp.json();
    if (!resp.ok) {
      alert('Ошибка: ' + (data.error || 'не удалось выполнить сверку'));
      switchView('new');
      return;
    }
    state.currentSession = data;
    renderResult(data);
    switchView('result');
  } catch (err) {
    alert('Ошибка сети: ' + err.message);
    switchView('new');
  }
});

// ============ ИСТОРИЯ ТОЛЬКО (без ПСЦ) — два шага ============
let historyOnlyFile = null;
let historyParsedRows = [];
let historyRowCounter = 0;

const dropZoneHistory = $('drop-zone-history');
const fileInputHistory = $('file-input-history');
const fileListHistory = $('file-list-history');
const btnParseHistory = $('btn-parse-history');
const btnHistoryCheck = $('btn-history-check');
const historyUploadArea = $('history-upload-area');
const historyEditArea = $('history-edit-area');

dropZoneHistory.addEventListener('click', () => fileInputHistory.click());

dropZoneHistory.addEventListener('dragover', (e) => {
  e.preventDefault();
  dropZoneHistory.classList.add('drag-over');
});

dropZoneHistory.addEventListener('dragleave', () => {
  dropZoneHistory.classList.remove('drag-over');
});

dropZoneHistory.addEventListener('drop', (e) => {
  e.preventDefault();
  dropZoneHistory.classList.remove('drag-over');
  const files = e.dataTransfer.files;
  if (files.length > 0) {
    historyOnlyFile = files[0];
    renderHistoryOnlyFile();
  }
});

fileInputHistory.addEventListener('change', () => {
  if (fileInputHistory.files.length > 0) {
    historyOnlyFile = fileInputHistory.files[0];
    renderHistoryOnlyFile();
  }
  fileInputHistory.value = '';
});

function renderHistoryOnlyFile() {
  if (!historyOnlyFile) {
    fileListHistory.innerHTML = '';
    btnParseHistory.disabled = true;
    return;
  }
  const size = (historyOnlyFile.size / 1024).toFixed(0);
  fileListHistory.innerHTML = `<div class="file-item">
    <div class="file-info">
      <span class="file-ext">PDF</span>
      <span class="file-name">${escapeHtml(historyOnlyFile.name)}</span>
      <span class="file-size">${size} КБ</span>
    </div>
    <button type="button" class="btn-remove" id="btn-rm-history" title="Удалить">✕</button>
  </div>`;
  $('btn-rm-history').addEventListener('click', () => {
    historyOnlyFile = null;
    renderHistoryOnlyFile();
  });
  btnParseHistory.disabled = false;
}

// Шаг 1: Парсинг PDF
btnParseHistory.addEventListener('click', async () => {
  if (!historyOnlyFile) return;
  const fd = new FormData();
  fd.append('spec', historyOnlyFile);

  switchView('loading');
  $('loading-msg').textContent = 'Распознаём спецификацию…';

  try {
    const resp = await fetch('/api/parse-spec-only', {method: 'POST', body: fd});
    const data = await resp.json();
    if (!resp.ok) {
      alert('Ошибка: ' + (data.error || 'не удалось распознать'));
      switchView('history-only');
      return;
    }
    // Заполняем таблицу
    historyParsedRows = data.rows.map((r, i) => ({
      id: ++historyRowCounter,
      pos: r.pos || (i + 1),
      name: r.name || '',
      unit: r.unit || 'шт',
      qty: r.qty || 0,
      price: r.price || 0,
      amount: r.amount || 0,
    }));
    renderHistorySpecRows();
    historyUploadArea.style.display = 'none';
    historyEditArea.style.display = '';
    switchView('history-only');
  } catch (err) {
    alert('Ошибка сети: ' + err.message);
    switchView('history-only');
  }
});

// Вернуться к загрузке
$('btn-history-back-upload').addEventListener('click', () => {
  historyUploadArea.style.display = '';
  historyEditArea.style.display = 'none';
  historyOnlyFile = null;
  historyParsedRows = [];
  renderHistoryOnlyFile();
});

// Рендер таблицы распознанных строк
function renderHistorySpecRows() {
  const tbody = $('history-spec-body');
  tbody.innerHTML = historyParsedRows.map((r, i) => `
    <tr data-id="${r.id}">
      <td class="auto-num">${i + 1}</td>
      <td><input type="text" value="${escapeHtml(r.name)}" data-id="${r.id}" data-f="name" placeholder="Наименование"></td>
      <td><input type="text" value="${escapeHtml(r.unit)}" data-id="${r.id}" data-f="unit" style="width:50px"></td>
      <td><input type="number" value="${r.qty}" data-id="${r.id}" data-f="qty" style="width:60px" placeholder="0"></td>
      <td><input type="text" value="${r.price}" data-id="${r.id}" data-f="price" style="width:100px" placeholder="0.00"></td>
      <td class="numeric auto-amount">${r.qty && r.price ? fmtNum(parseFloat(r.qty) * parseFloat(r.price)) : ''}</td>
      <td><button type="button" class="btn-remove" data-rm="history" data-id="${r.id}">✕</button></td>
    </tr>
  `).join('');

  // Inputs — focus-safe + real-time calculation
  tbody.querySelectorAll('input').forEach(inp => {
    const handler = () => {
      const id = parseInt(inp.dataset.id);
      const field = inp.dataset.f;
      const row = historyParsedRows.find(r => r.id === id);
      if (!row) return;
      row[field] = inp.value;
      // Пересчёт суммы
      if (field === 'qty' || field === 'price') {
        const q = parseFloat(row.qty) || 0;
        const p = parseFloat(row.price) || 0;
        row.amount = q * p;
        const tr = tbody.querySelector(`tr[data-id="${id}"]`);
        if (tr) {
          tr.querySelector('.auto-amount').textContent = row.amount ? fmtNum(row.amount) : '';
        }
        // Update total
        const total = historyParsedRows.reduce((sum, r) => sum + (parseFloat(r.amount) || 0), 0);
        $('history-total-sum').textContent = 'Итого: ' + fmtNum(total) + ' ₽';
      }
    };
    inp.addEventListener('input', handler);
    inp.addEventListener('change', handler);
  });

  // Remove buttons
  tbody.querySelectorAll('[data-rm="history"]').forEach(btn => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const id = parseInt(btn.dataset.id);
      historyParsedRows = historyParsedRows.filter(r => r.id !== id);
      renderHistorySpecRows();
    });
  });

  // Update total sum
  const total = historyParsedRows.reduce((sum, r) => sum + (parseFloat(r.amount) || 0), 0);
  $('history-total-sum').textContent = 'Итого: ' + fmtNum(total) + ' ₽';
}

$('btn-history-add-row').addEventListener('click', () => {
  historyRowCounter++;
  historyParsedRows.push({id: historyRowCounter, pos: historyParsedRows.length + 1, name: '', unit: 'шт', qty: '', price: '', amount: 0});
  renderHistorySpecRows();
});

$('btn-history-clear').addEventListener('click', () => {
  if (!confirm('Очистить все позиции?')) return;
  historyParsedRows = [];
  renderHistorySpecRows();
});

// Вставка из буфера обмена (Excel / Word)
$('btn-history-paste').addEventListener('click', () => {
  navigator.clipboard.readText().then(text => {
    const parsed = parsePasteText(text);
    if (parsed.length === 0) {
      alert('Не удалось распознать таблицу. Скопируйте данные из Excel (с табуляцией между колонками).');
      return;
    }
    for (const p of parsed) {
      historyRowCounter++;
      historyParsedRows.push({
        id: historyRowCounter,
        pos: p.pos || historyParsedRows.length + 1,
        name: p.name,
        unit: p.unit,
        qty: p.qty,
        price: p.price,
        amount: (parseFloat(p.qty) || 0) * (parseFloat(p.price) || 0)
      });
    }
    renderHistorySpecRows();
  }).catch(err => {
    alert('Не удалось прочитать буфер обмена. Разрешите доступ к буферу или используйте Ctrl+V в текстовое поле. Ошибка: ' + err.message);
  });
});

// Шаг 2: Проверка мин. цен
btnHistoryCheck.addEventListener('click', async () => {
  const rows = historyParsedRows
    .filter(r => r.name.trim())
    .map((r, i) => ({
      pos: i + 1,
      name: r.name.trim(),
      unit: r.unit.trim() || 'шт',
      qty: parseFloat(r.qty) || 0,
      price: parseFloat(r.price) || 0,
      amount: (parseFloat(r.qty) || 0) * (parseFloat(r.price) || 0),
    }));
  if (rows.length === 0) {
    alert('Добавьте хотя бы одну позицию');
    return;
  }

  switchView('loading');
  $('loading-msg').textContent = 'Выполняется проверка минимальных цен…';

  try {
    const resp = await fetch('/api/history-only-analyze', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({spec: rows}),
    });
    const data = await resp.json();
    if (!resp.ok) {
      alert('Ошибка: ' + (data.error || 'не удалось выполнить проверку'));
      switchView('history-only');
      return;
    }
    state.currentSession = data;
    renderResult(data);
    switchView('result');
  } catch (err) {
    alert('Ошибка сети: ' + err.message);
    switchView('history-only');
  }
});

// ═══════ УМНЫЙ ПАРСЕР PDF (opendataloader) ═══════
let advancedFile = null;
let advancedParsedRows = [];
let advancedRowCounter = 0;

const dropZoneAdvanced = $('drop-zone-advanced');
const fileInputAdvanced = $('file-input-advanced');
const fileListAdvanced = $('file-list-advanced');
const btnParseAdvanced = $('btn-parse-advanced');
const advancedUploadArea = $('advanced-upload-area');
const advancedEditArea = $('advanced-edit-area');

// Drag & drop
['dragenter','dragover','dragleave','drop'].forEach(ev => {
  dropZoneAdvanced.addEventListener(ev, (e) => { e.preventDefault(); e.stopPropagation(); });
});
['dragenter','dragover'].forEach(ev => {
  dropZoneAdvanced.addEventListener(ev, () => dropZoneAdvanced.classList.add('dragover'));
});
['dragleave','drop'].forEach(ev => {
  dropZoneAdvanced.addEventListener(ev, () => dropZoneAdvanced.classList.remove('dragover'));
});
dropZoneAdvanced.addEventListener('drop', (e) => {
  const files = Array.from(e.dataTransfer.files).filter(f => f.name.toLowerCase().endsWith('.pdf'));
  if (files.length) setAdvancedFile(files[0]);
});
dropZoneAdvanced.addEventListener('click', () => fileInputAdvanced.click());
fileInputAdvanced.addEventListener('change', () => {
  if (fileInputAdvanced.files.length) setAdvancedFile(fileInputAdvanced.files[0]);
});

function setAdvancedFile(file) {
  advancedFile = file;
  fileListAdvanced.innerHTML = `<div class="file-chip">📄 ${escapeHtml(file.name)}</div>`;
  btnParseAdvanced.disabled = false;
}

function renderAdvancedFile() {
  if (advancedFile) {
    fileListAdvanced.innerHTML = `<div class="file-chip">📄 ${escapeHtml(advancedFile.name)}</div>`;
    btnParseAdvanced.disabled = false;
  } else {
    fileListAdvanced.innerHTML = '';
    btnParseAdvanced.disabled = true;
  }
}

// Распознать
btnParseAdvanced.addEventListener('click', async () => {
  if (!advancedFile) return;
  btnParseAdvanced.disabled = true;
  btnParseAdvanced.textContent = '🧠 Распознаём…';
  const fd = new FormData();
  fd.append('spec', advancedFile);

  try {
    const res = await fetch('/api/parse-advanced', {method:'POST', body:fd});
    const data = await res.json();
    if (!res.ok) {
      alert(data.error || 'Ошибка распознавания');
      btnParseAdvanced.disabled = false;
      btnParseAdvanced.textContent = '🧠 Распознать умным парсером';
      return;
    }
    advancedParsedRows = (data.rows || []).map((r, i) => ({
      id: ++advancedRowCounter,
      pos: r.pos || (i + 1),
      name: r.name || '',
      unit: r.unit || 'шт',
      qty: r.qty || 1,
      price: r.price || 0,
      amount: r.amount || (r.qty * r.price) || 0,
    }));
    advancedUploadArea.style.display = 'none';
    advancedEditArea.style.display = '';
    renderAdvancedSpecRows();
    btnParseAdvanced.disabled = false;
    btnParseAdvanced.textContent = '🧠 Распознать умным парсером';
  } catch (err) {
    alert('Ошибка сети: ' + err.message);
    btnParseAdvanced.disabled = false;
    btnParseAdvanced.textContent = '🧠 Распознать умным парсером';
  }
});

// Вернуться к загрузке
$('btn-advanced-back-upload').addEventListener('click', () => {
  advancedUploadArea.style.display = '';
  advancedEditArea.style.display = 'none';
  advancedFile = null;
  advancedParsedRows = [];
  renderAdvancedFile();
});

// Добавить строку
$('btn-advanced-add-row').addEventListener('click', () => {
  advancedParsedRows.push({id: ++advancedRowCounter, pos: advancedParsedRows.length + 1, name:'', unit:'шт', qty:1, price:'', amount:0});
  renderAdvancedSpecRows();
});

// Очистить
$('btn-advanced-clear').addEventListener('click', () => {
  advancedParsedRows = [];
  renderAdvancedSpecRows();
});

// Вставка из буфера обмена (Excel / Word)
$('btn-advanced-paste').addEventListener('click', () => {
  navigator.clipboard.readText().then(text => {
    const parsed = parsePasteText(text);
    if (parsed.length === 0) {
      alert('Не удалось распознать таблицу. Скопируйте данные из Excel (с табуляцией между колонками).');
      return;
    }
    for (const p of parsed) {
      advancedRowCounter++;
      advancedParsedRows.push({
        id: advancedRowCounter,
        pos: p.pos || advancedParsedRows.length + 1,
        name: p.name,
        unit: p.unit,
        qty: p.qty,
        price: p.price,
        amount: (parseFloat(p.qty) || 0) * (parseFloat(p.price) || 0)
      });
    }
    renderAdvancedSpecRows();
  }).catch(err => {
    alert('Не удалось прочитать буфер обмена. Разрешите доступ к буферу или используйте Ctrl+V в текстовое поле. Ошибка: ' + err.message);
  });
});

// Рендер
function renderAdvancedSpecRows() {
  const tbody = $('advanced-spec-body');
  tbody.innerHTML = advancedParsedRows.map((r, i) => `
    <tr data-id="${r.id}">
      <td class="auto-num">${i + 1}</td>
      <td><input type="text" value="${escapeHtml(r.name)}" data-id="${r.id}" data-f="name" placeholder="Наименование"></td>
      <td><input type="text" value="${escapeHtml(r.unit)}" data-id="${r.id}" data-f="unit" style="width:50px"></td>
      <td><input type="number" value="${r.qty}" data-id="${r.id}" data-f="qty" style="width:60px" placeholder="0"></td>
      <td><input type="text" value="${r.price}" data-id="${r.id}" data-f="price" style="width:100px" placeholder="0.00"></td>
      <td class="numeric auto-amount">${r.qty && r.price ? fmtNum(parseFloat(r.qty) * parseFloat(r.price)) : ''}</td>
      <td><button type="button" class="btn-remove" data-rm="advanced" data-id="${r.id}">✕</button></td>
    </tr>
  `).join('');

  tbody.querySelectorAll('input').forEach(inp => {
    const handler = () => {
      const id = parseInt(inp.dataset.id);
      const field = inp.dataset.f;
      const row = advancedParsedRows.find(r => r.id === id);
      if (!row) return;
      row[field] = inp.value;
      if (field === 'qty' || field === 'price') {
        const q = parseFloat(row.qty) || 0;
        const p = parseFloat(row.price) || 0;
        row.amount = q * p;
        const tr = tbody.querySelector(`tr[data-id="${id}"]`);
        if (tr) {
          tr.querySelector('.auto-amount').textContent = row.amount ? fmtNum(row.amount) : '';
        }
        const total = advancedParsedRows.reduce((sum, r) => sum + (parseFloat(r.amount) || 0), 0);
        $('advanced-total-sum').textContent = 'Итого: ' + fmtNum(total) + ' ₽';
      }
    };
    inp.addEventListener('input', handler);
    inp.addEventListener('change', handler);
  });

  tbody.querySelectorAll('[data-rm="advanced"]').forEach(btn => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const id = parseInt(btn.dataset.id);
      advancedParsedRows = advancedParsedRows.filter(r => r.id !== id);
      renderAdvancedSpecRows();
    });
  });

  const total = advancedParsedRows.reduce((sum, r) => sum + (parseFloat(r.amount) || 0), 0);
  $('advanced-total-sum').textContent = 'Итого: ' + fmtNum(total) + ' ₽';
}

// Проверить мин. цены
$('btn-advanced-check').addEventListener('click', async () => {
  if (!advancedParsedRows.length) {
    alert('Нет позиций для проверки');
    return;
  }
  const payload = {
    spec: advancedParsedRows.map((r, i) => ({
      pos: r.pos || (i + 1),
      name: r.name,
      unit: r.unit,
      qty: parseFloat(r.qty) || 1,
      price: parseFloat(r.price) || 0,
      amount: parseFloat(r.amount) || 0,
    }))
  };
  try {
    const res = await fetch('/api/history-only-analyze', {
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (!res.ok) { alert(data.error || 'Ошибка'); return; }
    state.currentSession = data;
    renderResult(data);
    switchView('result');
  } catch (err) {
    alert('Ошибка сети: ' + err.message);
    switchView('advanced-parse');
  }
});

// ============ РУЧНАЯ СВЕРКА СО ВСЕМИ ПСЦ ============
function addManualSpecRow(data) {
  state.manualSpecCounter++;
  const id = state.manualSpecCounter;
  const row = data || {id, name: '', unit: 'шт', qty: '', price: ''};
  row.id = id;
  state.manualSpecRows.push(row);
  renderManualSpecRows();
}

function renderManualSpecRows() {
  const tbody = $('manual-spec-body');
  tbody.innerHTML = state.manualSpecRows.map((r, i) => `
    <tr data-id="${r.id}">
      <td class="auto-num">${i + 1}</td>
      <td><input type="text" value="${escapeHtml(r.name)}" data-id="${r.id}" data-f="name" placeholder="Наименование"></td>
      <td><input type="text" value="${escapeHtml(r.unit)}" data-id="${r.id}" data-f="unit" style="width:50px"></td>
      <td><input type="number" value="${r.qty}" data-id="${r.id}" data-f="qty" style="width:60px" placeholder="0"></td>
      <td><input type="text" value="${r.price}" data-id="${r.id}" data-f="price" style="width:100px" placeholder="0.00"></td>
      <td class="numeric auto-amount">${r.qty && r.price ? fmtNum(parseFloat(r.qty) * parseFloat(r.price)) : ''}</td>
      <td><button type="button" class="btn-remove" data-rm="spec" data-id="${r.id}">✕</button></td>
    </tr>
  `).join('');

  tbody.querySelectorAll('input').forEach(inp => {
    inp.addEventListener('input', () => {
      const id = parseInt(inp.dataset.id);
      const f = inp.dataset.f;
      const row = state.manualSpecRows.find(r => r.id === id);
      if (row) {
        row[f] = inp.value;
        const tr = inp.closest('tr');
        const amtCell = tr.querySelector('.auto-amount');
        const q = parseFloat(row.qty) || 0;
        const p = parseFloat(row.price) || 0;
        amtCell.textContent = (q && p) ? fmtNum(q * p) : '';
      }
    });
  });

  tbody.querySelectorAll('[data-rm]').forEach(btn => {
    btn.addEventListener('click', () => {
      const id = parseInt(btn.dataset.id);
      state.manualSpecRows = state.manualSpecRows.filter(r => r.id !== id);
      renderManualSpecRows();
    });
  });
}

$('btn-add-spec-row').addEventListener('click', () => addManualSpecRow());

// Вставка из Excel в спецификацию
$('btn-spec-paste').addEventListener('click', () => {
  navigator.clipboard.readText().then(text => {
    const parsed = parsePasteText(text);
    if (!parsed.length) { alert('Не удалось распознать таблицу'); return; }
    for (const p of parsed) {
      state.manualSpecCounter++;
      state.manualSpecRows.push({
        id: state.manualSpecCounter,
        pos: p.pos || state.manualSpecRows.length + 1,
        name: p.name,
        unit: p.unit,
        qty: p.qty,
        price: p.price,
      });
    }
    renderManualSpecRows();
  }).catch(err => alert('Ошибка буфера: ' + err.message));
});

// ============ КАТАЛОГ ПСЦ (загрузка / удаление) ============
let selectedPscCatalogId = null;

async function loadPscCatalog() {
  try {
    const resp = await fetch('/api/psc-catalog');
    const items = await resp.json();
    const sel = $('psc-catalog-select');
    sel.innerHTML = '<option value="">— выбрать из каталога —</option>';
    items.forEach(item => {
      const opt = document.createElement('option');
      opt.value = item.id;
      opt.textContent = `${item.name} (${item.row_count} поз.)`;
      sel.appendChild(opt);
    });
  } catch (e) {
    console.error('Failed to load PSC catalog:', e);
  }
}

$('psc-catalog-select').addEventListener('change', async () => {
  const id = $('psc-catalog-select').value;
  if (!id) {
    selectedPscCatalogId = null;
    $('btn-delete-psc').style.display = 'none';
    return;
  }
  selectedPscCatalogId = parseInt(id);
  $('btn-delete-psc').style.display = '';
});

$('btn-delete-psc').addEventListener('click', async () => {
  if (!selectedPscCatalogId) return;
  if (!confirm('Удалить этот ПСЦ из каталога?')) return;
  await fetch(`/api/psc-catalog/${selectedPscCatalogId}`, {method: 'DELETE'});
  selectedPscCatalogId = null;
  $('psc-catalog-select').value = '';
  $('btn-delete-psc').style.display = 'none';
  loadPscCatalog();
});

// Drag & drop для ПСЦ
const dropZonePsc = $('drop-zone-psc-catalog');
const fileInputPsc = $('psc-file-input');
const pscFileList = $('psc-file-list');

if (dropZonePsc) {
  dropZonePsc.addEventListener('click', () => fileInputPsc.click());
  dropZonePsc.addEventListener('dragover', (e) => {
    e.preventDefault();
    dropZonePsc.classList.add('drag-over');
  });
  dropZonePsc.addEventListener('dragleave', () => dropZonePsc.classList.remove('drag-over'));
  dropZonePsc.addEventListener('drop', (e) => {
    e.preventDefault();
    dropZonePsc.classList.remove('drag-over');
    handlePscFile(e.dataTransfer.files[0]);
  });
}

fileInputPsc.addEventListener('change', () => {
  if (fileInputPsc.files[0]) handlePscFile(fileInputPsc.files[0]);
  fileInputPsc.value = '';
});

async function handlePscFile(file) {
  if (!file) return;
  const name = $('manual-psc-name').value.trim() || file.name.replace(/\.pdf$/i, '');
  const fd = new FormData();
  fd.append('psc', file);
  fd.append('name', name);

  pscFileList.innerHTML = '<span class="hint">Загрузка и распознавание…</span>';
  try {
    const resp = await fetch('/api/psc-catalog/upload', {method: 'POST', body: fd});
    const data = await resp.json();
    if (!resp.ok) {
      pscFileList.innerHTML = '<span style="color:#b50000">Ошибка: ' + escapeHtml(data.error || 'не удалось загрузить') + '</span>';
      return;
    }
    $('manual-psc-name').value = '';
    pscFileList.innerHTML = `<div class="file-item"><div class="file-info"><span class="file-ext">PDF</span><span class="file-name">${escapeHtml(data.name)}</span><span class="file-size">${data.row_count} поз.</span></div></div>`;
    loadPscCatalog();
  } catch (e) {
    pscFileList.innerHTML = '<span style="color:#b50000">Ошибка сети: ' + escapeHtml(e.message) + '</span>';
  }
}

// Load catalog on manual view switch
const origSwitchView = switchView;
switchView = function(name) {
  origSwitchView(name);
  if (name === 'manual') loadPscCatalog();
};

// ============ СВЕРКА СО ВСЕМИ ПСЦ ИЗ КАТАЛОГА ============
$('btn-manual-analyze').addEventListener('click', async () => {
  const specRows = state.manualSpecRows
    .filter(r => r.name.trim())
    .map((r, i) => ({
      pos: i + 1,
      name: r.name.trim(),
      unit: r.unit.trim() || 'шт',
      qty: parseFloat(r.qty) || 0,
      price: parseFloat(r.price) || 0,
      amount: (parseFloat(r.qty) || 0) * (parseFloat(r.price) || 0),
    }));

  if (specRows.length === 0) {
    alert('Добавьте хотя бы одну позицию спецификации');
    return;
  }

  switchView('loading');
  $('loading-msg').textContent = 'Выполняется сверка со всеми ПСЦ из каталога…';

  try {
    const resp = await fetch('/api/manual-analyze-catalog', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({spec: specRows}),
    });
    const data = await resp.json();
    if (!resp.ok) {
      alert('Ошибка: ' + (data.error || 'не удалось выполнить сверку'));
      switchView('manual');
      return;
    }
    state.currentSession = data;
    renderResult(data);
    switchView('result');
  } catch (err) {
    alert('Ошибка сети: ' + err.message);
    switchView('manual');
  }
});

// Init with 3 empty rows
for (let i = 0; i < 3; i++) { addManualSpecRow(); }

// ============ ОТПРАВКА ФОРМЫ (устарело — теперь двухшаговый процесс выше) ============

// ============ РЕНДЕР РЕЗУЛЬТАТА ============
function statusClass(status) {
  if (status === 'Без расхождений') return 'status-ok';
  if (status === 'Без расхождений, но нужна проверка вручную') return 'status-warn';
  if (status === 'Расхождение цены') return 'status-err';
  if (status === 'Расхождение по некоторым ПСЦ') return 'status-orange';
  if (status === 'Нужна ручная проверка') return 'status-fuzzy';
  if (status === 'Нет в ПСЦ') return 'status-none';
  if (status === 'Не проверялось в ПСЦ') return 'status-history';
  return '';
}

function fmtNum(v) {
  if (v === null || v === undefined || v === '') return '';
  const n = typeof v === 'number' ? v : parseFloat(v);
  if (isNaN(n)) return '';
  return n.toLocaleString('ru-RU', {minimumFractionDigits: 2, maximumFractionDigits: 2});
}

function renderResult(session) {
  $('r-title').textContent = session.title || 'Результат сверки';
  const results = session.results || [];
  const stats = {};
  let total = 0;
  for (const r of results) {
    stats[r.status] = (stats[r.status] || 0) + 1;
    total += r.amount || 0;
  }
  const sources = results[0]?.psc_matches
    ? Object.keys(results[0].psc_matches)
    : [];

  const statsEl = $('r-stats');
  const histCount = (session.history_info || []).filter(h => h.mins_by_year && Object.keys(h.mins_by_year).length).length;
  statsEl.innerHTML = `
    <div class="stat-box">
      <div class="stat-label">Всего позиций</div>
      <div class="stat-value">${results.length}</div>
    </div>
    <div class="stat-box">
      <div class="stat-label">Общая сумма</div>
      <div class="stat-value">${fmtNum(total)} ₽</div>
    </div>
    ${Object.entries(stats).map(([k, v]) => `
      <div class="stat-box">
        <div class="stat-label">${k}</div>
        <div class="stat-value">${v}</div>
      </div>
    `).join('')}
    ${session.history_info ? `
      <div class="stat-box">
        <div class="stat-label">Мин. цены найдены</div>
        <div class="stat-value">${histCount} / ${results.length}</div>
      </div>
    ` : ''}
  `;

  const thead = $('r-table').querySelector('thead');
  const tbody = $('r-table').querySelector('tbody');
  thead.innerHTML = '';
  tbody.innerHTML = '';

  const headRow = document.createElement('tr');
  let hdrs = ['№', 'Наименование', 'Ед.', 'Кол-во', 'Цена', 'Сумма'];
  for (const src of sources) hdrs.push(src);
  if (session.history_info?.length) {
    hdrs.push('Мин 2026', 'Мин 2025', 'Мин 2024', 'Мин 2023');
  }
  hdrs.push('Статус', 'Действие');
  headRow.innerHTML = hdrs.map(h => `<th>${h}</th>`).join('');
  thead.appendChild(headRow);

  const histByPos = {};
  (session.history_info || []).forEach(h => histByPos[h.pos] = h);

  results.forEach((r, idx) => {
    const tr = document.createElement('tr');
    tr.className = statusClass(r.status) + ' clickable';
    tr.dataset.idx = idx;
    let cells = [
      `<td>${r.pos}</td>`,
      `<td>${escapeHtml(r.spec_name)}</td>`,
      `<td>${escapeHtml(r.unit || '')}</td>`,
      `<td class="numeric">${r.qty ?? ''}</td>`,
      `<td class="numeric">${fmtNum(r.spec_price)}</td>`,
      `<td class="numeric">${fmtNum(r.amount)}</td>`,
    ];
    for (const src of sources) {
      const m = r.psc_matches[src] || {};
      const p = m.psc_price;
      const diff = m.diff;
      let cell = fmtNum(p) || '—';
      if (diff !== null && diff !== undefined && Math.abs(diff) > 0.01) {
        const sign = diff > 0 ? '+' : '';
        cell += `<div class="muted" style="font-size:11px">Δ ${sign}${fmtNum(diff)}</div>`;
      }
      cells.push(`<td class="numeric">${cell}</td>`);
    }
    if (session.history_info?.length) {
      const h = histByPos[r.pos] || {};
      const m = h.mins_by_year || {};
      cells.push(`<td class="numeric">${fmtNum(m['2026']?.price)}</td>`);
      cells.push(`<td class="numeric">${fmtNum(m['2025']?.price)}</td>`);
      cells.push(`<td class="numeric">${fmtNum(m['2024']?.price)}</td>`);
      cells.push(`<td class="numeric">${fmtNum(m['2023']?.price)}</td>`);
    }
    cells.push(`<td><span class="status-chip">${r.status}</span></td>`);
    // Кнопка добавления в ПСЦ для позиций без совпадения
    if (r.status === 'Нет в ПСЦ' || r.status === 'Не проверялось в ПСЦ') {
      cells.push(`<td><button type="button" class="btn-sm btn-add-psc" data-idx="${idx}" title="Добавить в каталог ПСЦ">➕</button></td>`);
    } else {
      cells.push(`<td></td>`);
    }
    tr.innerHTML = cells.join('');
    tr.addEventListener('click', (e) => {
      if (e.target.closest('.btn-add-psc')) return;
      openEditor(idx);
    });
    tbody.appendChild(tr);
  });
}

function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));
}

// ============ РЕДАКТОР ПОЗИЦИИ ============
let editingIdx = null;

function openEditor(idx) {
  editingIdx = idx;
  const r = state.currentSession.results[idx];
  $('edit-pos').textContent = `№${r.pos}`;
  $('edit-name').value = r.spec_name;
  $('edit-status').value = r.status;

  const fieldsHtml = Object.entries(r.psc_matches).map(([src, m]) => `
    <div class="field">
      <label>ПСЦ: ${escapeHtml(src)}</label>
      <div style="display:flex;gap:8px">
        <input type="text" data-src="${escapeHtml(src)}" data-field="psc_name"
               value="${escapeHtml(m.psc_name || '')}" placeholder="Наименование ПСЦ"
               style="flex:2">
        <input type="number" step="0.01" data-src="${escapeHtml(src)}" data-field="psc_price"
               value="${m.psc_price ?? ''}" placeholder="Цена" style="flex:1">
      </div>
    </div>
  `).join('');
  $('edit-psc-fields').innerHTML = fieldsHtml;

  $('edit-modal').classList.remove('hidden');
}

$('edit-cancel').addEventListener('click', () => {
  $('edit-modal').classList.add('hidden');
});

$('edit-save').addEventListener('click', async () => {
  if (editingIdx === null) return;
  const r = state.currentSession.results[editingIdx];
  r.status = $('edit-status').value;
  for (const inp of $$('#edit-psc-fields input')) {
    const src = inp.dataset.src;
    const field = inp.dataset.field;
    if (!r.psc_matches[src]) r.psc_matches[src] = {};
    if (field === 'psc_price') {
      r.psc_matches[src][field] = inp.value ? parseFloat(inp.value) : null;
    } else {
      r.psc_matches[src][field] = inp.value;
    }
  }
  const priced = Object.entries(r.psc_matches)
    .filter(([_, m]) => m.psc_price !== null && m.psc_price !== undefined);
  if (priced.length) {
    const [src, best] = priced.reduce((a, b) => a[1].psc_price < b[1].psc_price ? a : b);
    r.best_psc_source = src;
    r.best_psc_price = best.psc_price;
    r.best_psc_name = best.psc_name;
  }

  await fetch(`/api/sessions/${state.currentSession.id}`, {
    method: 'PATCH',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({results: state.currentSession.results}),
  });

  $('edit-modal').classList.add('hidden');
  renderResult(state.currentSession);
});

// ============ ДОБАВЛЕНИЕ В ПСЦ ============
let addPscIdx = null;

function openAddPscModal(idx) {
  addPscIdx = idx;
  const r = state.currentSession.results[idx];
  $('add-psc-spec-name').textContent = `Спецификация: ${r.spec_name}`;
  $('add-psc-name').value = r.spec_name;
  $('add-psc-price').value = r.spec_price || '';
  $('add-psc-unit').value = r.unit || 'шт';
  $('add-psc-new-name').value = '';
  $('add-psc-catalog-select').value = '';
  $('add-psc-new-name-field').style.display = '';
  loadAddPscCatalog();
  $('add-psc-modal').classList.remove('hidden');
}

async function loadAddPscCatalog() {
  try {
    const resp = await fetch('/api/psc-catalog');
    const items = await resp.json();
    const sel = $('add-psc-catalog-select');
    sel.innerHTML = '<option value="">— создать новый —</option>';
    items.forEach(item => {
      const opt = document.createElement('option');
      opt.value = item.id;
      opt.textContent = `${item.name} (${item.row_count} поз.)`;
      sel.appendChild(opt);
    });
  } catch (e) {
    console.error('Failed to load PSC catalog:', e);
  }
}

$('add-psc-catalog-select').addEventListener('change', () => {
  const val = $('add-psc-catalog-select').value;
  $('add-psc-new-name-field').style.display = val ? 'none' : '';
});

$('add-psc-cancel').addEventListener('click', () => {
  $('add-psc-modal').classList.add('hidden');
  addPscIdx = null;
});

$('add-psc-save').addEventListener('click', async () => {
  if (addPscIdx === null) return;
  const r = state.currentSession.results[addPscIdx];
  const catalogId = $('add-psc-catalog-select').value;
  const newName = $('add-psc-new-name').value.trim();
  const pscName = $('add-psc-name').value.trim();
  const price = parseFloat($('add-psc-price').value) || 0;
  const unit = $('add-psc-unit').value.trim() || 'шт';

  if (!pscName || !price) {
    alert('Введите наименование и цену');
    return;
  }

  const row = {pos: 1, name: pscName, unit, price};

  if (catalogId) {
    // Добавляем к существующему ПСЦ
    const resp = await fetch(`/api/psc-catalog/${catalogId}`);
    const psc = await resp.json();
    const rows = psc.rows || [];
    rows.push(row);
    await fetch('/api/psc-catalog', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({name: psc.name, rows}),
    });
    alert(`Позиция добавлена в ПСЦ "${psc.name}"`);
  } else if (newName) {
    // Создаём новый ПСЦ
    await fetch('/api/psc-catalog', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({name: newName, rows: [row]}),
    });
    alert(`Создан новый ПСЦ "${newName}" с позицией`);
  } else {
    alert('Введите название нового ПСЦ или выберите из каталога');
    return;
  }

  $('add-psc-modal').classList.add('hidden');
  addPscIdx = null;
});

// Обработчик кнопок ➕ в таблице результатов
document.addEventListener('click', (e) => {
  const btn = e.target.closest('.btn-add-psc');
  if (!btn) return;
  const idx = parseInt(btn.dataset.idx);
  openAddPscModal(idx);
});

// ============ ЭКСПОРТ ============
$('btn-export').addEventListener('click', () => {
  if (!state.currentSession) return;
  window.location = `/api/sessions/${state.currentSession.id}/export`;
});

$('btn-back').addEventListener('click', () => {
  switchView('new');
});

// ============ ИСТОРИЯ ============
async function loadHistory() {
  const resp = await fetch('/api/sessions');
  const items = await resp.json();
  const el = $('history-list');
  if (!items.length) {
    el.innerHTML = '<p class="muted">История пуста. Выполните свою первую сверку.</p>';
    return;
  }
  el.innerHTML = items.map(s => `
    <div class="session-item" data-id="${s.id}">
      <div class="info">
        <div class="title">${escapeHtml(s.title || '(без названия)')}</div>
        <div class="meta">Создано: ${s.created} · Обновлено: ${s.updated}</div>
        <div class="sources">Спецификация: ${escapeHtml(s.spec_filename || '—')} · ПСЦ: ${s.psc_sources.map(escapeHtml).join(', ')}</div>
      </div>
      <div style="display:flex;gap:8px;align-items:center">
        <a href="/api/sessions/${s.id}/export" class="btn-sm">⬇ Excel</a>
        <button class="btn-remove" data-del="${s.id}">Удалить</button>
      </div>
    </div>
  `).join('');
  el.querySelectorAll('.session-item').forEach(it => {
    it.addEventListener('click', async (e) => {
      if (e.target.closest('.btn-remove') || e.target.closest('a')) return;
      const id = it.dataset.id;
      const resp = await fetch(`/api/sessions/${id}`);
      const s = await resp.json();
      state.currentSession = {id: s.id, title: s.title, ...s.data};
      renderResult(state.currentSession);
      switchView('result');
    });
  });
  el.querySelectorAll('[data-del]').forEach(btn => {
    btn.addEventListener('click', async (e) => {
      e.stopPropagation();
      if (!confirm('Удалить эту сверку?')) return;
      await fetch(`/api/sessions/${btn.dataset.del}`, {method: 'DELETE'});
      loadHistory();
    });
  });
}
