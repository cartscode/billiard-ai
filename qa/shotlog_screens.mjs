// The shot logger in a real browser, worked through like an operator would, on the practice table.
//
//   node qa/shotlog_screens.mjs [folder for pictures]
//
// Needs Playwright and Microsoft Edge (set PLAYWRIGHT and PYTHON as for qa/screens.mjs). Nothing is downloaded.
import { spawn } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import { createRequire } from 'node:module'
import { createServer } from 'node:net'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT || 'playwright')
const ROOT = fileURLToPath(new URL('..', import.meta.url)), PICTURES = process.argv[2]
const folder = mkdtempSync(join(tmpdir(), 'shotlog-')), wait = ms => new Promise(r => setTimeout(r, ms))
const port = await new Promise(r => { const s = createServer().listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => r(p)) }) })
const at = `http://127.0.0.1:${port}`
const server = spawn(process.env.PYTHON || 'python', [join(ROOT, 'run_shotlog.py'), '--practice', '--port', port, '--data', folder, '--videos', folder, '--players', join(folder, 'none.json')], { stdio: 'ignore' })
let bad = 0, n = 0, seen = []
const check = (ok, what) => { n++; if (!ok) bad++; console.log(ok ? '  ok  ' : 'FAILED', what) }
const get = async p => (await fetch(at + '/api/v1' + p)).json()
async function until(f, what, s = 45) { for (let i = 0; i < s * 10; i++) { try { if (await f()) return true } catch { /* not yet */ } await wait(100) } check(false, 'waited too long: ' + what); return false }
const browser = await chromium.launch({ channel: 'msedge' })
try {
  await until(() => get('/state'), 'the logger')
  const page = await browser.newPage({ viewport: { width: 1600, height: 900 } }), errors = []; page.setDefaultTimeout(8000)
  page.on('console', m => m.type() === 'error' && !/favicon/.test(m.location().url) && errors.push(m.text())); page.on('pageerror', e => errors.push(String(e)))
  const click = name => page.getByRole('button', { name, exact: true }).click({ timeout: 5000 })
  const shot = name => PICTURES && page.screenshot({ path: join(PICTURES, name + '.png') })
  const text = s => page.locator(s).innerText()
  seen = errors; await page.goto(at)

  await page.locator('#begin').waitFor()
  check(true, 'setup opens by itself when there is no match')
  await click('Use these players')
  await until(async () => /name/.test(await text('#problem')), 'a refusal')
  check(/Every player needs a name/.test(await text('#problem')), 'missing names are refused in words')
  for (const [i, [name, shirt]] of [['Ana <b>', 'red'], ['Ben', 'blue']].entries()) {
    await page.locator(`[data-seat="${i}"][data-k=name]`).fill(name); await page.locator(`[data-seat="${i}"][data-k=shirt]`).fill(shirt)
  }
  await shot('1-players')
  await click('Use these players'); await click('Show the picture')
  await until(async () => await page.locator('#boxes button').count() === 3, 'three people')
  check(await page.locator('[data-teach="0"]').isDisabled(), 'a shirt cannot be taught before a person is chosen')
  const who = [['This is Ana <b>', 0], ['This is Ben', 1], ['Not a player', 2]]
  for (const [name, i] of who) {
    const boxes = await page.locator('#boxes button').evaluateAll(all => all.map(b => [b.getBoundingClientRect().left, b.dataset.track]).sort((a, b) => a[0] - b[0]))
    await page.locator(`#boxes [data-track="${boxes[i][1]}"]`).click(); await click(name)
  }
  await until(async () => (await get('/state')).shirts.counts.join() === '24,24', 'the shirts')
  await until(async () => /Using the shirts you taught/.test(await text('#shirts')), 'the method')
  check((await text('#boxes')).includes('Ana <b>'), 'the picture names the people it knows, and markup in a name stays text')
  await shot('2-shirts')
  // the practice film from its beginning: Start logging alone would go on where the picture is
  await click('Stop')
  await until(async () => !(await get('/state')).running && await page.locator('#stop').isHidden(), 'the stop')
  await page.locator('#begin2').click()
  if (!await until(async () => (await get('/state')).phase === 'playing', 'logging', 10)) {
    const state = await get('/state')
    throw Error([state.status, state.phase, state.problem, await text('#problem')].join(' '))
  }
  check(await until(() => page.locator('#setup').isHidden(), 'the setup to close', 5), 'setup makes room when logging starts')
  await until(async () => await page.locator('#live img').evaluate(i => i.naturalWidth > 1000), 'the picture')
  await until(async () => (await get('/state')).current, 'a running shot')
  await until(async () => /Shot in progress: Ana/.test(await text('#live .extra')), 'the live shooter', 5)
  check(true, 'the live view names the shooter while the shot runs')

  // sections move while the match runs
  const box = async id => page.locator('#' + id).boundingBox()
  const places = () => page.evaluate(() => [...document.querySelectorAll('.card')].map(c => c.id + c.style.cssText).join())
  check(await page.locator('#stats').isHidden(), 'statistics start out of the way')
  await page.locator('#sections summary').click()
  await page.locator('#sectionList input[value=stats]').check()
  await page.locator('#sections summary').click()
  const before = await box('stats'), log = await box('log')
  await page.mouse.move(before.x + 20, before.y + 20); await page.mouse.down(); await page.mouse.move(before.x + 20, before.y - 200, { steps: 6 }); await page.mouse.up()
  check((await box('stats')).y < before.y - 100, 'a section can be dragged')
  const all = async () => Promise.all(['live', 'score', 'check', 'log', 'stats', 'replay'].map(box))
  const apart = b => b.every((a, i) => b.every((c, j) => i >= j || a.x + a.width <= c.x + 1 || c.x + c.width <= a.x + 1 || a.y + a.height <= c.y + 1 || c.y + c.height <= a.y + 1))
  check(apart(await all()), 'sections never overlap after a move')
  await page.locator('#log .corner').scrollIntoViewIfNeeded(); const now = await box('log')
  await page.mouse.move(now.x + now.width - 6, now.y + now.height - 6); await page.mouse.down(); await page.mouse.move(now.x + now.width + 260, now.y + now.height - 100, { steps: 6 }); await page.mouse.up()
  check((await box('log')).width > log.width + 100 && apart(await all()), 'a section can be resized')
  await page.getByRole('button', { name: 'Move or resize Score' }).focus(); const s0 = await box('score')
  await page.keyboard.press('Shift+ArrowDown')
  check((await box('score')).height > s0.height && apart(await all()), 'the keyboard can do the same')
  const kept = await places()
  await page.reload(); await until(async () => await page.locator('#logBox').count(), 'the page')
  check((await places()) === kept, 'the arrangement is kept')
  await click('Sections').catch(() => page.locator('#sections summary').click())
  await page.locator('#sectionList input[value=stats]').uncheck(); check(await page.locator('#stats').isHidden(), 'a section can be hidden')
  await click('Reset layout')
  check(await page.locator('#stats').isHidden(), 'reset restores the detection-first layout')
  await page.locator('#sectionList input[value=stats]').check()
  check(await page.locator('#stats').isVisible() && apart(await all()), 'the layout can be reset')
  await page.locator('#sections summary').click()

  await until(async () => (await get('/state')).revision?.startsWith('5'), 'five shots')
  await until(async () => await page.locator('#logBox tbody tr').count() === 5, 'five rows')
  const names = await page.locator('#logBox tbody tr td:nth-child(4)').allInnerTexts()
  check(names.join() === 'Ana <b>,Predicted: Ben,Ben,Ana <b>,Ana <b>', 'four shots have the right player and the unclear one is only predicted: ' + names)
  check(/Who played/.test(await text('#check')) && /Ben\s+by turn order/.test(await text('#check')), 'the unclear shot is asked, with turn order only as a hint')
  await shot('3-match')
  await page.locator('#check [data-name="1"]').click()
  await until(async () => /Nothing to check/.test(await text('#check')), 'the answer')
  check((await page.locator('#stats tbody tr').nth(1).locator('td').nth(1).innerText()) === '2', 'one tap fixes the player and the statistics')
  const score = async () => (await page.locator('#score .score b').allInnerTexts()).join('-'), stage = () => text('#stage')
  check(await score() === '0-0' && /Did the rack end/.test(await stage()), 'a potted 9 gives no point before the operator agrees')
  check(await page.locator('#logBox tbody tr').count() === 5, 'the rack in question stays in view')
  await shot('3b-rack-end')
  await page.locator('#score [data-win="0"]').dblclick(); await until(async () => await score() === '1-0', 'the point')
  check(await score() === '1-0', 'a double click gives one point')
  check(await page.locator('#logBox tbody tr').count() === 0 && /No shots in rack 2 yet/.test(await text('#logBox')), 'the log starts empty for the new rack')
  await page.locator('#rackView').selectOption('previous')
  check(await page.locator('#logBox tbody tr').count() === 5, 'the previous rack is still there')
  await shot('3c-previous-rack')

  await page.locator('#logBox tbody tr').first().getByRole('button', { name: /See/ }).click()
  await until(async () => await page.locator('#replayBox img').evaluate(i => i.naturalWidth > 500), 'the replay')
  check(true, 'a shot can be replayed')
  await page.locator('#logBox tbody tr').first().getByRole('button', { name: /Correct/ }).click()
  await page.locator('#editor [data-ball="9"]').click(); await shot('4-correct'); await page.locator('#save').click()
  await until(async () => await score() === '0-0', 'the new score')
  check(true, 'taking the 9 away takes the rack away')
  await click('Undo last change'); await until(async () => await score() === '1-0', 'undo')
  check(true, 'undo brings it back')
  await page.locator('#rackView').selectOption('current')
  await click('Add a shot'); await page.locator('#editor [data-player="1"]').click(); await page.locator('#result').selectOption('safety'); await page.locator('#save').click()
  await until(async () => await page.locator('#logBox tbody tr').count() === 1, 'the added shot')
  check(/^01\s+6/.test(await page.locator('#logBox tbody tr').first().innerText()) && /Safety/.test(await page.locator('#logBox tbody tr').first().innerText()), 'the next shot is shot 01 of rack 2 and shot 6 of the match')

  // a correction that would move later shots is shown first
  await page.locator('#rackView').selectOption('1')
  await page.locator('#logBox tbody tr').first().getByRole('button', { name: /Correct/ }).click()
  await page.locator('#editor [data-ball="9"]').click(); await page.locator('#end').selectOption(''); await page.locator('#save').click()
  await page.locator('#agree[open]').waitFor(); await shot('4b-review')
  check(/shots 6 move/.test(await text('#agree')) && /1 – 0 becomes 0 – 0/.test(await text('#agree')), 'the consequences are shown before anything changes')
  await click('Leave it'); check(await score() === '1-0', 'and nothing changes when the operator says no')
  await page.locator('#cancel').click()
  await page.locator('#rackView').selectOption('current')

  // recognition details
  await page.locator('#sections summary').click(); await page.locator('#sectionList input[value=seen]').check(); await page.locator('#sections summary').click()
  await until(async () => /Pictures checked for people/.test(await text('#seen')), 'the details')
  check(/Shirt recognised/.test(await text('#seen')) && apart(await all()), 'the recognition details can be shown')
  await page.locator('[data-layer=players]').uncheck(); await until(async () => (await get('/state')).overlays.players === false, 'the layer')
  check((await get('/state')).overlays.balls === true, 'each layer has its own switch')
  await shot('4c-details')
  await page.locator('#logBox tbody tr').first().getByRole('button', { name: /Correct/ }).click(); await page.locator('#remove').click()
  await until(async () => await page.locator('#logBox tbody tr').count() === 0, 'the removal'); check(true, 'and removed')

  for (const [w, h] of [[1920, 1080], [1366, 768], [1024, 768], [390, 844]]) {
    await page.setViewportSize({ width: w, height: h }); await wait(250)
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
    const small = await page.evaluate(() => [...document.querySelectorAll('button,summary')].filter(b => b.offsetParent && !b.matches('.grip') && b.getBoundingClientRect().height < 31).map(b => b.textContent))
    check(wide <= 0 && !small.length, `${w} x ${h}: nothing sticks out and buttons are large enough ${small} ${wide > 0 ? wide : ''}`)
    await shot(`5-${w}`)
  }
  server.kill(); await page.setViewportSize({ width: 1600, height: 900 })
  await until(async () => /not answering/.test(await text('#problem')), 'the warning', 8)
  check(true, 'a stopped logger is said plainly')
  const real = errors.filter(e => !/ERR_CONNECTION|Failed to fetch|400 \(|409 \(/.test(e)); check(!real.length, 'no errors in the page ' + real.slice(0, 3))
} catch (e) { check(false, e.message.slice(0, 400)); console.log(seen.slice(0, 4)) } finally {
  await browser.close(); server.kill(); await wait(500); rmSync(folder, { recursive: true, force: true })
  console.log(`${n - bad} of ${n} checks passed`); process.exitCode = bad ? 1 : 0
}
