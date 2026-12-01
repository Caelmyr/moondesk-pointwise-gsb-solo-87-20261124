'use strict';

/* 亮纹复找交接面板：三档剖线存档 -> 交接条、复找号证据与中档峰值归属。 */

const hState = {panelId: null, ledgers: [], active: null};

function hById(id) {
  return document.getElementById(id);
}

function hEndpoint(suffix = '') {
  return '/moon/panels/' + hState.panelId + '/handoffs' + suffix;
}

async function hJson(path, method, data) {
  const options = {method};
  if (data !== undefined) {
    options.body = JSON.stringify(data);
    options.headers = {'Content-Type': 'application/json'};
  }
  const reply = await fetch(path, options);
  if (!reply.ok) {
    const problem = await reply.json().catch(() => ({}));
    throw Error(problem.error || '交接服务读取失败。');
  }
  return reply.json();
}

function hNote(message, error = false) {
  const note = hById('h-note');
  note.textContent = message;
  note.toggleAttribute('data-error', error);
}

function hStationText(stations) {
  if (!stations || !stations.length) return '无';
  return stations.map(station => `(${station.x}, ${station.y})`).join(' ');
}

function hFillSelects() {
  const panel = window.__moondeskPanel && window.__moondeskPanel();
  const reports = panel ? panel.reports.filter(report => report.mode === 'profile') : [];
  for (const id of ['h-tier1', 'h-tier2', 'h-tier3']) {
    const select = hById(id);
    const previous = select.value;
    select.replaceChildren();
    const placeholder = document.createElement('option');
    placeholder.value = '';
    placeholder.textContent = '请选择剖线存档';
    select.append(placeholder);
    for (const report of reports) {
      const option = document.createElement('option');
      option.value = report.id;
      option.textContent = `${report.heading} · ${new Date(report.created).toLocaleString('zh-CN', {hour12: false})}`;
      select.append(option);
    }
    if (previous && reports.some(report => report.id === previous)) select.value = previous;
  }
  if (!reports.length) hNote('该观测还没有亮度剖线存档：先用“亮度剖线”项目保存三份不同门槛的检查。');
}

function hRenderLedgers() {
  const holder = hById('h-ledgers');
  holder.replaceChildren();
  if (!hState.ledgers.length) {
    const empty = document.createElement('p');
    empty.textContent = '还没有交接账本。';
    holder.append(empty);
    return;
  }
  for (const ledger of hState.ledgers) {
    const button = document.createElement('button');
    button.className = 'archive-row';
    const thresholds = ledger.reports.map(report => report.threshold).join(' / ');
    button.append(`门槛 ${thresholds}`);
    const date = document.createElement('small');
    date.textContent = new Date(ledger.created).toLocaleString('zh-CN', {hour12: false});
    button.append(date);
    button.classList.toggle('active', ledger.id === hState.active?.id);
    button.onclick = async () => {
      hState.active = await hJson(hEndpoint('/' + ledger.id));
      hRenderLedgers();
      hRenderDetail();
    };
    holder.append(button);
  }
}

function hRunTable(runs) {
  const wrap = document.createElement('div');
  wrap.className = 'table-wrap';
  const table = document.createElement('table');
  const head = document.createElement('thead');
  const headRow = document.createElement('tr');
  for (const label of ['亮纹', '来路号', '亮站（源像素 x）']) {
    const cell = document.createElement('th');
    cell.scope = 'col';
    cell.textContent = label;
    headRow.append(cell);
  }
  head.append(headRow);
  const body = document.createElement('tbody');
  for (const run of runs) {
    const row = document.createElement('tr');
    const cells = [
      '第 ' + run.index + ' 纹',
      run.origin_numbers.join('、'),
      run.stations.map(station => station.x).join(', '),
    ];
    for (const value of cells) {
      const cell = document.createElement('td');
      cell.textContent = value;
      row.append(cell);
    }
    body.append(row);
  }
  table.append(head, body);
  wrap.append(table);
  return wrap;
}

function hSlipList(slips) {
  const list = document.createElement('ul');
  list.className = 'slip-list';
  for (const slip of slips) {
    const item = document.createElement('li');
    const title = document.createElement('strong');
    title.textContent = `${slip.id} · ${slip.kind_label}（第${slip.tier}档第${slip.run_index}纹）`;
    item.append(title);
    const lines = [
      slip.kind === 'new'
        ? `另起新号 ${slip.number}，与上一档没有共同实站，不做插值续号。`
        : slip.kind === 'named'
          ? `当场具名给旧号 ${slip.number}，这张条只替它过站。`
          : `几纹合一，来路号 ${slip.origins.join('、')} 的证据一起留给下一档；本张条不冒任一号的现场凭据。`,
      '证明实站：' + hStationText(slip.evidence_stations),
    ];
    for (const text of lines) {
      const paragraph = document.createElement('p');
      paragraph.textContent = text;
      item.append(paragraph);
    }
    list.append(item);
  }
  return list;
}

function hRenderDetail() {
  const holder = hById('h-detail');
  holder.replaceChildren();
  const ledger = hState.active;
  if (!ledger) return;

  const intro = document.createElement('p');
  intro.textContent = `原片 ${ledger.source.source_hash.slice(0, 10)}… · 剖线 y=${ledger.source.line[1]}，x ${ledger.source.line[0]}→${ledger.source.line[2]} · ${ledger.threshold_note}`;
  holder.append(intro);

  for (const tier of [1, 2, 3]) {
    const heading = document.createElement('h3');
    const report = ledger.reports[tier - 1];
    heading.textContent = `第${tier}档（门槛 ${report.threshold}）`;
    holder.append(heading);
    holder.append(hRunTable(ledger.runs[String(tier)]));
    if (tier >= 2) {
      const sub = document.createElement('p');
      sub.className = 'muted-label';
      sub.textContent = '本档当场签发的交接条';
      holder.append(sub, hSlipList(ledger.slips[String(tier)]));
    }
  }

  const numbersHeading = document.createElement('h3');
  numbersHeading.textContent = '复找号三档原位证据';
  holder.append(numbersHeading);
  for (const entry of ledger.numbers) {
    const button = document.createElement('button');
    button.className = 'number-chip';
    button.textContent = `号${entry.number} · ${entry.status_label}`;
    button.classList.toggle('active', entry.survives_three_tiers);
    button.onclick = () => hShowNumber(entry.number);
    holder.append(button);
  }

  const peakHeading = document.createElement('h3');
  peakHeading.textContent = '中档亮纹峰值归属';
  holder.append(peakHeading);
  for (const reading of ledger.peak_readings) {
    const paragraph = document.createElement('p');
    const owner = reading.kind === 'individual' ? `号${reading.number} 的个体读数` : reading.kind_label;
    paragraph.textContent = `${owner}：峰值 ${reading.peak_luma}，峰在 ${hStationText(reading.peak_stations)}`
      + (reading.reason ? `（${reading.reason}）` : '');
    holder.append(paragraph);
  }
}

async function hShowNumber(number) {
  const record = await hJson(hEndpoint('/' + hState.active.id + '/numbers/' + number));
  const lines = [
    `复找号 ${number} · ${record.number_record.status_label}`,
    '第一档原位：' + hStationText(record.number_record.evidence['1']),
    '第二档原位：' + hStationText(record.number_record.evidence['2']),
    '第三档原位：' + hStationText(record.number_record.evidence['3']),
    '涉及交接条：' + record.slips.map(slip => `${slip.id}（${slip.kind_label}）`).join('、'),
    record.individual_peak
      ? `个体峰值读数：${record.individual_peak.peak_luma} @ ${hStationText(record.individual_peak.peak_stations)}`
      : '无个体峰值读数（峰值只记在中档合纹读数上，不算到本号头上）。',
  ];
  hNote(lines.join(' ｜ '));
}

async function hRefresh() {
  if (!hState.panelId) return;
  hFillSelects();
  hState.ledgers = await hJson(hEndpoint());
  if (hState.active) {
    hState.active = hState.ledgers.find(ledger => ledger.id === hState.active.id) || null;
    if (hState.active) hState.active = await hJson(hEndpoint('/' + hState.active.id));
  }
  hRenderLedgers();
  hRenderDetail();
}

hById('h-build').onclick = async () => {
  const ids = ['h-tier1', 'h-tier2', 'h-tier3'].map(id => hById(id).value);
  if (ids.some(value => !value)) {
    hNote('请按低、中、高三档顺序各选一份剖线存档。', true);
    return;
  }
  try {
    const ledger = await hJson(hEndpoint(), 'POST', {reports: ids});
    hState.active = ledger;
    hNote('交接账本已签发并归档，重开仍可查回每张条签给谁、哪几站作证。');
    await hRefresh();
  } catch (error) {
    hNote(error.message, true);
  }
};

document.addEventListener('moondesk:panel', async event => {
  const panel = event.detail;
  hState.panelId = panel ? panel.id : null;
  hState.active = null;
  hById('handoff-desk').hidden = !panel;
  if (panel) await hRefresh();
});
