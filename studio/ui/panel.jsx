import './panel.css';
import './agent.css';
import React,{useState,useEffect,useRef} from 'react';
import {createRoot} from 'react-dom/client';

const labels={base:'日常灯效',thinking:'工作中',await:'等你确认',done:'任务完成',idle:'空闲'};
const names={Mute:'◉',Print:'PrtSc',Scrool:'ScrLk',Pause:'Pause',Backspace:'←',Insert:'Ins','Page Up':'PgUp','Page Down':'PgDn',CapsLock:'Caps',Space:'',App:'☰',Win_L:'⊞','}}':']'};
const paths={
  play:'M7 4L20 12 7 20Z',retry:'M20 7V3m0 4h-4m4 0a9 9 0 1 0 1 8',
  stop:'M5 5H19V19H5Z',speed:'M3 18a10 10 0 1 1 18 0M12 14l5-6M12 14v.2',
  sun:'M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0',
  close:'M6 6l12 12M6 18L18 6',log:'M5 4h14v16H5zM9 9h6m-6 5h4',
  down:'M6 9l6 6 6-6',color:'M15 4l5 5m-7-3 5 5M5 20l4-1L21 7a2 2 0 0 0-4-4L5 15z',
  cable:'M9 3v5m6-5v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4',
  check:'M4 12l5 5L20 6'
};
function Icon({id,size=17}){return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d={paths[id]}/></svg>}
function keyName(k){return names[k]??(k.match(/^[!@#$%^&*()~_+{:?"|]/)?k.slice(-1):k.match(/[,.\/]/)?k[0]:k.replace(/_[LR]$/,''))}
function Board({data,current,color,base,lit,multi,onTry,rgb}){
 const cycle=(current==='done'?.9:base.kind==='blink'?1.25:base.kind==='pulse'?1.6:2.25)*([1,1.6,1.25,1,.86,.75][base.speed]||1)
 const animation=current==='base'||base.kind==='builtin'||base.kind==='solid'?'':base.kind
 return <button className={'board '+(lit?animation:'offline')} style={{'--cycle':cycle+'s','--intensity':(.58+.084*base.bright)}} disabled={!lit} aria-label="点键盘切换试灯状态" onClick={onTry}>
 <svg viewBox={`-9 -9 ${data.width+18} ${data.height+18}`} role="img" aria-label={rgb?'OpenRGB 灯光示意图':'狼途 T88 实体布局示意图'}>
 <defs><linearGradient id="body" x2="0" y2="1"><stop stopColor="#393f49"/><stop offset="1" stopColor="#191d24"/></linearGradient>
 <linearGradient id="cap" x2=".04" y2="1"><stop stopColor="#373d46"/><stop offset="1" stopColor="#22262e"/></linearGradient></defs>
 <rect x="-8" y="-7" width={data.width+16} height={data.height+15} rx="14" fill="url(#body)" stroke="#555e68"/>
 <rect x="-3" y="-2" width={data.width+6} height={data.height+4} rx="10" fill="#0e1217"/>
 {data.keys.map((k,i)=>{
   const {left:x,top:y,width:w,height:h}=k
   const c=!lit?'#7a838e':multi?`hsl(${(157+x*.21+y*.09+base.mode*4)%360} 88% 73%)`:color
   const name=keyName(k.name)
   return <g key={i} transform={`translate(${x},${y})`} style={{'--led':c,'--lag':(-x/145)+'s'}}>
    <rect className="halo" x="-1" y="1" width={w+2} height={h+1} rx="6" fill={c} opacity=".24"/>
    <rect width={w} height={h} rx="5" fill="#11161c" stroke={c} strokeOpacity=".57"/>
    <rect x="1" y=".5" width={w-2} height={h-4} rx="4.5" fill="url(#cap)" stroke="#ffffff1d"/>
    <rect x="4" y={h-3.1} width={w-8} height="1.8" rx="1" className="shine" fill={c}/>
    {k.name==='Space'?<path d={`M${w/2-23} 22 h46`} stroke={c} strokeWidth="2"/>:<text x={w/2} y={h/2+3} fontSize={name.length>=4?11.5:14} textAnchor="middle" fill={c} className="legend">{name}</text>}
   </g>})}
 <g transform="translate(769 170)"><text fontFamily="Consolas,monospace" fontWeight="bold" fontSize="16" letterSpacing="2" fill="#707a86">{rgb?'RGB':'T88'}</text>
 {[0,1,2].map(n=><circle key={n} cx={55+n*14} cy="-5" r="3" fill={lit&&n===0?color:'#343b47'}/>)}</g>
 </svg></button>
}
async function request(route,body){
 const res=await fetch('/api/'+route,body?{method:'POST',keepalive:true,headers:{'Content-Type':'application/json','X-T88-Panel':'1'},body:JSON.stringify(body)}:{cache:'no-store'})
 const data=await res.json()
 if(!res.ok)throw Error(data.error||'请求失败')
 return data
}
function Swatch({name,value,change,tone=value}){
 return <label className="swatch" style={{'--sw':tone}} title={name}><input type="color" aria-label={name} value={value} onChange={e=>change(e.target.value)}/></label>
}
function Slider({name,context,icon,min,value,change}){
 return <label className="slider"><Icon id={icon}/>{name}<input aria-label={context+' · '+name} type="range" min={min} max="5" value={value} style={{'--pc':((value-min)/(5-min)*100)+'%'}} onChange={e=>change(+e.target.value)}/><b>{value}</b></label>
}
const FX={solid:'常亮',breath:'呼吸',blink:'闪烁',pulse:'脉冲'}
const STATE_KEYS=['thinking','await','done']
const TABS=['Agent 灯效','日常灯效','接管顺序','记录']
const keyLabel=(key,available)=>key==='dsh'?'DeepSeek':key==='qoderwork'?'QoderWork':available[key]
function Switch({label,on,change}){
 return <button className="toggle" role="switch" aria-label={label} aria-checked={on} onClick={()=>change(!on)}><span/></button>
}
function EffectOptions({items}){
 return Object.entries(items).map(([key,text])=><option key={key} value={key}>{text}</option>)
}
function Mode({name,fx,change,modes}){
 const agent=!!fx.kind
 const native=!agent||fx.kind==='builtin'
 function choose(value){
   if(Object.hasOwn(FX,value))return change({kind:value})
   const mode=Number(value)
   const colorful=agent&&fx.mode===mode?fx.colorful:mode!==1
   change({...(agent?{kind:'builtin'}:{}),mode,colorful})
 }
 return <div className="mode">
  <label className="select"><select aria-label={name+(agent?'灯效':'模式')} value={native?fx.mode:fx.kind} onChange={e=>choose(e.target.value)}>
   {agent?<><optgroup label="基础灯效"><EffectOptions items={FX}/></optgroup>
    {modes&&<optgroup label="日常灯效"><EffectOptions items={modes}/></optgroup>}</>:<EffectOptions items={modes}/>}
  </select><Icon id="down" size={14}/></label>
  {native&&<button className={'mix '+(fx.colorful?'selected':'')} title={fx.colorful?'切换为左侧单色':'切换为多彩'} aria-label={name+'多彩'} aria-pressed={fx.colorful} onClick={()=>change({colorful:!fx.colorful})}>{fx.colorful?'多彩':'单色'}</button>}
 </div>
}
function effectLabel(fx,modes){return fx.kind==='builtin'?modes[fx.mode]:FX[fx.kind]}
function effectTone(fx){return fx.kind==='builtin'&&fx.colorful?'conic-gradient(#59dac7,#828eff,#ea90c4,#f5c160,#59dac7)':fx.color}
function Control({name,fx,state,change,modes,preview,online}){
 const title=name+' · '+labels[state]
 const builtin=fx.kind==='builtin'
 return <div className="control">
  <div className="state-name"><Swatch name={title+'颜色'} value={fx.color} tone={effectTone(fx)} change={v=>change({color:v,...(builtin?{colorful:false}:{})},true)}/>{labels[state]}</div>
  <div className="kind"><Mode name={title} fx={fx} modes={modes} change={change}/></div>
  <Slider name="亮度" context={title} icon="sun" min={1} value={fx.bright} change={v=>change({bright:v},true)}/>
  {fx.kind==='solid'?<span className="constant">{state==='done'?'保持 2.7 秒':'保持常亮'}</span>:<Slider name="速度" context={title} icon="speed" min={1} value={fx.speed} change={v=>change({speed:v},true)}/>}
  <button className="test" disabled={!online} aria-label={title+'试亮'} onClick={()=>preview(state)}><Icon id="play" size={13}/>试亮</button>
 </div>
}
const shortId=n=>'#'+String(n).padStart(2,'0')
const ago=seconds=>seconds<5?'刚刚':seconds<60?seconds+' 秒前':seconds<3600?Math.floor(seconds/60)+' 分钟前':Math.floor(seconds/3600)+' 小时前'
function Queue({view,profiles,modes,dismiss}){
 const rows=view.sessions
 const waiting=rows.filter(r=>r.state==='await').length
 const active=Object.keys(view.available).filter(k=>profiles[k].enabled)
 return <div className="sequence">
  <div className="row queue-head"><strong>{rows.length} 个活跃会话</strong><span>{waiting} 个等你确认　·　{rows.length-waiting} 个工作中</span></div>
  {!rows.length?<p className="noagents">当前没有进行中的会话</p>:rows.map(({agent:k,state,number,age,source},i)=>{
    const fx=profiles[k][state]
    return <div className="entry" key={number}>
     <span className="rank">{i+1}</span>
     <strong>{keyLabel(k,view.available)} <code>{shortId(number)}</code></strong>
     <span className={state==='await'?'attention':''}>{labels[state]}</span>
     <span className="stamp" style={{'--tone':effectTone(fx)}}>{effectLabel(fx,modes)}</span>
     <small>{source==='callback'?'本机回调':'日志'} · {ago(age)}</small>
     <b>{!view.settings.enabled?'已暂停':i?'等待接管':view.preview?'试灯后接管':view.ready?(view.synced&&view.lit_agent===k?'正在控灯':'正在切换'):'等待连接'}</b>
     <button className="dismiss" aria-label={'移出会话 '+shortId(number)} title="移出失效的灯光提醒，不会终止任务" onClick={()=>dismiss(number)}>移出</button>
    </div>
  })}
  <div className="desc">等你确认的会话优先，同级按最近进入的顺序显示。仅最后一个正常结束的会话播放完成灯。</div>
  <div className="desc">编号只在本次运行中有效。移出只清除提醒，不会中断任务。收到新事件时会重新加入。</div>
  <div className="sources"><strong>监听情况</strong>
   {active.length===0?<p className="noagents">可在「Agent 灯效」中开启监听。</p>:active.map(key=>{
     const m=view.monitors[key]
     const last=Math.max(m.last,m.callback)
     return <div className="source" key={key}><span>{view.available[key]}</span>
       <span>{view.demo?'模拟模式':m.running?'检测到进程':'未检测到进程'}</span>
       <span>{m.files?'近期日志 '+m.files+' 份':'暂无近期日志'}</span>
       <span>{last?(m.callback>=m.last?'回调':'日志')+' · '+ago(Math.max(0,Math.floor(Date.now()/1000-last))):'尚未收到事件'}</span>
       {(m.skipped>0||m.errors>0)&&<small className="attention">跳过 {m.skipped} 份 · 读取异常 {m.errors} 次</small>}
     </div>
   })}
  </div>
 </div>
}
function Devices({view,busy,submit,close}){
 const {driver,devices,device,error}=view.output
 const native=driver==='t88'
 function useDevice(driver,id){
   submit({action:'output',driver,device:id})
   close()
 }
 return <section className="devicepicker" id="devices" aria-label="键盘连接">
   <div className="row"><strong>选择键盘</strong><button className="text" onClick={close} aria-label="关闭键盘选择"><Icon id="close"/></button></div>
   <div className={'devrow '+(native?'picked':'')}>
    <Icon id="cable" size={21}/><div><strong>狼途 T88</strong><small>USB 独立驱动 · 19 种原生灯效</small></div>
    <button disabled={native||busy} onClick={()=>useDevice('t88')}>{native?'已选用':'使用 T88'}</button>
   </div>
   <div className="row sdkhead"><strong>通过 OpenRGB 连接</strong>
     <button className="text" disabled={busy} onClick={()=>submit({action:'scan'})}><Icon id="retry" size={14}/>{busy?'正在检测…':'重新检测'}</button>
   </div>
   {devices.map((d,i)=><div key={d.id+i} className={'devrow '+(d.id===device?'picked':'')}>
    <Icon id="cable" size={21}/><div><strong>{d.name}</strong><small>{d.leds} 颗灯 · {d.reason||'逐灯控制 · 4 种基础灯效'}</small></div>
    <button aria-label={'选择 '+d.name} disabled={busy||!d.supported||device===d.id} onClick={()=>useDevice('openrgb',d.id)}>{!d.supported?'不可用':device===d.id?'已选用':'使用此键盘'}</button>
   </div>)}
   {error&&<div className="scanmsg" role="status">{error}</div>}
   <p>{view.demo?'模拟设备仅用于预览，不连接本机 OpenRGB 或 USB 设备。':'请打开 OpenRGB 的 SDK 服务器，使用本机端口 6742。只控制你选中的键盘，请勿让两个驱动同时控制同一设备。'}</p>
   {!view.demo&&<p>如果列表里没有你的键盘，请先在 <a href="https://openrgb.org/devices_1.1.html" target="_blank" rel="noreferrer">支持列表</a> 核对型号，确认 OpenRGB 能单独更改它的灯光。</p>}
 </section>
}

function Panel(){
 const [devicesOpen,showDevices]=useState(false)
 const [layout,setLayout]=useState(null),[view,setView]=useState(null),[cfg,setCfg]=useState(null)
 const [error,setError]=useState(''),[offline,setOffline]=useState(false),[busy,setBusy]=useState(false)
 const [tab,setTab]=useState(0),[choice,selectAgent]=useState('')
 const local=useRef(null),pending=useRef(null),inflight=useRef(0),version=useRef(0),chain=useRef(Promise.resolve())
 function accept(data){
    if(!data.settings.profiles||!data.sessions){setError('请重启独立灯控程序');return}
    setView(data);setOffline(false)
    selectAgent(old=>old||data.owner||Object.keys(data.available)[0])
    if(!inflight.current&&!pending.current){setCfg(data.settings);local.current=data.settings}
 }
 useEffect(()=>{
   let stop=false,t
   async function refresh(){
    const v=version.current
    try{
     if(!layout)setLayout(await request('layout'))
     const data=await request('view')
     if(!stop&&v===version.current&&!inflight.current)accept(data)
    }catch{if(!stop)setOffline(true)}
    if(!stop)t=setTimeout(refresh,450)
   }
   refresh()
   function onLeave(){if(document.hidden)flush()}
   document.addEventListener('visibilitychange',onLeave)
   return ()=>{stop=true;clearTimeout(t);document.removeEventListener('visibilitychange',onLeave)}
 },[!!layout])
 function submit(body){
   version.current++;inflight.current++;setBusy(true);setError('')
   chain.current=chain.current.then(async()=>{
     let data
     try{data=await request('control',body)}catch(e){setError(e.message)}
     finally{inflight.current--;setBusy(!!inflight.current||!!pending.current);if(data)accept(data)}
   })
 }
 function flush(){
    if(pending.current){const {timer,body}=pending.current;clearTimeout(timer);pending.current=null;submit(body)}
 }
 function edit(scope,value,delay=false){
    const key=choice
    if(pending.current){
       const prev=pending.current.body
       if(prev.scope!==scope||prev.agent!==key)flush()
       else{clearTimeout(pending.current.timer);value={...prev.value,...value}}
    }
    const next=structuredClone(local.current)
    const target=scope==='master'?next:scope==='base'?next.base:scope==='agent'?next.profiles[key]:next.profiles[key][scope]
    Object.assign(target,value)
    setCfg(next);local.current=next;setBusy(true)
    const body={action:'change',scope,agent:key,value}
    pending.current={timer:setTimeout(flush,delay?180:0),body}
 }
 function preview(kind){flush();submit({action:'preview',kind,agent:choice})}
 if(!layout||!view||!cfg)return <div className="waiting">{error||(offline?'灯控服务未运行，请双击桌面的「AI 哨灯 T88」':'正在连接 T88…')}</div>
 const {current,ready,demo,available,agents,history,lit_agent,sessions:queue}=view,b=cfg.base
 const output=view.output||{driver:'t88'},rgb=output.driver==='openrgb'
 const online=ready&&!offline,trial=view.preview
 const selected=cfg.profiles[choice], name=keyLabel(choice,available)
 const fx=current==='base'?b:cfg.profiles[lit_agent]?.[current]||b
 const multi=!rgb&&(current==='base'||fx.kind==='builtin')&&fx.colorful
 const color=rgb&&current==='base'?'#99acbb':multi?'#87e6c5':fx.color
 const next={base:'thinking',thinking:'await',await:'done',done:'base'}[current]
 const mode=rgb?'OpenRGB 原灯效':layout.modes[b.mode]
 const owner=lit_agent?keyLabel(lit_agent,available):''
 const multiple=queue.filter(row=>row.agent===lit_agent).length>1
 const sessionTag=!trial&&multiple&&queue[0]?.agent===lit_agent?' '+shortId(queue[0].number):''
 const status=current==='base'?mode:owner+sessionTag+' · '+labels[current]
 const selectedCount=queue.filter(row=>row.agent===choice).length
 const kindText=current==='base'?'日常灯效':effectLabel(fx,layout.modes)
 const summary=!cfg.enabled?'已暂停自动提醒':queue.length>1?(view.active==='await'?'等待确认优先':'同级最近进入优先'):view.active==='idle'?'全部空闲':'当前任务'
 const nextAgent=cfg.enabled?queue[trial||!online?0:1]:null
 const nextLabel=!online?'重连后':trial?'试灯后':'下一位'
 const activeTrial=trial&&trial!=='base'?keyLabel(view.trial_agent,available):''
 return <div className="shell" style={{'--light':online?color:'#9197a4'}}>
  <header><img src="/icon.svg" alt=""/><strong>AI 哨灯</strong><i/><span>{rgb?'OpenRGB':'T88 独立灯控'}</span>
   <button className={'device '+(online?'':'lost')} disabled={offline||!view.output} aria-expanded={devicesOpen} aria-controls="devices" onClick={()=>{flush();showDevices(!devicesOpen);if(!devicesOpen)submit({action:'scan'})}} title="选择键盘或切换驱动"><em/><span>{offline?'服务已退出':demo?'模拟设备':ready?rgb?output.name:'T88 · USB 已连接':'设备未连接'}</span>选择键盘<Icon id="down" size={14}/></button>
   <div className="master">AI 总开关<Switch label="AI 总开关" on={cfg.enabled} change={v=>edit('master',{enabled:v})}/></div>
  </header>
  {devicesOpen&&view.output&&<Devices view={view} busy={busy} submit={submit} close={()=>showDevices(false)}/>}
  {(!online||error)&&<div className="warning">{error||(offline?'请重新打开桌面的「AI 哨灯 T88」':view.problem)}<button onClick={()=>{setError('');if(!offline)submit({action:'reconnect'})}}>重试</button></div>}
  <main>
   <section className="hero">
    <div className="row"><div className="live"><span className="light"/><strong>{online?status:'等待连接'}</strong>
     <span className="sub">{!online?'未控制键盘':trial?kindText+' · 试灯中 · '+view.remaining+' 秒':kindText+' · '+(current==='done'?'即将恢复日常灯效':summary)}</span></div>
     <div className="try"><span>{trial?activeTrial:name}</span><button className={'run '+(trial?'pause':'')} disabled={!online} onClick={()=>preview(trial?'cancel':'cycle')}><Icon id={trial?'stop':'play'} size={15}/>{trial?'结束试灯':'试灯一轮'}</button></div>
    </div>
    <Board rgb={rgb} data={layout.keys} current={current} color={color} base={fx} multi={multi} lit={online} onTry={()=>preview(next)}/>
    <div className="below"><span>{online?(demo?'模拟预览':busy?'正在更新…':rgb&&current==='base'?'原灯效由 OpenRGB 管理':view.synced?'指令已发送':'正在同步灯效…'):'未发送指令'}</span>
    {nextAgent?<button onClick={()=>{flush();setTab(2)}} className="nextup">{nextLabel} · {keyLabel(nextAgent.agent,available)} {shortId(nextAgent.number)}　查看顺序</button>:<span>{trial?'试灯后自动交回控制':rgb?'示意布局 · 点键盘切换试灯状态':'点键盘切换试灯状态'}</span>}</div>
   </section>
   <section className="controls">
    <nav>{TABS.map((title,i)=><button key={i} aria-pressed={tab===i} onClick={()=>{flush();setTab(i)}}>{title}{i===2&&<small>{queue.length}</small>}</button>)}
    <span className="save">{busy?'保存中…':error?'保存失败':demo?'仅模拟':offline?'离线':'本机自动保存'}</span></nav>
    {tab===0&&<div className="editors">
     <div className="pills" role="group" aria-label="选择要编辑的 Agent">{Object.keys(available).map(k=>{
       const p=cfg.profiles[k],title=available[k],active=agents[k]!=='idle'
       return <button title={title+' · '+(p.enabled?labels[agents[k]]:'未启用')} key={k} aria-label={'编辑 '+title} aria-pressed={choice===k} className={active?'working':''} onClick={()=>{flush();selectAgent(k)}} style={{'--dot':p.enabled?effectTone(p.thinking):'#747c89'}}><em/>{keyLabel(k,available)}</button>
     })}</div>
     <div className="editorline"><strong>{available[choice]}</strong><Switch label={'启用 '+available[choice]} on={selected.enabled} change={v=>edit('agent',{enabled:v})}/>
     <span>{!selected.enabled?'未启用 · 可单独试灯':!cfg.enabled?'总开关已关':selectedCount>1?selectedCount+' 个会话 · '+labels[agents[choice]]:labels[agents[choice]]}</span>
     <small>{trial?(fx.kind==='builtin'?'部分日常灯效需要按键触发':'试灯期间仍会记录新任务'):rgb?'OpenRGB · 4 种基础灯效': '每个状态可选 '+Object.keys(FX).length+' 种基础灯效和 '+Object.keys(layout.modes).length+' 种日常灯效'}</small></div>
     {STATE_KEYS.map(state=><Control key={choice+state} state={state} name={name} fx={selected[state]} modes={rgb?null:layout.modes} online={online} preview={preview} change={(v,d)=>edit(state,v,d)}/>)}
    </div>}
    {tab===1&&rgb&&<div className="everyday">
     <div className="row"><h2>恢复 OpenRGB 原灯效</h2><button className="text" disabled={!online} onClick={()=>preview('base')}>暂时交还 10 秒</button></div>
     <div className="desc">请在空闲时用 OpenRGB 设置平时的灯光。任务开始前，哨灯会记住这把键盘的模式和逐键颜色。全部任务结束、暂停或退出时，会尝试恢复原来的灯光。</div>
     <div className="desc">面板显示示意布局。原灯效、动画相位和实际颜色以键盘为准。</div>
    </div>}
    {tab===1&&!rgb&&<div className="everyday">
     <div className="row"><h2>日常灯效</h2><button className="text" disabled={!online} onClick={()=>preview('base')}>试亮 10 秒</button></div>
     <div className="everyrow"><Swatch name="日常单色" value={b.color} change={v=>edit('base',{color:v,colorful:false},true)}/><Mode name="日常" fx={b} modes={layout.modes} change={v=>edit('base',v)}/></div>
     <Slider name="亮度" context="日常" icon="sun" min={1} value={b.bright} change={v=>edit('base',{bright:v},true)}/>
     <Slider name="速度" context="日常" icon="speed" min={0} value={b.speed} change={v=>edit('base',{speed:v},true)}/>
     <div className="desc">所有 Agent 空闲，或关闭 AI 总开关时，键盘恢复这里的灯效。</div>
    </div>}
    {tab===2&&<Queue view={view} profiles={cfg.profiles} modes={layout.modes} dismiss={number=>submit({action:'dismiss',number})}/>}
    {tab===3&&<div className="log">{history.length?history.map((e,i)=><p key={i}><time>{e.time}</time>{e.text.split(' · ').map(x=>available[x]||x).join(' · ')}</p>):'暂无记录'}</div>}
   </section>
   <p className="hint">{demo?'模拟模式 · 不会连接实体键盘':<>关闭面板后继续在托盘运行，退出时恢复日常灯效。 <button className="text" onClick={()=>submit({action:'reconnect'})}>重连键盘</button></>}</p>
  </main>
 </div>
}
createRoot(document.getElementById('root')).render(<Panel/>)
