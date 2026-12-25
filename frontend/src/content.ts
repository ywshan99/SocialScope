export interface Summary {
  expires_at:string|null
  expired:boolean
  id:number
  version:number
  external_id:string
  account_id:number
  title:string
  preview:string
  subject:string
  platform:string
  handle:string
  updated_at:string
  published_at:string
}

export interface Detail {
  external_id:string
  latest:number
  revision:{
    version:number
    title:string
    text:string
    platform:string
    handle:string
    owner_name:string
    owner_id:number
    published_at:string
    modified_at:string
    source_url:string
    imported_at:string
    filename:string
    position:number
    file_sha256:string
    authorization:'own'|'permitted'
  }
}

export function date(value:string){
  return value ? new Date(value).toLocaleString('zh-CN',{hour12:false}) : '未提供'
}

export async function upload(file:File, account:number, basis:string){
  const response=await fetch('/api/accounts/'+account+'/imports',{
    method:'POST',body:file,headers:{
      'Content-Type':'application/octet-stream',
      'X-Filename':encodeURIComponent(file.name),
      'X-Authorization-Basis':basis
    }
  })
  const data=await response.json().catch(()=>null)
  if(!response.ok||!data) throw new Error(data?.message||'服务不可用，请刷新内容列表核对结果')
  return data as {added:number;updated:number;skipped:number;stale:number}
}

