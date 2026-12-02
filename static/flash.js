'use strict';

const byId = id => document.getElementById(id);
const state = {sheet: null, current: 'static', image: null};

function status(message, error = false) {
  const el = byId('status');
  el.textContent = message;
  el.toggleAttribute('data-error', error);
}

async function call(path, options = {}) {
  const reply = await fetch(path, options);
  if (!reply.ok) {
    const problem = await reply.json().catch(() => ({}));
    throw Error(problem.error || '三闪移动单服务调用失败。');
  }
  return reply.json();
}

const jsonGet = path => call(path);
const jsonPost = (path, body) => call(path, {
  method: 'POST',
  headers: {'Content-Type': 'application/json'},
  body: JSON.stringify(body || {}),
});

async function refreshList(selectId) {
  const sheets = await jsonGet('/flash/sheets');
  const nav = byId('sheet-list');
  nav.innerHTML = '';
  for (const sheet of sheets) {
    const button = document.createElement('button');
    button.textContent = `${sheet.title} · ${sheet.stage}`;
    button.addEventListener('click', () => openSheet(sheet.id));
    if (sheet.id === selectId) button.classList.add('active');
    nav.append(button);
  }
  return sheets;
}

async function openSheet(id) {
  state.sheet = await jsonGet('/flash/sheets/' + id);
  byId('desk').hidden = false;
  byId('empty').hidden = true;
  byId('prefer').value = state.sheet.plan ? preferredKey(state.sheet.plan) : 'horizontal';
  renderPlan();
  renderMeasurements();
  renderVerification();
  await showImage('static');
  refreshList(id);
}

function preferredKey(plan) {
  return plan.chosen.key === 'vertical' ? 'vertical' : 'horizontal';
}

function renderPlan() {
  const sheet = state.sheet;
  if (!sheet.plan) {
    byId('plan-view').textContent = '尚未规划。';
    return;
  }
  const p = sheet.plan;
  const lines = [
    `可否双保：${p.can_keep_both ? '可以' : '不能（步长5 时 (2/3)·25≈16.67 > 7）'}`,
    `选中步向量：[${p.chosen.vector.join(', ')}]，长度 ${p.chosen.length}`,
    `新增横方差 ${p.chosen.added_var_x}，竖方差 ${p.chosen.added_var_y}，协方差 ${p.chosen.added_cov_xy}`,
    `承诺：${p.promise.summary}`,
  ];
  if (sheet.adopted_vector) lines.push(`真实采用步向量：[${sheet.adopted_vector.join(', ')}]`);
  byId('plan-view').textContent = lines.join('\n');
}

function renderMeasurements() {
  const sheet = state.sheet;
  if (!sheet.measurements || !sheet.measurements.static) {
    byId('measure-view').textContent = '尚未拍摄保存检查。';
    return;
  }
  const blocks = [];
  for (const role of ['static', 'flash']) {
    const m = sheet.measurements[role];
    blocks.push(`【${role === 'static' ? '静置原照' : '三闪原照'}】暗底 ${m.dark_floor}`);
    for (const spot of m.spots) {
      if (spot.missing) {
        blocks.push(`  光点${spot.spot_index} 留缺：${spot.reasons.join('、')}`);
        continue;
      }
      blocks.push(
        `  光点${spot.spot_index} 光心(${spot.centroid.join(', ')}) ` +
        `横方差 ${spot.var_x} 竖方差 ${spot.var_y} 协方差 ${spot.cov_xy} ` +
        `净光 ${spot.net_weight}`);
    }
  }
  const diffs = sheet.measurements.diffs || [];
  for (const d of diffs) {
    if (d) blocks.push(`  散布差 光点${d.spot_index}: Δ横 ${d.d_var_x} Δ竖 ${d.d_var_y} Δ协 ${d.d_cov_xy}`);
  }
  byId('measure-view').textContent = blocks.join('\n');
}

function renderVerification() {
  const sheet = state.sheet;
  const view = byId('verify-view');
  if (!sheet.verification) {
    view.textContent = sheet.recheck ? '可执行核签。' : '尚无回片与核签。';
    return;
  }
  const v = sheet.verification;
  const lines = [`结论：${v.outcome}`, ...v.reasons];
  if (v.best_fit) lines.push(`最佳拟合：长度 ${v.best_fit.length} 角度 ${v.best_fit.theta_deg}°`);
  if (v.compatible_clusters && v.compatible_clusters.length) {
    lines.push('相容方向区间：' + v.compatible_clusters
      .map(c => `[${c.low_deg}°, ${c.high_deg}°] 宽 ${c.width_deg}°`).join('；'));
  }
  if (v.all_honor_commitment !== null) lines.push(`是否全部兑现承诺：${v.all_honor_commitment ? '是' : '否'}`);
  view.textContent = lines.join('\n');
}

async function showImage(role) {
  state.current = role;
  const sheet = state.sheet;
  const exists = (role === 'recheck') ? sheet.recheck : sheet.images && sheet.images[role];
  const canvas = byId('plate');
  const ctx = canvas.getContext('2d');
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (!exists) {
    ctx.fillStyle = '#11151c';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    byId('download').removeAttribute('href');
    return;
  }
  const url = `/flash/sheets/${sheet.id}/image/${role}.png`;
  byId('download').href = url;
  byId('download').download = `${sheet.title}-${role}.png`;
  const img = new Image();
  img.src = url;
  await img.decode();
  state.image = img;
  const scale = canvas.width / 80;
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(img, 0, 0, 80, 80, 0, 0, canvas.width, canvas.height);
  drawOverlays(ctx, scale);
}

function drawOverlays(ctx, scale) {
  const card = state.sheet.card;
  ctx.save();
  ctx.lineWidth = 1;
  ctx.font = '10px sans-serif';
  // 暗底参照窗
  const [dx0, dy0, dx1, dy1] = card.dark_window;
  ctx.strokeStyle = '#e8be82';
  ctx.strokeRect(dx0 * scale, dy0 * scale, (dx1 - dx0 + 1) * scale, (dy1 - dy0 + 1) * scale);
  // 光点检查窗与光心
  ctx.strokeStyle = '#96d2ce';
  ctx.fillStyle = '#96d2ce';
  for (const [cx, cy] of card.spots) {
    const half = card.window_half;
    ctx.strokeRect((cx - half) * scale, (cy - half) * scale, (2 * half + 1) * scale, (2 * half + 1) * scale);
    ctx.beginPath();
    ctx.arc(cx * scale, cy * scale, 2.5, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.restore();
}

function guard(action) {
  return async event => {
    try {
      await action(event);
      status('操作完成。');
    } catch (error) {
      status(error.message, true);
    }
  };
}

byId('new-sheet').addEventListener('click', guard(async () => {
  const sheet = await jsonPost('/flash/sheets', {
    title: `三闪移动单 ${new Date().toLocaleString()}`,
    prefer: byId('prefer').value,
  });
  await refreshList(sheet.id);
  await openSheet(sheet.id);
}));

byId('plan').addEventListener('click', guard(async () => {
  const sheet = await jsonPost(`/flash/sheets/${state.sheet.id}/plan`, {prefer: byId('prefer').value});
  state.sheet = sheet;
  renderPlan();
}));

byId('shoot').addEventListener('click', guard(async () => {
  const sheet = await jsonPost(`/flash/sheets/${state.sheet.id}/shoot`, {});
  state.sheet = sheet;
  renderPlan();
  renderMeasurements();
  await showImage('flash');
}));

byId('recheck-synth').addEventListener('click', guard(async () => {
  const sheet = await jsonPost(`/flash/sheets/${state.sheet.id}/recheck/synthetic`, {});
  state.sheet = sheet;
  renderMeasurements();
  await showImage('recheck');
}));

byId('recheck-file').addEventListener('change', guard(async event => {
  const file = event.target.files[0];
  if (!file) return;
  const form = new FormData();
  form.append('recheck', file);
  const sheet = await call(`/flash/sheets/${state.sheet.id}/recheck/import`, {method: 'POST', body: form});
  state.sheet = sheet;
  renderMeasurements();
  await showImage('recheck');
  event.target.value = '';
}));

byId('verify').addEventListener('click', guard(async () => {
  const sheet = await jsonPost(`/flash/sheets/${state.sheet.id}/verify`, {});
  state.sheet = sheet;
  renderVerification();
  await refreshList(sheet.id);
}));

document.querySelectorAll('[data-img]').forEach(button => {
  button.addEventListener('click', () => showImage(button.dataset.img));
});

refreshList().then(sheets => {
  if (sheets.length) openSheet(sheets[0].id);
});
