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
  const blocked = new Set(['rejected','cancelled','unavailable'])
  function pending(id, current, key) {
    if (!current.pending.size) publish(id,'await')
    current.pending.add(key)
  }
  function answered(id, current, key, outcome) {
    if (!current || current !== active.get(id)) return
    if (blocked.has(outcome)) current.denied = true
    if (current.pending.delete(key) && !current.pending.size) publish(id,'thinking')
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
      active.set(id,{turn:String(tick()),native,pending:new Set(),denied:false})
      publish(id,'thinking')
    } else if (event?.type === 'approval/asked' || event?.type === 'approval/decided') {
      const current = active.get(id)
      if (!current || (native != null && current.native != null && current.native !== native)) return
      const key = event.data?.id
      if (event.type === 'approval/asked') pending(id,current,key)
      else answered(id,current,key,event.data?.outcome)
    } else if (event?.type === 'turn/end') {
      const current = active.get(id)
      if (native != null && current?.native != null && current.native !== native) return
      const finished = event.data?.reason?.kind === 'completed'
      publish(id,'idle',current?.denied ? 'cancelled' : finished ? 'completed' : 'failed')
      active.delete(id)
    }
  })
  function wait(request, next, approval=false) {
    const ref = request?.sessionId ?? request?.session_id ?? request?.session?.id ?? request?.agent?.session?.id
    const id = ref == null ? (active.size === 1 ? active.keys().next().value : null) : String(ref)
    const current = active.get(id)
    // The session's audit events are authoritative. Use the host's return
    // value only for versions that don't deliver an approval audit pair.
    if (!current || (approval && current.pending.size)) {
      return typeof next === 'function' ? next() : undefined
    }
    const key = Symbol()
    pending(id,current,key)
    const finish = value => {
      answered(id,current,key,approval ? value : undefined)
      return value
    }
    const fail = error => {
      answered(id,current,key,'unavailable')
      throw error
    }
    let result
    try { result = typeof next === 'function' ? next() : undefined }
    catch (error) { return fail(error) }
    if (typeof result?.then === 'function') return Promise.resolve(result).then(finish,fail)
    return result === undefined ? result : finish(result)
  }
  ctx.on('approval/request',(request,next)=>wait(request,next,true))
  ctx.on('user-questions/request',wait)
}
