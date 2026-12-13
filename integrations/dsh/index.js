import { track } from './track.js'

// The lamp is optional. Keep the host's event chain independent of the panel.
export function apply(ctx) {
  track(ctx, event => {
    fetch('http://127.0.0.1:8766/api/state', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(event), signal: AbortSignal.timeout(1200),
      redirect: 'error'
    }).catch(() => {})
  })
}
