import type {Account} from './api'

export const fields=[
  ['external_id','内容 ID','编号','内容编号','作品ID','内容ID','id'],
  ['text','正文','内容','文案','body','content'],
  ['title','标题','名称'],
  ['published_at','发布时间','发布日期','publish_time'],
  ['modified_at','修改时间','更新时间','updated_at'],
  ['source_url','来源地址','链接','原始地址','url']
] as const
export type FieldName=typeof fields[number][0]
export type FieldMap=Partial<Record<FieldName,string>>
export interface Plan {
  token:string;file_sha256:string;added:number;updated:number;skipped:number;protected:number
  stale:number;missing_dates:number;ignored_fields:number;cleared:number;affected_analyses:number
  affected_rules:number;updated_positions:number[]
}

function csvNames(line:string){
  const names:string[]=[]
  let word='',quoted=false
  for(let i=0;i<line.length;i++){
    const c=line[i]
    if(c==='"'){
      if(quoted&&line[i+1]==='"'){word+='"';i++}
      else quoted=!quoted
    }else if(!quoted&&c===','){names.push(word);word=''}
    else word+=c
  }
  if(quoted)throw new Error('请检查 CSV 表头中的双引号')
  return [...names,word]
}
export async function inspectFile(file:File){
  if(file.size>5*1024*1024)throw new Error('文件超过 5 MiB，请拆分后导入')
  if(!/\.(csv|json|jsonl)$/i.test(file.name))throw new Error('请选择 JSON、JSONL 或 CSV 文件')
  const text=new TextDecoder('utf-8',{fatal:true}).decode(await file.arrayBuffer())
  const names=new Set<string>()
  if(/\.csv$/i.test(file.name)){
    const header=csvNames(text.split(/[\r\n]/,1)[0]||'')
    header.forEach(name=>names.add(name))
    if(header.length!==names.size)throw new Error('CSV 表头存在重复字段')
  }else{
    const rows=/\.jsonl$/i.test(file.name)?text.trimEnd().split(/\r?\n/).map(line=>JSON.parse(line)):JSON.parse(text)
    if(!Array.isArray(rows)||rows.length>2000)throw new Error('请使用不超过 2,000 条的对象数组或逐行 JSON')
    for(const row of rows){
      if(!row||Array.isArray(row)||typeof row!=='object')throw new Error('每条记录应为一个对象')
      for(const name of Object.keys(row))names.add(name)
    }
  }
  if(!names.size||names.size>80||[...names].some(n=>!n.trim()||n.trim()!==n||n.length>80))
    throw new Error('请检查列名是否为空、过长或超过 80 列')
  if([...names].some(n=>/cookie|token|password|passwd|secret|authorization|credential|apikey|sessionid|privatekey|accesskey|密钥|密码|令牌|凭证|口令|^(auth|session|signature|sig|key)$/i.test(n.normalize('NFKC').replace(/[\s_.-]/g,''))))
    throw new Error('发现可能含凭据的列，请先从原文件中移除')
  const mapping:FieldMap={}
  for(const group of fields){
    const match=group.find(k=>names.has(k))
    if(match)mapping[group[0]]=match
  }
  return {names:[...names],mapping,custom:[...names].some(n=>!fields.some(f=>f[0]===n))}
}

export async function stagedImport(file:File,account:Account,basis:string,policy:string,map?:FieldMap,token?:string){
  const headers:Record<string,string>={
    'Content-Type':'application/octet-stream','X-Filename':encodeURIComponent(file.name),
    'X-Authorization-Basis':basis,'X-Account-Revision':account.updated_at,
    'X-Subject-Id':String(account.subject_id),'X-Import-Policy':policy
  }
  if(map)headers['X-Field-Map']=encodeURIComponent(JSON.stringify(map))
  if(token)headers['X-Preview-Token']=token
  const res=await fetch('/api/accounts/'+account.id+'/imports/'+(token?'confirm':'preview'),{
    method:'POST',body:file,headers,signal:AbortSignal.timeout(60000)})
  const data=await res.json().catch(()=>null)
  if(!res.ok||!data)throw new Error(data?.message||'请求异常，请刷新列表核对结果')
  return data as Plan
}
