// One camera above the table, in a real browser, with nothing but the choices the page starts with.
//
//   node qa/shotlog_overhead.mjs [folder for pictures]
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
  await page.goto(at); await page.locator('#begin').waitFor()
  for (const [i, [name, shirt]] of [['Ana', 'red'], ['Ben', 'blue']].entries()) { await page.locator(`[data-seat="${i}"][data-k=name]`).fill(name); await page.locator(`[data-seat="${i}"][data-k=shirt]`).fill(shirt) }
  await click('Use these players')
  check(await page.locator('[data-f=layout]').inputValue() === 'overhead', 'one camera above the table is the first choice')
  await click('Show the picture')
  await until(async () => await page.locator('#boxes button').count() >= 2, 'boxes around the players')
  check(true, 'player boxes appear before any shot')
  // a shirt marked by hand, then both players by their boxes
  await page.locator('#people').scrollIntoViewIfNeeded(); const pic = await page.locator('#people').boundingBox()
  await page.mouse.move(pic.x + pic.width * 0.05, pic.y + pic.height * 0.83); await page.mouse.down(); await page.mouse.move(pic.x + pic.width * 0.11, pic.y + pic.height * 0.9, { steps: 4 }); await page.mouse.up()
  check(await page.locator('#mark').count() === 1 && await page.locator('[data-teach="1"]').isEnabled(), 'a shirt without a box can be marked by hand')
  await click('This is Ben'); await until(async () => (await get('/state')).shirts.counts[1] >= 1, 'the marked shirt')
  // the drawn players jump from place to place, so each of them is shown again until the logger has enough
  await until(async () => {
    const s = await get('/state'), i = s.shirts.counts.findIndex(c => c < 12)
    if (i < 0) return true
    const mine = s.shirts.learning ? null : s.people.find(p => p.shirt === i)
    if (mine) { await page.locator(`#boxes [data-track="${mine.track}"]`).click({ timeout: 1000 }); await page.locator(`[data-teach="${i}"]`).click({ timeout: 1000 }) }
  }, 'the shirts', 30)
  check((await get('/state')).shirts.counts.every(c => c >= 12), 'both shirts are learned from their boxes')
  await shot('6-overhead-setup')
  // the whole film from its beginning: stop the preview first, because Start logging goes on where the picture is
  await click('Stop'); await until(async () => !(await get('/state')).running, 'the stop')
  await page.locator('[data-f=fast]').check(); await page.locator('#begin2').click()
  await until(async () => (await get('/state')).match.shots.length >= 1, 'the first shot')
  await until(async () => (await get('/state')).people.length >= 2, 'people while playing')
  check(true, 'people are still found while shots are logged')
  await until(async () => !(await get('/state')).running, 'the end of the film', 60)
  const s = await get('/state'), log = s.match.shots.map(x => `${x.rack}.${x.rack_shot} ${x.name} ${x.result}`)
  check(log.join() === '1.1 Ana pot,1.2 Ana miss,1.3 Ben pot,1.4 Ben pot,2.1 Ben pot,2.2 Ben miss,2.3 Ana pot,2.4 Ana pot', 'every shot has the right player and rack: ' + log)
  check(s.match.score.join() === '0,0' && s.match.waiting_racks.join() === '1,2', 'both racks wait for the operator')
  await until(async () => await page.locator('#score [data-win]').count() === 2, 'the question')
  await page.locator('#score [data-win="1"]').click(); await until(async () => (await get('/state')).match.score.join() === '0,1', 'rack 1')
  await until(async () => /rack 2/.test(await text('#score .ask')), 'the second question'); await page.locator('#score [data-win="0"]').click()
  await until(async () => (await get('/state')).match.score.join() === '1,1', 'rack 2'); check(true, 'both racks are confirmed with one click each')
  await page.locator('#rackView').selectOption('all'); check(await page.locator('#logBox tbody tr').count() === 8, 'all racks are kept')
  await shot('7-overhead-log')
  check(!errors.length, 'no errors in the page ' + errors.slice(0, 2))
} catch (e) { check(false, e.message.slice(0, 500)) } finally {
  await browser.close(); server.kill(); await wait(500); rmSync(folder, { recursive: true, force: true })
  console.log(`${n - bad} of ${n} checks passed`); process.exitCode = bad ? 1 : 0
}
