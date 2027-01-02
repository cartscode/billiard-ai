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
  if (r.status === 409 && d.review && !data.sure) {
    if (await agree(d.review)) return api(path, { ...data, sure: true }, method)
    throw Error('Nothing was changed.')
  }
  if (!r.ok) throw Error(d.error || 'The logger did not answer')
  return d
}
/** A correction that moves later shots to another rack is shown first. */
function agree(r) {
  const at = $('#agree'), list = n => n.length > 6 ? `${n.slice(0, 6).join(', ')} and ${n.length - 6} more` : n.join(', ')
  at.innerHTML = `<div class="stack"><h2 id="agreeTitle">This changes later racks</h2><p>Match shots ${list(r.moved)} move to another rack.</p>
    <p>Score: ${r.score_before.join(' – ')} becomes <b>${r.score_after.join(' – ')}</b>. Racks: ${r.racks_before} becomes ${r.racks_after}.</p>
    <div class="row"><button class="main" value="yes">Change it</button><button value="no" autofocus>Leave it</button></div></div>`
  return new Promise(done => {
    at.returnValue = ''
    at.onclick = e => { const b = e.target.closest('button'); if (b) at.close(b.value) }
    at.onclose = () => done(at.returnValue === 'yes')
    at.showModal()
  })
}
function tell(text) { $('#problem').textContent = text || ''; $('#problem').hidden = !text }
/** Run one action of the operator: no double clicks, and a refusal is shown in words. */
async function act(work) {
  if (busy) return
  busy = true
  try { asked = ''; await work(); await refresh() } catch (e) { asked = e.message; tell(asked) } finally { busy = false }
}

// ------------------------------------------------ movable, resizable sections
const CARDS = { live: 'Live view', score: 'Score', check: 'To check', log: 'Shot log', stats: 'Statistics', replay: 'Replay', seen: 'Recognition details' }
const START = { live: [0, 0, 7, 9], score: [7, 0, 5, 6], check: [7, 6, 5, 5], log: [0, 9, 7, 9], stats: [7, 11, 5, 5], replay: [7, 16, 5, 7], seen: [0, 18, 7, 10] }
const COLS = 12, ROW = 48, GAP = 12
let layout = structuredClone(START), hidden = ['seen']
try {
  const kept = JSON.parse(localStorage.shotlogLayout)
  for (const k in START) if (kept.at[k]?.length === 4 && kept.at[k].every(Number.isInteger)) layout[k] = kept.at[k]
  hidden = [...kept.hidden.filter(k => k in START), ...Object.keys(START).filter(k => !kept.at[k] && k === 'seen')]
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
$('#sectionList').addEventListener('click', e => { if (e.target.id === 'resetLayout') { layout = structuredClone(START); hidden = ['seen']; menu(); place(); keep() } })
new ResizeObserver(place).observe($('#grid'))
menu(); place()
const body = id => box(id).querySelector('.body'), extra = id => box(id).querySelector('.extra')
const autoButton = document.createElement('button')
autoButton.title = 'Decide movements, players and clear rack scores for this match while this tab stays open'
extra('check').after(autoButton)
let autoMatch = null
function setAuto(match) {
  autoMatch = match
  autoButton.textContent = match ? 'Auto-decide: On' : 'Auto-decide: Off'
  autoButton.setAttribute('aria-pressed', String(!!match))
}
setAuto(null)
autoButton.onclick = () => setAuto(autoMatch ? null : M?.id)

async function autoDecide() {
  if (!autoMatch || busy || autoMatch !== M?.id || document.querySelector('dialog[open]')) return
  const movement = M.movements?.[0]
  const available = s => s.id !== S.awaiting_pickup && !s.identity_conflict && !Object.keys(s.falls || {}).length && !(s.id === S.watching?.shot && S.watching.left > 0)
  const shot = M.shots.find(s => s.check.length && !s.ends_rack && available(s) && (s.safety_review || s.player != null || s.suggested != null))
  const win = M.shots.find(s => s.can_score && available(s))
  if (!movement && !shot && !win) return
  const match = M
  busy = true
  try {
    if (movement) {
      const {facts, paths} = await api('/shots/' + movement.id)
      if (autoMatch !== match.id || match !== M) return
      const rolling = (paths.cue_ball?.length || 0) >= 3
      const strike = facts.cue_stroke || facts.first || (rolling && !facts.pickup && !facts.hand &&
        (facts.rails || facts.posture || facts.aim >= 0.3))
      if (strike) await api('/movements/' + movement.id, {decision: 'valid'})
      // Keep machine guesses out of the operator-confirmed placement training set.
      else await api('/shots/' + movement.id, {deleted: true}, 'PATCH')
    } else if (!shot && win) {
      await api('/matches/' + match.id + '/rack', {action:'auto_score', shot:win.id})
    } else if (shot.safety_review) {
      await api('/shots/' + shot.id + '/safety', {result: shot.safety.score >= 45 ? 'safety' : 'miss', automatic: true})
    } else {
      const decision = shot.player == null ? {player: shot.suggested} : {checked: true}
      await api('/shots/' + shot.id, {...decision, automatic:true}, 'PATCH')
    }
    await refresh()
  } catch (e) {
    setAuto(null)
    throw e
  } finally { busy = false }
}
/** Only touch the page when something changed, so clicks and typing are never interrupted. */
function draw(where, html) { if (where.shown !== html) { where.shown = html; where.innerHTML = html; return true } }

// ------------------------------------------------ dashboard
const many = n => n === 1 ? '1 shot' : `${n} shots`
const sure = s => s.source !== 'camera' ? '' : s.score >= 0.8 ? 'high' : s.score >= 0.6 ? 'medium' : s.score > 0 ? 'low' : ''
const team = k => M.players.filter((_, i) => i % 2 === k).map(p => p.name).join(' and ')
const RACK_STAGE = { playing: 'Playing', end_candidate: 'Did the rack end?', rack_closed: 'Rack closed', waiting_for_setup: 'Waiting for the balls to be racked', ready_for_break: 'Ready for the break', match_complete: 'Match complete' }
let rackView = 'current'
const rackNow = () => M.rack - (S.stage === 'end_candidate' && M.rack > 1)  // the rack in question stays in view until it is confirmed
/** What waits for the operator before a rack counts. The oldest one comes first. */
function rackCard() {
  const open = M.racks.filter(r => r.state === 'candidate'), r = open[0]
  if (r) {
    const s = M.shots.find(x => x.id === r.last), nine = s.pots.some(p => p.ball === 9), sides = r.suggested_winner === 1 ? [1, 0] : [0, 1]
    return `<div class="stack ask" data-rack-shot="${r.last}"><p><b>${nine ? `The 9 went down in rack ${r.rack}.` : `Rack ${r.rack} ended, but its last ball was not seen.`} Who won?</b>${open.length > 1 ? ` <span class="soft">${open.length - 1} more waiting</span>` : ''}</p>
      <div class="row">${sides.map(k => `<button ${r.suggested_winner === k ? 'class="main"' : ''} data-win="${k}">${esc(team(k))}</button>`).join('')}<button data-reject>${nine ? 'The 9 is not down' : 'The rack goes on'}</button><button data-edit="${r.last}">Correct the shot</button></div></div>`
  }
  if (S.missed) return `<div class="stack ask" data-rack-shot="${M.shots.at(-1)?.id}"><p><b>${S.missed.kind === 'empty' ? 'The table looks empty, but this rack is still open.' : 'The balls were racked again.'} Did rack ${M.rack} end?</b></p>
      <div class="row">${[0, 1].map(k => `<button data-win="${k}">${esc(team(k))} won</button>`).join('')}<button data-dismiss>No, it goes on</button></div></div>`
  return ''
}
const RESULT = { pot: 'Pot', miss: 'Miss', safety: 'Safety', foul: 'Foul' }

function shooterLabel(s) {
  if (s.name) return esc(s.name)
  if (!s.estimate_reason) return '<span class="warn">Unknown</span>'
  return `<span class="warn">Likely ${esc(M.players[s.suggested].name)}</span> <small>${esc(s.estimate_reason)}</small>`
}

const detectionBar = document.createElement('div')
detectionBar.className = 'row'
detectionBar.style.padding = '6px'
detectionBar.hidden = true
body('live').before(detectionBar)
const safetyBar = document.createElement('div')
safetyBar.className = 'row'
safetyBar.style.padding = '4px 8px'
body('live').before(safetyBar)
function safetySummary(a) {
  if (!a) return ''
  return `Target ${a.low} · ${a.access}${a.blockers.length ? ' by ' + a.blockers.join(', ') : ''} · ${a.distance}% of table length · ${a.routes.length}/6 pots · Safety ${a.score}/100${a.adjustment ? ' (learned ' + (a.adjustment > 0 ? '+' : '') + a.adjustment + ')' : ''}`
}
function safetyActions(s) {
  if (S.overlays?.auto_safety == null || s.break || s.ends_rack || !['miss','safety'].includes(s.result)) return ''
  return `<button data-safety="${s.id}" data-label="safety">Mark safety</button> <button data-safety="${s.id}" data-label="miss">Mark miss</button>`
}
function showDetection() {
  safetyBar.hidden = !M || S.overlays?.auto_safety == null
  if (!safetyBar.hidden) {
    const latest = M.shots.at(-1)
    draw(safetyBar, [['auto_safety','Auto safety'],['shooting_lines','Shooting lines']].map(([key,label]) =>
      `<button data-safety-option="${key}" aria-pressed="${S.overlays[key]}">${label}: ${S.overlays[key] ? 'On' : 'Off'}</button>`).join('') +
      (latest?.safety?.score > 30 && !S.current ? `<small>Shot ${latest.n} · ${safetySummary(latest.safety)}</small>` : ''))
  }
  const d = S.detection
  detectionBar.hidden = !d || !S.running || S.phase !== 'playing'
  if (detectionBar.hidden) return
  const modes = {auto: 'Auto', hand: 'Ball in hand', rack: 'Racking', ready: 'Ready to shoot'}
  const state = d.mode === 'hand' || d.mode === 'rack' ? 'Paused · ' + modes[d.mode]
    : d.mode === 'ready' ? 'Next shot armed' : S.current ? 'Checking stroke'
    : d.hand ? 'Ball in hand · checking placement' : d.rack ? 'Waiting for break' : 'Watching for a shot'
  draw(detectionBar, `<b role="status">${state}</b>` + Object.entries(modes).map(([mode, text]) =>
    `<button data-mode="${mode}" aria-pressed="${d.mode === mode}" ${d.mode === mode ? 'disabled' : ''}>${text}</button>`).join(''))
}
function show() {
  showDetection()
  const live = S.running
  $('#status').textContent = !M ? 'Choose the players to begin.' : !live ? `${S.status}. ${M.players.map(p => p.name).join(' · ')}`
    : S.phase === 'setup' ? 'Showing the picture. Nothing is logged yet.'
    : S.phase === 'break' || S.phase === 'preparing' ? 'Waiting for the next rack. Shots are not logged until the balls are racked.'
    : S.phase === 'final' ? `${team(M.winner)} won the match.` : `Logging · ${clock(S.seconds)}${S.metrics.slow ? ' · this computer is too slow, some shots may be missed' : ''}`
  $('#status').className = S.metrics.slow && live || S.phase === 'break' ? 'warn' : ''
  $('#rack').hidden = !(live && ['break', 'preparing'].includes(S.phase))
  $('#unrack').hidden = !(live && S.phase === 'playing' && S.stage === 'ready_for_break' && M.rack > 1)
  $('#stop').hidden = !live
  $('#startLog').hidden = !(live && S.phase === 'setup')
  tell(asked || S.problem)
  const now = S.current
  extra('live').textContent = !live ? '' : now ? `Shot in progress: ${now.player != null ? M.players[now.player].name : M.next != null ? 'likely ' + M.players[M.next].name + ' by turn order' : 'player unclear'}` : S.practice && S.sources[0] === 'practice' ? 'Practice table' : ''
  if (live && S.watching) {
    const w = S.watching
    extra('live').textContent = 'Pocket watch · ' + w.balls.map(n => n || 'Cue').join(', ') + (w.left ? ' · ' + w.left.toFixed(1) + 's' : ' · late falls need review')
  }
  if (!live && !body('live').querySelector('img')) draw(body('live'), '<p class="soft">No picture. Open Setup and choose a source.</p>')
  if (!M) { for (const k of ['score', 'check', 'log', 'stats', 'replay', 'seen']) draw(body(k), '<p class="soft">Starts with the match.</p>'); return }

  const down = [1, 2, 3, 4, 5, 6, 7, 8, 9].filter(n => !M.remaining.includes(n)), next = M.next == null ? '' : M.players[M.next].name
  draw(body('score'), `${rackCard()}<div class="score">${[0, 1].map(k => `<div class="${M.next != null && M.next % 2 === k ? 'next' : ''}"><span>${esc(team(k))}</span><b>${M.score[k]}</b></div>`).join(`<div class="soft">Rack ${rackNow()}<br>Race to ${M.race}</div>`)}</div>
    <p id="stage" style="text-align:center" class="soft">${RACK_STAGE[S.stage] || ''} · ${many(M.racks[rackNow() - 1].shots)} in this rack</p>
    <div class="balls" style="justify-content:center;margin:10px 0" aria-label="Balls on the table: ${M.remaining.join(', ')}">${[1, 2, 3, 4, 5, 6, 7, 8, 9].map(n => ball(n, down.includes(n))).join('')}</div>
    <p class="soft" style="text-align:center">${M.winner != null ? `${esc(team(M.winner))} won` : next ? `Expected next: ${esc(next)}` : 'Next player not known yet'}</p>
    `)

  const open = M.shots.filter(s => s.check.length), first = open[0]
  const movements = M.movements || [], movement = movements[0]
  const waiting = open.length + movements.length
  extra('check').textContent = waiting ? `${waiting} waiting` : ''
  const motionCard = movement ? `<div class="stack ask">
    <b>Possible ball placement · ${clock(movement.time)}</b>
    <span>${esc(movement.reason)} ${movement.player != null ? 'Camera suggests ' + esc(M.players[movement.player].name) + '.' : ''}</span>
    <span class="soft">Pending review · No change to the turn or statistics.</span>
    <div class="row"><button data-placement="${movement.id}">Ball placement</button>
    <button data-valid="${movement.id}">Valid shot</button><button data-motion="${movement.id}">Replay</button></div>
    </div>` : ''
  draw(body('check'), motionCard + (!first ? `${movement ? '' : '<p class="soft">Nothing to check.</p>'}${S.notes.length ? `<p class="soft">${S.notes.slice(-3).map(n => `${clock(n.time)} ${esc(n.text)}`).join('<br>')}</p>` : ''}`
    : `<div class="stack" data-shot="${first.id}"><p><b>Shot ${first.n}</b> · ${clock(first.time)} · ${shooterLabel(first)} · ${first.safety_review ? 'Possible safety' : RESULT[first.result]} ${first.pots.map(p => ball(p.ball)).join(' ')}</p>
      ${Object.keys(first.falls || {}).map(n => `<div class="row"><strong>${+n || 'Cue ball'}</strong><button data-fall="${n}" data-decision="count">${+n ? 'Count pot' : 'Count scratch'}</button><button data-fall="${n}" data-decision="leave">Keep result</button></div>`).join('')}
      <p class="warn">${first.check.map(esc).join('<br>')}</p>
      ${first.safety_review ? `<small>${safetySummary(first.safety)}</small><div class="row">${safetyActions(first)}</div>` : ''}
      ${first.player == null || first.identity_conflict ? `<div class="row">${order(first).map(i => `<button data-name="${i}">${esc(M.players[i].name)}${first.expected === i ? ' <span class="soft">by turn</span>' : first.suggested === i ? ' <span class="soft">suggested</span>' : ''}</button>`).join('')}<button data-unknown>I don't know</button></div>` : first.safety_review || Object.keys(first.falls || {}).length ? '' : '<div class="row"><button class="main" data-ok>This is right</button></div>'}
      ${first.can_learn && (first.player == null || first.identity_conflict) ? `<label class="inline"><input type="checkbox" data-teach-shot ${S.shirts.mode && S.shirts.mode !== "manual" ? "checked" : ""}> Learn this shirt when I choose a player</label>` : ''}
      <div class="row"><button data-edit="${first.id}">Correct it</button>${first.clip || first.has_path ? `<button data-replay="${first.id}">See the shot</button>` : ''}</div>
      ${first.player == null && first.who.lean != null ? `<p class="soft">The camera leans to ${esc(M.players[first.who.lean].name)}, but that is not certain.</p>` : ''}</div>`))

  const last = M.shots.at(-1)?.id ?? 0
  const now2 = rackNow()
  const pick = rackView === 'all' ? null : rackView === 'current' ? now2 : rackView === 'previous' ? now2 - 1 : +rackView
  const listed = M.shots.filter(s => pick == null || s.rack === pick)
  extra('log').textContent = pick == null ? many(listed.length) : `Rack ${pick} · ${many(listed.length)}`
  const rows = [...listed].reverse().map(s => `<tr class="${s.check.length ? 'ask' : ''}${s.id > newest && newest ? ' new' : ''}"><td class="n">${String(s.rack_shot).padStart(2, '0')}</td>${pick == null ? `<td class="n">${s.rack}</td>` : ''}<td class="n soft">${s.n}</td><td class="n">${clock(s.time)}</td>
    <td>${shooterLabel(s)}</td><td>${s.break ? 'Break · ' : ''}${s.ends_rack ? 'Rack end · ' : ''}${s.foul ? esc(s.foul) : s.safety_review ? 'Possible safety' : RESULT[s.result]}${s.safety?.score > 30 ? `<br><small title="${safetySummary(s.safety)}">Safety ${s.safety.score}/100</small>` : ''}</td>
    <td>${s.pots.map(p => `<span title="${esc(POCKET[p.pocket] || 'pocket not known')}">${ball(p.ball)}</span>`).join(' ') || '–'}</td><td class="n">${s.thinking ? s.thinking.toFixed(0) + ' s' : '–'}</td>
    <td>${s.by !== 'camera' ? 'Operator' : s.who?.code === 'turn' ? 'Turn order' : s.who?.code === 'remembered' ? 'Remembered' : 'Camera' + (sure(s) ? ', ' + sure(s) : '')}</td>
    <td>${s.clip || s.has_path ? `<button data-replay="${s.id}" aria-label="See shot ${s.n}">See</button> ` : ''}<button data-edit="${s.id}" aria-label="Correct shot ${s.n}">Correct</button>
    ${safetyActions(s)} ${S.detection && s.source === 'camera' ? `<button data-false="${s.id}" aria-label="Mark shot ${s.n} as false">False shot</button>` : ''}</td></tr>`).join('')
  draw(body('log'), `<div id="logBox"><div class="row" style="margin-bottom:10px"><button data-add>Add a shot</button><button data-undo>Undo last change</button>
    ${M.movements && S.detection?.examples ? `<button data-reset-examples="yes">Reset placement examples (${S.detection.examples})</button>` : ''}
      <label class="inline">Show<select id="rackView">${option('current', `This rack (${now2})`, rackView)}${now2 > 1 ? option('previous', `Previous rack (${now2 - 1})`, rackView) : ''}${option('all', 'All racks', rackView)}${M.racks.slice(0, -1).map(r => option(r.rack, `Rack ${r.rack}`, rackView)).join('')}</select></label>
      <span class="soft">Save: ${[['shots.xlsx', 'Excel'], ['shots.csv', 'CSV'], ['export.json', 'JSON']].map(([f, n]) => `<a href="/api/v1/matches/${M.id}/${f}" download>${n}</a>`).join(' · ')}</span></div>
    ${rows ? `<table><thead><tr><th class="n">Shot${pick == null ? '<th class="n">Rack' : ''}<th class="n" title="Number in the whole match">Match<th class="n">Time<th>Player<th>Result<th>Balls<th class="n">Before<th>Seen by<th><span class="soft"></span></thead><tbody>${rows}</tbody></table>` : `<p class="soft">${pick == null ? 'No shots yet.' : pick === M.rack && M.rack > 1 ? `No shots in rack ${pick} yet. The earlier racks are kept: choose them under Show.` : 'No shots in this rack yet.'}</p>`}</div>`)
  newest = Math.max(newest, last)

  extra('stats').textContent = M.unknown_shots ? `Without a player, not counted: ${many(M.unknown_shots)}` : ''
  draw(body('stats'), `<table><thead><tr><th>Player<th class="n">Shots<th class="n">Balls<th class="n">Misses<th class="n">Safeties<th class="n">Fouls<th class="n" title="Shots with a pot, out of pots and misses">Pot %<th class="n">Best run<th class="n" title="Average seconds before a shot">Pace</thead><tbody>
    ${M.stats.map(p => `<tr><td>${esc(p.name)}</td><td class="n">${p.shots}</td><td class="n">${p.balls}</td><td class="n">${p.misses}</td><td class="n">${p.safeties}</td><td class="n">${p.fouls}</td><td class="n">${p.pot_share ?? '–'}</td><td class="n">${p.best_run}</td><td class="n">${p.average_seconds == null ? '–' : p.average_seconds + ' s'}</td></tr>`).join('')}</tbody></table>
    <p class="soft" style="margin-top:8px">Pot % counts pots and misses. Safeties and fouls are left out.</p>
    ${S.overlays?.auto_safety == null ? '' : `<h3>Safety play</h3><table><thead><tr><th>Player<th>Attempts<th>Successful<th>Failed<th>Success %<th>Escapes<th>Forced fouls<th>Re-safeties</tr></thead><tbody>
    ${M.stats.map(p => `<tr><td>${esc(p.name)}</td>${[p.safeties,p.successful_safeties,p.failed_safeties,p.safety_success_pct,p.safety_escapes,p.forced_fouls,p.re_safeties].map(v => `<td class="n">${v ?? '–'}</td>`).join('')}</tr>`).join('')}</tbody></table>
    <small>Success requires a leave score of 60 or more. Unmeasured attempts are excluded from this percentage.</small>`}`)
  if (!hidden.includes('seen')) seenCard()
  if (!body('replay').querySelector('#replayBox')) draw(body('replay'), '<p class="soft">Choose See next to a shot.</p>')
}
/** Every step from the camera to a name, so the first one that fails is visible. */
const LAYOUT = { overhead: 'One camera above the table', two: 'Table camera and player camera', switched: 'One program that switches views' }
const LAYERS = { players: 'People', balls: 'Balls', pockets: 'Pockets', paths: 'Ball paths', confidence: 'Detector scores' }
function seenCard() {
  const d = S.diagnostics, n = d.stages, m = S.metrics, name = i => i == null ? 'not known' : esc(M.players[S.shirts.group.indexOf(i)]?.name)
  const s = [...M.shots].reverse().find(x => x.who.looks != null)
  const step = (k, v, bad) => `<tr><td>${k}</td><td class="n ${bad ? 'warn' : ''}">${v ?? 0}</td></tr>`
  draw(body('seen'), `<div class="stack">${d.advice ? `<p class="warn">${esc(d.advice)}</p>` : ''}
    <p class="soft">${LAYOUT[d.layout]}${m.fps ? ` · ${m.fps} pictures/s of ${m.target} wanted · ${m.view === 'fixed' ? 'fixed view' : esc(m.view)} · ${esc(m.device)}` : ''}${d.player_model === 'approved' ? ' · your approved player model' : ''}</p>
    <div class="row">${Object.entries(LAYERS).map(([k, t]) => `<label class="inline"><input type="checkbox" data-layer="${k}" ${S.overlays[k] ? 'checked' : ''}>${t}</label>`).join('')}</div>
    <table><tbody>${step('Pictures checked for people', n.looks, !n.looks)}${step('Boxes found', n.found, n.looks && !n.found)}${step('People kept', n.people, n.found && !n.people)}${step('Shirt recognised', n.shirt_known, n.people && !n.shirt_known)}${step('Seen aiming', n.aiming)}${Object.entries(d.rejects).map(([k, v]) => step('Left out: ' + k, v)).join('')}${Object.entries(d.crops).map(([k, v]) => step('Shirt not readable: ' + k, v)).join('')}</tbody></table>
    ${S.people.length || S.rejected.length ? `<table><thead><tr><th>Person<th>Player<th class="n" title="Not a probability">Shirt score<th class="n">Looks<th>Now</thead><tbody>${S.people.map(p => `<tr><td>#${p.track}</td><td>${name(p.shirt)}</td><td class="n">${p.score.toFixed(2)}</td><td class="n">${p.samples}</td><td>${p.aiming ? 'aiming' : p.crop || 'in view'}</td></tr>`).join('')}${S.rejected.map(p => `<tr class="soft"><td>–</td><td>left out</td><td></td><td></td><td>${esc(p.why)}</td></tr>`).join('')}</tbody></table>` : ''}
    ${s ? `<h3>Last shot (${s.n})</h3><p>${s.who.code ? esc(s.who.why) : `${esc(s.name || 'Team known')}: evidence score ${s.score}`}<br><span class="soft">${s.who.looks} pictures${s.who.line ? ', stood behind the cue ball' : ''}${s.expected != null ? `. By turn order: ${esc(M.players[s.expected].name)}` : ''}${Object.keys(s.who.shares).length ? '. Evidence: ' + Object.entries(s.who.shares).map(([k, v]) => `${name(+k)} ${Math.round(100 * v)}%`).join(', ') : ''}</span></p>
      ${s.who.timeline?.length ? `<svg viewBox="0 0 300 ${14 * new Set(s.who.timeline.map(q => q[1])).size + 14}" role="img" aria-label="Evidence in the seconds before the shot">${[...new Set(s.who.timeline.map(q => q[1]))].map((k, y) => `<text x="0" y="${14 * y + 10}" fill="#a5b8c4" font-size="9">${name(k)}</text>` + s.who.timeline.filter(q => q[1] === k).map(q => `<rect x="${(270 + q[0] * 65).toFixed(0)}" y="${14 * y + 2}" width="5" height="10" fill="#37d3b0" opacity="${Math.max(0.12, q[2])}"/>`).join('')).join('')}<line x1="270" x2="270" y1="0" y2="100" stroke="#ffc46b"/></svg><p class="soft">Each bar is one picture. The line is the start of the shot.</p>` : ''}` : ''}</div>`)
}
$('#grid').addEventListener('change', e => {
  if (e.target.id === 'rackView') { rackView = e.target.value; show() }
  else if (e.target.dataset.layer) act(() => api('/overlays', { [e.target.dataset.layer]: e.target.checked }))
})
const order = s => M.players.map((_, i) => i).filter(i => s.identity_conflict || s.team == null || i % 2 === s.team).sort((a, b) => (b === s.suggested) - (a === s.suggested))

$('#grid').addEventListener('click', e => {
  const b = e.target.closest('button')
  if (!b) return
  const waiting = b.closest('[data-shot]')?.dataset.shot, end = +b.closest('[data-rack-shot]')?.dataset.rackShot
  if (b.dataset.safetyOption) act(() => api('/overlays', {[b.dataset.safetyOption]: !S.overlays[b.dataset.safetyOption]}))
  else if (b.dataset.safety) act(() => api('/shots/' + b.dataset.safety + '/safety', {result:b.dataset.label}))
  else if (b.dataset.motion) replay({...M.movements.find(m => m.id === +b.dataset.motion), n: 'under review'})
  else if (b.dataset.placement || b.dataset.valid) act(() => api('/movements/' + (b.dataset.placement || b.dataset.valid), {decision: b.dataset.valid ? 'valid' : 'placement'}))
  else if (b.dataset.resetExamples) {
    if (confirm('Reset learned placement patterns across all matches in this logger? Match logs will be preserved.')) act(() => api('/placement/reset', {confirm:true}))
  }
  else if (b.dataset.mode) act(() => api('/detection', {mode: b.dataset.mode}))
  else if (b.dataset.false) {
    const shot = M.shots.find(s => s.id === +b.dataset.false)
    if (shot && confirm(`Remove shot ${shot.n} from the log and learn its motion across matches? Undo last change reverses both.`))
      act(() => api('/shots/' + shot.id + '/false', {}))
  }
  else if (b.dataset.fall) act(() => api('/shots/' + waiting + '/fall', {ball:+b.dataset.fall, decision:b.dataset.decision}))
  else if (b.dataset.name) {
    const teach = b.closest('[data-shot]').querySelector('[data-teach-shot]')?.checked
    act(async () => {
      await api('/shots/' + waiting, { player: +b.dataset.name }, 'PATCH')
      if (teach) await api('/shots/' + waiting + '/learn', {})
    })
  }
  else if (b.dataset.win) act(() => api(`/matches/${M.id}/rack`, { action: 'close', winner: +b.dataset.win, shot: end }))
  else if ('reject' in b.dataset) act(() => api(`/matches/${M.id}/rack`, { action: 'reject', shot: end }))
  else if ('dismiss' in b.dataset) act(() => api('/rack', { action: 'dismiss' }))
  else if ('unknown' in b.dataset) act(() => api('/shots/' + waiting, {player:null,checked:true}, 'PATCH'))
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
  const d = s ? { player: s.player, pots: s.pots.map(p => ({ ...p })), foul: s.foul, result: s.result === 'safety' ? 'safety' : 'miss', note: s.note, rack_end: s.rack_end } : { player: M.next, pots: [], foul: null, result: null, note: '', rack_end: null }
  const at = s ? null : M.shots.at(-1)?.id
  let after = at
  const box = $('#editor')
  const correction = () => {
    const patch = { ...d, checked: true }
    // An unrelated edit must not turn a prediction into a training example.
    if (d.result === (s.result === 'safety' ? 'safety' : 'miss') && !s.safety_review) delete patch.result
    return patch
  }
  const learnCorrection = () => s?.can_learn && d.player != null && d.player !== s.player && S.shirts.mode && S.shirts.mode !== 'manual'
  const paint = () => {
    box.innerHTML = `<div class="stack"><h2 id="editorTitle">${s ? `Correct shot ${s.rack_shot} of rack ${s.rack}` : 'Add a shot'}</h2>
      ${s ? '' : `<label>After<select id="after">${[...M.shots].reverse().map(x => `<option value="${x.id}" ${x.id === after ? 'selected' : ''}>Shot ${x.n} · ${esc(x.name || 'Unknown')} · ${RESULT[x.result]}</option>`).join('') || '<option value="">First shot</option>'}</select></label>`}
      <div class="stack"><h3>Player</h3><div class="row">${M.players.map((p, i) => `<button data-player="${i}" aria-pressed="${d.player === i}">${esc(p.name)}</button>`).join('')}<button data-player="" aria-pressed="${d.player == null}">Unknown</button></div></div>
      <div class="stack"><h3>Balls potted</h3><div class="balls">${[1, 2, 3, 4, 5, 6, 7, 8, 9].map(n => `<button data-ball="${n}" aria-label="Ball ${n}" aria-pressed="${d.pots.some(p => p.ball === n)}">${n}</button>`).join('')}</div>
      ${d.pots.map((p, i) => `<div class="pocketRow">${ball(p.ball)}<select data-pocket="${i}" aria-label="Pocket of the ${p.ball}"><option value="">Pocket not known</option>${S.pockets.map(k => `<option value="${k}" ${k === p.pocket ? 'selected' : ''}>${POCKET[k]}</option>`).join('')}</select></div>`).join('')}</div>
      <div class="pair"><label>Foul<select id="foul"><option value="">No foul</option>${S.fouls.map(f => `<option ${f === d.foul ? 'selected' : ''}>${f}</option>`).join('')}</select></label>
      <label>When nothing drops<select id="result"><option value="miss">Miss</option><option value="safety" ${d.result === 'safety' ? 'selected' : ''}>Safety</option></select></label></div>
      <label>This shot ended the rack<select id="end">${option('', 'Only if the 9 went down', '')}${[0, 1].map(k => option(k, `Yes, ${team(k)} won`, d.rack_end?.winner)).join('')}${option('?', 'Yes, winner not known', d.rack_end && d.rack_end.winner == null ? '?' : '')}</select></label>
      <label>Note<input id="note" maxlength="300" value="${esc(d.note)}"></label><p id="editProblem" class="bad" role="alert"></p>
      <div class="row"><button class="main" id="save">${learnCorrection() ? 'Save and learn this shirt' : 'Save'}</button><button id="cancel">Cancel</button>${s ? '<button id="remove" style="margin-left:auto">Remove shot</button>' : ''}${s?.can_learn && d.player != null ? (learnCorrection() ? '<button id="saveOnly">Save only</button>' : '<button id="learn">Save and learn this shirt</button>') : ''}</div></div>`
  }
  const read = () => { d.foul = $('#foul').value || null; d.result = $('#result').value || null; d.note = $('#note').value; d.rack_end = { '': null, '?': { winner: null } }[$('#end').value] ?? ($('#end').value === '' ? null : { winner: +$('#end').value }); if ($('#after')) after = +$('#after').value || null }
  const send = async work => { try { await work(); box.close(); await refresh() } catch (e) { $('#editProblem').textContent = e.message } }
  box.onclick = e => {
    const b = e.target.closest('button')
    if (!b) return
    read()
    if ('player' in b.dataset) d.player = b.dataset.player === '' ? null : +b.dataset.player
    else if (b.dataset.ball) { const n = +b.dataset.ball; if (n === 9 && d.pots.some(p => p.ball === 9)) d.rack_end = null; d.pots = d.pots.some(p => p.ball === n) ? d.pots.filter(p => p.ball !== n) : [...d.pots, { ball: n, pocket: null }].sort((x, y) => x.ball - y.ball) }
    else if (b.id === 'cancel') return box.close()
    else if (b.id === 'remove') return send(() => api('/shots/' + s.id, { deleted: true }, 'PATCH'))
    else if (b.id === 'learn' || b.id === 'save' && learnCorrection()) return send(async () => {
      await api('/shots/' + s.id, correction(), 'PATCH')
      await api(`/shots/${s.id}/learn`, {})
    })
    else if (b.id === 'save' || b.id === 'saveOnly') return send(() => s ? api('/shots/' + s.id, correction(), 'PATCH') : api(`/matches/${M.id}/shots`, { ...d, ...(after && { after }) }))
    const again = b.dataset.ball ? `[data-ball="${b.dataset.ball}"]` : `[data-player="${b.dataset.player}"]`
    paint(); box.querySelector(again).focus()
  }
  box.onchange = e => { if (e.target.dataset.pocket) d.pots[+e.target.dataset.pocket].pocket = e.target.value || null }
  paint(); box.showModal()
}

// ------------------------------------------------ setup
const form = { doubles: false, players: [{}, {}, {}, {}], race: 5, order: 'turns', breaks: 'winner', first: '', live: false, layout: 'overhead', table: '', people: '', transitions: 'confirm', joined: '', start: 0, replay: true, fast: false, model: 'best' }
let known = [], sources = [], settingUp = true
async function openSetup(on = $('#setup').hidden) {
  $('#setup').hidden = !on; $('#setupButton').setAttribute('aria-expanded', on)
  if (!on) return
  const [p, s] = await Promise.all([api('/players'), sources.length ? sources : api('/sources')])
  known = p.players; sources = s
  for (const player of M?.players || []) {
    const saved = known.find(x => player.id ? x.id === player.id : x.name === player.name)
    if (saved) Object.assign(saved, player)
    else known.push(player)
  }
  form.table ||= sources[0]?.id ?? ''
  if (p.problem) tell(asked = p.problem)
  settingUp = !M; paintSetup()
}
const option = (v, text, now) => `<option value="${esc(v)}" ${String(v) === String(now) ? 'selected' : ''}>${esc(text)}</option>`
function paintSetup() {
  const seats = form.doubles ? 4 : 2
  const seat = i => `<div class="player"><label>${form.doubles ? `Team ${i % 2 + 1}, player ${i > 1 ? 2 : 1}` : `Player ${i + 1}`}<input data-seat="${i}" data-k="name" list="known" maxlength="60" value="${esc(form.players[i].name)}" autocomplete="off"></label>
    <label>Primary color<input data-seat="${i}" data-k="shirt" list="colours" maxlength="30" value="${esc(form.players[i].shirt)}" autocomplete="off"></label>
    <label>Secondary color<input data-seat="${i}" data-k="secondary" list="colours" maxlength="30" placeholder="Optional" value="${esc(form.players[i].secondary)}" autocomplete="off"></label></div>`
  const match = settingUp ? `<fieldset><legend>1. Players</legend><datalist id="known">${known.map(p => `<option value="${esc(p.name)}">${esc(p.nickname || p.id)}</option>`).join('')}</datalist><datalist id="colours">${COLOURS.map(c => `<option>${c}</option>`).join('')}</datalist>
      <div class="row"><button data-mode="0" aria-pressed="${!form.doubles}">Singles</button><button data-mode="1" aria-pressed="${form.doubles}">Doubles</button></div>
      ${(form.doubles ? [0, 2, 1, 3] : [0, 1]).map(seat).join('')}
      <div class="pair"><label>Race to<input data-f="race" type="number" min="1" max="50" value="${form.race}"></label><label>Next break<select data-f="breaks">${option('winner', 'Winner breaks', form.breaks)}${option('loser', 'Loser breaks', form.breaks)}${option('alternate', 'Alternate', form.breaks)}</select></label></div>
      <div class="pair"><label>Breaks first<select data-f="first">${option('', 'Not known yet', form.first)}${form.players.slice(0, seats).map((p, i) => option(i, p.name || `Player ${i + 1}`, form.first)).join('')}</select></label>
      ${form.doubles ? `<label>Partners change<select data-f="order">${option('turns', 'Every turn', form.order)}${option('shots', 'Every shot', form.order)}</select></label>` : ''}</div>
      <label>When the 9 goes down<select data-f="transitions">${option('confirm', 'Ask me who won (safest)', form.transitions)}${option('auto', 'Count clear racks by itself', form.transitions)}</select></label>
      <label>Balls on the table, if the rack has already begun<input data-f="joined" placeholder="Leave empty for a new rack, or for example 4 7 9" value="${esc(form.joined)}" inputmode="numeric" autocomplete="off"></label>
      <button class="main" id="begin">Use these players</button></fieldset>`
    : `<fieldset><legend>1. Players</legend><p>${M.players.map(p => esc(p.name) + (p.shirt ? ` (${esc([p.shirt, p.secondary].filter(Boolean).join(' + '))})` : '')).join(' · ')}</p><button id="other" ${S.running ? 'disabled' : ''}>New match</button></fieldset>`
  const list = now => sources.filter(s => s.live === form.live || s.id === 'practice').map(s => option(s.id, s.name + (s.problem ? ' (no picture)' : ''), now)).join('')
  const source = settingUp ? '' : `<fieldset><legend>2. Source</legend><div class="row"><button data-live="0" aria-pressed="${!form.live}">Recording</button><button data-live="1" aria-pressed="${form.live}">Live cameras</button>${form.live ? '<button id="find">Find cameras</button>' : ''}</div>
      ${form.live && !sources.some(s => s.live) ? '<p class="soft">Find cameras opens each camera on this computer for a moment.</p>' : `${form.table === 'practice' ? '' : `<label>What the camera shows<select data-f="layout">${option('overhead', 'One camera above the table', form.layout)}${option('two', 'Table camera and a second player camera', form.layout)}${option('switched', 'One program that switches between views', form.layout)}</select></label>`}
      <label>${form.layout === 'switched' ? 'Program' : 'Table camera (from above)'}<select data-f="table">${list(form.table)}</select></label>
      ${form.table === 'practice' || form.layout !== 'two' ? '' : `<label>Player camera<select data-f="people">${option('', 'Choose', form.people)}${list(form.people)}</select></label>`}
      ${form.layout === 'overhead' && form.table !== 'practice' ? '<p class="soft">People are looked for in the whole picture. Keep some floor around the table in view, so the player at the table can be seen.</p>' : ''}
      <div class="row">${sources.filter(s => s.picture && [form.table, form.people].includes(s.id)).map(s => `<figure style="margin:0;width:48%"><img src="${s.picture}" alt="" style="width:100%;border-radius:6px"><figcaption class="soft">${esc(s.name)}</figcaption></figure>`).join('')}</div>`}
      <div class="pair">${form.live ? '' : `<label>Start at (seconds)<input data-f="start" type="number" min="0" value="${form.start}"></label>`}<label>Speed<select data-f="model">${option('best', 'Best (graphics card)', form.model)}${option('balanced', 'Balanced', form.model)}</select></label></div>
      <label style="display:flex;align-items:center;gap:8px"><input data-f="replay" type="checkbox" style="width:auto;min-height:0" ${form.replay ? 'checked' : ''}>Keep replay pictures of each shot</label>
      ${form.live ? '' : `<label style="display:flex;align-items:center;gap:8px"><input data-f="fast" type="checkbox" style="width:auto;min-height:0" ${form.fast ? 'checked' : ''}>Log the recording as fast as this computer can</label>`}
      <button class="main" id="view" ${S.running || !form.table ? 'disabled' : ''}>Show the picture</button></fieldset>
    <fieldset><legend>3. Shirts</legend>
      ${S.shirts.mode ? `<label>Recognition mode<select id="recognitionMode">${[['manual','Manual'],['semi','Semi-automatic'],['auto','Fully automatic']].map(([k,v])=>option(k,v,S.shirts.mode)).join('')}</select></label>` : ''}
      <div id="shirts"></div></fieldset>
    <fieldset><legend>4. Log</legend><p class="soft">${form.live ? 'Start when the balls are racked.' : 'A recording starts again from its start time.'}</p><button class="main" id="begin2" ${form.table ? '' : 'disabled'}>Start logging</button></fieldset>`
  $('#setup').innerHTML = match + source
  if (!settingUp) paintShirts()
}
async function inspectSamples(group, change = {}) {
  const samples = await api('/samples', {group, match:M.id, ...change})
  let panel = $('#sampleReview')
  if (!panel) {
    panel = document.createElement('dialog')
    panel.id = 'sampleReview'
    document.body.append(panel)
  }
  const swatch = ({weights, place}, index, restore) => {
    const colors = weights.map((v,i) => [v,i]).sort((a,b) => b[0]-a[0]).slice(0,3)
    const bars = colors.map(([weight,i]) => {
      const color = i >= 24 ? ['#181818','#777','#eee'][i-24] : `hsl(${i%12*30} 70% ${i<12?26:54}%)`
      return `<span style="display:inline-block;background:${color};height:14px;width:${Math.round(weight*110)}px"></span>`
    }).join('')
    return `<div class="row"><span>#${index+1} · ${esc(place)}</span>${bars}<button data-index="${index}" data-restore="${restore}">${restore?'Restore':'Isolate'}</button></div>`
  }
  panel.innerHTML = `<div class="stack"><button id="doneSamples">Done</button><h3>Shirt samples · ${esc(M.players[S.shirts.group.indexOf(group)].name)}</h3>
    <p>Colors summarize each sample. Isolated samples stay saved and are excluded from recognition.</p>
    <b>Isolated (${samples.isolated.length})</b>${samples.isolated.map((r,i)=>swatch(r,i,true)).join('')}
    <b>Active (${samples.active.length})</b>${samples.active.map((r,i)=>swatch(r,i,false)).join('')}</div>`
  panel.onclick = e => {
    if (e.target.id === 'doneSamples') return panel.close()
    if (e.target.dataset.index != null) act(() => inspectSamples(group, {index:+e.target.dataset.index, restore:e.target.dataset.restore === 'true'}))
  }
  if (!panel.open) panel.showModal()
}

function paintShirts() {
  const at = $('#shirts')
  if (!at) return
  const q = S.shirts, showing = S.running && S.phase === 'setup'
  const wearers = [...new Set(q.group)].map(g => [q.group.indexOf(g), M.players.filter((_, i) => q.group[i] === g).map(p => p.name).join(' and '), q.counts[g]])
  const help = {manual: 'Choose a box or drag over a shirt, then select the player.',
    semi: 'Confirm each player once by selecting their box and name. Keep them in view for 24 clear samples.',
    auto: 'Collecting up to 24 clear samples per player from stable color matches. Check labels and correct mistakes.'}
  const people = showing && (S.people.length && person != null || mark)
  if (draw(at, `<div class="stack">
    <p class="soft">${help[q.mode] || help.manual}</p>
    <p class="soft">Profiles are saved locally by uniform and camera layout. ${q.mode !== 'manual' ? 'Purple boxes indicate possible referees and are excluded from shots. Select a box to override.' : ''}
    ${showing ? 'Box scores show shirt evidence, not probability.' : 'Show the picture to check labels.'}</p>
    ${showing ? '<div id="people"><img alt="Player camera"><div id="boxes"></div></div>' : ''}
    ${wearers.map(([i, n, c]) => `<div class="row"><button data-teach="${i}" ${people ? '' : 'disabled'}>This is ${esc(n)}</button><span class="${c >= 5 ? '' : 'soft'}">${c >= 24 ? `Learned in ${q.places[q.group[i]]} place${q.places[q.group[i]] > 1 ? 's' : ''}` : c >= 5 ? `Usable, ${c} of 24 pictures` : `${c} of 24 pictures`}</span>${q.isolated && (c || q.isolated[q.group[i]]) ? `<button data-samples="${q.group[i]}">Samples · ${q.isolated[q.group[i]]} isolated</button>` : ''}${c ? `<button data-forget="${i}">Forget</button>` : ''}</div>`).join('')}
    <div class="row"><button data-teach="" ${people ? '' : 'disabled'}>Not a player</button><span class="${q.officials ? '' : 'soft'}">${q.officials ? `${q.officials} of 24 pictures` : 'Do this for the referee and staff'}</span></div>
    <p id="shirtTest" class="${q.ready ? '' : 'warn'}">${q.ready ? `Ready: ${Math.min(...q.right)}% of the pictures are recognised by the others.` : 'Not ready yet. You can still log, and choose the players yourself.'}</p>
    ${q.warnings.map(w => `<p class="warn">${esc(w)}</p>`).join('')}
    ${new Set(q.group).size < q.group.length ? '<p class="warn">Players in the same shirt cannot be told apart. The log shows their team, and you choose the player.</p>' : ''}
    <p class="soft">${q.method === 'taught' ? 'Using the shirts you taught.' : q.method === 'house' ? 'Using the trained lime and yellow shirts. Teaching them for this match is safer.' : 'Only colour names are used until every shirt has 5 pictures. Many shots will stay open.'}</p></div>`) && showing) picture()
  const boxes = $('#boxes')
  if (boxes) draw(boxes, S.people.map(p => { const [l, t, r, b] = p.box, [w, h] = S.size; return `<button data-track="${p.track}" aria-pressed="${p.track === person}" aria-label="Person ${p.track}" style="border-color:${p.official ? '#d18aff' : p.shirt == null ? '#ffc46b' : ['#64dc50','#50a0ff','#ffdc5a','#64c3e1'][p.shirt]};left:${100 * l / w}%;top:${100 * t / h}%;width:${100 * (r - l) / w}%;height:${100 * (b - t) / h}%"><span>${esc(p.label || '?')}${p.shirt == null ? '' : ' · ' + Math.round(100 * p.score) + '%'}</span></button>` }).join('') + (mark ? `<div id="mark" style="left:${100 * mark[0]}%;top:${100 * mark[1]}%;width:${100 * (mark[2] - mark[0])}%;height:${100 * (mark[3] - mark[1])}%"></div>` : ''))
}
/** No box around a player: drag over the shirt instead. */
let mark = null, drew = false
$('#setup').addEventListener('pointerdown', e => {
  const at = e.target.closest('#people')
  drew = false
  if (!at || e.button) return
  e.preventDefault()
  const r = at.getBoundingClientRect(), spot = f => [Math.min(1, Math.max(0, (f.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (f.clientY - r.top) / r.height))], a = spot(e)
  const move = f => { const b = spot(f); mark = [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])]; person = null; paintShirts() }
  addEventListener('pointermove', move)
  addEventListener('pointerup', () => { removeEventListener('pointermove', move); if (mark && (mark[2] - mark[0] < 0.01 || mark[3] - mark[1] < 0.01)) mark = null; drew = !!mark; paintShirts() }, { once: true })
})
const settings = () => ({ replay: form.replay ? 'on' : 'off', size: form.model === 'best' ? 'dual' : '1280' })
const capture = phase => api('/capture', { phase, live: form.live && form.table !== 'practice', ...(form.table !== 'practice' && { layout: form.layout }), sources: [form.table, ...(form.people && form.layout === 'two' && form.table !== 'practice' ? [form.people] : [])], start: form.live ? 0 : +form.start || 0, fast: phase === 'playing' && form.fast, settings: settings() })
async function startLogging() { if (S.running) await api('/capture/stop', {}); await capture('playing'); openSetup(false) }
$('#setup').addEventListener('input', e => {
  const t = e.target
  if (t.dataset.seat) {
    const p = form.players[t.dataset.seat]; p[t.dataset.k] = t.value
    if (t.dataset.k === 'name') {
      const k = known.find(k => k.name === t.value)
      p.id = k?.id
      if (k?.shirt) for (const key of ['shirt', 'secondary']) {
        p[key] = k[key] || ''
        t.closest('.player').querySelector(`[data-k="${key}"]`).value = p[key]
      }
    }
  } else if (t.dataset.f) form[t.dataset.f] = t.type === 'checkbox' ? t.checked : t.value
})
$('#setup').addEventListener('change', e => {
  if (e.target.id === 'recognitionMode') return act(() => api('/recognition', {mode: e.target.value}))
  if (['table', 'people', 'layout'].includes(e.target.dataset.f)) paintSetup() })
$('#setup').addEventListener('click', e => {
  const b = e.target.closest('button'), d = b?.dataset
  if (!b) return
  if (d.mode) { form.doubles = d.mode === '1'; paintSetup() }
  else if (d.live) { form.live = d.live === '1'; form.people = ''; form.table = sources.find(s => s.live === form.live)?.id ?? (form.live ? '' : sources[0]?.id ?? ''); paintSetup() }
  else if (d.track) { if (drew) return void (drew = false); person = +d.track; mark = null; $('#shirts').shown = ''; paintShirts() }
  else if ('teach' in d) act(async () => { const player = d.teach === '' ? null : +d.teach; await (mark ? api('/teach/region', { region: mark, player }) : api('/teach', { track: person, player })); person = mark = null })
  else if (d.samples) act(() => inspectSamples(+d.samples))
  else if (d.forget) {
    if (confirm('Forget this saved shirt for this camera layout? This also clears the current training samples.')) act(() => api('/forget', { player: +d.forget }))
  }
  else if (b.id === 'begin') act(async () => { await api('/matches', { players: form.players.slice(0, form.doubles ? 4 : 2), race: +form.race, order: form.order, breaks: form.breaks, first: form.first === '' ? null : +form.first, transitions: form.transitions, on_table: form.joined.trim() ? form.joined.split(/[^0-9]+/).filter(Boolean).map(Number) : null }); rackView = 'current'; M = null; newest = 0; await refresh(); settingUp = false; paintSetup() })
  else if (b.id === 'other') { settingUp = true; paintSetup() }
  else if (b.id === 'find') act(async () => { sources = await api('/sources?cameras=1'); form.table = sources.find(s => s.live)?.id ?? ''; if (!form.table) throw Error('No camera was found'); paintSetup() })
  else if (b.id === 'view') act(async () => { await capture('setup'); await refresh(); paintSetup() })
  else if (b.id === 'begin2') act(startLogging)
})
$('#setupButton').onclick = () => openSetup()
$('#startLog').onclick = () => act(startLogging)
$('#stop').onclick = () => act(async () => { await api('/capture/stop', {}); await refresh(); if (!$('#setup').hidden) paintSetup() })
$('#rack').onclick = () => act(() => api('/rack', {}))
$('#unrack').onclick = () => act(() => api('/rack', { action: 'not_ready' }))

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
  const d = await api('/state?have=' + (M ? `${M.id}.${M.revision}` : '')).catch(e => {
    if (e instanceof TypeError) throw Error('Cannot reach the shot logger. Retrying…')
    throw e
  })
  if (d.match && !Array.isArray(d.match.racks)) {
    throw Error('The running shot logger needs an update. Restart run_shotlog.py and reload this page.')
  }
  S = d
  if (d.match) M = d.match
  else if (!d.match_id) M = null
  if (autoMatch && autoMatch !== M?.id) setAuto(null)
  autoButton.disabled = !M
  show()
  if (!$('#setup').hidden && !settingUp) { if (was !== S.running) paintSetup(); else paintShirts() }
  was = S.running
}
async function loop() {
  try { await refresh(); await autoDecide() } catch (e) { tell(e.message) }
  setTimeout(loop, S?.running ? 400 : 1500)
}
setInterval(film2, 180)
refresh().then(() => { if (!M || !M.shots.length && S.phase !== 'playing') return openSetup(true) }).catch(e => tell(e.message)).finally(loop)
