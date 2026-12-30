// From the preview to the log without a restart, marked screens, corrections and looking again, in a real browser.
//
//   node qa/shotlog_continue.mjs [folder for pictures]
//
// The film is drawn (qa/shotlog_film.py). The networks are replaced, the rest of the route is the real one.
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
const server = spawn(process.env.PYTHON || 'python', [join(ROOT, 'qa', 'shotlog_film.py'), port, folder], { stdio: 'ignore', cwd: ROOT })
let bad = 0, n = 0
const check = (ok, what) => { n++; if (!ok) bad++; console.log(ok ? '  ok  ' : 'FAILED', what) }
const get = async p => (await fetch(at + '/api/v1' + p)).json()
async function until(f, what, s = 40) { for (let i = 0; i < s * 10; i++) { try { if (await f()) return true } catch { /* not yet */ } await wait(100) } check(false, 'waited too long: ' + what); return false }
const browser = await chromium.launch({ channel: 'msedge' }), errors = []
try {
  await until(() => get('/state'), 'the logger')
  const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } }); page.setDefaultTimeout(8000)
  page.on('pageerror', e => errors.push(String(e)))
  const click = name => page.getByRole('button', { name, exact: true }).click(), text = s => page.locator(s).innerText()
  const shot = name => PICTURES && page.screenshot({ path: join(PICTURES, name + '.png') })
  const step = () => page.locator('#steps [aria-current]').innerText()
  await page.goto(at); await page.locator('#begin').waitFor()
  for (const [i, [name, shirt]] of [['Ana', 'red'], ['Ben', 'blue']].entries()) { await page.locator(`[data-seat="${i}"][data-k=name]`).fill(name); await page.locator(`[data-seat="${i}"][data-k=shirt]`).fill(shirt) }
  await page.locator('#operator').fill('Robin'); await click('Use these players'); await click('Show the picture')
  await until(async () => await page.locator('#boxes button').count() >= 2, 'boxes'); check(await step() === 'Check the picture', 'the page says where the match is')
  const session = (await get('/state')).session
  await until(async () => /Camera · \d+ balls.*6\/6 pockets/.test(await text('#cameraCount')), 'camera inventory during preview', 5)
  check(await page.locator('#cameraCount').isVisible(), 'the preview shows camera counts separately from the log')

  // a screen, first as a rectangle, then by its corners
  await click('Mark an area'); await page.locator('#people').scrollIntoViewIfNeeded(); let pic = await page.locator('#people').boundingBox()
  const spot = (x, y) => [pic.x + pic.width * x, pic.y + pic.height * y]
  await page.mouse.move(...spot(0.02, 0.03)); await page.mouse.down(); await page.mouse.move(...spot(0.12, 0.09), { steps: 4 }); await page.mouse.up()
  await click('Save this area'); await until(async () => (await get('/state')).areas.rows.length === 1, 'the first area')
  await click('Mark an area'); await page.locator('#people').scrollIntoViewIfNeeded(); pic = await page.locator('#people').boundingBox()
  for (const c of [[0.9, 0.03], [0.98, 0.03], [0.98, 0.12], [0.93, 0.14]]) await page.mouse.click(...spot(...c))
  await page.locator('#areaKind').selectOption('poster'); await click('Save this area')
  await until(async () => (await get('/state')).areas.rows.length === 2, 'the second area')
  const areas = (await get('/state')).areas.rows
  check(areas[0].points.length === 4 && areas[1].points.length === 4 && areas[1].kind === 'poster' && Math.abs(areas[1].points[0][0] - 0.9) < 0.01, 'screens are marked with a rectangle or corner by corner')
  check(await page.locator('#people svg polygon').count() === 2, 'marked areas are drawn over the picture'); await shot('8-areas')
  await page.getByRole('button', { name: 'Remove area 2' }).click(); await until(async () => (await get('/state')).areas.rows.length === 1, 'the removal')

  await until(async () => {
    const s = await get('/state'), i = s.shirts.counts.findIndex(c => c < 12)
    if (i < 0) return true
    const mine = s.shirts.learning ? null : s.people.find(p => p.shirt === i) || s.people.find(p => p.shirt == null && !p.said)
    if (mine) {  // the box says which of the two it is: red waits at the top, blue at the bottom
      const who = mine.shirt ?? (mine.box[0] < 250 ? +(mine.box[1] > 500) : null)
      if (who === i) { await page.locator(`#boxes [data-track="${mine.track}"]`).click({ timeout: 1000 }); await page.locator(`[data-teach="${i}"]`).click({ timeout: 1000 }) }
    }
  }, 'the shirts', 40)

  // the start: the running picture simply goes on
  const before = await get('/state')
  await page.locator('#startLog').dblclick()
  await until(async () => (await get('/state')).mode === 'official', 'the logging')
  const after = await get('/state')
  check(after.session === session && after.switches.length === 1 && after.seconds >= before.seconds && after.switches[0].time >= before.seconds, `Start logging goes on at ${after.switches[0].time.toFixed(1)} s, after ${before.seconds} s of preview, also with a double click`)
  let loads = 0; const count = r => { if (/people\.jpg/.test(r.url())) loads++ }
  await until(() => page.locator('#setup').isHidden(), 'the setup to close', 5); await wait(600); page.on('request', count); await wait(1500); page.off('request', count)
  check(!loads, 'the setup picture is not loaded behind the closed setup ' + (loads || ''))
  await page.reload(); await page.locator('#pause').waitFor()
  check((await get('/state')).session === session && (await get('/state')).mode === 'official', 'a reload of the page changes nothing')
  await click('Pause logging'); await until(async () => await step() === 'Paused', 'the pause'); const paused = (await get('/state')).seconds; await wait(700)
  check((await get('/state')).seconds > paused, 'the picture goes on while the logging is paused'); await click('Continue logging')
  await until(async () => (await get('/state')).mode === 'official', 'going on')
  await click('Hold the video'); await wait(400); const held = (await get('/state')).seconds; await wait(600)
  check((await get('/state')).seconds === held, 'the video can be held'); await click('Play the video')
  await until(async () => (await get('/state')).match.shots.length >= 2, 'two shots', 70)
  const s = await get('/state'), first = s.match.shots[0]
  check(first.time > after.switches[0].time && new Set(s.match.shots.map(x => x.time)).size === s.match.shots.length, 'the first shot is a stroke from after the start, and each is there once')
  await shot('9-logging')

  // a correction: what it teaches, the log of corrections, the review and undo
  await page.locator('#logBox tbody tr').last().getByRole('button', { name: /Correct/ }).click()
  await page.locator('#editor [data-player="' + (first.player ?? 0) + '"]').click(); await page.locator('#why').fill('checked on the video'); await page.locator('#save').click()
  await until(async () => await page.locator('#lesson').count() === 1, 'what was learned'); check(/learned from this shot/.test(await text('#lesson')), 'the page says what a correction taught: ' + (await text('#lesson')).split('\n')[0])
  await page.locator('#lesson [data-seen-lesson]').click(); await until(async () => await page.locator('#lesson').count() === 0, 'the note to go')
  await until(async () => /checked on the video/.test(await text('#fixes')), 'the correction log')
  check(/Robin/.test(await text('#fixes')) && /To review/.test(await text('#fixes')), 'the correction log names the operator, the reason and the training state')
  await page.locator('#fixes [data-w=text]').fill('nothing like this'); await until(async () => /No corrections here/.test(await text('#fixes .rows')), 'the search'); await page.locator('#fixes [data-w=text]').fill('video')
  await until(async () => await page.locator('#fixes tbody tr').count() === 1, 'the search result'); check(true, 'the correction log can be searched')
  await click('Approve'); await until(async () => /Approved/.test(await text('#fixes tbody')), 'the review'); check(true, 'a sample is approved with one click')
  await page.locator('#fixes details summary').click(); check(/Sample [0-9a-f]{32}: to review .* → approved/.test((await text('#fixes details')).replace(/\s+/g, ' ')), 'the details show where the sample comes from'); await shot('10-corrections')
  await page.locator('#fixes [data-w=text]').fill(''); await click('Undo last change')
  await until(async () => /Withdrawn/.test(await text('#fixes tbody')), 'the withdrawal'); check(true, 'undo takes the sample out of the training')

  // looking again
  await click('Check a part again'); await page.locator('#from').fill('0'); await page.locator('#to').fill('8'); const shots = (await get('/state')).match.shots.length
  await click('Check it'); await until(async () => /New shot|Nothing is different/.test(await text('#again')), 'the check', 40)
  check(/New shot/.test(await text('#again')) && (await get('/state')).match.shots.length === shots, 'the break from before the start is found, and nothing changes by itself'); await shot('11-again')
  await page.locator('#again input[type=checkbox]').first().check(); await click('Take the chosen changes'); await click('Change it')
  await until(async () => (await get('/state')).match.shots.length === shots + 1, 'the new shot'); const now = (await get('/state')).match.shots
  check(now[0].time < first.time && now[0].name === 'Ana' && now[0].break, 'the chosen shot goes to its place in the log')
  await click('Close'); await until(async () => !(await get('/state')).frozen, 'the video to go on'); check(true, 'the video goes on afterwards')
  for (const [w, h] of [[1600, 1000], [1100, 800], [760, 1000], [390, 844]]) {
    await page.setViewportSize({ width: w, height: h }); await wait(250)
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
    check(wide <= 0, `${w} x ${h}: nothing sticks out ${wide > 0 ? wide : ''}`)
  }
  check(!errors.length, 'no errors in the page ' + errors.slice(0, 2))
} catch (e) { check(false, e.message.slice(0, 500)) } finally {
  await browser.close(); server.kill(); await wait(500); rmSync(folder, { recursive: true, force: true })
  console.log(`${n - bad} of ${n} checks passed`); process.exitCode = bad ? 1 : 0
}
