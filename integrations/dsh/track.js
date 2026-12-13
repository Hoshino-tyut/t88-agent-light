import { createHash } from 'node:crypto'

// Scope individual approvals to their originating turn. Never forward prompts.
export function track(ctx, send, includeSubagents = false) {
  const active = new Map()
  const children = new Set()
  let counter = 0
  const tick = () => (counter = Math.max(Date.now() * 1000, counter + 1))
  const publish = (id, state, outcome) => {
    const session_id = createHash('sha256').update(id).digest('hex').slice(0,32)
    const turn_id = active.get(id)?.turn || ''
    send({ agent:'dsh', state, session_id, turn_id, seq:tick(), ...(outcome ? {outcome} : {}) })
  }
  for (const event of ['subagent/start','subagent/end']) {
    ctx.on(event, info => {
      if (info?.id != null) children.add(String(info.id))
      if (children.size > 4096) children.delete(children.values().next().value)
    })
  }
  ctx.on('session/event', (session, event) => {
    const id = String(session?.id ?? '')
    if (!includeSubagents && (children.has(id) || session?.header?.origin === 'subagent' ||
         session?.header?.delegationDepth > 0)) return
    const native = event?.data?.turnId ?? event?.data?.turn_id
    if (event?.type === 'turn/start') {
      if (native != null && native === active.get(id)?.native) return
      active.set(id,{turn:String(tick()),native,waiting:0})
      publish(id,'thinking')
    } else if (event?.type === 'turn/end') {
      const current = active.get(id)
      if (native != null && current?.native != null && current.native !== native) return
      publish(id,'idle',event.data?.reason?.kind === 'completed' ? 'completed' : 'failed')
      active.delete(id)
    }
  })
  function wait(request, next) {
    const ref = request?.sessionId ?? request?.session_id ?? request?.session?.id
    const id = ref == null ? (active.size === 1 ? active.keys().next().value : null) : String(ref)
    const current = active.get(id)
    if (current && ++current.waiting === 1) publish(id,'await')
    const resume = () => {
      if (current && current === active.get(id) && --current.waiting === 0) publish(id,'thinking')
    }
    let result
    try { result = typeof next === 'function' ? next() : undefined }
    catch (error) { resume(); throw error }
    if (typeof result?.then === 'function') return Promise.resolve(result).finally(resume)
    return result
  }
  ctx.on('approval/request',wait)
  ctx.on('user-questions/request',wait)
}
