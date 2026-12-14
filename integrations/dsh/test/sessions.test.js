import assert from 'node:assert/strict'
import test from 'node:test'
import { track } from '../track.js'

test('two concurrent sessions retain approval ownership and failure outcomes', async () => {
  const handlers = new Map()
  const sent = []
  track({ on: (key, value) => handlers.set(key, value) }, data => sent.push(data))
  const turn = handlers.get('session/event')
  turn({id:'a'}, {type:'turn/start'})
  turn({id:'b'}, {type:'turn/start'})
  const result = await handlers.get('approval/request')({ sessionId:'a' }, async () => 123)
  assert.equal(result,123)
  turn({id:'b'}, {type:'turn/end',data:{reason:{kind:'failed'}}})
  turn({id:'a'}, {type:'turn/end',data:{reason:{kind:'completed'}}})
  assert.deepEqual(sent.map(e=>e.state), ['thinking','thinking','await','thinking','idle','idle'])
  assert.equal(sent[4].outcome,'failed')
  assert.equal(sent[5].outcome,'completed')
  assert.equal(sent[2].session_id,sent[0].session_id)
  assert.equal(sent[2].turn_id,sent[5].turn_id)
  assert.notEqual(sent[0].session_id,sent[1].session_id)
  assert.ok(sent.every((v,i)=>!i||v.seq>sent[i-1].seq))
})

test('a late approval cannot resurrect an ended turn', async () => {
  const handlers = new Map()
  const sent = []
  track({on:(k,h)=>handlers.set(k,h)}, data=>sent.push(data))
  const turn=handlers.get('session/event')
  turn({id:'a'}, {type:'turn/start'})
  const waiting=handlers.get('user-questions/request')({},async()=>true)
  turn({id:'a'}, {type:'turn/end',data:{reason:{kind:'completed'}}})
  await waiting
  assert.deepEqual(sent.map(e=>e.state),['thinking','await','idle'])
})

test('a rejected approval cannot turn into a success flash at turn/end', async () => {
  const events = []
  const handlers = new Map()
  track({on:(type,fn)=>handlers.set(type,fn)}, e=>events.push(e))
  const emit = (id,type,data={})=>handlers.get('session/event')({id},{type,data})
  emit('a','turn/start')
  emit('b','turn/start')
  emit('a','approval/asked',{id:'req-1'})
  assert.equal(events.at(-1).state,'await')
  emit('a','approval/decided',{id:'req-1',outcome:'rejected'})
  assert.equal(events.at(-1).state,'thinking')
  emit('a','turn/end',{reason:{kind:'completed'}})
  assert.equal(events.at(-1).outcome,'cancelled')
  emit('b','turn/end',{reason:{kind:'completed'}})
  assert.equal(events.at(-1).outcome,'completed')
  emit('a','turn/start')
  const allowed = await handlers.get('approval/request')({sessionId:'a'},async()=>'allowed-once')
  assert.equal(allowed,'allowed-once')
  emit('a','turn/end',{reason:{kind:'completed'}})
  assert.equal(events.at(-1).outcome,'completed')
})

test('approval promise fallback handles refusal without leaking the request', async () => {
  const events = []
  const handlers = new Map()
  track({on:(type,fn)=>handlers.set(type,fn)}, e=>events.push(e))
  const turn=handlers.get('session/event')
  turn({id:'a'},{type:'turn/start'})
  await handlers.get('approval/request')({note:'not-public'},async()=>'rejected')
  turn({id:'a'},{type:'turn/end',data:{reason:{kind:'completed'}}})
  assert.equal(events.at(-1).outcome,'cancelled')
  assert.ok(!JSON.stringify(events).includes('not-public'))
})
