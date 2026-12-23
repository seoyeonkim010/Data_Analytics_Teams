import { useEffect, useRef, useState } from 'react'
import { ArrowUp, ChevronRight, FolderOpen, LoaderCircle, X } from 'lucide-react'

type FolderListing = {path:string;parent:string|null;folders:{name:string;path:string}[]}

export default function FolderPicker({initialPath,root,onSelect,onClose}:{initialPath:string;root:string;onSelect:(path:string)=>void;onClose:()=>void}){
 const [listing,setListing]=useState<FolderListing|null>(null)
 const [path,setPath]=useState(initialPath)
 const [loading,setLoading]=useState(false)
 const [error,setError]=useState('')
 const input=useRef<HTMLInputElement>(null)
 const request=useRef(0)
 async function browse(next:string){
  const id=++request.current
  setLoading(true);setError('')
  try{
   const response=await fetch(`/api/folders?path=${encodeURIComponent(next||'.')}`)
   const data=await response.json()
   if(!response.ok)throw new Error(data.detail||'Unable to browse folders')
   if(id===request.current){setListing(data);setPath(data.path)}
  }catch(e){if(id===request.current)setError((e as Error).message)}
  finally{if(id===request.current)setLoading(false)}
 }
 useEffect(()=>{
  const previous=document.activeElement as HTMLElement|null
  const overflow=document.body.style.overflow
  document.body.style.overflow='hidden'
  input.current?.focus()
  void browse(initialPath)
  function keyboard(event:KeyboardEvent){
   if(event.key==='Escape')onClose()
   if(event.key==='Tab'){
    const elements=Array.from(document.querySelectorAll<HTMLElement>('.folder-dialog button:not(:disabled), .folder-dialog input'))
    const first=elements[0],last=elements[elements.length-1]
    if(event.shiftKey&&document.activeElement===first){event.preventDefault();last?.focus()}
    else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first?.focus()}
   }
  }
  document.addEventListener('keydown',keyboard)
  return ()=>{request.current++;document.body.style.overflow=overflow;document.removeEventListener('keydown',keyboard);previous?.focus()}
 },[])
 return <div className="modal-backdrop" onClick={onClose}><section className="folder-dialog" role="dialog" aria-modal="true" aria-labelledby="folder-title" onClick={e=>e.stopPropagation()}>
  <header><h2 id="folder-title">Choose a data folder</h2><button aria-label="Close folder browser" onClick={onClose}><X size={20}/></button></header>
  <p>Browse folders inside <strong>{root}</strong>.</p>
  <form onSubmit={e=>{e.preventDefault();void browse(path)}}><input ref={input} aria-label="Browse folder path" value={path} onChange={e=>setPath(e.target.value)}/><button className="secondary-button" type="submit">Go</button></form>
  <div className="folder-navigation"><button className="secondary-button" disabled={loading||!listing?.parent} onClick={()=>void browse(listing!.parent!)}><ArrowUp size={14}/>Up</button><button className="secondary-button" disabled={loading} onClick={()=>void browse('.')}>Data root</button><span>{listing?.path||'.'}</span></div>
  {error&&<p role="alert" className="text-error">{error}</p>}
  <div className="folder-list" aria-busy={loading}>{loading?<div className="empty-state"><LoaderCircle size={18} className="spin"/>Loading folders…</div>:listing?.folders.map(folder=><button key={folder.path} onClick={()=>void browse(folder.path)}><FolderOpen size={18}/><span>{folder.name}</span><ChevronRight size={16}/></button>)}{!loading&&listing&&!listing.folders.length&&<p>No subfolders. You can select this folder.</p>}</div>
  <footer><span>Supported files will be copied into this investigation.</span><button className="primary-button" disabled={loading||!!error||!listing} onClick={()=>onSelect(listing!.path)}>Select this folder</button></footer>
 </section></div>
}
