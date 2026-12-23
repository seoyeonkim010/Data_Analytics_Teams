import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowDownToLine, ArrowRight, ArrowUp, ArrowUpRight, Check, CheckCheck, ChevronDown, ChevronRight, CircleAlert, Clock3, FileText, FlaskConical, FolderOpen, GitBranch, Layers3, LoaderCircle, MessageSquare, Minus, Plus, Search, ShieldCheck, Sparkles, Square, X } from 'lucide-react'
import type { Activity, Config, Investigation, Mode } from './types'
import Office from './Office'
import FolderPicker from './FolderPicker'
import CostUsage, { CostStrip } from './CostUsage'
import KanbanBoard from './KanbanBoard'

const defaultGoal = 'Investigate the yield drop in the second half of September'
const baseSkills = ['scientific-inquiry','data-quality','peer-review','report-writing']
async function api<T>(url:string, options?:RequestInit):Promise<T> {
 const response = await fetch(url,{...options,headers:{'Content-Type':'application/json',...options?.headers}})
 if(!response.ok) {const body = await response.json().catch(()=>({detail:'Request failed'}));throw new Error(typeof body.detail==='string'?body.detail:JSON.stringify(body.detail))}
 return response.json()
}
function label(value:string){return value.replaceAll('_',' ').replaceAll('-',' ')}

export default function App(){
 const [config,setConfig]=useState<Config|null>(null)
 const [history,setHistory]=useState<Investigation[]>([])
 const [runId,setRunId]=useState<string|null>(()=>localStorage.getItem('office.run'))
 const selectedRunId=useRef(runId)
 selectedRunId.current=runId
 const [run,setRun]=useState<Investigation|null>(null)
 const [events,setEvents]=useState<Activity[]>([])
 const [goal,setGoal]=useState('')
 const [objective,setObjective]=useState('')
 const [folder,setFolder]=useState('examples/data')
 const [count,setCount]=useState(3)
 const [skills,setSkills]=useState(baseSkills)
 const [mode,setMode]=useState<Mode>('live')
 const [tab,setTab]=useState('tasks')
 const [error,setError]=useState('')
 const [busy,setBusy]=useState(false)
 const [showReport,setShowReport]=useState(false)
 const [showFolders,setShowFolders]=useState(false)
 const [artifacts,setArtifacts]=useState<{path:string;bytes:number}[]>([])
 const loadHistory=useCallback(()=>api<Investigation[]>('/api/runs').then(setHistory).catch(()=>{}),[])
 useEffect(()=>{api<Config>('/api/config').then(setConfig).catch(e=>setError(`Backend unavailable. ${e.message}`));void loadHistory();const timer=window.setInterval(()=>void loadHistory(),1800);return ()=>window.clearInterval(timer)},[loadHistory])
 const mergeEvents=useCallback((incoming:Activity[])=>setEvents(old=>Array.from(new Map([...old,...incoming].map(e=>[e.id,e])).values()).sort((a,b)=>a.id-b.id).slice(-250)),[])
 useEffect(()=>{
  if(!runId){setRun(null);setEvents([]);return}
  localStorage.setItem('office.run',runId)
  setRun(null);setEvents([]);setTab('tasks');setArtifacts([])
  let alive=true
  async function refresh(){try{const data=await api<Investigation>(`/api/runs/${runId}`);if(alive){setRun(data);mergeEvents(data.events||[])}}catch(e){if(alive)setError((e as Error).message)}}
  void refresh()
  const timer=window.setInterval(()=>{void refresh()},1800)
  const stream=new EventSource(`/api/runs/${runId}/events`)
  stream.onmessage=e=>{if(alive)mergeEvents([JSON.parse(e.data)])}
  return ()=>{alive=false;window.clearInterval(timer);stream.close()}
 },[runId,mergeEvents,loadHistory])
 useEffect(()=>{if(runId&&run?.report_ready)api<{path:string;bytes:number}[]>(`/api/runs/${runId}/artifacts`).then(data=>{if(selectedRunId.current===runId)setArtifacts(data)}).catch(()=>{})},[runId,run?.report_ready])
 useEffect(()=>{
  if(!showReport)return
  const previous=document.body.style.overflow
  document.body.style.overflow='hidden'
  function closeOnEscape(event:KeyboardEvent){if(event.key==='Escape')setShowReport(false)}
  document.addEventListener('keydown',closeOnEscape)
  return ()=>{document.body.style.overflow=previous;document.removeEventListener('keydown',closeOnEscape)}
 },[showReport])
 const runningRuns=history.filter(item=>item.status==='running'||item.status==='queued')
 const active=run?.status==='running'||run?.status==='queued'
 const tasks=run?.tasks||[]
 const completed=tasks.filter(t=>t.status==='completed').length
 const total=tasks.length
 const progress=total?Math.round(completed/total*100):0
 function newRun(){setGoal('');setObjective('');setShowReport(false);setRunId(null);setRun(null);setEvents([]);setError('');localStorage.removeItem('office.run')}
 async function start(override?:Mode){
  const requestedMode=override||mode
  setError('');setBusy(true)
  try{
   const result=await api<{id:string}>('/api/runs',{method:'POST',body:JSON.stringify({goal:goal||(requestedMode==='demo'?defaultGoal:''),objective,data_folder:folder,analyst_count:count,skills,mode:requestedMode})})
   setRunId(result.id);void loadHistory()
  }catch(e){setError((e as Error).message)}finally{setBusy(false)}
 }
 async function action(name:string){
  if(!runId)return
  setBusy(true);setError('')
  try{await api(`/api/runs/${runId}/${name}`,{method:'POST'});const data=await api<Investigation>(`/api/runs/${runId}`);if(selectedRunId.current===runId)setRun(data);void loadHistory()}catch(e){if(selectedRunId.current===runId)setError((e as Error).message)}finally{setBusy(false)}
 }
 const reportBase=`/api/runs/${runId}/reports`
 return <div className="app-shell">
  <aside className="sidebar">
   <a href="#" className="brand" onClick={e=>{e.preventDefault();newRun()}}><div className="brand-mark"><Sparkles size={22}/></div><span>hypothesis<span>OFFICE</span></span></a>
   <button className="new-button" onClick={newRun}><Plus size={17}/>New investigation<span>↗</span></button>
   <div className="sidebar-section">WORKSPACE</div>
   <button className={`nav-item ${!runId?'selected':''}`} onClick={newRun}><Layers3 size={17}/>Overview</button>
   <div className="history-title"><span>RECENT INVESTIGATIONS</span><Clock3 size={13}/></div>
   <div className="history-list">{history.length?history.map(item=><button key={item.id} onClick={()=>{setShowReport(false);setRunId(item.id);setError('')}} className={`history-item ${item.id===runId?'selected':''}`}><MessageSquare size={15}/><span>{item.request.goal}</span><i title={label(item.status)} aria-label={label(item.status)} className={`status-dot ${item.status}`}/></button>):<p>Your next question<br/>starts a new possibility.</p>}</div>
   <div className="sidebar-note"><div className="note-icon"><GitBranch size={19}/></div><b>More than one perspective.</b><p>Independent hypotheses.<br/>Shared understanding.</p><span>Built with OpenAI Agents SDK <ArrowUpRight size={12}/></span></div>
   <div className="profile"><div>Y</div><span>Your workspace<small>Local development</small></span><ChevronDown size={15}/></div>
  </aside>
  <main>
   <header className="topbar"><div><span>Workspace</span><ChevronRight size={13}/><b>{runId?'Investigation':'Overview'}</b></div><div className="topbar-right"><span className="local-badge"><i/>Local workspace</span><span className="avatar-small">Y</span></div></header>
   <div className="main-content">
    {error&&<div role="alert" className="error-banner"><CircleAlert size={18}/><span>{error}</span><button aria-label="Dismiss error" onClick={()=>setError('')}><X size={16}/></button></div>}
    {runningRuns.length>0&&<div className="running-investigations"><span><LoaderCircle size={15} className="spin"/>{runningRuns.length} investigation{runningRuns.length!==1?'s':''} running</span><p>Start another investigation while your teams work.</p><div>{runningRuns.map(item=><button key={item.id} className={item.id===runId?'selected':''} onClick={()=>{setShowReport(false);setRunId(item.id);setError('')}} title={item.request.goal}>{item.request.goal}<ArrowUpRight size={13}/></button>)}</div></div>}
    {!runId?<>
     <section className="welcome"><span className="welcome-tag"><span>✳</span> A LITTLE CURIOSITY GOES A LONG WAY</span><h1>A fresh perspective.<br/><span>A fuller picture.</span></h1><p>Give your team a question. Watch them explore, challenge assumptions,<br className="desktop-br"/> and turn different hypotheses into a clearer understanding.</p></section>
     <div className="composer">
      <div className="composer-top"><Sparkles size={18}/><label htmlFor="goal">What would you like to understand?</label><span className="mode-label">{mode==='live'?'LIVE INVESTIGATION':'DEMO WORKFLOW'}</span></div>
      <textarea id="goal" value={goal} onChange={e=>setGoal(e.target.value)} maxLength={2000} placeholder="For example, why did our manufacturing yield drop last month?" rows={2}/>
      <details className="objective-details"><summary><Plus size={13}/> Add an objective or success criteria</summary><textarea aria-label="Objective and success criteria" value={objective} onChange={e=>setObjective(e.target.value)} maxLength={6000} placeholder="What decision should the report support? What would a useful answer include?" rows={2}/></details>
      <div className="composer-bottom"><div className="folder-input"><FolderOpen size={16}/><input aria-label="Data folder path" value={folder} onChange={e=>setFolder(e.target.value)} placeholder="Path to your data folder"/><button className="browse-button" onClick={()=>setShowFolders(true)} disabled={!config}>Browse</button></div><button className="start-button" onClick={()=>void start()} disabled={busy||!config||(mode==='live'&&(!config.api_key_configured||goal.trim().length<5))}>{busy?<LoaderCircle className="spin" size={17}/>:<>Start investigation<ArrowUp size={17}/></>}</button></div>
     </div>
     <div className="setup-row"><div className="analyst-selector"><div className="selector-icon"><FlaskConical size={19}/></div><div><b>Your analyst team</b><span>Different minds, one objective</span></div><div className="stepper"><button aria-label="Fewer analyst agents" disabled={count<=2} onClick={()=>setCount(count-1)}><Minus size={14}/></button><output aria-label="Number of analyst agents">{count}</output><button aria-label="More analyst agents" disabled={count>=6} onClick={()=>setCount(count+1)}><Plus size={14}/></button></div></div><div className="review-note"><ShieldCheck size={18}/><span>Independent analysis.<br/><b>Built-in peer review.</b></span></div><button className="demo-button" disabled={busy} onClick={()=>void start('demo')}>Take a look around<ArrowRight size={15}/><small>Try a demo · no API key needed</small></button></div>
     <details className="settings"><summary>Skills & run settings<ChevronDown size={14}/></summary><div className="settings-content"><p>Skills guide the investigation without limiting which explanations agents can explore. Add your own folders under <code>skills/</code>.</p><div className="skill-options">{config?.skills.map(s=><label key={s.id} title={s.description}><input type="checkbox" checked={skills.includes(s.id)} onChange={()=>setSkills(old=>old.includes(s.id)?old.filter(v=>v!==s.id):[...old,s.id])}/><span>{label(s.id)}</span></label>)}</div><div className="mode-options"><label>Run mode<select value={mode} onChange={e=>setMode(e.target.value as Mode)}><option value="live">Live · OpenAI API</option><option value="demo">Demo · simulated workflow</option></select></label><span>Main: {config?.main_model||'Connecting…'}<br/>Analysts: {config?.analyst_model||'Connecting…'}<br/>Data root: {config?.data_root||'…'}</span></div><p>Unix-local executes on your machine with separate agent workspaces. It is not a container security boundary.</p></div></details>
     {config&&!config.api_key_configured&&<div className="key-note"><CircleAlert size={14}/><span>Ready for your API key. Add <code>OPENAI_API_KEY</code> to <code>.env</code> and restart the backend to run live.</span></div>}
     <Office count={count} events={[]} tasks={[]} running={false}/>
     <div className="principles"><span><Search size={16}/>Explore beyond the obvious</span><span><GitBranch size={16}/>Challenge each other's findings</span><span><FileText size={16}/>Bring the evidence together</span></div>
    </>:run?<>
     <div className="run-heading"><div><span className="eyebrow">{run.request.mode==='demo'?'DEMO · SIMULATED WORKFLOW':'INVESTIGATION'} <span className="run-number">/ {run.id.slice(0,8)}</span></span><h1>{run.request.goal}</h1><p>{run.phase}</p><p className="run-folder"><FolderOpen size={13}/>{run.request.data_folder}</p></div><div className="run-actions">{active?<button disabled={busy} className="secondary-button" onClick={()=>void action('stop')}><Square size={13}/>Stop</button>:run.status!=='completed'?<button disabled={busy} className="secondary-button" onClick={()=>void action('resume')}><ArrowRight size={15}/>Resume</button>:<button className="primary-button" onClick={()=>setShowReport(true)}><FileText size={16}/>Open report<ArrowUpRight size={14}/></button>}</div></div>
     {run.request.mode==='demo'&&<div className="demo-banner"><Sparkles size={15}/>Demo mode shows simulated tasks and peer review assignments. No model calls or analysis of selected files. Report charts use fictional demo data.</div>}
     {run.error&&<div className="error-banner"><CircleAlert size={17}/>{run.error}</div>}
     <Office count={run.request.analyst_count} events={events} tasks={tasks} running={!!active}/>
     <div className="stats-row"><div><span className="stat-icon green"><CheckCheck size={19}/></span><p><b>{completed}<small> / {total||'—'}</small></b><span>Tasks completed</span></p></div><div><span className="stat-icon purple"><FlaskConical size={19}/></span><p><b>{tasks.filter(t=>t.kind==='analysis').length}</b><span>Hypotheses explored</span></p></div><div><span className="stat-icon orange"><GitBranch size={19}/></span><p><b>{tasks.filter(t=>t.kind==='review'&&t.status==='completed').length}</b><span>Independent reviews</span></p></div><div className="progress-stat"><span>{run.status==='completed'?'Investigation complete':`${progress}% of created tasks done`}</span><div className="progress-track"><i style={{width:`${progress}%`}}/></div><small>{run.status==='completed'?'Your report is ready to explore.':'New tasks appear as the investigation develops.'}</small></div></div>
     {run.usage&&<CostStrip usage={run.usage} onOpen={()=>setTab('usage')}/>}
     <div className="investigation-work-stack"><section className="task-panel"><div className="panel-tabs">{[['tasks','Task board'],['evidence','Evidence'],['report','Final report'],['usage','Cost & usage']].map(([key,title])=><button key={key} className={tab===key?'active':''} onClick={()=>setTab(key)}>{title}{key==='tasks'&&<span>{total}</span>}</button>)}</div>
      {tab==='usage'&&run.usage?<CostUsage usage={run.usage} runId={run.id}/>:tab==='tasks'?<KanbanBoard key={run.id} tasks={tasks} active={!!active}/>:tab==='evidence'?<div className="evidence-panel"><h3>Frozen input snapshot</h3><p>Each input is copied and hashed before work begins.</p>{run.inventory?.map(file=><div className="file-row" key={file.path}><FileText size={16}/><div><b>{file.path}</b><small title={file.sha256}>SHA-256 {file.sha256.slice(0,16)}…</small></div><span>{(file.bytes/1024).toFixed(1)} KB</span></div>)}<h3>Reproducible artifacts</h3>{artifacts.length?artifacts.map(file=><a className="file-row" key={file.path} href={`/api/runs/${runId}/artifacts/${file.path.split('/').map(encodeURIComponent).join('/')}`} download><FileText size={16}/><div><b>{file.path}</b><small>{(file.bytes/1024).toFixed(1)} KB</small></div><ArrowDownToLine size={16}/></a>):<p>Scripts, tables and charts from live analysis will appear here after completion.</p>}</div>:<div className="report-panel"><div className="report-illustration"><FileText size={42}/><span><Check size={17}/></span></div><h3>{run.report_ready?'The pieces, brought together.':'The full picture is taking shape.'}</h3><p>{run.report_ready?'Explore the findings, competing explanations, peer reviews and remaining uncertainties.':'Your main agent will synthesize the evidence after independent analysis and cross-validation.'}</p>{run.report_ready&&<><button className="primary-button" onClick={()=>setShowReport(true)}>Open report<ArrowUpRight size={15}/></button><div className="download-links"><a href={`${reportBase}/report.html?download=true`} download>HTML <ArrowDownToLine size={13}/></a><a href={`${reportBase}/report.md?download=true`} download>Markdown <ArrowDownToLine size={13}/></a><a href={`${reportBase}/evidence.json?download=true`} download>Evidence JSON <ArrowDownToLine size={13}/></a></div></>}</div>}
     </section><details className="activity-panel" open><summary className="activity-title"><h2>Office updates</h2><span><i className={active?'pulse':''}/>{active?'LIVE':'LOG'}<ChevronDown className="activity-chevron" size={15} aria-hidden="true"/></span></summary><p className="activity-subtitle">A window into your team's work.</p><div className="activity-list">{[...events].reverse().slice(0,40).map(event=><div className={`activity-event ${event.kind}`} key={event.id}><div className={`event-avatar ${event.agent==='main'?'main-avatar':''}`}>{(event.kind==='review_assignment'||event.kind==='handoff')?<GitBranch size={14}/>:event.agent==='main'?<Sparkles size={13}/>:event.agent.split('-')[1]}</div><div><div className="event-heading"><b>{label(event.agent)}</b><time>{new Date(event.created_at).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'})}</time></div><p>{event.message}</p></div></div>)}</div></details></div>
    </>:<div className="empty-state"><LoaderCircle className="spin"/>Opening investigation…</div>}
    <footer className="page-footer"><span>Curiosity is a team sport.</span><span>Hypothesis Office <i/> OpenAI Agents SDK</span></footer>
   </div>
  </main>
  {showFolders&&config&&<FolderPicker initialPath={folder} root={config.data_root} onClose={()=>setShowFolders(false)} onSelect={path=>{setFolder(path);setShowFolders(false)}}/>}
  {showReport&&run?.report_ready&&<div className="modal-backdrop" onClick={()=>setShowReport(false)}><section role="dialog" aria-modal="true" aria-label="Final investigation report" className="report-modal" onClick={e=>e.stopPropagation()}><header><div><FileText size={18}/><b>Investigation report</b></div><div><a href={`${reportBase}/report.html?download=true`} download className="secondary-button"><ArrowDownToLine size={15}/>Download</a><a href={`${reportBase}/report.html`} target="_blank" rel="noreferrer" aria-label="Open report in new tab"><ArrowUpRight size={18}/></a><button autoFocus aria-label="Close report" onClick={()=>setShowReport(false)}><X size={20}/></button></div></header><iframe sandbox="" title="Final report" src={`${reportBase}/report.html`}/></section></div>}
 </div>
}
