// The live desk in a real browser: one screen, few taps, and the audit's three QA cycles by hand.
//
//   node qa/screens.mjs [folder for pictures]
//
// Needs Playwright and Microsoft Edge. Nothing is downloaded: set PLAYWRIGHT to the folder of an
// installed playwright package if node cannot find it, and PYTHON to the python that runs the desk.
// The camera is scripted, as in audit_checks.py. Everything runs in a temporary folder on 127.0.0.1.
import { spawn } from 'node:child_process'
import { appendFileSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { createServer } from 'node:net'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT || 'playwright')
const HERE = fileURLToPath(new URL('.', import.meta.url)), PICTURES = process.argv[2]
const SIZES = [[1920, 1080], [1920, 940], [1366, 768], [1180, 820]]
const METRICS = { view: 'top', top: 9, side: 0, unknown: 0, six_pockets: 9, analyzed: 9, cue: 9, shots: 0, frames: 9, ready: true, fps: 10, target: 10 }
const CLEAN = 'SIMULATED 1 - break and a clean 9'
const ONLY = new RegExp(process.env.ONLY || '.')
const folder = mkdtempSync(join(tmpdir(), 'sharks-screens-'))
const wait = ms => new Promise(r => setTimeout(r, ms))
const port = await new Promise(r => { const s = createServer().listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)) }) })
const URL_ = `http://127.0.0.1:${port}`
let server, page, taps = 0, shots = 0, failed = 0, count = 0

// ------------------------------------------------ the desk and its camera
async function boot() {
  server = spawn(process.env.PYTHON || 'python', ['-B', join(HERE, 'audit_checks.py'), '--serve', folder, String(port)], { stdio: 'ignore' })
  for (let i = 0; i < 150; i++) { try { return await http('/desk/state') } catch { await wait(100) } }
  throw Error('The desk did not start')
}
const kill = () => new Promise(r => { server.once('exit', r); server.kill() })
async function http(path, body) {
  const r = await fetch(URL_ + path, body && { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  const d = await r.json()
  if (!r.ok) throw Error(d.error)
  return d
}
const state = () => http('/desk/state')
async function act(op, more = {}) {
  const m = (await state()).match
  return http('/desk/action', { op, ...(m && { key: m.key, revision: m.revision }), ...more })
}
async function until(ready, what) {
  for (let i = 0; i < 100; i++) { if (await ready()) return; await wait(50) }
  throw Error('Waited too long: ' + what)
}
async function start(more = {}, players = 2) {
  if ((await state()).running) await halt()
  const who = [['Ana', 'lime'], ['Ben', 'yellow'], ['Cy', 'blue'], ['Di', 'red']].map(([name, kit]) => ({ name, kit }))
  await http('/desk/action', { op: 'start', confirmed: true, arm: false, live: false, sources: [CLEAN], players: who.slice(0, players), ...more })
  if ((more.sources ?? [1]).length) await until(async () => (await state()).status === 'Tracking', 'tracking')
  await until(async () => (await score()) === '0-0' && !(await page.locator('#recent [data-edit]').count()), 'the new match on screen')
}
async function halt() { await act('stop'); await until(async () => !(await state()).running, 'the feed to stop') }
async function feed(...events) { appendFileSync(join(folder, 'cam.jsonl'), events.map(e => JSON.stringify(e) + '\n').join('')); await wait(100) }
async function see(facts = {}, finish = true) {
  const id = 'c' + ++shots
  await feed({ pending: true, capture_id: id, time: shots * 3, kit: null, aim: null, source: 'Camera' })
  if (finish) await feed({ capture_id: id, kind: 'Auto', source: 'Camera', pots: [], scratch: false, first: null, rails: null, time: shots * 3, duration: 2, estimated: !!facts.first, ...facts })
  await page.waitForFunction(([id, done]) => deskQueue.some(q => q.id === id && (!done || !q.pending)), [id, finish])
  return id
}

// ------------------------------------------------ the operator
const text = sel => page.locator(sel).first().innerText()
const shown = sel => page.locator(sel).first().isVisible()
const score = () => page.locator('#board .side strong').allInnerTexts().then(a => a.join('-'))
const atTable = () => text('#summary h2')
const balls = () => page.locator('#pots button').allInnerTexts().then(a => a.map(Number))
async function tap(sel) {
  await page.waitForFunction(() => !document.querySelector('.fresh:not([hidden])') && Date.now() - padAt > 500)
  await page.click(sel, { timeout: 4000 }); taps++
}
// Do something and wait until the desk has saved it and the page shows it.
async function saves(...sels) {
  const was = (await state()).match.revision
  for (const sel of sels) await tap(sel)
  await until(async () => (await state()).match.revision !== was, 'a saved decision')
  const now = (await state()).match.revision
  await page.waitForFunction(r => match?.revision === r && !calling, now)
}
const play = async () => { await tap('#startNow'); await page.waitForFunction(() => match.phase === 'playing') }
const confirm = async facts => { await see(facts); await saves('[data-call=confirm]') }
const call = what => `[data-call=${what}]`, ball = n => `#calls [data-ball="${n}"]`, shooter = i => `#calls [data-shooter="${i}"]`, kind = k => `#calls [data-kind="${k}"]`
const pad = n => `#pots [aria-label="Pocket ${n}"]`, padKind = k => `#entry [data-kind="${k}"]`, SAVE = '#addShot'
const go = name => page.click(`[data-page=${name}]`)

function T(id, title, ok, got) {
  count++; if (!ok) failed++
  if (!ok || process.env.VERBOSE) console.log(ok ? 'PASS' : 'FAIL', id, title, '|', JSON.stringify(got)?.slice(0, 700))
}
async function part(name, run) {
  const began = Date.now()
  try { await run() } catch (e) { T(name, 'ran to the end', false, e.message.slice(0, 900)); if (PICTURES) await page.screenshot({ path: join(PICTURES, 'stopped-' + name.replace(/\W+/g, '-') + '.png') }) }
  console.log(name, ((Date.now() - began) / 1000).toFixed(1) + ' s')
}

// ------------------------------------------------ one screen
// Nothing to scroll, nothing outside the screen or hidden inside a panel, and every control big enough for a finger.
const look = () => page.evaluate(() => {
  const bad = [], e = document.documentElement
  if (e.scrollHeight > innerHeight || document.body.scrollHeight > innerHeight + 1) bad.push('page is ' + Math.max(e.scrollHeight, document.body.scrollHeight) + ' px high')
  if (e.scrollWidth > innerWidth) bad.push('page is ' + e.scrollWidth + ' px wide')
  for (const b of document.querySelectorAll('button,a,select,input,textarea,summary')) {
    const r = b.getBoundingClientRect(), name = (b.id || b.textContent || b.ariaLabel || b.tagName).trim().slice(0, 30)
    if (!b.checkVisibility() || !r.width) continue
    if (r.top < 0 || r.left < 0 || r.bottom > innerHeight + .5 || r.right > innerWidth + .5) bad.push(name + ' is outside the screen')
    else {
      const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)
      if (!top || !(b.contains(top) || top.contains(b))) bad.push(name + ' is covered')
    }
    if (r.height < 43.5 || r.width < 43.5) bad.push(name + ' is ' + Math.round(r.width) + ' x ' + Math.round(r.height))
  }
  for (const id of ['side', 'calls', 'entry', 'board', 'controls']) {
    const p = document.getElementById(id)
    if (!p) bad.push('no ' + id)
    else if (p.checkVisibility() && p.scrollHeight > p.clientHeight + 1) bad.push(id + ' has to scroll')
  }
  return bad
})
async function fits(name) {
  for (const [width, height] of SIZES) {
    await page.setViewportSize({ width, height }); await wait(60)
    const bad = await look()
    T('M2 ' + width + 'x' + height, name, !bad.length, bad)
    if (PICTURES) await page.screenshot({ path: join(PICTURES, `${name.replace(/\W+/g, '-')}-${width}x${height}.png`) })
  }
  await page.setViewportSize({ width: 1920, height: 1080 })
}
async function oneScreen() {
  await fits('no match')
  await start()
  await fits('nothing waiting')
  await tap(padKind('Foul')); await fits('foul by hand')
  await page.click('#more > summary'); await fits('contact and rails by hand')
  await tap('#cancelForm')
  await see({ pots: [3], first: 1, rails: 5 }); await fits('a pot to confirm')
  await tap(kind('Foul')); await fits('foul on a call')
  await saves(kind('Legal'), call('save'))
  await see({ first: 1, rails: 0 }); await fits('a possible foul')
  await see({ pots: [], lost: [1, 2], first: 1, rails: 1 })
  await feed({ metrics: { ...METRICS, lost: 'lost' } }); await page.locator('#notices p').first().waitFor()
  await fits('camera lost and two calls')
  await saves(call('clean'))
  await fits('a question about hidden balls')
  await feed({ metrics: METRICS })
  await saves(call('reject'))
  await tap('#recent [data-edit]'); await fits('correct an earlier shot'); await tap('#cancelForm')
  await start({}, 4); await see({ pots: [2, 4], first: 1, rails: 3, kit: 'red' }); await fits('scotch doubles')
  // An upright tablet scrolls down, but never sideways, and the call comes first.
  await page.setViewportSize({ width: 820, height: 1180 }); await wait(60)
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), small = (await look()).filter(x => / x /.test(x))
  T('M2 820x1180', 'upright tablet', wide <= 0 && !small.length && (await page.locator(call('confirm')).boundingBox()).y < 1180, [wide, small])
  if (PICTURES) await page.screenshot({ path: join(PICTURES, 'upright.png') })
  await page.setViewportSize({ width: 1920, height: 1080 })
}

// ------------------------------------------------ how many taps
async function counted(id, title, most, facts, want, ...sels) {
  await see(facts); taps = 0; await saves(...sels)
  const row = (await state()).match.shots.at(-1), used = taps
  T(id, title + ' in ' + most, used <= most && Object.entries(want).every(([k, v]) => row[k] === v), [used, row.player, row.result, row.balls])
}
async function fewTaps() {
  await start({ break_start: false })
  await counted('TAP-1', 'Confirm a normal shot', 1, { pots: [1], first: 1 }, { result: 'Pot', balls: '1' }, call('confirm'))
  await counted('TAP-2', 'Wrong ball', 3, { pots: [2], first: 2 }, { balls: '3' }, ball(2), ball(3), call('save'))
  await counted('TAP-3', 'A ball was missed', 2, { pots: [2], first: 2 }, { balls: '2, 4' }, ball(4), call('save'))
  await counted('TAP-4', 'It was a foul', 3, { pots: [], first: 5, rails: 1 }, { result: 'Wrong first ball' }, kind('Foul'), kind('Wrong first ball'), call('save'))
  await counted('TAP-5', 'It was a scratch', 2, { pots: [], first: 5, rails: 1 }, { result: 'Scratch' }, kind('Scratch'), call('save'))
  await counted('TAP-6', 'It was a safety', 2, { pots: [], first: 5, rails: 1 }, { result: 'Safety' }, kind('Safety'), call('save'))
  await counted('TAP-7', 'Wrong player', 2, { pots: [5], first: 5 }, { player: 'Ana' }, shooter(0), call('save'))
  await counted('TAP-8', 'Wrong ball and wrong player', 4, { pots: [6], first: 6 }, { player: 'Ben', balls: '7' }, ball(6), ball(7), shooter(1), call('save'))
  await counted('TAP-9', 'Possible foul was none', 1, { first: 6, rails: 0 }, { result: 'Miss' }, call('clean'))
  await counted('TAP-10', 'Possible foul was another one', 2, { first: 6, rails: 0 }, { result: 'Scratch' }, kind('Scratch'), call('save'))
  taps = 0; await saves(SAVE)
  T('TAP-11', 'A miss by hand in 1', taps === 1 && (await state()).match.shots.at(-1).result === 'Miss', taps)
  taps = 0; await saves(pad(6), SAVE)
  T('TAP-12', 'A pot by hand in 2', taps === 2 && (await state()).match.shots.at(-1).balls === '6', taps)
  T('TAP-13', 'Shots by hand are not flagged for checking', !(await state()).match.shots.at(-1).review, '')

  // Half-entered work survives what the camera does meanwhile.
  await tap(pad(8)); await see({ pots: [9], first: 8 }, false); await wait(900)
  T('PAD-1', 'A new call does not replace a shot being entered', await shown('#entry') && (await page.getAttribute(pad(8), 'class')) === 'chosen' && (await text('#notices')).includes('waiting'), await text('#side'))
  await saves(SAVE)
  T('PAD-2', 'After saving, the waiting call is shown', await shown('#calls') && !(await shown('#entry')), await text('#side'))
  await saves(call('reject'))
  // A quick second tap must not decide the next call.
  await see({ pots: [], first: 9, rails: 1 }); await see({ pots: [9], first: 9 })
  const before = (await state()).match.shots.length
  await tap('#calls h2'); await page.locator(call('confirm')).dblclick(); await wait(700)
  T('PAD-3', 'A double tap decides one call', (await state()).match.shots.length === before + 1, '')
  await go('details'); await page.locator('#workspace').waitFor()
  T('PAD-4', 'Other pages show that a call waits', /Live match.*1/s.test(await text('[data-page=live]')), await text('[data-page=live]'))
  await page.locator('#log summary').first().click(); await page.click('#log [data-edit]')
  T('PAD-5', 'Edit in the full log opens the pad on the live desk', await shown('#liveDesk') && /^Shot \d/.test(await text('#entryTitle')), '')
  if (PICTURES) { await go('details'); await page.screenshot({ path: join(PICTURES, 'details.png'), fullPage: true }); await go('live') }
  await tap('#cancelForm')
  await until(async () => (await shown('#calls')) && !(await page.locator('.fresh:not([hidden])').count()), 'the call')
  const was = (await state()).match.shots.length; await page.evaluate(() => document.activeElement.blur())
  await page.keyboard.press('9'); await page.keyboard.press('9'); await page.keyboard.press('Enter')
  await until(async () => (await state()).match.shots.length === was + 1, 'the shot from the keyboard')
  T('KEY-1', 'Keys work: ball twice, then Enter', true, '')
  const now = (await state()).match.key; await start({ sources: [] })
  await go('history'); await page.click(`[data-report="${now}"]`); await page.waitForFunction(k => match?.key === k, now)
  T('PAD-6', 'An old match opens to read, without scoring buttons', await shown('#workspace') && !(await shown('#liveDesk')), '')
  await go('live'); await page.waitForFunction(k => match?.key !== k, now)
  T('PAD-7', 'Live match goes back to the current match', (await score()) === '0-0' && await shown('#entry'), await text('#side'))
}

// ------------------------------------------------ the three QA cycles
async function throughSetup(rules) {
  await go('setup'); await page.selectOption('#mode', 'Recording'); await page.selectOption('#src', CLEAN)
  const next = () => page.click('#forward')
  await next(); await next(); await next(); await next(); await page.uncheck('#autoAssign'); await next()
  for (const [i, n] of [[0, 'Ana'], [1, 'Ben']]) await page.locator('#roster .name').nth(i).fill(n)
  await next(); await page.check('#confirmed'); await next(); await page.selectOption('#opening', 'Break · Team A')
  if (rules) await page.selectOption('#ruleset', rules)
  if (rules && PICTURES) await page.screenshot({ path: join(PICTURES, 'rules.png') })
  await page.uncheck('#arm'); await next(); await next(); await next(); await next()
  await until(async () => (await state()).status === 'Tracking', 'the match from the setup pages')
}
async function normal() {
  await throughSetup()
  await page.locator('#liveDesk').waitFor()
  T('QA1-01', 'Start a match in the setup pages', (await score()) === '0-0' && (await atTable()) === 'Ana', await text('#board'))
  await confirm({ pots: [3], first: 1, rails: 5 })
  T('QA1-02', 'Legal break pots a ball', (await atTable()) === 'Ana' && !(await balls()).includes(3), await balls())
  await see({ first: 1, rails: 2 }); taps = 0; await saves(call('confirm'))
  T('QA1-03', 'Miss passes the turn', (await atTable()) === 'Ben', await atTable())
  T('QA1-04', 'Accept a camera call', taps === 1 && !(await page.locator('#recent .warn').count()), taps)
  for (const n of [1, 2, 4, 5, 6, 7, 8, 9]) await confirm({ pots: [n], first: n, rails: 1 })
  T('QA1-05', 'Run-out ends the rack', (await score()) === '0-1' && /rack\s*2/i.test(await text('#board')), await text('#board'))
  await play()
  await go('details')
  const [file] = await Promise.all([page.waitForEvent('download'), page.click('#export')])
  T('QA1-06', 'Excel report', readFileSync(await file.path()).subarray(0, 2).toString() === 'PK', '')
  T('QA1-07', 'Log on screen agrees with the match', await page.locator('#log details').count() === (await state()).match.shots.length, '')
  await go('players'); await page.locator('#library button:has-text("Ben")').last().click(); await page.waitForFunction(() => $('career').innerText.includes('balls'))
  T('QA1-08', 'Career totals', /1 racks .* 8 balls/.test(await text('#career')), await text('#career'))
  const cast = await page.context().newPage(); await cast.goto(URL_ + '/desk/broadcast'); await cast.getByText('Ben').first().waitFor()
  T('QA1-09', 'Broadcast shows the match', /ben/i.test(await cast.innerText('body')), ''); await cast.close()
  await go('live'); await tap('#stop'); await until(async () => !(await state()).running, 'stop')
  T('QA1-10', 'Stopping the feed keeps the match', (await score()) === '0-1', await score())
}
async function complex() {
  await start({}, 4)
  await confirm({ first: 1, rails: 4 }); await confirm({ first: 1, rails: 2 })
  T('QA2-01', 'Scotch doubles order', (await atTable()) === 'Cy', await atTable())
  await start()
  await confirm({ pots: [1], first: 1, rails: 5 }); await confirm({ pots: [9], first: 2, rails: 1 })
  T('QA2-02', 'Combination 2 to 9', (await score()) === '1-0', await score())
  await play(); await confirm({ pots: [1], first: 1, rails: 5 }); await confirm({ pots: [9], scratch: true, first: 2 })
  T('QA2-03', '9 potted with a scratch', (await score()) === '1-0' && /ball in hand/i.test(await text('#summary')) && (await balls()).includes(9), await text('#summary'))
  await saves('#undo')
  T('QA2-04', 'Undo, and the call waits again', (await atTable()) === 'Ana' && await shown('#calls') && !/ball in hand/i.test(await text('#summary')), await text('#side'))
  await saves(call('reject')); await tap('#push'); await page.waitForFunction(() => match.push_pending)
  await see({ first: null }); await saves(call('confirm')); const choice = await shown('#pass'); await saves('#pass')
  T('QA2-05', 'Push-out, then pass back', choice && (await atTable()) === 'Ana', await atTable())
  await confirm({ pots: [2, 3], first: 2, rails: 1 })
  T('QA2-06', 'Two balls in one shot', !(await balls()).some(n => [2, 3].includes(n)), await balls())
  await see({ pots: [9] })
  const open = (await http('/desk/public')).match.score.join('-')
  T('QA2-07', 'An uncertain 9 waits for the operator', (await score()) === '1-0' && open === '1-0', [await score(), open])
  const had = (await state()).match.shots.length; await saves(call('reject'))
  T('QA2-08', 'Reject a wrong camera call', !(await shown('#calls')) && (await state()).match.shots.length === had, '')
  await tap('#recent [data-edit] >> nth=1'); await saves(padKind('Legal'), SAVE)
  T('QA2-09', 'Correct an earlier shot', (await state()).match.shots.at(-2).result === 'Miss' && (await state()).match.shots.length === had, (await state()).match.shots.at(-2).result)
  await start({ race_to: 9 }); await halt()
  for (let i = 0; i < 9; i++) { if (i) await play(); await saves(pad(9), SAVE) }
  T('QA2-10', 'A race to 9 closes at 9', (await score()) === '9-0' && /Ana wins/.test(await text('#side')), await text('#side'))
  await start()
  for (let i = 0; i < 3; i++) { await see({ first: 1, rails: 0 }); await see({ first: 1, rails: 2 }) }
  T('QA2-11', 'Estimated fouls alone cannot award a rack', (await score()) === '0-0' && /1 of 6/.test(await text('#calls')), await text('#calls'))
}
async function failure() {
  await start(); await confirm({ pots: [1], first: 1, rails: 5 })
  await see({}, false); await feed({ die: 1 }); await page.waitForFunction(() => $('status').textContent.startsWith('Capture error'))
  T('QA3-01', 'Camera dies during a shot', (await page.locator('.cap.warn #status').count()) === 1 && (await page.locator('#recent [data-edit]').count()) === 1, await text('#status'))
  await saves(kind('Legal'), call('save'))
  T('QA3-02', 'Operator finishes the open shot', (await state()).match.shots.at(-1).result === 'Miss', '')
  await saves(pad(2), SAVE)
  T('QA3-03', 'Score by hand without a camera', !(await balls()).includes(2), await balls())
  const was = [await score(), await page.locator('#recent').innerText()]
  await kill(); await page.waitForFunction(() => $('status').textContent === 'Connection unavailable'); await boot()
  await page.waitForFunction(() => $('status').textContent !== 'Connection unavailable')
  T('QA3-04', 'Desk killed and started again, page still open', String(was) === String([await score(), await page.locator('#recent').innerText()]), was)
  await act('resume', { sources: [CLEAN], live: false }); await page.waitForFunction(() => $('status').textContent === 'Tracking')
  T('QA3-05', 'Resume tracking after a restart', await shown('#stop'), await text('#status'))
  await see({}, false); await kill(); await boot(); await act('resume', { sources: [CLEAN], live: false })
  await until(async () => (await state()).status === 'Tracking', 'tracking'); const newer = await see({ pots: [3], first: 3, rails: 1 })
  const old = await text('#calls'); await saves(kind('Legal'), call('save'))
  T('QA3-06', 'Settle a shot that a crash interrupted', /interrupted/i.test(old) && (await page.evaluate(() => deskQueue.map(q => q.id).join())) === newer, old)
  await saves(call('reject'))
  const had = (await state()).match.shots.length; await wait(600)
  await page.locator(SAVE).dblclick(); await wait(700)
  T('QA3-07', 'A double click saves one shot', (await state()).match.shots.length === had + 1, (await state()).match.shots.length - had)
  const first = (await state()).match.key; await start(); await halt()
  await go('history'); await page.click(`[data-reopen="${first}"]`); await page.waitForFunction(k => match?.key === k, first); await page.locator('#liveDesk').waitFor()
  T('QA3-08', 'Go back to an unfinished match', await shown('#liveDesk'), '')
  const store = join(folder, 'matches'), other = readdirSync(store).find(n => /^[0-9a-f]{32}\.json$/.test(n) && !n.startsWith(first)), good = readFileSync(join(store, other))
  writeFileSync(join(store, other), good.subarray(0, 40)); await go('history'); await page.locator(`[data-restore="${other.slice(0, 32)}"]`).waitFor()
  T('QA3-09', 'One damaged old match file', (await text('#reports')).includes('damaged'), '')
  await page.click(`[data-restore="${other.slice(0, 32)}"]`); await page.locator(`[data-report="${other.slice(0, 32)}"]`).waitFor()
  T('QA3-10', 'Restored, and both are listed', await page.locator('[data-report]').count() >= 2, '')
}

// ------------------------------------------------ the SBA 1.2 choice (singles, starts off)
async function sba() {
  const names = sel => page.locator(sel).allInnerTexts().then(a => a.join(','))
  await start({ break_start: false, profile: 'SBA-1.2' })
  await page.waitForFunction(() => match?.profile === 'SBA-1.2') // the last match can look the same
  T('SBA-1', 'By hand the result has to be chosen', await names('#padKinds button') === 'Miss,Safety,No attempt,Scratch,Foul…' && await page.locator(SAVE).isDisabled(), await names('#padKinds button'))
  await fits('SBA nothing waiting')
  await tap(pad(1)); T('SBA-2', 'With a ball down it is no foul or a foul', await names('#padKinds button') === 'No foul,Scratch,Foul…' && (await text(SAVE)) === 'Save pot 1', [await names('#padKinds button'), await text(SAVE)])
  await saves(SAVE)
  await see({ first: 2, rails: 0, estimated: true }); await fits('SBA no ball went down')
  const before = (await state()).match.revision
  await page.waitForFunction(() => Date.now() - shownAt > 600); await page.keyboard.press('Enter'); await wait(200)
  T('SBA-3', 'A call without a pot cannot be confirmed blindly', !(await page.locator(call('confirm')).count()) && (await state()).match.revision === before && !(await text('#calls')).includes('Possible foul'), await text('#calls'))
  taps = 0; await saves(kind('Miss'), call('save'))
  let row = (await state()).match.shots.at(-1)
  T('SBA-4', 'Miss in 2 taps', row.result === 'Miss' && taps === 2, [row.result, taps])
  await see({ pots: [3], first: 3, estimated: true })
  T('SBA-5', 'It says what it saw and calls no foul', (await text('#calls')).includes('possible wrong first ball') && await shown(call('confirm')), await text('#calls'))
  await tap(ball(3)); T('SBA-6', 'Taking the ball away asks for the result again', !(await page.locator(call('save')).count()), await text('#callActions'))
  await saves(ball(3), call('save'))
  row = (await state()).match.shots.at(-1); T('SBA-7', 'And back is a pot', row.result === 'Pot' && row.balls === '3', row.result)
  await see({ pots: [9], scratch: true, first: 2 }); await fits('SBA scratch with the 9')
  T('SBA-8', 'The button says that the 9 goes back', (await text(call('confirm'))).includes('9 goes back'), await text(call('confirm')))
  await saves(call('confirm'))
  T('SBA-9', 'The 9 is back', (await state()).match.remaining.includes(9), (await state()).match.remaining)
  await tap(pad(9)); await tap(padKind('Scratch'))
  T('SBA-10', 'The same by hand', (await text(SAVE)).includes('9 goes back'), await text(SAVE))
  await saves(SAVE)
  await tap('#recent [data-edit]'); T('SBA-11', 'An earlier shot opens with its own result', await page.locator(padKind('Scratch')).getAttribute('aria-pressed') === 'true', await names('#padKinds button')); await tap('#cancelForm')
  await see({ first: 2, fallback: true }); T('SBA-12', 'It says when the player camera was away', (await text('#calls')).includes('player camera was away'), await text('#calls'))
  await feed({ metrics: { ...METRICS, fallback: true } }); await page.locator('#notices p').first().waitFor()
  await fits('player camera away'); await feed({ metrics: METRICS }); await saves(kind('No attempt'), call('save'))
  await start({ profile: 'SBA-1.2' }); await see({ rails: 5 })
  T('SBA-13', 'A break is never a safety', !(await page.locator(kind('Safety')).count()) && await shown(kind('Miss')), await names('#calls [data-kind]'))
  await fits('SBA break without a pot'); await saves(kind('Miss'), call('save'))
  T('SBA-14', 'The match says which rules it uses', (await page.locator('#raceTo').textContent()).includes('SBA 1.2'), '')
  await halt()
  const pick = await page.evaluate(() => {
    const seen = [], note = () => { openingUI(); seen.push([$('ruleset').value, $('ruleset').disabled, $('ruleText').textContent.includes('trial rules')]) }
    note(); $('ruleset').value = 'SBA-1.2'; note(); $('format').selectedIndex = 1; note(); $('format').selectedIndex = 0; note()
    return JSON.stringify(seen)
  })
  T('SBA-15', 'Off at first, only for singles', pick === JSON.stringify([['', false, false], ['SBA-1.2', false, true], ['', true, false], ['', false, false]]), pick)
  await throughSetup('SBA-1.2')
  T('SBA-16', 'Chosen on the setup page', (await state()).match.profile === 'SBA-1.2', (await state()).match.profile)
}

const browser = await chromium.launch({ channel: 'msedge' })
try {
  await boot()
  page = await (await browser.newContext({ viewport: { width: 1920, height: 1080 } })).newPage()
  page.setDefaultTimeout(6000)
  page.on('pageerror', e => T('page', 'no script errors', false, e.message))
  page.on('dialog', d => d.accept())
  await page.goto(URL_); await page.locator('#sections').waitFor(); await go('live')
  for (const [name, run] of [['One screen', oneScreen], ['Taps', fewTaps], ['Normal match', normal], ['Complex play', complex], ['Failure and recovery', failure], ['SBA rules', sba]].filter(p => ONLY.test(p[0])))
    await part(name, async () => { if (await page.locator('[data-page=live]').count()) await go('live'); await run() })
} finally {
  await browser.close(); await kill()
  try { rmSync(folder, { recursive: true, force: true }) } catch { console.log('Left behind: ' + folder) }
}
console.log(`${count - failed} of ${count} passed`)
process.exit(failed ? 1 : 0)
