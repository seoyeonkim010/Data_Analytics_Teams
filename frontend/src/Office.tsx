import { useLayoutEffect, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import { Coffee, Flower2, Pause, Play, Radio, Sparkles } from 'lucide-react'
import type { Activity, Task } from './types'

const colors = ['mint', 'peach', 'lilac', 'blue', 'rose', 'yellow']

function Steam() {
 return <span className="coffee-steam" aria-hidden="true"><i/><i/><i/></span>
}

export default function Office({ count, events, tasks, running }: { count: number; events: Activity[]; tasks: Task[]; running: boolean }) {
 const [paused, setPaused] = useState(false)
 const [assignmentPath, setAssignmentPath] = useState('')
 const floor = useRef<HTMLDivElement>(null)
 const agents = ['main', ...Array.from({ length: count }, (_, i) => `analyst-${i + 1}`)]
 const latestAssignment = [...events].reverse().find(e => e.kind === 'review_assignment' || e.kind === 'handoff')
 const assignmentFrom = latestAssignment?.data.from
 const assignmentTo = latestAssignment?.data.to

 // Animate review assignments, including transfers recorded by older runs.
 useLayoutEffect(() => {
  const room = floor.current
  if (!room || !running || typeof assignmentFrom !== 'string' || typeof assignmentTo !== 'string') {
   setAssignmentPath('')
   return
  }
  function measure() {
   if (!room) return
   const stations = Array.from(room.querySelectorAll<HTMLElement>('[data-agent]'))
   const from = stations.find(station => station.dataset.agent === assignmentFrom)
   const to = stations.find(station => station.dataset.agent === assignmentTo)
   if (!from || !to || from === to) {
    setAssignmentPath('')
    return
   }
   const bounds = room.getBoundingClientRect()
   const start = from.getBoundingClientRect()
   const end = to.getBoundingClientRect()
   const x1 = start.left + start.width / 2 - bounds.left
   const y1 = start.top + start.height / 3 - bounds.top
   const x2 = end.left + end.width / 2 - bounds.left
   const y2 = end.top + end.height / 3 - bounds.top
   const bend = Math.max(18, Math.min(y1, y2) - 45)
   setAssignmentPath(`M ${x1} ${y1} Q ${(x1 + x2) / 2} ${bend} ${x2} ${y2}`)
  }
  measure()
  const observer = new ResizeObserver(measure)
  observer.observe(room)
  return () => observer.disconnect()
 }, [count, running, assignmentFrom, assignmentTo, latestAssignment?.id])

 return <section className={`office-card ${paused ? 'motion-paused' : ''}`} aria-label="Agent office">
  <div className="office-heading">
   <div><span className="eyebrow">THE TEAM ROOM</span><h2>Good questions. Different perspectives.</h2></div>
   <div className="office-controls">
    <button className="room-motion-toggle" onClick={() => setPaused(value => !value)} aria-label={paused ? 'Resume room animation' : 'Pause room animation'} title={paused ? 'Resume room animation' : 'Pause room animation'}>{paused ? <Play size={12}/> : <Pause size={12}/>}</button>
    <span className={`live-pill ${running ? 'is-live' : ''}`}><i/>{running ? 'Working together' : 'Ready when you are'}</span>
   </div>
  </div>
  <div ref={floor} className={`office-floor members-${count}`}>
   <div className="window" aria-hidden="true"><i className="window-cloud cloud-one"/><i className="window-cloud cloud-two"/><span/><span/><span/><div className="sun"/></div>
   <div className="wall-art">STAY<br/><b>CURIOUS.</b><Sparkles size={15}/></div>
   <div className="office-plant plant-one" aria-hidden="true"><Flower2/><i/></div><div className="office-plant plant-two" aria-hidden="true"><Flower2/><i/></div>
   <div className="rug"/>
   <div className="coffee-corner"><div className="coffee-cup"><Coffee size={19}/><Steam/></div><span>fresh ideas<br/>brewing</span></div>
   {assignmentPath && <svg className="office-handoff" aria-hidden="true"><g key={latestAssignment?.id}><path className="handoff-trail" d={assignmentPath}/><path className="handoff-packet" d={assignmentPath} pathLength="1000"/></g></svg>}
   {agents.map((agent, i) => {
    const last = [...events].reverse().find(e => e.agent === agent)
    const active = running && (tasks.some(t => t.status === 'running' && t.agent === agent) || last?.kind === 'review_assignment' || last?.kind === 'handoff')
    return <div key={agent} data-agent={agent} style={{ '--motion-delay': `${-i * 1.7}s` } as CSSProperties} className={`station station-${i} ${colors[i % colors.length]} ${active ? 'working' : 'at-ease'}`}>
     <div className="speech" title={last?.message}><span key={last?.id ?? 'ready'} className="speech-copy">{last?.message || (i === 0 ? 'Ready to connect the dots' : 'Ready for a new perspective')}</span></div>
     <div className="desk"><div className="monitor"><span/><i/></div><div className="keyboard"/><div className="notebook"/><div className="mug"><Steam/></div></div>
     <div className="chair"/>
     <div className="character"><div className="hair"/><div className="face"><i/><i/></div><div className="shirt"/><div className="arm arm-left"/><div className="arm arm-right"/></div>
     <div className="agent-label"><i/>{i === 0 ? 'Main agent' : `Analyst ${i}`}<span>{i === 0 ? 'ORCHESTRATOR' : active ? 'INVESTIGATING' : 'ANALYST'}</span></div>
    </div>
   })}
  </div>
  <div className="office-footer"><span><Radio size={14}/>{latestAssignment ? latestAssignment.message : 'Independent work first. Thoughtful cross-checks next.'}</span><span className="office-legend"><i className={running ? 'pulse' : ''}/>{count + 1} agents · {running ? 'Live activity' : 'Unix-local workspaces'}</span></div>
 </section>
}
