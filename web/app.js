'use strict';
const $ = id => document.getElementById(id);
const api = async (path, opts) => {
  const r = await fetch(path, opts);
  let d;
  try { d = await r.json(); } catch (_) { d = {}; }
  if (!r.ok) { const e = new Error(d.error || ('HTTP ' + r.status)); e.data = d; throw e; }
  return d;
};
const post = (path, body) => api(path, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
const esc = s => String(s ?? '').replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
const NAMES = {
  overview:'概览', chat:'智能体会话', workorders:'工单中心', device:'设备实操',
  equipment:'设备台账', parts:'备件库存', manual:'维修手册', tools:'工具管理', audit:'审计日志'
};
let state = { conversations:[], currentConv:null, workorders:[], device:null };

/* ---------------- routing ---------------- */
function route() {
  let v = (location.hash || '#/overview').replace('#/','');
  if (!NAMES[v]) v = 'overview';
  document.querySelectorAll('.view').forEach(x => x.classList.remove('active'));
  $('v-' + v).classList.add('active');
  document.querySelectorAll('#nav a').forEach(a => a.classList.toggle('active', a.dataset.v === v));
  $('crumb').textContent = NAMES[v];
  const load = {
    overview: loadOverview, chat: loadConversations, workorders: loadWorkOrders,
    device: loadDevice, equipment: loadEquipment, parts: loadParts,
    manual: loadManual, tools: loadTools, audit: loadAudit
  }[v];
  if (load) load().catch(e => console.error(v, e));
}
window.addEventListener('hashchange', route);

/* ---------------- overview ---------------- */
async function loadOverview() {
  const d = await api('/api/overview');
  const cards = [
    ['设备总数', d.equipment_total, '台在册设备', ''],
    ['会话数', d.conversations, '累计报修会话', ''],
    ['待审批工单', d.workorders_draft, '草稿状态', d.workorders_draft > 0 ? 'warn' : ''],
    ['备件低库存', d.spare_low, '低于安全库存', d.spare_low > 0 ? 'alert' : '']
  ];
  $('kpis').innerHTML = cards.map(([k,v,u,c]) =>
    `<div class="kpi ${c}"><div class="k">${k}</div><div class="v">${v}</div><div class="u">${u}</div></div>`).join('');
  $('topStatus').textContent = '设备状态 ' + d.device_state + (d.device_fault ? ' · ' + d.device_fault : '');
  const a = await api('/api/audit');
  $('recentAudit').innerHTML = a.entries.length ? a.entries.slice(0,8).map(e =>
    `<div style="padding:8px 0;border-bottom:1px dashed var(--line)"><div style="font-size:12px">${esc(e.event)} · ${esc(e.detail)}</div>
     <div style="font-size:11px;color:var(--hint)">${esc(e.at)}${e.actor?' · '+esc(e.actor):''}</div></div>`).join('')
    : '<div class="empty">暂无动态</div>';
}

/* ---------------- chat ---------------- */
async function loadConversations() {
  const d = await api('/api/conversations');
  state.conversations = d.items;
  $('convList').innerHTML = d.items.length ? d.items.map(c =>
    `<li class="conv-item ${state.currentConv===c.id?'active':''}" data-id="${c.id}">
       <div class="t">${esc(c.title)}</div><div class="d">${esc(c.updated_at)} · ${c.messages||0} 条</div></li>`).join('')
    : '<div class="empty">还没有会话，点「新建会话」开始</div>';
  document.querySelectorAll('.conv-item').forEach(li => li.onclick = () => openConv(li.dataset.id));
  if (state.currentConv) await openConv(state.currentConv, false);
}
async function openConv(cid, refreshList = true) {
  state.currentConv = cid;
  if (refreshList) await loadConversations();
  const d = await api('/api/conversations/' + cid);
  const conv = d.conversation;
  if (!conv) return;
  $('chatLog').innerHTML = conv.messages.length ? conv.messages.map(m => renderMsg(m)).join('')
    : '<div class="empty">这个会话还没有消息。输入报修请求开始。</div>';
  $('chatLog').scrollTop = $('chatLog').scrollHeight;
}
function renderMsg(m) {
  if (m.role === 'user') return `<div class="msg user"><div class="who">我 · ${esc(m.at)}</div><div class="bubble">${esc(m.content)}</div></div>`;
  const tools = (m.tool_calls || []).map(t => `<span class="tag gray">${esc(t)}</span>`).join('');
  const draft = m.draft ? `<div class="trace">草稿 ${esc(m.draft.draft_id)} · 状态 ${esc(m.draft.status)}</div>` : '';
  return `<div class="msg bot"><div class="who">设备维修助手 · ${esc(m.at)}</div>
    <div class="bubble">${md(m.content)}</div><div class="tools-line">${tools}</div>${draft}</div>`;
}
function md(text) {
  return esc(text).split('\n').map(l => l.startsWith('## ')
    ? `<h4>${l.slice(3)}</h4>` : l).join('\n');
}
$('newConv').onclick = async () => {
  const d = await post('/api/conversations', {title:'新的报修会话'});
  state.currentConv = d.conversation.id;
  await loadConversations();
  await openConv(state.currentConv, false);
  $('chatText').focus();
};
$('sendBtn').onclick = async () => {
  const text = $('chatText').value.trim();
  if (!text) return;
  const btn = $('sendBtn'); btn.disabled = true; btn.textContent = '处理中…';
  $('chatMsg').textContent = '智能体正在按 3.4 节顺序调用工具…';
  $('chatMsg').className = 'msgline';
  try {
    const d = await post('/api/chat', {message:text, conversation_id:state.currentConv});
    state.currentConv = d.conversation_id;
    $('chatText').value = '';
    await loadConversations();
    await openConv(state.currentConv, false);
    $('chatMsg').textContent = '完成 · 设备 ' + (d.identified?.equipment_id || 'N/A')
      + (d.draft ? ' · 草稿 ' + d.draft.draft_id : ' · 未生成草稿');
    $('chatMsg').className = 'msgline ok';
  } catch (e) {
    $('chatMsg').textContent = '失败：' + e.message;
    $('chatMsg').className = 'msgline err';
  } finally { btn.disabled = false; btn.textContent = '发送'; }
};

/* ---------------- work orders ---------------- */
async function loadWorkOrders() {
  const d = await api('/api/work-orders');
  state.workorders = d.items;
  $('woList').innerHTML = d.items.length ? `<table class="tbl"><tr><th>草稿编号</th><th>设备</th><th>故障码</th><th>状态</th><th>创建时间</th><th>操作</th></tr>` +
    d.items.map(w => {
      const st = w.status === 'POSTED' ? 'green' : w.status === 'DRAFT' ? 'amber' : 'blue';
      return `<tr><td class="num">${esc(w.draft_id)}</td><td>${esc(w.draft?.equipment_id||'-')}</td>
        <td>${esc(w.draft?.fault_code||'-')}</td><td><span class="tag ${st}">${esc(w.status)}</span></td>
        <td>${esc(w.created_at)}</td><td>${w.status==='DRAFT'?`<button class="btn sm" onclick="pickDraft('${esc(w.draft_id)}')">审批</button>`:
          `<button class="btn sm" onclick="viewDraft('${esc(w.draft_id)}')">查看</button>`}</td></tr>`;
    }).join('') + '</table>' : '<div class="empty">还没有工单草稿，请先在会话中提交报修请求</div>';
  const mes = await api('/api/mes-audit');
  $('mesList').innerHTML = mes.entries.length ? `<table class="tbl"><tr><th>工单编号</th><th>草稿编号</th><th>设备</th><th>审批人</th><th>写入时间</th></tr>` +
    mes.entries.map(e => `<tr><td class="num">${esc(e.work_order_id)}</td><td class="num">${esc(e.draft_id)}</td>
      <td>${esc(e.equipment_id)}</td><td>${esc(e.approver)}</td><td>${esc(e.written_at)}</td></tr>`).join('') + '</table>'
    : '<div class="empty">暂无写入记录</div>';
}
window.pickDraft = id => { $('apDraft').value = id; $('apApprover').focus(); $('apMsg').textContent = ''; };
window.viewDraft = id => {
  const w = state.workorders.find(x => x.draft_id === id);
  if (!w) return;
  $('apDraft').value = w.draft_id;
  $('apMsg').textContent = '工单 ' + w.work_order_id + ' 已写入 MES，审批人 ' + w.approver;
  $('apMsg').className = 'msgline ok';
};
$('apBtn').onclick = async () => {
  const body = {draft_id:$('apDraft').value.trim(), approver:$('apApprover').value.trim(), work_order_id:$('apWoId').value.trim()};
  $('apMsg').textContent = '处理中…'; $('apMsg').className = 'msgline';
  try {
    const d = await post('/api/work-orders/approve', body);
    if (d.approval.status === 'POSTED') {
      $('apMsg').textContent = '审批通过，已写入 MES：' + d.approval.entry.work_order_id;
      $('apMsg').className = 'msgline ok';
    } else {
      $('apMsg').textContent = '审批被拒绝：' + d.approval.error;
      $('apMsg').className = 'msgline err';
    }
    await loadWorkOrders();
  } catch (e) { $('apMsg').textContent = '失败：' + e.data?.approval?.error || e.message; $('apMsg').className = 'msgline err'; }
};

/* ---------------- device ---------------- */
const STEP_HINT = {
  lockout:'断开电源并挂警示牌', check_fan:'手册 §HDF 检查项 1', measure_temp:'检查项 2',
  check_oil:'检查项 3', replace_part:'SP-012 不足则用 SP-013', reset_alarm:'清除 HDF 报警',
  test_run:'复核人须不同于操作人', complete:'设备转入正常运行'
};
async function loadDevice() {
  const d = await api('/api/device'); renderDevice(d.state);
}
function renderDevice(s) {
  state.device = s;
  const badge = $('devBadge'); badge.textContent = s.device_state; badge.className = 'state-badge state-' + s.device_state;
  const gate = $('devBanner');
  if (!s.approved) { gate.className='banner gate'; gate.textContent='门禁拦截：工单未审批，禁止现场操作。请先到工单中心完成审批。'; }
  else if (s.device_state === 'NORMAL') { gate.className='banner ok'; gate.textContent='维修闭环完成：设备正常，全部操作已留痕。工单 '+s.approved_work_order; }
  else { gate.className='banner warn'; gate.textContent='已审批工单 '+s.approved_work_order+'，允许按状态机顺序操作。'; }
  $('devMetrics').innerHTML = [
    ['过程温度','process_temp_k','K'],['转速','rotational_speed_rpm','rpm'],
    ['扭矩','torque_nm','Nm'],['刀具磨损','tool_wear_min','min']
  ].map(([k,key,u]) => `<div class="metric"><div class="k">${k}</div><div class="v">${esc(s.metrics[key])}<span class="u">${u}</span></div></div>`).join('');
  $('devFault').textContent = s.fault_code || '已清除';
  $('devWo').textContent = s.approved_work_order || '未审批';
  const first = s.steps.findIndex(x => x.status !== 'done');
  $('devSteps').innerHTML = s.steps.map((st,i) => {
    const cls = st.status==='done' ? 'done' : i===first ? 'current' : '';
    const ok = st.status==='done' ? `<div class="ok">✓ ${esc(st.at)}${st.operator?' · '+esc(st.operator):''}${st.reviewer?' · 复核 '+esc(st.reviewer):''}${st.note?' · '+esc(st.note):''}</div>` : '';
    return `<li class="step-item ${cls}"><span class="n">${i+1}</span><div><div class="nm">${esc(st.name)}</div>
      <div class="meta">${esc(STEP_HINT[st.id]||'')}</div>${ok}</div></li>`;
  }).join('');
  const next = s.steps[first];
  $('devNext').disabled = !s.approved || !next || s.device_state==='NORMAL';
  $('devNext').textContent = next ? '执行：'+next.name : '全部完成';
  $('devLog').innerHTML = s.log.length ? `<table class="tbl"><tr><th>#</th><th>时间</th><th>操作</th><th>操作人</th><th>复核人</th><th>结果</th></tr>` +
    s.log.slice().reverse().map(e => `<tr><td>${e.seq}</td><td>${esc(e.at)}</td><td>${esc(e.action)}</td>
      <td>${esc(e.operator)}</td><td>${esc(e.reviewer)}</td><td>${esc(e.result)}</td></tr>`).join('') + '</table>'
    : '<div class="empty">暂无操作记录</div>';
}
$('devNext').onclick = async () => {
  const s = state.device; const next = s.steps.find(x => x.status !== 'done'); if (!next) return;
  $('devMsg').textContent='处理中…'; $('devMsg').className='msgline';
  try {
    const d = await post('/api/device/step', {action:next.id, operator:$('devOp').value.trim(),
      reviewer:$('devRv').value.trim(), part_id:$('devPart').value});
    renderDevice(d.state); $('devMsg').textContent=d.message; $('devMsg').className='msgline ok';
  } catch (e) { $('devMsg').textContent=e.data?.message||e.message; $('devMsg').className='msgline err'; }
};
$('devReset').onclick = async () => {
  const d = await post('/api/device/reset', {}); renderDevice(d.state);
  $('devMsg').textContent='仿真状态已重置'; $('devMsg').className='msgline ok';
};

/* ---------------- resource tables ---------------- */
async function loadEquipment() {
  const d = await api('/api/equipment');
  $('eqList').innerHTML = `<table class="tbl"><tr><th>设备编号</th><th>名称</th><th>型号</th><th>车间</th><th>工位</th><th>关键部件</th><th>版本</th></tr>` +
    d.items.map(x => `<tr><td class="num">${esc(x.equipment_id)}</td><td>${esc(x.equipment_name)}</td>
      <td>${esc(x.model)}</td><td>${esc(x.workshop)}</td><td>${esc(x.station)}</td>
      <td>${esc(x.key_components)}</td><td>${esc(x.ledger_version)}</td></tr>`).join('') + '</table>';
}
async function loadParts() {
  const d = await api('/api/spare-parts');
  $('partList').innerHTML = `<table class="tbl"><tr><th>编号</th><th>名称</th><th>适用机型</th><th>数量</th><th>安全库存</th><th>库位</th><th>替代品</th></tr>` +
    d.items.map(x => {
      const low = Number(x.qty) < Number(x.safety_stock);
      return `<tr${low?' style="background:var(--red-bg)"':''}><td class="num">${esc(x.part_id)}</td><td>${esc(x.part_name)}</td>
        <td>${esc(x.applicable_models)}</td><td>${esc(x.qty)} ${esc(x.unit)}</td>
        <td>${esc(x.safety_stock)}</td><td>${esc(x.bin_location)}</td><td>${esc(x.substitute_part_id||'-')}</td></tr>`;
    }).join('') + '</table>';
}
async function loadManual() {
  const d = await api('/api/manual');
  window._manual = d.items;
  renderManual(d.items);
}
function renderManual(items) {
  $('manualList').innerHTML = items.length ? `<table class="tbl"><tr><th>手册编号</th><th>设备</th><th>机型</th><th>章节</th><th>检查步骤</th><th>安全事项</th></tr>` +
    items.map(x => `<tr><td class="num">${esc(x.manual_id)}</td><td class="num">${esc(x.equipment_id)}</td>
      <td>${esc(x.model)}</td><td>${esc(x.section)}</td><td>${esc(x.check_steps)}</td><td>${esc(x.safety_notice)}</td></tr>`).join('') + '</table>'
    : '<div class="empty">没有匹配的手册章节</div>';
}
$('manualSearch').oninput = e => {
  const q = e.target.value.toLowerCase();
  renderManual((window._manual||[]).filter(x =>
    [x.fault_code,x.model,x.equipment_id,x.manual_id,x.section].some(v => String(v).toLowerCase().includes(q))));
};
async function loadTools() {
  const d = await api('/api/tools');
  $('toolList').innerHTML = d.items.map(t => {
    const risky = 'approve_work_order' === t.name;
    return `<div class="card" style="margin:0"><h3><span class="bar" style="background:${risky?'var(--amber)':'var(--blue)'}"></span>
      <span class="mono">${esc(t.name)}</span></h3>
      <div style="font-size:13px;color:var(--muted);margin-bottom:10px">${esc(t.description)}</div>
      <div class="row"><span class="tag ${risky?'amber':'blue'}">${esc(t.risk_level||(risky?'写操作':'只读'))}</span>
      ${risky?'<span class="tag red">需人工审批</span>':''}</div>
      <pre class="code" style="margin-top:10px;max-height:170px">${esc(JSON.stringify(t.parameters,null,2))}</pre></div>`;
  }).join('');
}
async function loadAudit() {
  const d = await api('/api/audit');
  $('auditList').innerHTML = d.entries.length ? `<table class="tbl"><tr><th>#</th><th>时间</th><th>事件</th><th>详情</th><th>操作人</th><th>会话</th></tr>` +
    d.entries.map(e => `<tr><td>${e.seq}</td><td>${esc(e.at)}</td><td><span class="tag purple">${esc(e.event)}</span></td>
      <td>${esc(e.detail)}</td><td>${esc(e.actor||'-')}</td><td class="num">${esc(e.conversation_id||'-')}</td></tr>`).join('') + '</table>'
    : '<div class="empty">暂无审计记录</div>';
}

route();
