import { get } from 'node:http'

export function instanceLinks(port) {
  const value = String(port ?? 5000)
  if (!/^[0-9]{1,5}$/.test(value) || Number(value) < 1024 || Number(value) > 65535) {
    throw new Error('端口须为 1024 到 65535 之间的整数。')
  }
  const base = 'http://127.0.0.1:' + Number(value)
  return {
    login: base + '/admin/login',
    dashboard: base + '/admin/dashboard',
    chat: base + '/admin/chat',
  }
}

export function probe(port, signal) {
  const links = instanceLinks(port)
  return new Promise((resolve, reject) => {
    function finish(status) {
      if (signal?.aborted) reject(signal.reason)
      else resolve({ status, ...links })
    }
    const request = get(links.login, { signal, agent: false }, response => {
      if (response.statusCode !== 200) {
        response.destroy()
        finish('unexpected_service')
        return
      }
      const body = []
      let size = 0
      response.on('data', chunk => {
        size += chunk.length
        if (size <= 65536) body.push(chunk)
        else {
          finish('unexpected_service')
          response.destroy()
        }
      })
      response.once('end', () => {
        const text = Buffer.concat(body).toString('utf8')
        finish(text.includes('access-card') && text.includes('/admin/assets/console.css')
          ? 'web_ready' : 'unexpected_service')
      })
      response.once('error', () => finish('unavailable'))
    })
    const timer = setTimeout(() => {
      finish('unavailable')
      request.destroy()
    }, 3000)
    request.once('close', () => clearTimeout(timer))
    request.once('error', () => finish('unavailable'))
  })
}
