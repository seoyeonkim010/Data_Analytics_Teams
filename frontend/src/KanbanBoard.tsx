import { useEffect, useRef, useState } from 'react'
import { CheckCheck, Circle, CircleAlert, Columns3, LoaderCircle, X } from 'lucide-react'
import type { Task } from './types'
import './kanban.css'

const columns = [
 { id: 'pending', title: 'Queued', icon: Circle, empty: 'No tasks waiting.' },
 { id: 'running', title: 'In progress', icon: LoaderCircle, empty: 'No tasks in progress.' },
 { id: 'completed', title: 'Completed', icon: CheckCheck, empty: 'Completed work will appear here.' },
 { id: 'attention', title: 'Needs attention', icon: CircleAlert, empty: 'No tasks need attention.' },
] as const
const label = (value: string) => value.replaceAll('_', ' ').replaceAll('-', ' ')
const columnFor = (task: Task) => ['pending', 'running', 'completed'].includes(task.status) ? task.status : 'attention'

export default function KanbanBoard({ tasks, active }: { tasks: Task[]; active: boolean }) {
 const [phase, setPhase] = useState('all')
 const [selectedId, setSelectedId] = useState<string | null>(null)
 const dialogRef = useRef<HTMLDialogElement>(null)
 const selectedTask = tasks.find(task => task.id === selectedId)
 useEffect(() => {
  if (!selectedId) return
  const dialog = dialogRef.current
  if (!dialog) return
  const previous = document.body.style.overflow
  document.body.style.overflow = 'hidden'
  dialog.showModal()
  return () => {
   dialog.close()
   document.body.style.overflow = previous
  }
 }, [selectedId])
 const visible = tasks.filter(task => phase === 'all' || task.kind === phase)
 const phases = Array.from(new Set(tasks.map(task => task.kind)))
 return <section className="kanban-panel" aria-labelledby="kanban-heading">
  <header className="kanban-heading">
   <div><span className="eyebrow"><Columns3 size={13}/> THE INVESTIGATION AT A GLANCE</span><h2 id="kanban-heading">Kanban board</h2><p>{tasks.length ? 'Follow each task from the queue to its findings. Select a card to inspect the details.' : 'Your team’s plan will appear here as tasks are created.'}</p></div>
   <label className="kanban-filter">Phase<select aria-label="Filter Kanban by phase" value={phase} onChange={event => setPhase(event.target.value)}><option value="all">All phases</option>{phases.map(kind => <option key={kind} value={kind}>{label(kind)}</option>)}</select></label>
  </header>
  <div className="kanban-summary"><span>{visible.length} of {tasks.length} task{tasks.length !== 1 ? 's' : ''}</span><span>{active ? 'Updates automatically as your team works' : 'Latest saved task status'}</span></div>
  <div className="kanban-columns">
   {columns.map(column => {
    const items = visible.filter(task => columnFor(task) === column.id)
    const Icon = column.icon
    return <section key={column.id} className={`kanban-column kanban-${column.id}`} aria-label={`${column.title}: ${items.length} tasks`}>
     <h3><Icon size={15}/>{column.title}<span>{items.length}</span></h3>
     <div className="kanban-cards">{items.map(task => <button type="button" className="kanban-card" key={task.id} onClick={() => setSelectedId(task.id)} aria-haspopup="dialog">
      <span className="kanban-card-meta"><span>{label(task.kind)}</span><small>{label(task.agent)}</small></span><strong>{task.title}</strong><span className="kanban-card-footer"><span>{label(task.status)}</span><span>Details <span aria-hidden="true">↗</span></span></span>
     </button>)}{!items.length && <p className="kanban-empty">{phase !== 'all' ? 'No matching tasks in this column.' : column.empty}</p>}</div>
    </section>
   })}
  </div>
  {selectedTask && <dialog ref={dialogRef} className="task-dialog" aria-labelledby="task-dialog-title" onClose={() => setSelectedId(null)} onClick={event => { if (event.target === event.currentTarget) dialogRef.current?.close() }}>
   <div className="task-dialog-content">
    <header><div><span className="eyebrow">{label(selectedTask.kind)} · {label(selectedTask.status)}</span><h2 id="task-dialog-title">{selectedTask.title}</h2><p>{label(selectedTask.agent)} · {selectedTask.attempts} attempt{selectedTask.attempts !== 1 ? 's' : ''}</p></div><button type="button" autoFocus aria-label="Close task details" onClick={() => dialogRef.current?.close()}><X size={20}/></button></header>
    <div className="task-dialog-body">
     <h3>Task</h3><p>{String(selectedTask.payload.hypothesis || selectedTask.payload.goal || 'Evidence and methodology for this task.')}</p>
     {selectedTask.error && <div className="task-dialog-error"><h3>Error</h3><p>{selectedTask.error}</p></div>}
     <h3>Findings</h3>
     {selectedTask.result ? <><p>{String(selectedTask.result.conclusion || selectedTask.result.summary || selectedTask.result.rationale || 'Completed')}</p><h3>Structured result</h3><pre>{JSON.stringify(selectedTask.result, null, 2)}</pre></> : <p>Results will appear when this task completes.</p>}
    </div>
    <footer>Task {selectedTask.id}</footer>
   </div>
  </dialog>}
 </section>
}
