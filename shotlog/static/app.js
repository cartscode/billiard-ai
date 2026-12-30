'use strict'
const $ = s => document.querySelector(s)
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';')
const clock = t => t == null ? '–' : `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`
const ball = (n, down) => `<span class="ball b${n}${down ? ' down' : ''}">${n}</span>`
function cameraCount(d) {
  if (!d) return ''
  const names = ids => ids.map(n => n || 'cue').join(', ')
  const checks = []
  if (d.uncertain.length) checks.push('Check 1 and 9')
  if (d.missing.length) checks.push('Out of view: ' + names(d.missing))
  if (d.extra.length) checks.push('Seen outside log: ' + names(d.extra))
  if (d.pockets !== 6) checks.push('Check table view')
  const count = d.visible.length
  return `<p id="cameraCount" class="${checks.length ? 'warn' : 'soft'}" style="text-align:center">Camera · ${count} ball${count === 1 ? '' : 's'}${d.visible.includes(0) ? ' including cue' : ' · cue unseen'} · ${d.pockets}/6 pockets${checks.length ? '<br>' + esc(checks.join(' · ')) : ''}</p>`
}
const POCKET = { top_left: 'top left', top_middle: 'top middle', top_right: 'top right', bottom_left: 'bottom left', bottom_middle: 'bottom middle', bottom_right: 'bottom right' }
const COLOURS = ['red', 'orange', 'yellow', 'lime', 'green', 'blue', 'purple', 'pink', 'black', 'gray', 'white']
let operator = ''
try { operator = localStorage.shotlogOperator || '' } catch { /* private window */ }
let S = null, M = null, chosen = null, person = null, asked = null, busy = false, newest = 0

async function api(path, data, method = 'POST') {
  const r = await fetch('/api/v1' + path, data === undefined ? {} : { method, headers: { 'Content-Type': 'application/json', 'X-Shotlog': '1', 'X-Operator': encodeURIComponent(operator) }, body: JSON.stringify(data) })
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
  at.innerHTML = `<div class="stack"><h2 id="agreeTitle">${r.moved.length ? 'This changes later racks' : 'Change it?'}</h2><p>${r.moved.length ? `Match shots ${list(r.moved)} move to another rack.` : 'No later shot moves to another rack.'}</p>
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
const CARDS = { live: 'Live view', score: 'Score', check: 'To check', log: 'Shot log', stats: 'Statistics', replay: 'Replay', seen: 'Recognition details', fixes: 'Correction log' }
const START = { live: [0, 0, 7, 9], score: [7, 0, 5, 6], check: [7, 6, 5, 5], log: [0, 9, 7, 9], stats: [7, 11, 5, 5], replay: [7, 16, 5, 7], seen: [0, 18, 7, 10], fixes: [0, 23, 12, 7] }
const COLS = 12, ROW = 48, GAP = 12
const hiddenByDefault = ['seen', 'stats']
let layout = structuredClone(START), hidden = [...hiddenByDefault]
try {
  const kept = JSON.parse(localStorage.shotlogLayout)
  for (const k in START) if (kept.at[k]?.length === 4 && kept.at[k].every(Number.isInteger)) layout[k] = kept.at[k]
  hidden = [...kept.hidden.filter(k => k in START), ...hiddenByDefault.filter(k => !kept.at[k])]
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
$('#sectionList').addEventListener('click', e => { if (e.target.id === 'resetLayout') { layout = structuredClone(START); hidden = [...hiddenByDefault]; menu(); settle(); place(); keep() } })
new ResizeObserver(place).observe($('#grid'))
menu(); settle(); place()
const body = id => box(id).querySelector('.body'), extra = id => box(id).querySelector('.extra')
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
const RESULT = { pot: 'Pot', miss: 'Miss', safety: 'Safety', foul: 'Foul', push: 'Push out' }
const STEPS = { setup: 'Setup', calibration: 'Check the picture', lag: 'Lag', confirm_breaker: 'Who breaks?', rack_preparation: 'Racking', break_armed: 'Ready for the break', playing: 'Playing', rack_review: 'Who won the rack?', complete: 'Match complete' }
function steps() {
  const lag = M?.opening.mode === 'lag'
  $('#steps').hidden = !M
  draw($('#steps'), Object.entries(STEPS).filter(([k]) => lag || !['lag', 'confirm_breaker'].includes(k)).map(([k, n]) => `<li ${k === S.step ? 'aria-current="step"' : ''}>${n}</li>`).join('') + (S.step === 'paused' ? '<li aria-current="step">Paused</li>' : ''))
}
/** The lag: the logger suggests, the operator says who won and who breaks. */
let lagWinner = null
function openingCard() {
  if (M.opening.decided || M.shots.length) return ''
  const seen = M.opening.lag, name = r => r.player == null ? `The ${r.lane ? 'second' : 'first'} ball` : esc(M.players[r.player].name)
  const told = seen ? `<p class="soft">${seen.runs.map(r => `${name(r)}: ${r.wrong.length ? esc(r.wrong.join(', ')) : `stopped ${Math.round(100 * r.rest)}% of the table from the head rail`}`).join('<br>')}${seen.best == null ? `<br>${esc(seen.why)}` : `<br>Suggestion: ${name(seen.runs[seen.best])}. ${esc(seen.why)}.`}</p>` : '<p class="soft">Lag shots are watched, but they are not shots of the match.</p>'
  return `<div class="stack ask" id="opening"><p><b>${lagWinner == null ? 'Who won the lag?' : 'Who breaks first?'}</b></p>${lagWinner == null ? told : ''}
    <div class="row">${lagWinner == null ? [0, 1].map(k => `<button ${seen?.player != null && seen.player % 2 === k ? 'class="main"' : ''} data-lag="${k}">${esc(team(k))}</button>`).join('') + '<button data-lag="skip">No lag</button>' + (seen ? '<button data-lag="again">Lag again</button>' : '')
      : M.players.map((p, i) => `<button ${i === lagWinner ? 'class="main"' : ''} data-breaker="${i}">${esc(p.name)}</button>`).join('') + '<button data-lag="back">Back</button>'}</div></div>`
}
/** Who played, and how that is known: seen, confirmed, only predicted, or open. */
const guess = s => s.predicted ? `<span class="guess" title="${esc(s.predicted.why)}">Predicted: ${esc(M.players[s.predicted.player].name)}</span>` : ''
const player = s => s.name ? esc(s.name) : s.predicted ? guess(s) : s.team != null ? `<span class="warn" title="${esc(s.who.why)}">${esc(team(s.team))}?</span>` : `<span class="warn" title="${esc(s.who.why || '')}">Unknown</span>`
const FROM = { motion: 'movement', 'shirt history': 'shirt seen earlier', combined: 'pictures and turn order', 'rules only': 'turn order only' }
let lessonSeen = null
function lessonCard() {
  const l = S.lesson
  if (!l || lessonSeen === l.shot + l.why || !M.shots.some(s => s.id === l.shot)) return ''
  const same = l.similar.filter(o => M.shots.find(s => s.id === o.id)?.confirmed == null)
  return `<div class="stack" id="lesson"><p class="soft">${esc(l.why)}.</p>${same.length ? `<p>${many(same.length)} more ${same.length === 1 ? 'shows' : 'show'} the same shirt: ${same.map(o => o.n).join(', ')}.</p>` : ''}
    <div class="row">${same.length ? `<button data-same="${same.map(o => o.id)}">Give ${same.length === 1 ? 'it' : 'them'} to ${esc(M.players[l.player].name)}</button>` : ''}${l.region ? `<button data-spot="${l.shot}">Mark the shirt in the replay</button>` : ''}<button data-seen-lesson>${same.length || l.region ? 'No, thanks' : 'OK'}</button></div></div>`
}
function leftCard() {
  const l = M.left_out[0]
  return l ? `<div class="stack ask" data-left="${l.id}"><p><b>Not logged at ${clock(l.time)}.</b> ${l.pots.length ? `Balls down: ${l.pots.map(n => ball(n)).join(' ')}` : ''}${M.left_out.length > 1 ? ` <span class="soft">${M.left_out.length - 1} more</span>` : ''}</p><p class="soft">${esc(l.reason)}.</p>
    <div class="row"><button data-log="1">Log it as a shot</button><button data-log="">Not a shot</button></div></div>` : ''
}

function show() {
  const live = S.running
  steps()
  $('#status').textContent = !M ? 'Choose the players to begin.' : !live ? `${S.status}. ${M.players.map(p => p.name).join(' · ')}`
    : S.mode === 'preview' ? `Showing the picture · ${clock(S.seconds)}. Nothing is logged yet.`
    : S.mode === 'paused' ? 'Logging is paused. The picture goes on.'
    : S.mode === 'lag' ? 'Watching the lag. Nothing is logged yet.'
    : S.phase === 'break' || S.phase === 'preparing' ? 'Waiting for the next rack. Shots are not logged until the balls are racked.'
    : S.phase === 'final' ? `${team(M.winner)} won the match.` : `Logging · ${clock(S.seconds)}${S.metrics.slow ? ' · this computer is too slow, some shots may be missed' : ''}`
  $('#status').className = S.metrics.slow && live || S.phase === 'break' ? 'warn' : ''
  $('#rack').hidden = !(live && ['break', 'preparing'].includes(S.phase))
  $('#unrack').hidden = !(live && S.phase === 'playing' && S.stage === 'ready_for_break' && M.rack > 1)
  $('#stop').hidden = !live
  $('#startLog').hidden = !(live && S.mode === 'preview')
  $('#pause').hidden = !(live && ['official', 'lag', 'paused'].includes(S.mode) && S.phase !== 'final')
  $('#pause').textContent = S.mode === 'paused' ? 'Continue logging' : 'Pause logging'
  $('#hold').hidden = !(live && !S.live)
  $('#hold').textContent = S.frozen ? 'Play the video' : 'Hold the video'
  tell(asked || S.problem)
  const now = S.current
  extra('live').textContent = !live ? '' : now ? `Shot in progress: ${now.player != null ? M.players[now.player].name : now.predicted ? `predicted ${M.players[now.predicted.player].name}` : 'player unclear'}` : S.practice && S.sources[0] === 'practice' ? 'Practice table' : ''
  if (!live && !body('live').querySelector('img')) draw(body('live'), '<p class="soft">No picture. Open Setup and choose a source.</p>')
  if (!M) { for (const k of Object.keys(CARDS).filter(k => k !== 'live')) draw(body(k), '<p class="soft">Starts with the match.</p>'); return }

  const down = [1, 2, 3, 4, 5, 6, 7, 8, 9].filter(n => !M.remaining.includes(n)), next = M.next == null ? '' : M.players[M.next].name
  draw(body('score'), `${openingCard()}${rackCard()}<div class="score">${[0, 1].map(k => `<div class="${M.next != null && M.next % 2 === k ? 'next' : ''}"><span>${esc(team(k))}</span><b>${M.score[k]}</b></div>`).join(`<div class="soft">Rack ${rackNow()}<br>Race to ${M.race}</div>`)}</div>
    <p id="stage" style="text-align:center" class="soft">${RACK_STAGE[S.stage] || ''} · ${many(M.racks[rackNow() - 1].shots)} in this rack</p>
    <div class="balls" style="justify-content:center;margin:10px 0" aria-label="Balls in log: ${M.remaining.join(', ')}">${[1, 2, 3, 4, 5, 6, 7, 8, 9].map(n => ball(n, down.includes(n))).join('')}</div>
    ${live ? cameraCount(S.inventory) : ''}
    <p class="soft" style="text-align:center">${M.winner != null ? `${esc(team(M.winner))} won` : next ? `Expected next: ${esc(next)}${M.next_sure ? '' : ' (not certain)'}` : 'Next player not known yet'}</p>
    `)

  const open = M.shots.filter(s => s.check.length), first = open[0]
  const waits = open.length + M.left_out.length
  extra('check').textContent = waits ? `${waits} waiting` : ''
  draw(body('check'), leftCard() + lessonCard() + (!first ? `${M.left_out.length ? '' : '<p class="soft">Nothing to check.</p>'}${S.notes.length ? `<p class="soft">${S.notes.slice(-3).map(n => `${clock(n.time)} ${esc(n.text)}`).join('<br>')}</p>` : ''}`
    : `<div class="stack" data-shot="${first.id}"><p><b>Shot ${first.n}</b> · ${clock(first.time)} · ${first.name ? esc(first.name) : guess(first) || 'Player unknown'} · ${RESULT[first.result]} ${first.pots.map(p => ball(p.ball)).join(' ')}</p>
      <p class="warn">${first.check.map(esc).join('<br>')}</p>
      ${first.predicted ? `<p class="soft">Predicted from ${FROM[first.predicted.source]}: ${esc(first.predicted.why)}.</p>` : ''}
      ${first.player == null ? `<div class="row">${order(first).map(i => `<button data-name="${i}">${esc(M.players[i].name)}${first.suggested === i ? ` <span class="soft">${first.predicted && first.predicted.source !== 'rules only' ? 'predicted' : 'by turn order'}</span>` : ''}</button>`).join('')}<button data-ok>I don't know</button></div>` : '<div class="row"><button class="main" data-ok>This is right</button></div>'}
      <div class="row"><button data-edit="${first.id}">Correct it</button>${first.clip || first.has_path ? `<button data-replay="${first.id}">See the shot</button>` : ''}</div>
      ${first.player == null && first.who.lean != null ? `<p class="soft">The camera leans to ${esc(M.players[first.who.lean].name)}, but that is not certain.</p>` : ''}</div>`))

  const last = M.shots.at(-1)?.id ?? 0
  const now2 = rackNow()
  const pick = rackView === 'all' ? null : rackView === 'current' ? now2 : rackView === 'previous' ? now2 - 1 : +rackView
  const listed = M.shots.filter(s => pick == null || s.rack === pick)
  extra('log').textContent = pick == null ? many(listed.length) : `Rack ${pick} · ${many(listed.length)}`
  const rows = [...listed].reverse().map(s => `<tr class="${s.check.length ? 'ask' : ''}${s.id > newest && newest ? ' new' : ''}"><td class="n">${String(s.rack_shot).padStart(2, '0')}</td>${pick == null ? `<td class="n">${s.rack}</td>` : ''}<td class="n soft">${s.n}</td><td class="n">${clock(s.time)}</td>
    <td>${player(s)}</td><td>${s.break ? 'Break · ' : ''}${s.ends_rack ? 'Rack end · ' : ''}${s.foul ? esc(s.foul) : RESULT[s.result]}</td>
    <td>${s.pots.map(p => `<span title="${esc(POCKET[p.pocket] || 'pocket not known')}">${ball(p.ball)}</span>`).join(' ') || '–'}</td><td class="n">${s.thinking ? s.thinking.toFixed(0) + ' s' : '–'}</td>
    <td>${s.by === 'camera' ? 'Camera' + (sure(s) ? ', ' + sure(s) : '') : 'Operator'}</td>
    <td>${s.clip || s.has_path ? `<button data-replay="${s.id}" aria-label="See shot ${s.n}">See</button> ` : ''}<button data-edit="${s.id}" aria-label="Correct shot ${s.n}">Correct</button></td></tr>`).join('')
  draw(body('log'), `<div id="logBox"><div class="row" style="margin-bottom:10px"><button data-add>Add a shot</button><button data-undo>Undo last change</button>${S.recording ? '<button data-again>Check a part again</button>' : ''}
      <label class="inline">Show<select id="rackView">${option('current', `This rack (${now2})`, rackView)}${now2 > 1 ? option('previous', `Previous rack (${now2 - 1})`, rackView) : ''}${option('all', 'All racks', rackView)}${M.racks.slice(0, -1).map(r => option(r.rack, `Rack ${r.rack}`, rackView)).join('')}</select></label>
      <span class="soft">Save: ${[['shots.xlsx', 'Excel'], ['shots.csv', 'CSV'], ['export.json', 'JSON']].map(([f, n]) => `<a href="/api/v1/matches/${M.id}/${f}" download>${n}</a>`).join(' · ')}</span></div>
    ${rows ? `<table><thead><tr><th class="n">Shot${pick == null ? '<th class="n">Rack' : ''}<th class="n" title="Number in the whole match">Match<th class="n">Time<th>Player<th>Result<th>Balls<th class="n">Before<th>Seen by<th><span class="soft"></span></thead><tbody>${rows}</tbody></table>` : `<p class="soft">${pick == null ? 'No shots yet.' : pick === M.rack && M.rack > 1 ? `No shots in rack ${pick} yet. The earlier racks are kept: choose them under Show.` : 'No shots in this rack yet.'}</p>`}</div>`)
  newest = Math.max(newest, last)

  extra('stats').textContent = M.unknown_shots ? `Without a player, not counted: ${many(M.unknown_shots)}` : ''
  draw(body('stats'), `<table><thead><tr><th>Player<th class="n">Shots<th class="n">Balls<th class="n">Misses<th class="n">Safeties<th class="n">Fouls<th class="n" title="Shots with a pot, out of pots and misses">Pot %<th class="n">Best run<th class="n" title="Average seconds before a shot">Pace</thead><tbody>
    ${M.stats.map(p => `<tr><td>${esc(p.name)}</td><td class="n">${p.shots}</td><td class="n">${p.balls}</td><td class="n">${p.misses}</td><td class="n">${p.safeties}</td><td class="n">${p.fouls}</td><td class="n">${p.pot_share ?? '–'}</td><td class="n">${p.best_run}</td><td class="n">${p.average_seconds == null ? '–' : p.average_seconds + ' s'}</td></tr>`).join('')}</tbody></table>
    <p class="soft" style="margin-top:8px">Pot % counts pots and misses. Safeties and fouls are left out.</p>`)
  if (!hidden.includes('seen')) seenCard()
  if (!hidden.includes('fixes')) fixes()
  if (!body('replay').querySelector('#replayBox')) draw(body('replay'), '<p class="soft">Choose See next to a shot.</p>')
}
// ------------------------------------------------ the correction log
const WHY = { player: 'Player', confirmed: 'Confirmed', balls: 'Balls', foul: 'Foul', result: 'Result', rack: 'Rack', added: 'Added', removed: 'Removed', note: 'Note', 'taken back': 'Taken back' }
const TRAINING = { waiting: 'To review', approved: 'Approved', rejected: 'Rejected', withdrawn: 'Withdrawn', 'in dataset': 'In a dataset', trained: 'Used in training', 'in use': 'In the model in use', 'check again': 'Check again', none: 'No sample' }
const wish = { text: '', player: '', reason: '', training: '' }
let fixKey = '', fixRows = []
const said = (k, v) => v == null ? (k === 'player' ? 'unknown' : 'none') : k === 'player' ? M.players[v]?.name : k === 'pots' ? (v.map(p => p.ball).join(', ') || 'none') : k === 'rack_end' ? 'rack ended' : v === true ? 'yes' : v === false ? 'no' : v
const NAMED = { player: 'player', pots: 'balls', foul: 'foul', result: 'result', note: 'note', checked: 'confirmed', deleted: 'removed', rack_end: 'end of rack', again: 'seen again', score: 'score' }
async function fixes(force) {
  const at = body('fixes')
  if (!at.querySelector('.filters')) {
    at.shown = null
    at.innerHTML = `<div class="filters"><input type="search" placeholder="Search" aria-label="Search the corrections" data-w="text"><select aria-label="Player" data-w="player"></select><select aria-label="What changed" data-w="reason"><option value="">All changes</option>${Object.entries(WHY).map(([k, n]) => option(k, n, '')).join('')}</select><select aria-label="Training" data-w="training"><option value="">All samples</option>${Object.entries(TRAINING).map(([k, n]) => option(k, n, '')).join('')}</select></div><div class="rows"></div>`
  }
  draw(at.querySelector('[data-w=player]'), '<option value="">All players</option>' + M.players.map(p => option(p.name, p.name, wish.player)).join(''))
  const key = M.id + M.revision + JSON.stringify(wish)
  if (key !== fixKey || force) {
    fixKey = key
    fixRows = await api('/corrections?' + new URLSearchParams({ match: M.id, ...wish })).catch(() => [])
  }
  extra('fixes').textContent = fixRows.length === 1 ? '1 change' : `${fixRows.length} changes`
  draw(at.querySelector('.rows'), !fixRows.length ? '<p class="soft">No corrections here yet.</p>' : `<table><thead><tr><th>When<th>Shot<th>Change<th>Camera saw<th>Predicted<th>By<th>Training<th></thead><tbody>${fixRows.slice(0, 200).map(c => {
    const s = c.samples.at(-1), diff = Object.entries(c.changed).filter(([k]) => NAMED[k] && !['score', 'checked', 'again'].includes(k)).map(([k, [a, b]]) => `${NAMED[k]}: ${esc(said(k, a))} → ${esc(said(k, b))}`).join('<br>')
    return `<tr class="${c.undone ? 'soft' : ''}"><td>${esc(c.at.slice(5, 16).replace('T', ' '))}</td><td>${c.rack ? `${c.rack}.${String(c.rack_shot).padStart(2, '0')}` : '–'}</td><td class="wide">${WHY[c.kind]}${c.undone ? ' (taken back)' : ''}${diff ? `<br><span class="soft">${diff}</span>` : ''}${c.note ? `<br>“${esc(c.note)}”` : ''}</td>
      <td>${esc(c.seen ?? '–')}</td><td>${c.predicted ? `${esc(c.predicted)} <span class="soft">${FROM[c.predicted_from]}</span>` : '–'}</td><td>${esc(c.by)}</td>
      <td>${s ? `${TRAINING[s.state]}${['waiting', 'approved', 'rejected', 'check again'].includes(s.state) ? `<div class="row">${s.state !== 'approved' ? `<button data-sample="${s.uid}" data-state="approved">Approve</button>` : ''}${s.state !== 'rejected' ? `<button data-sample="${s.uid}" data-state="rejected">Reject</button>` : ''}</div>` : ''}` : '<span class="soft">No sample</span>'}</td>
      <td class="wide"><details><summary>Details</summary><p class="soft">Change ${esc(c.id)}<br>Expected by the rules: ${esc(c.expected ?? 'not known')}. Camera: ${esc(LAYOUT[c.camera] || 'none')}${c.session ? `. Source: ${esc(c.session)}` : ''}<br>${c.evidence.why ? esc(c.evidence.why) + '. ' : ''}${c.evidence.track != null ? `Person ${c.evidence.track}, ` : ''}${c.evidence.looks ?? 0} pictures${c.evidence.line ? ', stood behind the cue ball' : ''}.<br>${c.replay ? 'Replay pictures are kept.' : 'No replay pictures were kept for this shot.'}${c.marks.areas != null ? ` Areas version ${c.marks.areas}, ${esc(c.marks.player_model)} player model.` : ''}${s ? `<br>Sample ${esc(s.uid)}: ${s.history.map(h => `${esc(TRAINING[h.state].toLowerCase())} ${esc(h.at.slice(0, 16).replace('T', ' '))}${h.note ? ` (${esc(h.note)})` : ''}`).join(' → ')}` : ''}</p></details></td></tr>`
  }).join('')}</tbody></table>`)
}
$('#grid').addEventListener('input', e => { if (e.target.dataset.w) { wish[e.target.dataset.w] = e.target.value; fixes() } })

/** Every step from the camera to a name, so the first one that fails is visible. */
const LAYOUT = { overhead: 'One camera above the table', angled: 'One camera from the side or a corner', two: 'Table camera and player camera', switched: 'One program that switches views' }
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
const order = s => M.players.map((_, i) => i).filter(i => s.team == null || i % 2 === s.team).sort((a, b) => (b === s.suggested) - (a === s.suggested))

$('#grid').addEventListener('click', e => {
  const b = e.target.closest('button')
  if (!b) return
  const waiting = b.closest('[data-shot]')?.dataset.shot, end = +b.closest('[data-rack-shot]')?.dataset.rackShot
  if (b.dataset.lag) { const v = b.dataset.lag; if (v === 'again') act(() => api('/lag', { again: true })); else { lagWinner = v === 'back' ? null : v === 'skip' ? -1 : +v; show() } }
  else if (b.dataset.breaker) act(async () => { await api('/lag', { winner: lagWinner < 0 ? null : lagWinner, breaker: +b.dataset.breaker }); lagWinner = null })
  else if ('log' in b.dataset) act(() => api(`/matches/${M.id}/left-out`, { id: +b.closest('[data-left]').dataset.left, log: !!b.dataset.log }))
  else if (b.dataset.same) act(() => api(`/shots/${S.lesson.shot}/similar`, { shots: b.dataset.same.split(',').map(Number) }))
  else if (b.dataset.spot) replay(M.shots.find(s => s.id === +b.dataset.spot), S.lesson.player)
  else if ('seenLesson' in b.dataset) { lessonSeen = S.lesson.shot + S.lesson.why; show() }
  else if (b.dataset.sample) act(async () => { await api('/samples/' + b.dataset.sample, { state: b.dataset.state }); await fixes(true) })
  else if ('again' in b.dataset) again()
  else if (b.dataset.name) act(() => api('/shots/' + waiting, { player: +b.dataset.name }, 'PATCH'))
  else if (b.dataset.win) act(() => api(`/matches/${M.id}/rack`, { action: 'close', winner: +b.dataset.win, shot: end }))
  else if ('reject' in b.dataset) act(() => api(`/matches/${M.id}/rack`, { action: 'reject', shot: end }))
  else if ('dismiss' in b.dataset) act(() => api('/rack', { action: 'dismiss' }))
  else if ('ok' in b.dataset) act(() => api('/shots/' + waiting, { checked: true }, 'PATCH'))
  else if (b.dataset.edit) edit(M.shots.find(s => s.id === +b.dataset.edit))
  else if (b.dataset.replay) replay(M.shots.find(s => s.id === +b.dataset.replay))
  else if ('add' in b.dataset) edit(null)
  else if ('undo' in b.dataset) act(() => api(`/matches/${M.id}/undo`, {}))
})

// ------------------------------------------------ replay: the saved pictures, or the drawn ball paths
let film
async function replay(s, marking = null) {
  clearInterval(film)
  if (hidden.includes('replay')) { hidden = hidden.filter(h => h !== 'replay'); settle(); place(); menu() }
  extra('replay').textContent = `Shot ${s.n}`
  if (s.clip) {
    draw(body('replay'), `<div id="replayBox" class="stack">${marking == null ? '' : `<p>Stop the replay, then drag over the shirt of ${esc(M.players[marking].name)}.</p>`}<div class="film ${marking == null ? '' : 'mark'}"><img alt="Shot ${s.n}" draggable="false"><div id="spot" hidden></div></div><div class="row"><button id="play">Pause</button><input id="scrub" type="range" min="0" max="${s.clip - 1}" value="0" aria-label="Picture" style="flex:1;width:auto"></div></div>`)
    const at = n => { $('#scrub').value = n; $('#replayBox img').src = `/api/v1/shots/${s.id}/replay/${n}.jpg` }
    const go = () => { film = setInterval(() => { if (!$('#scrub')) return clearInterval(film); at((+$('#scrub').value + 1) % s.clip) }, 120); $('#play').textContent = 'Pause' }
    $('#play').onclick = () => { if ($('#play').textContent === 'Pause') { clearInterval(film); $('#play').textContent = 'Play' } else go() }
    $('#scrub').oninput = () => { clearInterval(film); $('#play').textContent = 'Play'; at(+$('#scrub').value) }
    at(0); if (marking == null) go(); else { $('#play').textContent = 'Play'; markIn(s, marking) }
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

/** The camera looked at the wrong person: the operator marks the right shirt in a picture of the shot. */
function markIn(s, who) {
  const at = $('#replayBox .film'), spot = $('#spot')
  at.onpointerdown = e => {
    if (e.button) return
    e.preventDefault()
    const r = at.getBoundingClientRect(), p = f => [Math.min(1, Math.max(0, (f.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (f.clientY - r.top) / r.height))], a = p(e)
    let region = null
    const move = f => { const b = p(f); region = [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])]; spot.hidden = false; spot.style.cssText = `left:${100 * region[0]}%;top:${100 * region[1]}%;width:${100 * (region[2] - region[0])}%;height:${100 * (region[3] - region[1])}%` }
    addEventListener('pointermove', move)
    addEventListener('pointerup', () => { removeEventListener('pointermove', move); if (region && region[2] - region[0] > 0.01 && region[3] - region[1] > 0.01) act(() => api(`/shots/${s.id}/learn/region`, { picture: +$('#scrub').value, region, player: who })) }, { once: true })
  }
}

// ------------------------------------------------ looking at a part of a recording again
async function again() {
  const at = $('#again'), end = Math.max(1, Math.floor(S.seconds))
  let held = false, timer
  const row = r => { const v = x => x ? `${esc(x.player || 'Unknown')}, ${x.balls.length ? 'balls ' + x.balls.join(', ') : 'no ball'}${x.foul ? ', ' + esc(x.foul) : ''}` : 'nothing'
    return `<tr><td><input type="checkbox" value="${esc(r.key)}" ${r.locked ? 'disabled' : ''} aria-label="Take this change" style="width:auto;min-height:0"></td><td class="n">${clock(r.time)}</td><td>${{ add: 'New shot', change: 'Different', remove: 'Not found again' }[r.kind]}</td><td class="wide">${v(r.was)}</td><td class="wide">${v(r.now)}${r.locked ? '<br><span class="soft">You corrected this one, so it stays.</span>' : ''}</td></tr>` }
  const paint = () => {
    const c = S.recheck
    draw(at, `<div class="stack"><h2 id="againTitle">Check a part again</h2>${!c ? `<p class="soft">The video is held meanwhile. Nothing in the log changes until you choose it.</p>
      <div class="pair"><label>From (seconds)<input id="from" type="number" min="0" value="${Math.max(0, end - 60)}"></label><label>To (seconds)<input id="to" type="number" min="1" value="${end}"></label></div>`
      : c.running ? `<p>Checking ${clock(c.start)} to ${clock(c.end)}: ${Math.round(100 * c.done)}%</p>` : c.problem ? `<p class="bad">${esc(c.problem)}</p>`
      : c.rows?.length ? `<p>${clock(c.start)} to ${clock(c.end)}. Choose what you want to take over.</p><table><thead><tr><th><th class="n">Time<th>What<th>In the log<th>Now seen</thead><tbody>${c.rows.map(row).join('')}</tbody></table>` : '<p>Nothing is different from the log.</p>'}
      <p id="againProblem" class="bad" role="alert"></p>
      <div class="row">${!c ? '<button class="main" id="look">Check it</button>' : !c.running && c.rows?.length ? '<button class="main" id="take">Take the chosen changes</button>' : ''}<button id="closeAgain">Close</button></div></div>`)
  }
  const run = async work => { try { await work(); await refresh(); paint() } catch (e) { const p = $('#againProblem'); if (p) p.textContent = e.message } }
  at.onclick = e => {
    const id = e.target.closest('button')?.id
    if (id === 'closeAgain') at.close()
    else if (id === 'look') run(async () => { const start = +$('#from').value, end = +$('#to').value; if (S.running && !S.frozen) { await api('/capture/freeze', { on: true }); held = true } await api('/recheck', { start, end }) })
    else if (id === 'take') run(() => api('/recheck', { keys: [...at.querySelectorAll('input:checked')].map(i => i.value) }))
  }
  at.onclose = async () => { clearInterval(timer); await api('/recheck', { close: true }).catch(() => {}); if (held && S.running) await api('/capture/freeze', { on: false }).catch(() => {}); refresh() }
  if (S.recheck) await api('/recheck', { close: true }).then(refresh)
  at.shown = null; paint(); at.showModal()
  timer = setInterval(() => { if (S.recheck) paint() }, 400)
}

// ------------------------------------------------ correcting one shot
function edit(s) {
  const d = s ? { player: s.player, pots: s.pots.map(p => ({ ...p })), foul: s.foul, result: ['safety', 'push'].includes(s.result) ? s.result : null, note: s.note, rack_end: s.rack_end } : { player: M.next, pots: [], foul: null, result: null, note: '', rack_end: null }
  const at = s ? null : M.shots.at(-1)?.id
  let after = at, why = ''
  const box = $('#editor')
  const paint = () => {
    box.innerHTML = `<div class="stack"><h2 id="editorTitle">${s ? `Correct shot ${s.rack_shot} of rack ${s.rack}` : 'Add a shot'}</h2>
      ${s ? '' : `<label>After<select id="after">${[...M.shots].reverse().map(x => `<option value="${x.id}" ${x.id === after ? 'selected' : ''}>Shot ${x.n} · ${esc(x.name || 'Unknown')} · ${RESULT[x.result]}</option>`).join('') || '<option value="">First shot</option>'}</select></label>`}
      <div class="stack"><h3>Player</h3><div class="row">${M.players.map((p, i) => `<button data-player="${i}" aria-pressed="${d.player === i}">${esc(p.name)}</button>`).join('')}<button data-player="" aria-pressed="${d.player == null}">Unknown</button></div></div>
      <div class="stack"><h3>Balls potted</h3><div class="balls">${[1, 2, 3, 4, 5, 6, 7, 8, 9].map(n => `<button data-ball="${n}" aria-label="Ball ${n}" aria-pressed="${d.pots.some(p => p.ball === n)}">${n}</button>`).join('')}</div>
      ${d.pots.map((p, i) => `<div class="pocketRow">${ball(p.ball)}<select data-pocket="${i}" aria-label="Pocket of the ${p.ball}"><option value="">Pocket not known</option>${S.pockets.map(k => `<option value="${k}" ${k === p.pocket ? 'selected' : ''}>${POCKET[k]}</option>`).join('')}</select></div>`).join('')}</div>
      <div class="pair"><label>Foul<select id="foul"><option value="">No foul</option>${S.fouls.map(f => `<option ${f === d.foul ? 'selected' : ''}>${f}</option>`).join('')}</select></label>
      <label>When nothing drops<select id="result"><option value="">Miss</option><option value="safety" ${d.result === 'safety' ? 'selected' : ''}>Safety</option><option value="push" ${d.result === 'push' ? 'selected' : ''}>Push out</option></select></label></div>
      <label>This shot ended the rack<select id="end">${option('', 'Only if the 9 went down', '')}${[0, 1].map(k => option(k, `Yes, ${team(k)} won`, d.rack_end?.winner)).join('')}${option('?', 'Yes, winner not known', d.rack_end && d.rack_end.winner == null ? '?' : '')}</select></label>
      <label>Note<input id="note" maxlength="300" value="${esc(d.note)}"></label>${s ? `<label>Why do you correct it? (optional, for the correction log)<input id="why" maxlength="200" value="${esc(why)}"></label>` : ''}<p id="editProblem" class="bad" role="alert"></p>
      <div class="row"><button class="main" id="save">Save</button><button id="cancel">Cancel</button>${s ? '<button id="remove" style="margin-left:auto">Remove shot</button>' : ''}${s?.can_learn && s.confirmed != null ? '<button id="learn">Learn this shirt</button>' : ''}</div></div>`
  }
  const read = () => { d.foul = $('#foul').value || null; d.result = $('#result').value || null; d.note = $('#note').value; why = $('#why')?.value || ''; d.rack_end = { '': null, '?': { winner: null } }[$('#end').value] ?? ($('#end').value === '' ? null : { winner: +$('#end').value }); if ($('#after')) after = +$('#after').value || null }
  const send = async work => { try { await work(); box.close(); await refresh() } catch (e) { $('#editProblem').textContent = e.message } }
  box.onclick = e => {
    const b = e.target.closest('button')
    if (!b) return
    read()
    if ('player' in b.dataset) d.player = b.dataset.player === '' ? null : +b.dataset.player
    else if (b.dataset.ball) { const n = +b.dataset.ball; if (n === 9 && d.pots.some(p => p.ball === 9)) d.rack_end = null; d.pots = d.pots.some(p => p.ball === n) ? d.pots.filter(p => p.ball !== n) : [...d.pots, { ball: n, pocket: null }].sort((x, y) => x.ball - y.ball) }
    else if (b.id === 'cancel') return box.close()
    else if (b.id === 'remove') return send(() => api('/shots/' + s.id, { deleted: true, reason: why }, 'PATCH'))
    else if (b.id === 'learn') return send(() => api(`/shots/${s.id}/learn`, {}))
    else if (b.id === 'save') return send(() => s ? api('/shots/' + s.id, { ...d, checked: true, reason: why }, 'PATCH') : api(`/matches/${M.id}/shots`, { ...d, ...(after && { after }) }))
    const again = b.dataset.ball ? `[data-ball="${b.dataset.ball}"]` : `[data-player="${b.dataset.player}"]`
    paint(); box.querySelector(again).focus()
  }
  box.onchange = e => { if (e.target.dataset.pocket) d.pots[+e.target.dataset.pocket].pocket = e.target.value || null }
  paint(); box.showModal()
}

// ------------------------------------------------ setup
const form = { doubles: false, players: [{}, {}, {}, {}], race: 5, order: 'turns', breaks: 'winner', first: '', live: false, layout: 'overhead', table: '', people: '', transitions: 'confirm', opening: '', joined: '', start: 0, replay: true, fast: false, model: 'best' }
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
      <div class="pair"><label>Race to<input data-f="race" type="number" min="1" max="50" value="${form.race}"></label><label>Next break<select data-f="breaks">${option('winner', 'Winner breaks', form.breaks)}${option('loser', 'Loser breaks', form.breaks)}${option('alternate', 'Alternate', form.breaks)}</select></label></div>
      <label>The match opens with<select data-f="opening">${option('', 'The break', form.opening)}${option('lag', 'A lag for the break', form.opening)}</select></label>
      <div class="pair"${form.opening ? ' hidden' : ''}><label>Breaks first<select data-f="first">${option('', 'Not known yet', form.first)}${form.players.slice(0, seats).map((p, i) => option(i, p.name || `Player ${i + 1}`, form.first)).join('')}</select></label>
      ${form.doubles ? `<label>Partners change<select data-f="order">${option('turns', 'Every turn', form.order)}${option('shots', 'Every shot', form.order)}</select></label>` : ''}</div>
      <label>When the 9 goes down<select data-f="transitions">${option('confirm', 'Ask me who won (safest)', form.transitions)}${option('auto', 'Count clear racks by itself', form.transitions)}</select></label>
      <label${form.opening ? ' hidden' : ''}>Balls on the table, if the rack has already begun<input data-f="joined" placeholder="Leave empty for a new rack, or for example 4 7 9" value="${esc(form.joined)}" inputmode="numeric" autocomplete="off"></label>
      <label>Your name, for the correction log (optional)<input id="operator" maxlength="40" value="${esc(operator)}" autocomplete="off"></label>
      <button class="main" id="begin">Use these players</button></fieldset>`
    : `<fieldset><legend>1. Players</legend><p>${M.players.map(p => esc(p.name) + (p.shirt ? ` (${esc(p.shirt)})` : '')).join(' · ')}</p><button id="other" ${S.running ? 'disabled' : ''}>New match</button></fieldset>`
  const list = now => sources.filter(s => s.live === form.live || s.id === 'practice').map(s => option(s.id, s.name + (s.problem ? ' (no picture)' : ''), now)).join('')
  const source = settingUp ? '' : `<fieldset><legend>2. Source</legend><div class="row"><button data-live="0" aria-pressed="${!form.live}">Recording</button><button data-live="1" aria-pressed="${form.live}">Live cameras</button>${form.live ? '<button id="find">Find cameras</button>' : ''}</div>
      ${form.live && !sources.some(s => s.live) ? '<p class="soft">Find cameras opens each camera on this computer for a moment.</p>' : `${form.table === 'practice' ? '' : `<label>What the camera shows<select data-f="layout">${option('overhead', 'One camera above the table', form.layout)}${option('angled', 'One camera from the side or a corner', form.layout)}${option('two', 'Table camera and a second player camera', form.layout)}${option('switched', 'One program that switches between views', form.layout)}</select></label>`}
      <label>${form.layout === 'switched' ? 'Program' : form.layout === 'angled' ? 'Camera' : 'Table camera (from above)'}<select data-f="table">${list(form.table)}</select></label>
      ${form.table === 'practice' || form.layout !== 'two' ? '' : `<label>Player camera<select data-f="people">${option('', 'Choose', form.people)}${list(form.people)}</select></label>`}
      ${form.layout === 'angled' ? '<p class="soft">All six pockets must stay in view. This view was not measured with real recordings yet, so check the first shots.</p>' : ''}${form.layout === 'overhead' && form.table !== 'practice' ? '<p class="soft">People are looked for in the whole picture. Keep some floor around the table in view, so the player at the table can be seen.</p>' : ''}
      <div class="row">${sources.filter(s => s.picture && [form.table, form.people].includes(s.id)).map(s => `<figure style="margin:0;width:48%"><img src="${s.picture}" alt="" style="width:100%;border-radius:6px"><figcaption class="soft">${esc(s.name)}</figcaption></figure>`).join('')}</div>`}
      <div class="pair">${form.live ? '' : `<label>Start at (seconds)<input data-f="start" type="number" min="0" value="${form.start}"></label>`}<label>Speed<select data-f="model">${option('best', 'Best (graphics card)', form.model)}${option('balanced', 'Balanced', form.model)}</select></label></div>
      <label style="display:flex;align-items:center;gap:8px"><input data-f="replay" type="checkbox" style="width:auto;min-height:0" ${form.replay ? 'checked' : ''}>Keep replay pictures of each shot</label>
      ${form.live ? '' : `<label style="display:flex;align-items:center;gap:8px"><input data-f="fast" type="checkbox" style="width:auto;min-height:0" ${form.fast ? 'checked' : ''}>Log the recording as fast as this computer can</label>`}
      ${S.running ? '<button id="change">Change to this source</button>' : `<button class="main" id="view" ${form.table ? '' : 'disabled'}>Show the picture</button>`}</fieldset>
    <fieldset><legend>3. Shirts</legend><div id="shirts"></div></fieldset>
    <fieldset><legend>4. Screens and posters</legend><div id="areas"></div></fieldset>
    <fieldset><legend>5. Log</legend><p class="soft">${S.running ? 'The picture goes on. The next new stroke is the first shot in the log.' : form.live ? 'Show the picture first, or start when the balls are racked.' : 'Starts at the time above.'}</p><button class="main" id="begin2" ${form.table ? '' : 'disabled'}>Start logging</button></fieldset>`
  $('#setup').innerHTML = match + source
  if (!settingUp) { paintShirts(); paintAreas() }
}
function paintShirts() {
  const at = $('#shirts')
  if (!at) return
  const q = S.shirts, showing = S.running, ref = showing && S.people.find(p => p.referee && !p.said)
  const wearers = [...new Set(q.group)].map(g => [q.group.indexOf(g), M.players.filter((_, i) => q.group[i] === g).map(p => p.name).join(' and '), q.counts[g]])
  const people = showing && (S.people.length && person != null || mark)
  if (draw(at, `<div class="stack">
    <p class="soft">${showing ? 'Choose a person in the picture, then say who it is. Keep them in view for a few seconds, then do it again when they stand somewhere else. No box around a player? Drag over the shirt.' : 'Show the picture first, with the players in view.'}</p>
    ${showing ? '<div id="people"><img alt="Player camera"><div id="boxes"></div></div>' : ''}
    ${S.areas.moved ? '<p class="warn">The camera seems to have moved. No shirt is learned by itself until you check the marked areas below.</p>' : ''}
    ${S.profiles.filter(o => o.fits).map(o => `<div class="row"><button data-jersey="${o.player}">Use ${esc(o.name)}'s ${esc(o.shirt || '')} shirt from ${esc(o.at)}</button><span class="soft">Somebody in the picture wears it now.</span></div>`).join('')}
    ${S.profiles.filter(o => !o.fits).map(o => `<p class="soft">${esc(o.name)} has an earlier shirt. ${esc(o.why)}, so it is not used.</p>`).join('')}
    ${ref ? `<div class="stack ask"><p>Person ${ref.track} is probably the referee: ${esc(ref.signs.join(', '))}.</p><div class="row"><button data-ref="${ref.track}">Yes, not a player</button></div></div>` : ''}
    ${wearers.map(([i, n, c]) => `<div class="row"><button data-teach="${i}" ${people ? '' : 'disabled'}>This is ${esc(n)}</button><span class="${c >= 5 ? '' : 'soft'}">${c >= 24 ? `Learned in ${q.places[q.group[i]]} place${q.places[q.group[i]] > 1 ? 's' : ''}` : c >= 5 ? `Usable, ${c} of 24 pictures` : `${c} of 24 pictures`}</span>${c ? `<button data-forget="${i}">Forget</button>` : ''}</div>`).join('')}
    <div class="row"><button data-teach="" ${people ? '' : 'disabled'}>Not a player</button><span class="${q.officials ? '' : 'soft'}">${q.officials ? `${q.officials} of 24 pictures` : q.alone ? 'Nobody else is in view' : 'Do this for the referee and staff, one after the other'}</span></div>
    <label class="inline"><input type="checkbox" id="alone" ${q.alone ? 'checked' : ''}>No referee is in view</label>
    <p id="shirtTest" class="${q.ready ? '' : 'warn'}">${q.ready ? `Ready: ${Math.min(...q.right)}% of the pictures are recognised by the others.` : 'Not ready yet. You can still log, and choose the players yourself.'}</p>
    ${q.warnings.map(w => `<p class="warn">${esc(w)}</p>`).join('')}
    ${new Set(q.group).size < q.group.length ? '<p class="warn">Players in the same shirt cannot be told apart. The log shows their team, and you choose the player.</p>' : ''}
    <p class="soft">${q.method === 'taught' ? 'Using the shirts you taught.' : q.method === 'house' ? 'Using the trained lime and yellow shirts. Teaching them for this match is safer.' : 'Only colour names are used until every shirt has 5 pictures. Many shots will stay open.'}</p></div>`) && showing) picture()
  const boxes = $('#boxes')
  if (boxes) draw(boxes, S.people.map(p => { const [l, t, r, b] = p.box, [w, h] = S.size; return `<button data-track="${p.track}" ${p.referee ? 'class="ref"' : ''} aria-pressed="${p.track === person}" aria-label="Person ${p.track}" style="left:${100 * l / w}%;top:${100 * t / h}%;width:${100 * (r - l) / w}%;height:${100 * (b - t) / h}%"><span>${p.shirt == null ? p.referee ? 'referee?' : '?' : esc(M.players[q.group.indexOf(p.shirt)].name)}</span></button>` }).join('') + (mark ? `<div id="mark" style="left:${100 * mark[0]}%;top:${100 * mark[1]}%;width:${100 * (mark[2] - mark[0])}%;height:${100 * (mark[3] - mark[1])}%"></div>` : ''))
}
/** Parts of the picture that do not count. Click the corners one by one, or drag a rectangle. */
let area = null, areaKind = 'screen', areaView = 'people'
const AREA = { screen: 'Screen or scoreboard', poster: 'Poster', mirror: 'Mirror', audience: 'Audience', other: 'Something else' }
const rowsNow = () => areaView === 'table' ? S.areas.table : S.areas.rows
const saveAreas = rows => act(async () => { await api('/areas', { rows, view: areaView }); area = null })
function paintAreas() {
  const at = $('#areas')
  if (!at) return
  const a = S.areas, rows = rowsNow()
  draw(at, !S.running ? '<p class="soft">Show the picture first.</p>' : `<div class="stack"><p class="soft">People and balls on a screen are not real. Mark every screen, scoreboard, poster and mirror in the picture.</p>
    ${a.moved ? `<div class="stack ask"><p>The table is not where it was when these areas were marked.</p><div class="row"><button data-fits>They still fit</button><button data-clear>Mark them again</button></div></div>` : ''}
    ${a.can_check ? '' : `<div class="row"><button data-view="people" aria-pressed="${areaView === 'people'}">Player camera</button><button data-view="table" aria-pressed="${areaView === 'table'}">Table camera</button></div>`}
    ${areaView === 'people' ? a.proposed.map((p, i) => `<div class="row"><button data-take="${i}">Leave out this ${p.kind}</button><span class="soft">${esc(p.why)}. Shown with a dashed line.</span></div>`).join('') : ''}
    ${rows.map((r, i) => `<div class="row"><span>${i + 1}. ${AREA[r.kind]}</span><button data-drop="${i}" aria-label="Remove area ${i + 1}">Remove</button></div>`).join('')}
    ${area ? `<p>${area.length ? `${area.length} corners. Three or more make an area.` : 'Click the corners in the picture above, or drag a rectangle.'}</p><div class="row"><select id="areaKind" style="width:auto" aria-label="What it is">${Object.entries(AREA).map(([k, n]) => option(k, n, areaKind)).join('')}</select><button class="main" data-done ${area.length < 3 ? 'disabled' : ''}>Save this area</button><button data-stop>Cancel</button></div>` : '<div class="row"><button data-mark>Mark an area</button></div>'}</div>`)
  const pic = $('#people'), line = (p, c) => `<polygon class="${c}" points="${p.map(q => q.join(',')).join(' ')}"/>`
  if (!pic) return
  if (!pic.querySelector('svg')) pic.insertAdjacentHTML('beforeend', '<svg viewBox="0 0 1 1" preserveAspectRatio="none" aria-hidden="true"></svg>')
  draw(pic.querySelector('svg'), rows.map(r => line(r.points, '')).join('') + (areaView === 'people' ? a.proposed.map(p => line(p.points, 'maybe')).join('') : '') + (area?.length ? line(area, 'maybe') : ''))
}
/** No box around a player: drag over the shirt instead. */
let mark = null, drew = false
$('#setup').addEventListener('pointerdown', e => {
  const at = e.target.closest('#people')
  drew = false
  if (!at || e.button) return
  e.preventDefault()
  const r = at.getBoundingClientRect(), spot = f => [Math.min(1, Math.max(0, (f.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (f.clientY - r.top) / r.height))], a = spot(e)
  if (area) {
    const box = f => { const b = spot(f); return [[a[0], a[1]], [b[0], a[1]], [b[0], b[1]], [a[0], b[1]]].map(p => p.map(v => +v.toFixed(4))) }
    drew = true
    return addEventListener('pointerup', f => { const b = spot(f); area = Math.abs(a[0] - b[0]) > 0.02 && Math.abs(a[1] - b[1]) > 0.02 ? box(f) : [...area, a.map(v => +v.toFixed(4))].slice(0, 12); paintAreas() }, { once: true })
  }
  const move = f => { const b = spot(f); mark = [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])]; person = null; paintShirts() }
  addEventListener('pointermove', move)
  addEventListener('pointerup', () => { removeEventListener('pointermove', move); if (mark && (mark[2] - mark[0] < 0.01 || mark[3] - mark[1] < 0.01)) mark = null; drew = !!mark; paintShirts() }, { once: true })
})
const settings = () => ({ replay: form.replay ? 'on' : 'off', size: form.model === 'best' ? 'dual' : '1280' })
const capture = (phase, more) => api('/capture', { ...more, phase, live: form.live && form.table !== 'practice', ...(form.table !== 'practice' && { layout: form.layout }), sources: [form.table, ...(form.people && form.layout === 'two' && form.table !== 'practice' ? [form.people] : [])], start: form.live ? 0 : +form.start || 0, fast: phase === 'playing' && form.fast, settings: settings() })
/** The running picture goes on: nothing is stopped, opened or wound back. */
async function startLogging() { await (S.running ? api('/capture/log', { fast: form.fast }) : capture('playing')); openSetup(false) }
$('#setup').addEventListener('input', e => {
  const t = e.target
  if (t.dataset.seat) {
    const p = form.players[t.dataset.seat]; p[t.dataset.k] = t.value
    if (t.dataset.k === 'name') { const k = known.find(k => k.name === t.value); p.id = k?.id; if (k?.shirt && !p.shirt) { p.shirt = k.shirt; t.closest('.player').querySelector('[data-k=shirt]').value = k.shirt } }
  } else if (t.id === 'operator') { operator = t.value; try { localStorage.shotlogOperator = operator } catch { /* private window */ } }
  else if (t.dataset.f) form[t.dataset.f] = t.type === 'checkbox' ? t.checked : t.value
})
$('#setup').addEventListener('change', e => {
  if (['table', 'people', 'layout'].includes(e.target.dataset.f)) paintSetup()
  else if (e.target.dataset.f === 'opening') { if (form.opening) { form.first = ''; form.joined = '' } paintSetup() }
  else if (e.target.id === 'alone') act(() => api('/referee', { alone: e.target.checked }))
  else if (e.target.id === 'areaKind') areaKind = e.target.value
})
$('#setup').addEventListener('click', e => {
  const b = e.target.closest('button'), d = b?.dataset
  if (!b) return
  if (d.mode) { form.doubles = d.mode === '1'; paintSetup() }
  else if (d.live) { form.live = d.live === '1'; form.people = ''; form.table = sources.find(s => s.live === form.live)?.id ?? (form.live ? '' : sources[0]?.id ?? ''); paintSetup() }
  else if (d.track) { if (drew) return void (drew = false); person = +d.track; mark = null; $('#shirts').shown = ''; paintShirts() }
  else if ('teach' in d) act(async () => { const player = d.teach === '' ? null : +d.teach, region = mark, track = person; person = mark = null; await (region ? api('/teach/region', { region, player }) : api('/teach', { track, player })) })
  else if (d.ref) act(() => api('/teach', { track: +d.ref, player: null }))
  else if (d.jersey) act(() => api('/jerseys', { player: +d.jersey }))
  else if (d.view) { areaView = d.view; area = null; picture(); paintAreas() }
  else if ('mark' in d) { area = []; paintAreas(); $('#people')?.scrollIntoView({ block: 'nearest' }) }
  else if ('stop' in d) { area = null; paintAreas() }
  else if ('done' in d) saveAreas([...rowsNow(), { kind: areaKind, points: area }])
  else if (d.take) { const p = S.areas.proposed[d.take]; if (p) saveAreas([...rowsNow(), { kind: p.kind, points: p.points }]) }
  else if (d.drop) saveAreas(rowsNow().filter((_, i) => i !== +d.drop))
  else if ('fits' in d) saveAreas(rowsNow())
  else if ('clear' in d) saveAreas([])
  else if (b.id === 'change') act(async () => { if (!confirm('Change the running source? A shot that is running now is left out.')) return; await capture(S.mode === 'preview' ? 'setup' : 'playing', { switch: true }); await refresh(); paintSetup() })
  else if (d.forget) act(() => api('/forget', { player: +d.forget }))
  else if (b.id === 'begin') act(async () => { await api('/matches', { players: form.players.slice(0, form.doubles ? 4 : 2), race: +form.race, order: form.order, breaks: form.breaks, first: form.first === '' ? null : +form.first, transitions: form.transitions, opening: form.opening || null, on_table: form.joined.trim() ? form.joined.split(/[^0-9]+/).filter(Boolean).map(Number) : null }); rackView = 'current'; M = null; newest = 0; await refresh(); settingUp = false; paintSetup() })
  else if (b.id === 'other') { settingUp = true; paintSetup() }
  else if (b.id === 'find') act(async () => { sources = await api('/sources?cameras=1'); form.table = sources.find(s => s.live)?.id ?? ''; if (!form.table) throw Error('No camera was found'); paintSetup() })
  else if (b.id === 'view') act(async () => { await capture('setup'); await refresh(); paintSetup() })
  else if (b.id === 'begin2') act(startLogging)
})
$('#setupButton').onclick = () => openSetup()
$('#startLog').onclick = () => act(startLogging)
$('#stop').onclick = async () => {
  if (busy) return
  $('#setup').inert = true
  try { await act(async () => { await api('/capture/stop', {}); await refresh(); if (!$('#setup').hidden) paintSetup() }) }
  finally { $('#setup').inert = false }
}
$('#pause').onclick = () => act(() => api('/capture/pause', { on: S.mode !== 'paused' }))
$('#hold').onclick = () => act(() => api('/capture/freeze', { on: !S.frozen }))
$('#rack').onclick = () => act(() => api('/rack', {}))
$('#unrack').onclick = () => act(() => api('/rack', { action: 'not_ready' }))

// ------------------------------------------------ keep up with the logger
function picture() {
  const img = $('#people img')
  if (!img) return
  const from = () => `/api/v1/${areaView}.jpg?${Date.now()}`
  const more = () => { if (img.isConnected) img.offsetParent ? img.src = from() : setTimeout(more, 400) }  // nothing is loaded while the setup is closed
  img.onload = img.onerror = () => setTimeout(more, 250)
  img.src = from()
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
  if (!$('#setup').hidden && !settingUp) { if (was !== S.running) paintSetup(); else { paintShirts(); paintAreas() } }
  was = S.running
}
async function loop() {
  try { await refresh() } catch { if (S) { S.running = false } tell('The logger is not answering. Is it still running?') }
  setTimeout(loop, S?.running ? 400 : 1500)
}
setInterval(film2, 180)
refresh().then(() => { if (!M || !M.shots.length && !['official', 'lag', 'paused'].includes(S.mode)) return openSetup(true) }).catch(e => tell(asked = e.message)).finally(loop)
