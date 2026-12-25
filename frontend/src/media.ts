import { reactive } from 'vue'
export interface Asset {
  thumbnail:number|null
  id:number;filename:string;mime:string;size:number;sha256:string
  account_id:number;item_id:number|null;external_id:string|null
  handle:string;platform:string;origin_handle:string;origin_platform:string
  expires_at:string|null;parent_until:string|null;expired:boolean
  authorization:string;created_at:string
}
export interface History {
  id:number;filename:string;status:string;message:string;created_at:string
}
export function bytes(size:number){
  if(size<1024)return size+' B'
  if(size<1048576)return (size/1024).toFixed(1)+' KiB'
  if(size<1073741824)return (size/1048576).toFixed(1)+' MiB'
  return (size/1073741824).toFixed(1)+' GiB'
}
export function deadline(a:Asset){
  return [a.expires_at,a.parent_until].filter(Boolean).sort()[0]||''
}
export function locked(a:Asset,now:number){
  return a.expired||!!deadline(a)&&Date.parse(deadline(a))<=now
}
interface Job {
  id:number;file:File;path:string;basis:string;progress:number;state:string
  message:string;cancel?:()=>void
}
export const queue=reactive<Job[]>([])
let serial=0,running=false
export function enqueue(files:File[],path:string,basis:string,done:()=>void){
  for(const file of files)queue.push({id:++serial,file,path,basis,state:'等待',message:'',progress:0})
  void run(done)
}
export function retry(job:Job,done:()=>void){
  job.state='等待'
  job.message=''
  job.progress=0
  void run(done)
}
export function cancel(job:Job){
  job.state='已取消'
  job.cancel?.()
}
function upload(job:Job){
  return new Promise<void>(resolve=>{
    const xhr=new XMLHttpRequest()
    job.state='上传中'
    job.cancel=()=>xhr.abort()
    xhr.open('POST',job.path)
    xhr.setRequestHeader('Content-Type','application/octet-stream')
    xhr.setRequestHeader('X-Filename',encodeURIComponent(job.file.name))
    xhr.setRequestHeader('X-Authorization-Basis',job.basis)
    xhr.upload.onprogress=e=>{
      if(e.lengthComputable)job.progress=Math.min(99,Math.floor(e.loaded/e.total*100))
    }
    xhr.upload.onload=()=>{job.state='校验中';job.cancel=undefined}
    xhr.responseType='json'
    xhr.onloadend=()=>{
      job.cancel=undefined
      if(job.state!=='已取消'){
        const ok=xhr.status===200&&xhr.response?.id
        job.state=ok?'完成':'失败'
        if(ok)job.progress=100
        job.message=xhr.response?.message||'连接失败，请核对导入结果'
      }
      resolve()
    }
    xhr.send(job.file)
  })
}
async function run(done:()=>void){
  if(running)return
  running=true
  try{
    let job
    while((job=queue.find(j=>j.state==='等待'))){
      try{await upload(job)}catch{job.state='失败';job.message='读取文件失败'}
      done()
    }
  }finally{running=false}
}


