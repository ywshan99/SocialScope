<script setup lang="ts">
import {shallowRef,ref,computed} from 'vue'
import {ElDrawer,ElPagination,ElButton} from 'element-plus'
import {request} from './api'
import EvidenceViewer from './EvidenceViewer.vue'
import type {Report,Publication,Locator,Evidence} from './trends'

const props=defineProps<{report:Report}>()
const visible=ref(false),label=ref(''),rows=shallowRef<Publication[]>([]),page=ref(1)
const entries=shallowRef<Evidence[]>([])
const selected=ref<Evidence>(),busy=ref(false),error=ref('')
const viewer=ref<InstanceType<typeof EvidenceViewer>>()
const detail=ref<{title:string;text:string;topic:string|null;source:Locator|null}>()
let seq=0
function open(title:string,records:Publication[]){
  seq++;page.value=1;label.value=title;rows.value=records;visible.value=true
  selected.value=undefined;detail.value=undefined;error.value=''
  void loadPage(1)
}
async function loadPage(index:number){
  const token=++seq
  const items=rows.value.slice((index-1)*12,index*12)
  entries.value=[];error.value='';busy.value=true
  try{
    const meta=await request<Pick<Evidence,'id'|'account_id'|'chars'|'file_sha'|'position'|'models'>[]>('trends/evidence','POST',{
      subject_id:props.report.scope.subject_id,
      records:items.map(({id,version,job_id,revision})=>({id,version,job_id,revision}))})
    if(token===seq)entries.value=items.map((r,i)=>({...r,...meta[i]!}))
  }catch(e){if(token===seq)error.value=(e as Error).message}
  finally{if(token===seq)busy.value=false}
}
defineExpose({open})
async function inspect(r:Evidence){
  const token=++seq
  selected.value=r;error.value='';busy.value=true;detail.value=undefined
  try{
    const data=await request<NonNullable<typeof detail.value>>('trends/source/'+r.id,'POST',{
      subject_id:props.report.scope.subject_id,version:r.version,job_id:r.job_id,revision:r.revision})
    if(token===seq)detail.value=data
  }catch(e){if(token===seq)error.value=(e as Error).message}
  finally{if(token===seq)busy.value=false}
}
const excerpt=computed(()=>{
  const d=detail.value
  if(!d)return ['','','']
  const body=d.title+'\n\n'+d.text
  if(!d.source||d.source.run||!d.topic)return [body,'','']
  const pos=d.source.offset+(d.source.kind==='正文'?Array.from(d.title).length+2:0)
  const prefix=Array.from(body).slice(0,pos).join('')
  return [prefix,d.topic,body.slice(prefix.length+d.topic.length)]
})
function media(){
  const s=detail.value?.source
  if(s?.run&&s.evidence)viewer.value?.open(s.run,false,s.evidence)
}
</script>
<template>
<ElDrawer v-model="visible" title="发布证据" size="min(555px,96vw)" destroy-on-close @closed="seq++;detail=undefined;rows=[];entries=[]">
  <div v-if="!selected" class="sources">
    <b>{{label}} · {{rows.length}} 条</b>
    <span v-if="busy">正在复核本页证据…</span>
    <span v-else-if="error">{{error}} <ElButton link type="primary" @click="loadPage(page)">重试</ElButton></span>
    <button v-for="r in entries" :key="r.id" @click="inspect(r)">
      <span>#{{r.id}} v{{r.version}} · {{r.platform}} · {{r.stamp.slice(0,16).replace('T',' ')}}</span>
      <strong>{{r.raw_topic&&r.raw_topic!==r.topic?r.raw_topic+' → ':''}}{{r.topic||'未提取主题'}} · {{r.chars}} 字{{r.cross?' · 同文组 '+r.cross:''}}</strong>
    </button>
    <ElPagination v-if="rows.length>12" v-model:current-page="page" @current-change="loadPage" layout="prev,pager,next" :page-size="12" :total="rows.length"/>
  </div>
  <template v-else>
    <ElButton link type="primary" @click="selected=undefined;detail=undefined;seq++;busy=false;error=''">← 返回证据列表</ElButton>
    <div v-if="error" class="meta">{{error}}</div>
    <div v-else-if="busy" class="meta">正在复核来源…</div>
    <template v-else-if="detail">
      <div class="meta">
        <b>#{{selected.id}} v{{selected.version}} · {{selected.platform}} · 账号 #{{selected.account_id}}</b><br>
        {{selected.stamp.replace('T',' ')}}<br>语义任务 #{{selected.job_id}} · 审核版本 {{selected.revision}}<br>
        主题 · {{detail.topic||'未提取'}} {{detail.source?'（'+detail.source.kind+'）':''}}
        <ElButton v-if="detail.source?.run" link type="primary" @click="media">定位媒体证据</ElButton>
      </div>
      <div class="raw">{{excerpt[0]}}<mark>{{excerpt[1]}}</mark>{{excerpt[2]}}</div>
      <div class="meta">导入序号 {{selected.position}} · 文件 SHA-256<br>{{selected.file_sha}}<br>{{selected.models}}</div>
    </template>
  </template>
</ElDrawer>
<EvidenceViewer ref="viewer"/>
</template>
<style scoped>
.sources button{display:grid;text-align:left;width:100%;padding:15px 0;border-bottom:1px solid var(--line);overflow-wrap:anywhere}
.sources span,.meta{font-size:13px;color:var(--muted)}
.meta{line-height:1.9;margin:20px 0;overflow-wrap:anywhere}
.raw{line-height:1.9;white-space:pre-wrap;overflow-wrap:anywhere}
mark{background:var(--tint);color:var(--accent)}
</style>
