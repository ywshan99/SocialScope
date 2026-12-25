<script setup lang="ts">
import {ref,watch,computed,onUnmounted} from 'vue'
import {ElButton,ElCheckbox,ElInput,ElSelect,ElOption,ElPagination,ElDialog,ElMessageBox,ElMessage,ElProgress} from 'element-plus'
import {Search,Images,Music,Video,Database,LockKeyhole,Check,Upload} from 'lucide-vue-next'
import {request,type Account} from './api'
import {date,type Summary} from './content'
import {queue,cancel,retry,locked,bytes,deadline,type Asset,type History} from './media'
import MediaImport from './MediaImport.vue'
import Outputs from './Outputs.vue'
const outputs=ref<InstanceType<typeof Outputs>>()
const emit=defineEmits<{jobs:[]}>()
const paused=ref(false),submitting=ref(false)
import GrantDialog from './GrantDialog.vue'

const props=defineProps<{accounts:Account[];active:boolean}>()
const importer=ref<InstanceType<typeof MediaImport>>(),grant=ref<InstanceType<typeof GrantDialog>>()
const tab=ref(0),q=ref(''),kind=ref(''),account=ref<number>(),overdue=ref(false),page=ref(1)
const link=ref<Summary>(),selection=ref<number[]>([]),preview=ref<Asset>(),show=ref(false)
const data=ref<{items:Asset[];files:number;total:number;bytes:number}>({items:[],files:0,total:0,bytes:0})
const tasks=ref<History[]>([]),error=ref(false),loading=ref(true),clock=ref(Date.now())
const activeJobs=computed(()=>queue.filter(j=>['等待','上传中','校验中'].includes(j.state)).length)
const timer=setInterval(()=>{clock.value=Date.now()},1000)
let seq=0, debounce:number
onUnmounted(()=>{clearInterval(timer);clearTimeout(debounce)})
function open(row?:Summary){importer.value?.open(row||link.value)}
function related(row?:Summary){
  link.value=row
  tab.value=0
  q.value=kind.value=''
  overdue.value=false
  account.value=undefined
  page.value=1
  selection.value=[]
  load()
}
defineExpose({open,related})
async function load(){
  const id=++seq
  const params=new URLSearchParams({page:String(page.value),q:q.value,overdue:String(overdue.value)})
  if(account.value)params.set('account_id',String(account.value))
  if(kind.value)params.set('kind',kind.value)
  if(link.value)params.set('item_id',String(link.value.id))
  loading.value=true
  try{
    const [result,history]=await Promise.all([request<typeof data.value>('media?'+params),request<History[]>('media/tasks')])
    if(id!==seq)return
    if(!result.items.length&&page.value>1){page.value=Math.max(1,Math.ceil(result.total/24));return}
    data.value=result
    tasks.value=history
    error.value=false
    selection.value=selection.value.filter(k=>result.items.some(r=>r.id===k))
    if(show.value){
      preview.value=result.items.find(r=>r.id===preview.value?.id)
      if(!preview.value)show.value=false
    }
  }catch{if(id===seq)error.value=true}
  finally{if(id===seq)loading.value=false}
}
watch([kind,q,account,overdue],()=>{
  ++seq
  selection.value=[]
  page.value=1
  clearTimeout(debounce)
  debounce=window.setTimeout(load,200)
})
watch(page,()=>{selection.value=[];load()})
watch(()=>props.active,active=>{if(active)load();else{show.value=false;link.value=undefined;selection.value=[]}},{immediate:true})
watch(()=>props.accounts,()=>{if(props.active)load()})
function inspect(a:Asset){preview.value=a;show.value=true}
function url(a:Asset){return '/api/media/'+a.id+'/file'}
async function analyze(kind:string){
  submitting.value=true
  try{
    const r=await request<{ids:number[]}>('ai/jobs/'+kind,'POST',{ids:selection.value})
    ElMessage.success('已提交 '+r.ids.length+' 个本地分析任务')
    selection.value=[]
    emit('jobs')
  }catch(e){ElMessage.error((e as Error).message)}
  finally{submitting.value=false}
}
async function prepare(){
  submitting.value=true
  try{
    const r=await request<{ids:number[];skipped:number}>('jobs/prepare?paused='+paused.value,'POST',{ids:selection.value})
    ElMessage.success('新建任务 '+r.ids.length+' 个，已有任务 '+r.skipped+' 个')
    selection.value=[]
    paused.value=false
    emit('jobs')
  }catch(e){ElMessage.error((e as Error).message)}
  finally{submitting.value=false}
}
async function remove(){
  const ids=[...selection.value]
  try{await ElMessageBox.confirm('删除选中的 '+ids.length+' 条媒体关联、处理结果、AI 证据引用及对应任务记录？最后一个关联删除后将清理本地副本，原文件不受影响。','批量删除',{type:'warning',confirmButtonText:'删除',cancelButtonText:'取消'})}catch{return}
  try{
    await request('media/batch-delete','POST',{ids})
    selection.value=[]
    clearFinished()
    await load()
    ElMessage.success('已清理所选媒体')
  }catch(e){ElMessage.error((e as Error).message)}
}
function clearFinished(){
  for(let i=queue.length-1;i>=0;i--)if(['完成','已取消','失败'].includes(queue[i].state))queue.splice(i,1)
}
</script>
<template>
<section class="box media">
  <div class="tabs">
    <button v-for="(name,i) in ['媒体文件','导入任务']" :key="name" :class="{current:tab===i}" @click="tab=i">{{name}} <em>{{i?activeJobs||'':data.total}}</em></button>
    <span><Database :size="15"/>全库 {{data.files}} 个文件 · {{bytes(data.bytes)}}</span>
  </div>
  <div v-if="error" class="empty"><b>媒体加载失败</b><button @click="load">重试</button></div>
  <template v-else-if="tab===0">
    <div class="tools">
      <ElInput v-model="q" clearable :prefix-icon="Search" placeholder="搜索文件名" maxlength="120"/>
      <ElSelect v-model="kind" clearable placeholder="全部类型">
        <ElOption label="图片" value="image"/><ElOption label="视频" value="video"/><ElOption label="音频" value="audio"/>
      </ElSelect>
      <ElSelect v-if="!link" v-model="account" clearable filterable placeholder="全部账号">
        <ElOption v-for="a in accounts" :key="a.id" :value="a.id" :label="a.platform+' · '+a.handle"/>
      </ElSelect>
      <button v-else @click="related()">内容 {{link.external_id}} ×</button>
      <ElCheckbox v-model="overdue">仅过期</ElCheckbox>
    </div>
    <div v-if="!data.items.length" class="empty">
      <div class="portrait"><Images :size="30"/></div>
      <b>{{loading?'正在读取媒体':kind||q||overdue||account||link?'没有匹配的媒体':'媒体库为空'}}</b>
      <p>{{accounts.length?'导入本地图片、视频或音频，按账号和内容管理':'请先创建分析对象并添加平台账号'}}</p>
      <button v-if="accounts.length" @click="open()"><Upload :size="16"/>选择本地文件</button>
    </div>
    <template v-else>
      <div class="actions">
        <ElCheckbox :model-value="selection.length===data.items.length" :indeterminate="!!selection.length&&selection.length<data.items.length" @change="v=>selection=v?data.items.map(a=>a.id):[]">本页全选</ElCheckbox>
        <span>已选 {{selection.length}}</span>
        <ElCheckbox v-model="paused">预处理任务初始暂停</ElCheckbox>
        <button :disabled="!selection.length||submitting" @click="prepare">提交预处理</button>
        <button :disabled="!selection.length||submitting" @click="analyze('ocr')">文字识别</button>
        <button :disabled="!selection.length||submitting" @click="analyze('transcription')">语音转写</button>
        <button :disabled="!selection.length" @click="grant?.open(selection)">管理授权</button>
        <button class="danger" :disabled="!selection.length" @click="remove">批量删除</button>
      </div>
      <p v-if="selection.length" class="hint">图片可直接识别。视频文字识别和语音转写需要先完成预处理。请在「本地分析」查看模型配置和证据。</p>
      <div class="grid">
        <article v-for="a in data.items" :key="a.id" :class="{chosen:selection.includes(a.id)}">
          <input v-model="selection" type="checkbox" :value="a.id" :aria-label="'选择 '+a.filename"/>
          <button class="thumb" :title="a.filename" @click="inspect(a)">
            <LockKeyhole v-if="locked(a,clock)" :size="32"/>
            <img v-else-if="a.thumbnail" :src="'/api/outputs/'+a.thumbnail+'/file'" loading="lazy" :alt="a.filename"/>
            <img v-else-if="a.mime.startsWith('image')" :src="url(a)" loading="lazy" :alt="a.filename"/>
            <Video v-else-if="a.mime.startsWith('video')" :size="42"/>
            <Music v-else :size="42"/>
            <small>{{a.mime.split('/')[1].toUpperCase()}} · {{bytes(a.size)}}</small>
          </button>
          <div class="caption">
            <button @click="inspect(a)">{{a.filename}}</button>
            <em>{{a.platform}} · {{a.handle}}{{a.external_id?' / '+a.external_id:''}}</em>
            <div><span :class="{danger:locked(a,clock)}">{{locked(a,clock)?'授权已到期':deadline(a)?date(deadline(a)).split(' ')[0]+' 到期':'长期有效'}}</span>
              <button v-if="!locked(a,clock)" @click="outputs?.open(a.id,a.filename)">处理结果</button><button @click="grant?.open([a.id])">授权</button>
            </div>
          </div>
        </article>
      </div>
      <ElPagination v-model:current-page="page" :page-size="24" :total="data.total" layout="prev,pager,next"/>
    </template>
  </template>
  <template v-else>
    <div class="actions"><b>当前队列 · {{activeJobs}} 个待完成</b><button @click="clearFinished">清除已结束任务</button></div>
    <p v-if="activeJobs">正在按顺序导入。请勿刷新或关闭此页面。</p>
    <div v-for="j in queue" :key="j.id" class="job">
      <div>{{j.file.name}}<em>{{j.message||bytes(j.file.size)}}</em></div>
      <ElProgress :percentage="j.progress" :status="j.state==='失败'?'exception':j.state==='完成'?'success':undefined"/>
      <span>{{j.state}}</span>
      <button v-if="j.state==='等待'||j.state==='上传中'" @click="cancel(j)">取消</button>
      <button v-else-if="['已取消','失败'].includes(j.state)" @click="retry(j,load)">重试</button>
      <Check v-else-if="j.state==='完成'" :size="17"/>
    </div>
    <h3>最近导入记录</h3>
    <p v-if="!tasks.length">暂无导入记录</p>
    <div v-for="t in tasks" :key="t.id" class="job past"><div>{{t.filename}}</div><span>{{date(t.created_at)}}</span><span :class="{danger:t.status==='failed'}">{{t.message}}</span></div>
  </template>
</section>
<Outputs ref="outputs" @changed="load"/>
<MediaImport ref="importer" :accounts="accounts" @start="tab=1" @changed="load"/>
<GrantDialog ref="grant" kind="media" @done="load"/>
<ElDialog v-model="show" title="媒体详情" destroy-on-close width="min(700px,94vw)" top="5vh">
  <div v-if="preview&&show" class="viewer">
    <p v-if="locked(preview,clock)" class="danger">授权已到期，预览已停用。</p>
    <img v-else-if="preview.mime.startsWith('image')" :src="url(preview)" :alt="preview.filename"/>
    <video v-else-if="preview.mime.startsWith('video')" controls playsinline :src="url(preview)"/>
    <audio v-else controls :src="url(preview)"/>
    <h2>{{preview.filename}}</h2>
    <p>{{preview.mime}} · {{bytes(preview.size)}} · {{date(preview.created_at)}} 导入</p>
    <p>导入时账号　{{preview.origin_platform}} · {{preview.origin_handle}}</p>
    <p>关联内容　{{preview.external_id||'未关联'}}</p>
    <p>{{preview.authorization==='own'?'本人创作':'已获授权'}}　媒体期限　{{preview.expires_at?date(preview.expires_at):'长期有效'}}</p>
    <p v-if="preview.parent_until">关联内容期限　{{date(preview.parent_until)}}</p>
    <p>SHA-256　{{preview.sha256}}</p>
  </div>
</ElDialog>
</template>
<style scoped>
.media{padding:0 24px 22px}
.tabs,.tabs span,.tools,.actions,.caption div{display:flex;align-items:center;gap:16px;flex-wrap:wrap}
.tabs{border-bottom:1px solid var(--line);gap:24px}
.tabs button{height:62px;color:var(--muted);font-weight:600;border-bottom:2px solid transparent;border-radius:0}
.tabs span{margin-left:auto;gap:7px;font-size:13px;color:var(--muted)}
button,.tabs .current{color:var(--accent)}
.tabs .current{border-color:var(--accent)}
.tools,.actions{margin:20px 0}
.tools .el-input{width:230px}
.tools .el-select{width:165px}
.actions{font-size:13px;color:var(--muted)}
.actions span,.actions b{margin-right:auto}
button:disabled{opacity:.45;cursor:default}
.danger{color:#e25862}
.hint{margin:0 0 16px}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(205px,1fr));gap:16px}
article{position:relative;overflow:hidden;border:1px solid var(--line);border-radius:11px}
.chosen,article:hover{border-color:var(--accent)}
article input{position:absolute;left:10px;top:10px;z-index:1;width:17px;height:17px;accent-color:var(--accent);cursor:pointer}
.thumb{width:100%;height:155px;background:var(--soft);justify-content:center;position:relative}
.thumb img{width:100%;height:100%;object-fit:contain}
.thumb small{position:absolute;bottom:9px;right:9px;background:#192337bd;padding:4px 7px;border-radius:5px;color:white;font:11px 'Segoe UI';letter-spacing:0}
.caption{padding:14px}
.caption>button,.caption em{display:block;text-overflow:ellipsis;overflow:hidden;white-space:nowrap;max-width:100%}
.caption>button{color:var(--text);font-weight:600}
.caption div{font-size:12px;margin-top:14px;justify-content:space-between;color:var(--muted)}
.el-pagination{justify-content:center;margin-top:20px}
.viewer{overflow-wrap:anywhere}
.viewer img,.viewer video,.viewer audio{width:100%;max-height:48vh;object-fit:contain;background:var(--soft)}
.viewer p{display:block;line-height:1.5}
.job{padding:15px 0;border-bottom:1px solid var(--line);display:grid;align-items:center;grid-template-columns:2fr 2fr 70px 45px;gap:14px;overflow-wrap:anywhere}
.past{grid-template-columns:2fr 1fr 1fr;font-size:13px}
.media h3{padding:0}
@media(max-width:700px){.media{padding:0 12px 16px}.tabs{gap:8px;padding-bottom:10px}.tabs span{margin:0}.job{grid-template-columns:1fr 1fr}.tools .el-input,.tools .el-select{width:100%}}
</style>




