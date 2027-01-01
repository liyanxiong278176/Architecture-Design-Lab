import http from 'k6/http'
import { scenario } from 'k6/execution'

const users = Number(__ENV.USERS),
  mode = __ENV.MODE,
  entries = JSON.parse(__ENV.ENTRIES)
const concurrency = Number(__ENV.CONCURRENCY),
  seconds = Number(__ENV.SECONDS)
export const options = {
  scenarios: {
    load:
      mode === 'close'
        ? { executor: 'shared-iterations', vus: 1, iterations: 1, maxDuration: '90s' }
        : { executor: 'constant-vus', vus: concurrency, duration: seconds + 's', gracefulStop: '15s' },
  },
  maxRedirects: 0,
  discardResponseBodies: true,
}

function request(uid, method, path, hot = false) {
  const edge = entries[scenario.iterationInTest % entries.length]
  const target = edge.split('-')[1]
  const base = 'http://' + target + (target.startsWith('api') ? ':8080' : '')
  console.log('S ' + uid)
  const res = http.request(method, base + path, null, { timeout: '60s' })
  console.log(
    [
      'E',
      res.status,
      res.timings.duration,
      hot ? 1 : 0,
      res.headers['X-Instance'] || '-',
      res.headers['X-Cache'] || '-',
      Number(res.headers['Content-Length'] || 0),
      edge,
    ].join(' '),
  )
}

export default function () {
  const i = scenario.iterationInTest
  const hot = mode === 'burst' && i % 2 === 0
  let uid = hot ? 1 : mode === 'burst' ? 2 + (Math.floor(i / 2) % Math.max(1, users - 1)) : 1 + (i % users)
  const g = mode === 'mixed' ? 1 + (uid % 100) : 6
  const q = '?g=' + g + '&uid=' + uid
  if (mode === 'close') return request(1, 'POST', '/close?g=6&members=' + Math.min(users, 10000))
  if (mode === 'photo') return request(uid, 'GET', '/photo')
  if (mode === 'menu' || mode === 'restaurants') return request(uid, 'GET', '/menu')
  if (mode === 'session') return request(uid, 'GET', '/session' + q)
  if (mode === 'repeat' || mode === 'vote' || (mode === 'mixed' && i % 5 === 0)) {
    const path = '/vote' + q + '&choice=' + (1 + (i % 3)) + '&token=' + __ENV.RUN + '-' + i
    request(uid, 'POST', path)
    if (mode === 'repeat') request(uid, 'POST', path)
  } else request(uid, 'GET', '/results' + q, hot)
}
