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
    field_map:Record<string,string>|null
    authorization:'own'|'permitted'
  }
}

export function date(value:string){
  return value ? new Date(value).toLocaleString('zh-CN',{hour12:false}) : '未提供'
}
