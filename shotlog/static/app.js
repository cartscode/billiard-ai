'use strict'
const $ = s => document.querySelector(s)
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';')
const clock = t => t == null ? '–' : `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`
const ball = (n, down) => `<span class="ball b${n}${down ? ' down' : ''}">${n}</span>`
const POCKET = { top_left: 'top left', top_middle: 'top middle', top_right: 'top right', bottom_left: 'bottom left', bottom_middle: 'bottom middle', bottom_right: 'bottom right' }
const COLOURS = ['red', 'orange', 'yellow', 'lime', 'green', 'blue', 'purple', 'pink', 'black', 'gray', 'white']
let S = null, M = null, chosen = null, person = null, asked = null, busy = false, newest = 0

async function api(path, data, method = 'POST') {
  const r = await fetch('/api/v1' + path, data === undefined ? {} : { method, headers: { 'Content-Type': 'application/json', 'X-Shotlog': '1' }, body: JSON.stringify(data) })
  const d = await r.json().catch(() => ({}))
  if (!r.ok) throw Error(d.error || 'The logger did not answer')
  return d
}
function tell(text) { $('#problem').textContent = text || ''; $('#problem').hidden = !text }
/** Run one action of the operator: no double clicks, and a refusal is shown in words. */
async function act(work) {
  if (busy) return
  busy = true
  try { asked = ''; await work(); await refresh() } catch (e) { asked = e.message; tell(asked) } finally { busy = false }
}

// ------------------------------------------------ movable, resizable sections
const CARDS = { live: 'Live view', score: 'Score', check: 'To check', log: 'Shot log', stats: 'Statistics', replay: 'Replay' }
const START = { live: [0, 0, 7, 9], score: [7, 0, 5, 4], check: [7, 4, 5, 5], log: [0, 9, 7, 9], stats: [7, 9, 5, 5], replay: [7, 14, 5, 7] }
const COLS = 12, ROW = 48, GAP = 12
let layout = structuredClone(START), hidden = []
try {
  const kept = JSON.parse(localStorage.shotlogLayout)
  for (const k in START) if (kept.at[k]?.length === 4 && kept.at[k].every(Number.isInteger)) layout[k] = kept.at[k]
  hidden = kept.hidden.filter(k => k in START)
} catch { /* first visit */ }
const box = id => document.getElementById(id)
const hit = (a, b) => a[0] < b[0] + b[2] && b[0] < a[0] + a[2] && a[1] < b[1] + b[3] && b[1] < a[1] + a[3]
/** Keep the moved section where it was put, push the others below it, then close the gaps. */
function settle(first) {
  const ids = Object.keys(layout).filter(k => !hidden.includes(k)).sort((a, b) => (b === first) - (a === first) || layout[a][1] - layout[b][1] || layout[a][0] - layout[b][0])
  const done = []
  for (const id of ids) {
    const c = layout[id]
    while (done.some(d => hit(c, layout[d]))) c[1]++
    if (id !== first) while (c[1] > 0 && !done.some(d => hit([c[0], c[1] - 1, c[2], c[3]], layout[d]))) c[1]--
    done.push(id)
  }
}
function place() {
  const unit = ($('#grid').clientWidth + GAP) / COLS
  let bottom = 0
  for (const id in layout) {
    const [x, y, w, h] = layout[id], c = box(id)
    c.hidden = hidden.includes(id)
    c.style.cssText = `left:${x * unit}px;top:${y * ROW}px;width:${w * unit - GAP}px;height:${h * ROW - GAP}px`
    if (!c.hidden) bottom = Math.max(bottom, y + h)
  }
  $('#grid').style.minHeight = innerWidth > 1000 ? bottom * ROW + 'px' : ''
}
function keep() { try { localStorage.shotlogLayout = JSON.stringify({ at: layout, hidden }) } catch { /* private window */ } }
const fit = c => { c[2] = Math.min(COLS, Math.max(3, c[2])); c[3] = Math.min(24, Math.max(3, c[3])); c[0] = Math.min(COLS - c[2], Math.max(0, c[0])); c[1] = Math.max(0, c[1]) }
function change(id, parts) { parts.forEach((v, i) => layout[id][i] += v); fit(layout[id]); settle(id); place(); keep() }
function grab(id, handle, sizing) {
  handle.addEventListener('pointerdown', e => {
    if (e.button) return
    e.preventDefault(); handle.focus?.(); handle.setPointerCapture(e.pointerId)
    const from = structuredClone(layout), unit = ($('#grid').clientWidth + GAP) / COLS
    box(id).classList.add('moving')
    const move = f => {
      const dx = Math.round((f.pageX - e.pageX) / unit), dy = Math.round((f.pageY - e.pageY) / ROW)
      layout = structuredClone(from)
      const c = layout[id]
      if (sizing) { c[2] = Math.min(COLS - c[0], c[2] + dx); c[3] += dy } else { c[0] += dx; c[1] += dy }
      fit(c); settle(id); place()
    }
    const end = () => { handle.removeEventListener('pointermove', move); box(id).classList.remove('moving'); keep() }
    handle.addEventListener('pointermove', move)
    handle.addEventListener('pointerup', end, { once: true }); handle.addEventListener('pointercancel', end, { once: true })
  })
}
for (const id in CARDS) {
  const c = $('#card').content.firstElementChild.cloneNode(true), grip = c.querySelector('.grip')
  c.id = id; c.querySelector('h2').textContent = CARDS[id]; grip.setAttribute('aria-label', `Move or resize ${CARDS[id]}`)
  $('#grid').append(c)
  grab(id, grip, false); grab(id, c.querySelector('.corner'), true)
  grip.addEventListener('keydown', e => {
    const step = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key]
    if (!step) return
    e.preventDefault(); change(id, e.shiftKey ? [0, 0, ...step] : [...step, 0, 0])
  })
}
function menu() {
  $('#sectionList').innerHTML = Object.entries(CARDS).map(([k, n]) => `<label><input type="checkbox" value="${k}" ${hidden.includes(k) ? '' : 'checked'}>${n}</label>`).join('') + '<button id="resetLayout">Reset layout</button>'
}
$('#sectionList').addEventListener('change', e => { const k = e.target.value; hidden = e.target.checked ? hidden.filter(h => h !== k) : [...hidden, k]; settle(k); place(); keep() })
$('#sectionList').addEventListener('click', e => { if (e.target.id === 'resetLayout') { layout = structuredClone(START); hidden = []; menu(); place(); keep() } })
new ResizeObserver(place).observe($('#grid'))
menu(); place()
const body = id => box(id).querySelector('.body'), extra = id => box(id).querySelector('.extra')
/** Only touch the page when something changed, so clicks and typing are never interrupted. */
function draw(where, html) { if (where.shown !== html) { where.shown = html; where.innerHTML = html; return true } }

// ------------------------------------------------ dashboard
const many = n => n === 1 ? '1 shot' : `${n} shots`
const sure = s => s.source !== 'camera' ? '' : s.score >= 0.8 ? 'high' : s.score >= 0.6 ? 'medium' : s.score > 0 ? 'low' : ''
const team = k => M.players.filter((_, i) => i % 2 === k).map(p => p.name).join(' and ')
const RESULT = { pot: 'Pot', miss: 'Miss', safety: 'Safety', foul: 'Foul' }

function show() {
  const live = S.running
  $('#status').textContent = !M ? 'Choose the players to begin.' : !live ? `${S.status}. ${M.players.map(p => p.name).join(' · ')}`
    : S.phase === 'setup' ? 'Showing the picture. Nothing is logged yet.'
    : S.phase === 'break' || S.phase === 'preparing' ? 'Waiting for the next rack. Shots are not logged until the balls are racked.'
    : S.phase === 'final' ? `${team(M.winner)} won the match.` : `Logging · ${clock(S.seconds)}${S.metrics.slow ? ' · this computer is too slow, some shots may be missed' : ''}`
  $('#status').className = S.metrics.slow && live || S.phase === 'break' ? 'warn' : ''
  $('#rack').hidden = !(live && ['break', 'preparing'].includes(S.phase))
  $('#stop').hidden = !live
  $('#startLog').hidden = !(live && S.phase === 'setup')
  tell(asked || S.problem)
  const now = S.current
  extra('live').textContent = !live ? '' : now ? `Shot in progress: ${now.player != null ? M.players[now.player].name : 'player unclear'}` : S.practice && S.sources[0] === 'practice' ? 'Practice table' : ''
  if (!live && !body('live').querySelector('img')) draw(body('live'), '<p class="soft">No picture. Open Setup and choose a source.</p>')
  if (!M) { for (const k of ['score', 'check', 'log', 'stats', 'replay']) draw(body(k), '<p class="soft">Starts with the match.</p>'); return }

  const down = [1, 2, 3, 4, 5, 6, 7, 8, 9].filter(n => !M.remaining.includes(n)), next = M.next == null ? '' : M.players[M.next].name
  draw(body('score'), `<div class="score">${[0, 1].map(k => `<div class="${M.next != null && M.next % 2 === k ? 'next' : ''}"><span>${esc(team(k))}</span><b>${M.score[k]}</b></div>`).join(`<div class="soft">Rack ${M.rack}<br>Race to ${M.race}</div>`)}</div>
    <div class="balls" style="justify-content:center;margin:10px 0" aria-label="Balls on the table: ${M.remaining.join(', ')}">${[1, 2, 3, 4, 5, 6, 7, 8, 9].map(n => ball(n, down.includes(n))).join('')}</div>
    <p class="soft" style="text-align:center">${M.winner != null ? `${esc(team(M.winner))} won` : next ? `Expected next: ${esc(next)}` : 'Next player not known yet'}</p>
    ${M.waiting_racks.length ? `<p class="warn" style="text-align:center">Rack ${M.waiting_racks.join(', ')} counts after you check its last shot.</p>` : ''}`)

  const open = M.shots.filter(s => s.check.length), first = open[0]
  extra('check').textContent = open.length ? `${open.length} waiting` : ''
  draw(body('check'), !first ? `<p class="soft">Nothing to check.</p>${S.notes.length ? `<p class="soft">${S.notes.slice(-3).map(n => `${clock(n.time)} ${esc(n.text)}`).join('<br>')}</p>` : ''}`
    : `<div class="stack" data-shot="${first.id}"><p><b>Shot ${first.n}</b> · ${clock(first.time)} · ${first.name ? esc(first.name) : 'Player unknown'} · ${RESULT[first.result]} ${first.pots.map(p => ball(p.ball)).join(' ')}</p>
      <p class="warn">${first.check.map(esc).join('<br>')}</p>
      ${first.player == null ? `<div class="row">${order(first).map(i => `<button data-name="${i}">${esc(M.players[i].name)}${first.suggested === i ? ' <span class="soft">by turn order</span>' : ''}</button>`).join('')}<button data-ok>I don't know</button></div>` : '<div class="row"><button class="main" data-ok>This is right</button></div>'}
      <div class="row"><button data-edit="${first.id}">Correct it</button>${first.clip || first.has_path ? `<button data-replay="${first.id}">See the shot</button>` : ''}</div></div>`)

  const last = M.shots.at(-1)?.id ?? 0
  extra('log').textContent = many(M.shots.length)
  const rows = [...M.shots].reverse().map(s => `<tr class="${s.check.length ? 'ask' : ''}${s.id > newest && newest ? ' new' : ''}"><td class="n">${s.n}</td><td class="n">${s.rack}</td><td class="n">${clock(s.time)}</td>
    <td>${s.name ? esc(s.name) : '<span class="warn">Unknown</span>'}</td><td>${s.break ? 'Break · ' : ''}${s.foul ? esc(s.foul) : RESULT[s.result]}</td>
    <td>${s.pots.map(p => `<span title="${esc(POCKET[p.pocket] || 'pocket not known')}">${ball(p.ball)}</span>`).join(' ') || '–'}</td><td class="n">${s.thinking ? s.thinking.toFixed(0) + ' s' : '–'}</td>
    <td>${s.by === 'camera' ? 'Camera' + (sure(s) ? ', ' + sure(s) : '') : 'Operator'}</td>
    <td>${s.clip || s.has_path ? `<button data-replay="${s.id}" aria-label="See shot ${s.n}">See</button> ` : ''}<button data-edit="${s.id}" aria-label="Correct shot ${s.n}">Correct</button></td></tr>`).join('')
  draw(body('log'), `<div id="logBox"><div class="row" style="margin-bottom:10px"><button data-add>Add a shot</button><button data-undo>Undo last change</button><a href="/api/v1/matches/${M.id}/shots.csv" download class="soft">Save as table</a></div>
    ${rows ? `<table><thead><tr><th class="n">Shot<th class="n">Rack<th class="n">Time<th>Player<th>Result<th>Balls<th class="n">Before<th>Seen by<th><span class="soft"></span></thead><tbody>${rows}</tbody></table>` : '<p class="soft">No shots yet.</p>'}</div>`)
  newest = Math.max(newest, last)

  extra('stats').textContent = M.unknown_shots ? `Without a player, not counted: ${many(M.unknown_shots)}` : ''
  draw(body('stats'), `<table><thead><tr><th>Player<th class="n">Shots<th class="n">Balls<th class="n">Misses<th class="n">Safeties<th class="n">Fouls<th class="n" title="Shots with a pot, out of pots and misses">Pot %<th class="n">Best run<th class="n" title="Average seconds before a shot">Pace</thead><tbody>
    ${M.stats.map(p => `<tr><td>${esc(p.name)}</td><td class="n">${p.shots}</td><td class="n">${p.balls}</td><td class="n">${p.misses}</td><td class="n">${p.safeties}</td><td class="n">${p.fouls}</td><td class="n">${p.pot_share ?? '–'}</td><td class="n">${p.best_run}</td><td class="n">${p.average_seconds == null ? '–' : p.average_seconds + ' s'}</td></tr>`).join('')}</tbody></table>
    <p class="soft" style="margin-top:8px">Pot % counts pots and misses. Safeties and fouls are left out.</p>`)
  if (!body('replay').querySelector('#replayBox')) draw(body('replay'), '<p class="soft">Choose See next to a shot.</p>')
}
const order = s => M.players.map((_, i) => i).filter(i => s.team == null || i % 2 === s.team).sort((a, b) => (b === s.suggested) - (a === s.suggested))

$('#grid').addEventListener('click', e => {
  const b = e.target.closest('button')
  if (!b) return
  const waiting = b.closest('[data-shot]')?.dataset.shot
  if (b.dataset.name) act(() => api('/shots/' + waiting, { player: +b.dataset.name }, 'PATCH'))
  else if ('ok' in b.dataset) act(() => api('/shots/' + waiting, { checked: true }, 'PATCH'))
  else if (b.dataset.edit) edit(M.shots.find(s => s.id === +b.dataset.edit))
  else if (b.dataset.replay) replay(M.shots.find(s => s.id === +b.dataset.replay))
  else if ('add' in b.dataset) edit(null)
  else if ('undo' in b.dataset) act(() => api(`/matches/${M.id}/undo`, {}))
})

// ------------------------------------------------ replay: the saved pictures, or the drawn ball paths
let film
async function replay(s) {
  clearInterval(film)
  if (hidden.includes('replay')) { hidden = hidden.filter(h => h !== 'replay'); settle(); place(); menu() }
  extra('replay').textContent = `Shot ${s.n}`
  if (s.clip) {
    draw(body('replay'), `<div id="replayBox" class="stack"><img alt="Shot ${s.n}"><div class="row"><button id="play">Pause</button><input id="scrub" type="range" min="0" max="${s.clip - 1}" value="0" aria-label="Picture" style="flex:1;width:auto"></div></div>`)
    const at = n => { $('#scrub').value = n; $('#replayBox img').src = `/api/v1/shots/${s.id}/replay/${n}.jpg` }
    const go = () => { film = setInterval(() => { if (!$('#scrub')) return clearInterval(film); at((+$('#scrub').value + 1) % s.clip) }, 120); $('#play').textContent = 'Pause' }
    $('#play').onclick = () => { if ($('#play').textContent === 'Pause') { clearInterval(film); $('#play').textContent = 'Play' } else go() }
    $('#scrub').oninput = () => { clearInterval(film); $('#play').textContent = 'Play'; at(+$('#scrub').value) }
    at(0); go()
  } else {
    const d = await api('/shots/' + s.id).catch(() => ({ paths: {} }))
    const ink = { 0: '#fff', 1: '#f2c21a', 2: '#4f7fe8', 3: '#e25555', 4: '#9a66d0', 5: '#f08030', 6: '#3fae63', 7: '#b04444', 8: '#777', 9: '#f2c21a' }
    const lines = Object.entries(d.paths).filter(([, p]) => p.length > 1).map(([n, p]) => {
      const k = n === 'cue_ball' ? 0 : +n[0], pts = p.map(q => `${(q[1] * 160).toFixed(1)},${(q[2] * 90).toFixed(1)}`), end = pts.at(-1).split(',')
      return `<polyline points="${pts.join(' ')}" fill="none" stroke="${ink[k]}" stroke-width=".7"/><circle cx="${end[0]}" cy="${end[1]}" r="2" fill="${ink[k]}"/><text x="${+end[0] + 3}" y="${+end[1] + 1.5}" fill="#fff" font-size="4">${k || 'cue'}</text>`
    }).join('')
    draw(body('replay'), `<div id="replayBox" class="stack"><svg viewBox="20 10 120 70" role="img" aria-label="Ball paths of shot ${s.n}"><rect x="20" y="10" width="120" height="70" fill="#0f3d4a"/>${lines}</svg><p class="soft">Ball paths. Turn on “Keep replay pictures” in Setup to see the video.</p></div>`)
  }
  box('replay').scrollIntoView({ block: 'nearest' })
}

// ------------------------------------------------ correcting one shot
function edit(s) {
  const d = s ? { player: s.player, pots: s.pots.map(p => ({ ...p })), foul: s.foul, result: s.result === 'safety' ? 'safety' : null, note: s.note } : { player: M.next, pots: [], foul: null, result: null, note: '' }
  const at = s ? null : M.shots.at(-1)?.id
  let after = at
  const box = $('#editor')
  const paint = () => {
    box.innerHTML = `<div class="stack"><h2 id="editorTitle">${s ? `Correct shot ${s.n}` : 'Add a shot'}</h2>
      ${s ? '' : `<label>After<select id="after">${[...M.shots].reverse().map(x => `<option value="${x.id}" ${x.id === after ? 'selected' : ''}>Shot ${x.n} · ${esc(x.name || 'Unknown')} · ${RESULT[x.result]}</option>`).join('') || '<option value="">First shot</option>'}</select></label>`}
      <div class="stack"><h3>Player</h3><div class="row">${M.players.map((p, i) => `<button data-player="${i}" aria-pressed="${d.player === i}">${esc(p.name)}</button>`).join('')}<button data-player="" aria-pressed="${d.player == null}">Unknown</button></div></div>
      <div class="stack"><h3>Balls potted</h3><div class="balls">${[1, 2, 3, 4, 5, 6, 7, 8, 9].map(n => `<button data-ball="${n}" aria-label="Ball ${n}" aria-pressed="${d.pots.some(p => p.ball === n)}">${n}</button>`).join('')}</div>
      ${d.pots.map((p, i) => `<div class="pocketRow">${ball(p.ball)}<select data-pocket="${i}" aria-label="Pocket of the ${p.ball}"><option value="">Pocket not known</option>${S.pockets.map(k => `<option value="${k}" ${k === p.pocket ? 'selected' : ''}>${POCKET[k]}</option>`).join('')}</select></div>`).join('')}</div>
      <div class="pair"><label>Foul<select id="foul"><option value="">No foul</option>${S.fouls.map(f => `<option ${f === d.foul ? 'selected' : ''}>${f}</option>`).join('')}</select></label>
      <label>When nothing drops<select id="result"><option value="">Miss</option><option value="safety" ${d.result === 'safety' ? 'selected' : ''}>Safety</option></select></label></div>
      <label>Note<input id="note" maxlength="300" value="${esc(d.note)}"></label><p id="editProblem" class="bad" role="alert"></p>
      <div class="row"><button class="main" id="save">Save</button><button id="cancel">Cancel</button>${s ? '<button id="remove" style="margin-left:auto">Remove shot</button>' : ''}</div></div>`
  }
  const read = () => { d.foul = $('#foul').value || null; d.result = $('#result').value || null; d.note = $('#note').value; if ($('#after')) after = +$('#after').value || null }
  const send = async work => { try { await work(); box.close(); await refresh() } catch (e) { $('#editProblem').textContent = e.message } }
  box.onclick = e => {
    const b = e.target.closest('button')
    if (!b) return
    read()
    if ('player' in b.dataset) d.player = b.dataset.player === '' ? null : +b.dataset.player
    else if (b.dataset.ball) { const n = +b.dataset.ball; d.pots = d.pots.some(p => p.ball === n) ? d.pots.filter(p => p.ball !== n) : [...d.pots, { ball: n, pocket: null }].sort((x, y) => x.ball - y.ball) }
    else if (b.id === 'cancel') return box.close()
    else if (b.id === 'remove') return send(() => api('/shots/' + s.id, { deleted: true }, 'PATCH'))
    else if (b.id === 'save') return send(() => s ? api('/shots/' + s.id, { ...d, checked: true }, 'PATCH') : api(`/matches/${M.id}/shots`, { ...d, ...(after && { after }) }))
    const again = b.dataset.ball ? `[data-ball="${b.dataset.ball}"]` : `[data-player="${b.dataset.player}"]`
    paint(); box.querySelector(again).focus()
  }
  box.onchange = e => { if (e.target.dataset.pocket) d.pots[+e.target.dataset.pocket].pocket = e.target.value || null }
  paint(); box.showModal()
}

// ------------------------------------------------ setup
const form = { doubles: false, players: [{}, {}, {}, {}], race: 5, order: 'turns', breaks: 'winner', first: '', live: false, table: '', people: '', start: 0, replay: true, fast: false, model: 'best' }
let known = [], sources = [], settingUp = true
async function openSetup(on = $('#setup').hidden) {
  $('#setup').hidden = !on; $('#setupButton').setAttribute('aria-expanded', on)
  if (!on) return
  const [p, s] = await Promise.all([api('/players'), sources.length ? sources : api('/sources')])
  known = p.players; sources = s
  form.table ||= sources[0]?.id ?? ''
  if (p.problem) tell(asked = p.problem)
  settingUp = !M; paintSetup()
}
const option = (v, text, now) => `<option value="${esc(v)}" ${String(v) === String(now) ? 'selected' : ''}>${esc(text)}</option>`
function paintSetup() {
  const seats = form.doubles ? 4 : 2
  const seat = i => `<div class="player"><label>${form.doubles ? `Team ${i % 2 + 1}, player ${i > 1 ? 2 : 1}` : `Player ${i + 1}`}<input data-seat="${i}" data-k="name" list="known" maxlength="60" value="${esc(form.players[i].name)}" autocomplete="off"></label>
    <label>Shirt<input data-seat="${i}" data-k="shirt" list="colours" maxlength="30" value="${esc(form.players[i].shirt)}" autocomplete="off"></label></div>`
  const match = settingUp ? `<fieldset><legend>1. Players</legend><datalist id="known">${known.map(p => `<option value="${esc(p.name)}">${esc(p.nickname || p.id)}</option>`).join('')}</datalist><datalist id="colours">${COLOURS.map(c => `<option>${c}</option>`).join('')}</datalist>
      <div class="row"><button data-mode="0" aria-pressed="${!form.doubles}">Singles</button><button data-mode="1" aria-pressed="${form.doubles}">Doubles</button></div>
      ${(form.doubles ? [0, 2, 1, 3] : [0, 1]).map(seat).join('')}
      <div class="pair"><label>Race to<input data-f="race" type="number" min="1" max="50" value="${form.race}"></label><label>Next break<select data-f="breaks">${option('winner', 'Winner breaks', form.breaks)}${option('alternate', 'Alternate', form.breaks)}</select></label></div>
      <div class="pair"><label>Breaks first<select data-f="first">${option('', 'Not known yet', form.first)}${form.players.slice(0, seats).map((p, i) => option(i, p.name || `Player ${i + 1}`, form.first)).join('')}</select></label>
      ${form.doubles ? `<label>Partners change<select data-f="order">${option('turns', 'Every turn', form.order)}${option('shots', 'Every shot', form.order)}</select></label>` : ''}</div>
      <button class="main" id="begin">Use these players</button></fieldset>`
    : `<fieldset><legend>1. Players</legend><p>${M.players.map(p => esc(p.name) + (p.shirt ? ` (${esc(p.shirt)})` : '')).join(' · ')}</p><button id="other" ${S.running ? 'disabled' : ''}>New match</button></fieldset>`
  const list = now => sources.filter(s => s.live === form.live || s.id === 'practice').map(s => option(s.id, s.name + (s.problem ? ' (no picture)' : ''), now)).join('')
  const source = settingUp ? '' : `<fieldset><legend>2. Source</legend><div class="row"><button data-live="0" aria-pressed="${!form.live}">Recording</button><button data-live="1" aria-pressed="${form.live}">Live cameras</button>${form.live ? '<button id="find">Find cameras</button>' : ''}</div>
      ${form.live && !sources.some(s => s.live) ? '<p class="soft">Find cameras opens each camera on this computer for a moment.</p>' : `<label>Table camera (from above)<select data-f="table">${list(form.table)}</select></label>
      ${form.table === 'practice' ? '' : `<label>Player camera<select data-f="people">${option('', 'None: the recording switches between views', form.people)}${list(form.people)}</select></label>`}
      <div class="row">${sources.filter(s => s.picture && [form.table, form.people].includes(s.id)).map(s => `<figure style="margin:0;width:48%"><img src="${s.picture}" alt="" style="width:100%;border-radius:6px"><figcaption class="soft">${esc(s.name)}</figcaption></figure>`).join('')}</div>`}
      <div class="pair">${form.live ? '' : `<label>Start at (seconds)<input data-f="start" type="number" min="0" value="${form.start}"></label>`}<label>Speed<select data-f="model">${option('best', 'Best (graphics card)', form.model)}${option('balanced', 'Balanced', form.model)}</select></label></div>
      <label style="display:flex;align-items:center;gap:8px"><input data-f="replay" type="checkbox" style="width:auto;min-height:0" ${form.replay ? 'checked' : ''}>Keep replay pictures of each shot</label>
      ${form.live ? '' : `<label style="display:flex;align-items:center;gap:8px"><input data-f="fast" type="checkbox" style="width:auto;min-height:0" ${form.fast ? 'checked' : ''}>Log the recording as fast as this computer can</label>`}
      <button class="main" id="view" ${S.running || !form.table ? 'disabled' : ''}>Show the picture</button></fieldset>
    <fieldset><legend>3. Shirts</legend><div id="shirts"></div></fieldset>
    <fieldset><legend>4. Log</legend><p class="soft">${form.live ? 'Start when the balls are racked.' : 'A recording starts again from its start time.'}</p><button class="main" id="begin2" ${form.table ? '' : 'disabled'}>Start logging</button></fieldset>`
  $('#setup').innerHTML = match + source
  if (!settingUp) paintShirts()
}
function paintShirts() {
  const at = $('#shirts')
  if (!at) return
  const q = S.shirts, showing = S.running && S.phase === 'setup'
  const wearers = [...new Set(q.group)].map(g => [q.group.indexOf(g), M.players.filter((_, i) => q.group[i] === g).map(p => p.name).join(' and '), q.counts[g]])
  const people = showing && S.people.length
  if (draw(at, `<div class="stack">
    <p class="soft">${showing ? 'Choose a person in the picture, then say who it is. Keep them in view for a few seconds.' : 'Show the picture first, with the players in view.'}</p>
    ${showing ? '<div id="people"><img alt="Player camera"><div id="boxes"></div></div>' : ''}
    ${wearers.map(([i, n, c]) => `<div class="row"><button data-teach="${i}" ${people && person != null ? '' : 'disabled'}>This is ${esc(n)}</button><span class="${c >= 5 ? '' : 'soft'}">${c >= 24 ? 'Learned' : c >= 5 ? `Usable, ${c} of 24 pictures` : `${c} of 24 pictures`}</span>${c ? `<button data-forget="${i}">Forget</button>` : ''}</div>`).join('')}
    <div class="row"><button data-teach="" ${people && person != null ? '' : 'disabled'}>Not a player</button><span class="${q.officials ? '' : 'soft'}">${q.officials ? `${q.officials} of 24 pictures` : 'Do this for the referee and staff'}</span></div>
    ${q.similar ? '<p class="warn">Two shirts look almost the same. The camera will often leave the player open.</p>' : ''}
    ${new Set(q.group).size < q.group.length ? '<p class="warn">Players in the same shirt cannot be told apart. The log shows their team, and you choose the player.</p>' : ''}
    <p class="soft">${q.method === 'taught' ? 'Using the shirts you taught.' : q.method === 'house' ? 'Using the trained lime and yellow shirts. Teaching them for this match is safer.' : 'Only colour names are used until every shirt has 5 pictures. Many shots will stay open.'}</p></div>`) && showing) picture()
  const boxes = $('#boxes')
  if (boxes) draw(boxes, S.people.map(p => { const [l, t, r, b] = p.box, [w, h] = S.size; return `<button data-track="${p.track}" aria-pressed="${p.track === person}" aria-label="Person ${p.track}" style="left:${100 * l / w}%;top:${100 * t / h}%;width:${100 * (r - l) / w}%;height:${100 * (b - t) / h}%"><span>${p.shirt == null ? '?' : esc(M.players[q.group.indexOf(p.shirt)].name)}</span></button>` }).join(''))
}
const settings = () => ({ replay: form.replay ? 'on' : 'off', size: form.model === 'best' ? 'dual' : '1280', angles: form.people ? 'fixed' : 'auto' })
const capture = phase => api('/capture', { phase, live: form.live && form.table !== 'practice', sources: [form.table, ...(form.people && form.table !== 'practice' ? [form.people] : [])], start: form.live ? 0 : +form.start || 0, fast: phase === 'playing' && form.fast, settings: settings() })
async function startLogging() { if (S.running) await api('/capture/stop', {}); await capture('playing'); openSetup(false) }
$('#setup').addEventListener('input', e => {
  const t = e.target
  if (t.dataset.seat) {
    const p = form.players[t.dataset.seat]; p[t.dataset.k] = t.value
    if (t.dataset.k === 'name') { const k = known.find(k => k.name === t.value); p.id = k?.id; if (k?.shirt && !p.shirt) { p.shirt = k.shirt; t.closest('.player').querySelector('[data-k=shirt]').value = k.shirt } }
  } else if (t.dataset.f) form[t.dataset.f] = t.type === 'checkbox' ? t.checked : t.value
})
$('#setup').addEventListener('change', e => { if (['table', 'people'].includes(e.target.dataset.f)) paintSetup() })
$('#setup').addEventListener('click', e => {
  const b = e.target.closest('button'), d = b?.dataset
  if (!b) return
  if (d.mode) { form.doubles = d.mode === '1'; paintSetup() }
  else if (d.live) { form.live = d.live === '1'; form.people = ''; form.table = sources.find(s => s.live === form.live)?.id ?? (form.live ? '' : sources[0]?.id ?? ''); paintSetup() }
  else if (d.track) { person = +d.track; $('#shirts').shown = ''; paintShirts() }
  else if ('teach' in d) act(async () => { await api('/teach', { track: person, player: d.teach === '' ? null : +d.teach }); person = null })
  else if (d.forget) act(() => api('/forget', { player: +d.forget }))
  else if (b.id === 'begin') act(async () => { await api('/matches', { players: form.players.slice(0, form.doubles ? 4 : 2), race: +form.race, order: form.order, breaks: form.breaks, first: form.first === '' ? null : +form.first }); M = null; newest = 0; await refresh(); settingUp = false; paintSetup() })
  else if (b.id === 'other') { settingUp = true; paintSetup() }
  else if (b.id === 'find') act(async () => { sources = await api('/sources?cameras=1'); form.table = sources.find(s => s.live)?.id ?? ''; if (!form.table) throw Error('No camera was found'); paintSetup() })
  else if (b.id === 'view') act(async () => { await capture('setup'); await refresh(); paintSetup() })
  else if (b.id === 'begin2') act(startLogging)
})
$('#setupButton').onclick = () => openSetup()
$('#startLog').onclick = () => act(startLogging)
$('#stop').onclick = () => act(async () => { await api('/capture/stop', {}); await refresh(); if (!$('#setup').hidden) paintSetup() })
$('#rack').onclick = () => act(() => api('/rack', {}))

// ------------------------------------------------ keep up with the logger
function picture() {
  const img = $('#people img')
  if (!img) return
  img.onload = img.onerror = () => setTimeout(() => { if (img.isConnected) img.src = '/api/v1/people.jpg?' + Date.now() }, 250)
  img.src = '/api/v1/people.jpg?' + Date.now()
}
function film2() {
  const at = body('live')
  if (!S?.running || document.hidden) return
  let img = at.querySelector('img')
  if (!img) { at.shown = null; at.innerHTML = '<img alt="Live picture">'; img = at.firstChild; img.ready = true; img.onload = () => { img.ready = true }; img.onerror = () => { img.ready = true } }
  if (img.ready) { img.ready = false; img.src = '/api/v1/frame.jpg?' + Date.now() }
}
let was = false
async function refresh() {
  const d = await api('/state?have=' + (M ? `${M.id}.${M.revision}` : ''))
  S = d
  if (d.match) M = d.match
  else if (!d.match_id) M = null
  show()
  if (!$('#setup').hidden && !settingUp) { if (was !== S.running) paintSetup(); else paintShirts() }
  was = S.running
}
async function loop() {
  try { await refresh() } catch { if (S) { S.running = false } tell('The logger is not answering. Is it still running?') }
  setTimeout(loop, S?.running ? 400 : 1500)
}
setInterval(film2, 180)
refresh().then(() => { if (!M || !M.shots.length && S.phase !== 'playing') return openSetup(true) }).catch(e => tell(asked = e.message)).finally(loop)
