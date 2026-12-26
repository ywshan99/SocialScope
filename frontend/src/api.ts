export interface Subject { id:number; name:string; note:string; updated_at:string }
export interface Account { id:number; platform:string; handle:string; nickname:string; subject_id:number; updated_at:string }

export async function request<T>(path:string, method='GET', payload?:object):Promise<T> {
  const res = await fetch('/api/'+path, {
    method, headers: {'Content-Type':'application/json'}, body: JSON.stringify(payload),
    signal: AbortSignal.timeout((path.startsWith('semantic/')||path.startsWith('trends/'))?60000:8000)
  })
  if (!res.ok) {
    const error = await res.json().catch(()=>null)
    throw new Error(error?.message || '无法访问本地服务')
  }
  return res.status===204 ? undefined as T : res.json()
}
