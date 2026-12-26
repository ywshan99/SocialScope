<script setup lang="ts">
import {ref,onMounted,onUnmounted,watch} from 'vue'
import {ElButton,ElMessage,ElMessageBox,ElSelect,ElOption,ElProgress,ElPagination} from 'element-plus'
import {HardDrive,Layers,Archive,ListChecks,ShieldCheck,Film} from 'lucide-vue-next'
import {request} from './api'
import {bytes} from './media'
import {date} from './content'
import Outputs from './Outputs.vue'
import EvidenceViewer from './EvidenceViewer.vue'
const evidence=ref<InstanceType<typeof EvidenceViewer>>()
const aiNames:Record<string,string>={ocr:'文字识别',transcription:'语音转写'}

interface Job {id:number;filename:string;media_id:number;state:string;kind:string;progress:number;attempt:number;message:string;created_at:string}
interface List {items:Job[];counts:Record<string,number>;total:number}
interface Storage {database:number;original:number;derived:number;reusable:number;saved:number;available:number}
const labels:Record<string,string>={queued:'等待中',running:'处理中',paused:'已暂停',done:'已完成',failed:'失败',cancelled:'已取消'}
const rows=ref<List>({items:[],counts:{},total:0}),storage=ref<Storage>()
const state=ref(''),page=ref(1),failed=ref(false),busy=ref(false),loading=ref(true)
const viewer=ref<InstanceType<typeof Outputs>>()
let seq=0,timer:number
async function load(){
  const current=++seq
  try{
    const [list,stats]=await Promise.all([request<List>('jobs?page='+page.value+(state.value?'&state='+state.value:'')),request<Storage>('storage')])
    if(current!==seq)return
    if(!list.items.length&&page.value>1){page.value=Math.max(1,Math.ceil(list.total/20));return}
    rows.value=list
    storage.value=stats
    failed.value=false
  }catch{if(current===seq)failed.value=true}
  finally{if(current===seq)loading.value=false}
}
function poll(){
  timer=window.setTimeout(async()=>{if(!busy.value)await load();if(!disposed)poll()},rows.value.counts.running||rows.value.counts.queued?1200:4000)
}
let disposed=false
onMounted(()=>{load();poll()})
onUnmounted(()=>{disposed=true;clearTimeout(timer)})
watch(state,()=>{page.value=1;load()})
watch(page,load)
async function action(path:string){
  if(path.endsWith('/cancel')){
    try{await ElMessageBox.confirm('取消本次处理？上次成功的结果将保留。','取消任务',{confirmButtonText:'确认取消',cancelButtonText:'返回'})}catch{return}
  }
  busy.value=true
  try{
    await request('jobs/'+path,'POST')
    if(path==='audit'){page.value=1;state.value='';ElMessage.success('已提交全库完整性检查')}
    await load()
  }catch(e){ElMessage.error((e as Error).message);await load()}
  finally{busy.value=false}
}
async function compact(){
  try{await ElMessageBox.confirm('整理 SQLite 空闲页。期间写入可能暂时等待，请保持服务运行。建议先备份数据库。','回收空闲空间',{confirmButtonText:'开始整理',cancelButtonText:'取消'})}catch{return}
  busy.value=true
  try{
    const res=await fetch('/api/storage/compact',{method:'POST',headers:{'Content-Type':'application/json'},body:'{"confirmed":true}'})
    if(!res.ok)throw new Error((await res.json()).message)
    ElMessage.success('数据库整理完成')
    await load()
  }catch(e){ElMessage.error((e as Error).message)}
  finally{busy.value=false}
}
defineExpose({load})
</script>
<template>
<p v-if="failed" class="error">任务读取失败，显示上次结果。<button @click="load">重试</button></p>
<div v-if="storage" class="stats">
  <section class="box stat"><HardDrive/><div>数据库占用<strong>{{bytes(storage.database)}}</strong><em>磁盘可用 {{bytes(storage.available)}}</em></div></section>
  <section class="box stat"><Archive/><div>原始媒体<strong>{{bytes(storage.original)}}</strong><em>去重节省 {{bytes(storage.saved)}}</em></div></section>
  <section class="box stat"><Layers/><div>处理结果<strong>{{bytes(storage.derived)}}</strong><em>可复用空闲页 {{bytes(storage.reusable)}}</em></div></section>
</div>
<section class="box jobs">
  <div class="toolbar">
    <h3>任务队列 <em>{{rows.total}}</em></h3>
    <ElSelect v-model="state" clearable placeholder="全部状态">
      <ElOption v-for="(label,k) in labels" :key="k" :value="k" :label="label"/>
    </ElSelect>
    <ElButton :disabled="busy" @click="action('audit')"><ShieldCheck :size="16"/>完整性检查</ElButton>
    <ElButton :disabled="busy||!storage?.reusable" @click="compact">回收空闲空间</ElButton>
  </div>
  <div v-if="!rows.items.length" class="empty">
    <div class="portrait"><ListChecks :size="30"/></div>
    <b>{{loading?'正在读取任务':state?'该状态下暂无任务':'暂无后台任务'}}</b>
    <p>在媒体库勾选文件并提交预处理，或在这里检查全库完整性。</p>
  </div>
  <div v-else class="scroll">
    <table>
      <thead><tr><th>任务 / 提交时间</th><th>状态</th><th>进度与结果</th><th>操作</th></tr></thead>
      <tbody><tr v-for="j in rows.items" :key="j.id">
        <td><b><Film v-if="j.media_id" :size="15"/><ShieldCheck v-else :size="15"/>{{j.filename||(j.kind==='semantic'?'语义分析':'全库完整性检查')}}</b><em>{{aiNames[j.kind]||''}} #{{j.id}} · {{date(j.created_at)}}</em></td>
        <td><span :class="j.state">{{labels[j.state]}}</span><em>执行 {{j.attempt}} 次</em></td>
        <td><ElProgress :percentage="j.progress" :stroke-width="6" :status="j.state==='failed'?'exception':j.state==='done'?'success':undefined"/><em>{{j.message||'等待处理'}}</em></td>
        <td>
          <button v-if="['queued','running'].includes(j.state)" :disabled="busy" @click="action(j.id+'/pause')">暂停</button>
          <button v-if="j.state==='paused'" :disabled="busy" @click="action(j.id+'/resume')">恢复</button>
          <button v-if="j.state==='failed'" :disabled="busy" @click="action(j.id+'/retry')">重试</button>
          <button v-if="['paused','queued','running'].includes(j.state)" class="danger" :disabled="busy" @click="action(j.id+'/cancel')">取消</button>
          <button v-if="j.state==='done'&&aiNames[j.kind]" @click="evidence?.open(j.id)">定位证据</button>
          <button v-else-if="j.state==='done'&&j.media_id" @click="viewer?.open(j.media_id,j.filename)">查看结果</button>
        </td>
      </tr></tbody>
    </table>
  </div>
  <ElPagination v-if="rows.total>20" v-model:current-page="page" :total="rows.total" :page-size="20" layout="prev,pager,next"/>
</section>
<EvidenceViewer ref="evidence"/>
<Outputs ref="viewer" @changed="load"/>
</template>
<style scoped>
.stats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;margin-bottom:20px}
.stat{display:flex;align-items:center;gap:16px;padding:22px;color:var(--muted)}
.stat svg{width:44px;height:44px;padding:11px;background:var(--tint);color:var(--accent);border-radius:12px}
.stat strong{display:block;font-size:22px;margin:4px 0}
.toolbar{display:flex;align-items:center;gap:10px;padding:20px 24px;flex-wrap:wrap}
h3{padding:0;height:auto;margin-right:auto}
.el-select{width:130px}
.toolbar .el-button{margin:0}
.toolbar svg{margin-right:5px}
td{padding-block:14px;min-width:110px}
td:first-child{width:30%;min-width:190px}
td b{display:flex;align-items:center;gap:8px}
td b svg{color:var(--accent)}
td:nth-child(3){width:32%;min-width:190px}
td span{padding:3px 8px;border-radius:5px;background:var(--soft);white-space:nowrap}
td em{margin-top:7px;line-height:1.6}
button:not(.el-button),.running{color:var(--accent)}
td .danger,.failed{color:#e25860}
.done{background:#10b98115;color:#15a379}
.paused{background:#f59e0b13;color:#ce8910}
.el-pagination{justify-content:center;margin:16px}
@media(max-width:900px){.stat svg{display:none}.stat{padding:12px}.stats{gap:8px}.stat strong{font-size:17px}}
@media(max-width:620px){.stats{grid-template-columns:1fr}.stat div{display:flex;align-items:center;flex-wrap:wrap;gap:9px}.stat em{margin:0}.toolbar{padding:16px}}
</style>

