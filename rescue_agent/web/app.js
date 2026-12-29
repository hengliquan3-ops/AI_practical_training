'use strict';

const byId = id => document.getElementById(id);
const labels = {
  done: '已完成', skipped: '已跳过', failed: '失败', partial: '部分完成',
  pending: '待运行', running: '运行中', plan: '发布计划', call: '调用工具',
  result: '工具返回', replan: '重规划', final: '结束任务',
};
const names = {'rescue.search': '区域搜索', 'rescue.verify_target': '候选目标复核'};
const notes = {
  target: '搜索 area_a，发现候选目标后进行复核。',
  empty: '搜索 area_c。无候选目标时，条件分支跳过复核。',
  recover: '模拟复核首次超时。保留搜索结果，重规划后恢复复核。',
};

const node = (tag, text, css) => {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (css) element.className = css;
  return element;
};

function dateLabel(value, options) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleString('zh-CN', options);
}

function pill(value) {
  const tag = node('span', labels[value] || value || '待运行', 'pill');
  if (['done', 'failed', 'skipped', 'partial', 'replan'].includes(value)) tag.classList.add(value);
  return tag;
}

function feedback(text, error = false) {
  byId('status').textContent = text;
  byId('status').classList.toggle('error', error);
}

async function api(path, init) {
  const response = await fetch(path, init);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || '请求失败');
  return data;
}

function render(run) {
  const events = run.events;
  const plan = events[0]?.input || {};
  const last = events.at(-1)?.output || {};
  byId('metric-status').textContent = labels[last.status] || '未知';
  byId('metric-calls').textContent = events.filter(e => e.event === 'call').length;
  byId('metric-replans').textContent = events.filter(e => e.event === 'replan').length;
  byId('metric-version').textContent = last.plan_version || events[0]?.plan_version || '—';
  byId('objective').textContent = plan.objective || '执行计划';
  byId('steps').replaceChildren(...(plan.steps ?? []).map(step => {
    const el = node('article', undefined, 'card step');
    el.append(node('span', step.step_id.toUpperCase(), 'step-code'),
      node('h3', names[step.tool_id] || step.tool_id), node('code', step.tool_id),
      pill(last.step_statuses?.[step.step_id]));
    const reason = last.step_reasons?.[step.step_id];
    if (step.depends_on?.length) el.append(node('p', '依赖 ' + step.depends_on.join('、')));
    if (reason) el.append(node('p', reason));
    return el;
  }));
  byId('event-empty').hidden = events.length > 0;
  byId('events').replaceChildren(...events.map(event => {
    const li = node('li');
    const details = node('details');
    const title = node('summary');
    title.append(pill(event.event),
      document.createTextNode([event.step_id?.toUpperCase(), event.plan_version].filter(Boolean).join(' · ')),
      node('time', dateLabel(event.ts, {hour: '2-digit', minute: '2-digit', second: '2-digit'})));
    const data = Object.fromEntries(['input', 'output', 'decision'].filter(key => event[key] != null)
      .map(key => [key, event[key]]));
    details.append(title, node('pre', JSON.stringify(data, null, 2), 'event-detail'));
    li.append(details);
    return li;
  }));
  feedback(last.answer || '已加载运行记录');
}

async function refreshHistory(selected) {
  const history = byId('history');
  const runs = await api('/api/runs');
  if (!runs.length) return;
  history.replaceChildren(...runs.map(run => {
    const option = node('option', [dateLabel(run.ts), labels[run.status], run.objective].filter(Boolean).join(' · '));
    option.value = run.id;
    return option;
  }));
  if (selected) history.value = selected;
  else render(await api('/api/runs/' + history.value));
}

byId('history').addEventListener('change', async event => {
  try {
    render(await api('/api/runs/' + event.target.value));
  } catch (error) {
    feedback(error.message, true);
  }
});

document.querySelectorAll('[name="scenario"]').forEach(input => {
  input.addEventListener('change', () => {
    byId('scenario-note').textContent = notes[input.value];
  });
});

byId('run').addEventListener('click', async () => {
  const button = byId('run');
  const history = byId('history');
  button.disabled = history.disabled = true;
  feedback('正在运行离线演示…');
  try {
    const scenario = document.querySelector('[name="scenario"]:checked').value;
    const run = await api('/api/runs', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({scenario})});
    render(run);
    await refreshHistory(run.id);
  } catch (error) {
    feedback(error.message, true);
  } finally {
    button.disabled = history.disabled = false;
  }
});

refreshHistory().catch(error => feedback(error.message, true));
