export interface Scope {
  subject_id:number;platforms:string[];start:string;end:string;unit:string;offset:number;merged:boolean;compare:boolean;baseline_start:string
}
export interface Locator {kind:string;offset:number;run:number|null;evidence:number|null}
export interface Publication {
  id:number;version:number;platform:string;stamp:string;period:string;hour:number;weekday:number
  raw_topic:string|null;topic:string|null;job_id:number;revision:number;cross:number|null
}
export interface Evidence extends Publication {
  account_id:number;chars:number;file_sha:string;position:number;models:string
}
export interface Profile {
  titled:number;hashtag:number;multiline:number;exclamation:number
  count:number;active_days:number;median_gap:number|null;median_chars:number;questions:number;weekend:number
  peak_hours:number[];peak_count:number;with_topic:number
}
interface Change {name:string;before:number;after:number;delta:number;points:number|null}
export type Anchor=Pick<Publication,'id'|'version'|'job_id'|'revision'|'platform'>&{name:string}
export interface Report {
  previous?:Pick<Report,'start'|'end'|'stats'|'records'|'excluded'|'platforms'>
  changes?:{percent:number|null;delta:number;topics:Change[];platforms:Change[]}
  aliases:{id:number;original:Anchor;canonical:Anchor}[]
  subject:string;scope:Scope;token:string;generated_at:string;expires_at:string|null
  start:string;end:string;unit:string;periods:string[];counts:number[];heat:number[][]
  platforms:(Profile&{platform:string;series:number[];topics:[string,number][]})[]
  topic_count:number;topics:{name:string;count:number;series:number[]}[]
  stats:Profile;cross_groups:number;records:Publication[]
  findings:{label:string;summary:string;ids:number[]}[]
  excluded:{undated:number;unapproved:number;stale:number}
}
export const weekdays=['一','二','三','四','五','六','日']
export const unitNames:Record<string,string>={auto:'自动',day:'日',week:'周',month:'月'}
export const percent=(value:number,base:number)=>base?(value*100/base).toFixed(1)+'%':'—'
export const hourLabel=(h:number)=>String(h).padStart(2,'0')+':00'
type SaveTarget={createWritable:()=>Promise<WritableStream<Uint8Array>>}
type SavePicker=(options:{suggestedName:string})=>Promise<SaveTarget>
const picker=(window as Window & {showSaveFilePicker?:SavePicker}).showSaveFilePicker
export const canStream=!!picker&&window.isSecureContext
export async function download(report:Report,format:string,direct:boolean,controller:AbortController){
  const filename='SocialScope-趋势报告-'+report.token.slice(0,12)+'.'+format
  const handle=direct&&picker?await picker.call(window,{suggestedName:filename}):undefined
  const timeout=window.setTimeout(()=>controller.abort(new Error('下载超时')),180000)
  try{
  const res=await fetch('/api/trends/export',{method:'POST',headers:{'Content-Type':'application/json'},
    signal:controller.signal,body:JSON.stringify({scope:report.scope,token:report.token,format})})
  if(!res.ok)throw new Error((await res.json().catch(()=>null))?.message||'导出失败，请刷新')
  if(handle){
    if(!res.body)throw new Error('无法读取报告数据')
    const writable=await handle.createWritable()
    await res.body.pipeTo(writable,{signal:controller.signal})
    return
  }
  const blob=await res.blob()
  const link=document.createElement('a')
  link.href=URL.createObjectURL(blob)
  link.download=filename
  link.click()
  setTimeout(()=>URL.revokeObjectURL(link.href),30000)
  }finally{clearTimeout(timeout)}
}
