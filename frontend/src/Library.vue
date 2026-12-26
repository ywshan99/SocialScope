<script setup lang="ts">
import { ref, computed, watch, onUnmounted } from 'vue'
import { ElButton, ElDrawer, ElInput, ElMessageBox, ElMessage, ElPagination, ElSelect, ElOption } from 'element-plus'
import { Search, Files, X, ChevronLeft, ChevronRight } from 'lucide-vue-next'
import { request, type Subject, type Account } from './api'
import { date, type Summary, type Detail } from './content'
import GrantDialog from './GrantDialog.vue'
import ImportDialog from './ImportDialog.vue'

const props=defineProps<{subjects:Subject[];accounts:Account[];online:boolean}>()
const emit=defineEmits<{setup:[];related:[row:Summary]}>()
const grant=ref<InstanceType<typeof GrantDialog>>()
const checked=ref<number[]>([])
const clock=ref(Date.now())
const isExpired=(r:Summary)=>r.expired||!!r.expires_at&&Date.parse(r.expires_at)<=clock.value
const tick=setInterval(()=>{
  clock.value=Date.now()
  if(showing.value&&rows.value.some(r=>r.id===selected.value&&isExpired(r)))showing.value=false
},1000)
onUnmounted(()=>clearInterval(tick))
const importer=ref<InstanceType<typeof ImportDialog>>()
const subject=ref<number>(), account=ref<number>(), query=ref(''), page=ref(1)
const total=ref(0), rows=ref<Summary[]>([]), notice=ref(''), failed=ref(false), loading=ref(true)
const showing=ref(false), detail=ref<Detail>(), selected=ref(0)
const revision=computed(()=>detail.value?.revision)
const choices=computed(()=>props.accounts.filter(a=>!subject.value||a.subject_id===subject.value))
let sequence=0, detailSeq=0, timer:number
async function load(){
  const seq=++sequence
  const params=new URLSearchParams({page:String(page.value),q:query.value})
  if(account.value)params.set('account_id',String(account.value))
  if(subject.value)params.set('subject_id',String(subject.value))
  loading.value=true
  try{
    const data=await request<{items:Summary[];total:number}>('contents?'+params)
    if(seq!==sequence)return
    total.value=data.total
    if(!data.items.length&&page.value>1){page.value=Math.max(1,Math.ceil(data.total/20));return}
    rows.value=data.items
    checked.value=checked.value.filter(id=>rows.value.some(row=>row.id===id))
    failed.value=false
  }catch{if(seq===sequence)failed.value=true}
  finally{if(seq===sequence)loading.value=false}
}
watch(()=>props.accounts,()=>{
  if(!props.subjects.some(s=>s.id===subject.value))subject.value=undefined
  if(!choices.value.some(a=>a.id===account.value))account.value=undefined
  load()
},{immediate:true})
watch([query,subject,account],()=>{
  ++sequence
  clearTimeout(timer)
  page.value=1
  timer=window.setTimeout(load,220)
})
watch(page,load)
onUnmounted(()=>clearTimeout(timer))
function open(){
  notice.value=''
  importer.value?.open(account.value)
}
defineExpose({open})
function done(message:string){
  notice.value=message
  query.value=''
  subject.value=account.value=undefined
  page.value=1
  load()
}
async function inspect(id:number,version?:number){
  const seq=++detailSeq
  try{
    const data=await request<Detail>('contents/'+id+(version?'?version='+version:''))
    if(seq!==detailSeq)return
    selected.value=id
    detail.value=data
    showing.value=true
  }catch(e){ElMessage.error((e as Error).message);load()}
}
async function removeBatch(){
  const ids=[...checked.value]
  try{
    await ElMessageBox.confirm('删除所选 '+ids.length+' 条内容的全部版本、来源及关联媒体、AI 证据及引用？此操作无法撤销。','批量删除',{type:'warning',confirmButtonText:'删除',cancelButtonText:'取消'})
  }catch{return}
  try{
    await request('contents/batch-delete','POST',{ids})
    checked.value=[]
    notice.value=''
    ElMessage.success('内容与关联媒体已清理')
    await load()
  }catch(e){ElMessage.error((e as Error).message)}
}
async function remove(row:Summary){
  try{
    await ElMessageBox.confirm('将删除内容「'+row.external_id+'」的全部版本、来源记录和关联媒体。此操作无法撤销。','删除原始内容',
      {type:'warning',confirmButtonText:'删除',cancelButtonText:'取消'})
  }catch{return}
  try{
    await request('contents/'+row.id,'DELETE')
    notice.value=''
    if(selected.value===row.id){showing.value=false;detail.value=undefined}
    ElMessage.success('内容及历史版本已删除')
    await load()
  }catch(e){ElMessage.error((e as Error).message)}
}
</script>
<template>
<div v-if="notice" class="notice" role="status">{{notice}}<button title="关闭提示" @click="notice=''"><X :size="16"/></button></div>
<section class="box library">
  <h3>内容列表 <em>{{total}}</em></h3>
  <div class="filters">
    <ElInput v-model="query" maxlength="120" clearable :prefix-icon="Search" placeholder="搜索标题、正文或内容 ID"/>
    <ElSelect v-model="subject" clearable filterable placeholder="全部分析对象" @change="account=undefined">
      <ElOption v-for="s in subjects" :key="s.id" :label="s.name+' #'+s.id" :value="s.id"/>
    </ElSelect>
    <ElSelect v-model="account" clearable filterable placeholder="全部平台账号">
      <ElOption v-for="a in choices" :key="a.id" :label="a.platform+' · '+a.handle" :value="a.id"/>
    </ElSelect>
  </div>
  <div v-if="failed" class="empty"><b>内容加载失败</b><button @click="load">重试</button></div>
  <div v-else-if="!rows.length" class="empty">
    <div class="portrait"><Files :size="30"/></div>
    <b>{{loading?'正在加载':query||subject||account?'没有匹配的内容':'内容库为空'}}</b>
    <p v-if="!accounts.length">请先创建分析对象并关联平台账号</p>
    <p v-else>可导入已获授权的 JSON 或 CSV 文件</p>
    <button v-if="online&&!loading" @click="accounts.length?open():emit('setup')">{{accounts.length?'导入内容':'管理平台账号'}}</button>
  </div>
  <template v-else>
    <div class="batch"><label><input type="checkbox" :checked="checked.length===rows.length" @change="checked=checked.length===rows.length?[]:rows.map(r=>r.id)"/> 本页全选</label><span>已选 {{checked.length}}</span><button :disabled="!checked.length" @click="grant?.open(checked)">管理授权</button><button :disabled="!checked.length" class="danger" @click="removeBatch">批量删除</button></div>
    <div class="scroll">
    <table>
      <thead><tr><th>内容</th><th>对象 / 平台账号</th><th>最近导入</th><th>操作</th></tr></thead>
      <tbody><tr v-for="r in rows" :key="r.id">
        <td><b><input v-model="checked" type="checkbox" :value="r.id" :aria-label="'选择 '+r.external_id"/> {{isExpired(r)?r.external_id:r.title||r.external_id}}</b><em :class="{danger:isExpired(r)}">{{isExpired(r)?'授权已到期':r.preview}}</em></td>
        <td>{{r.subject}}<em>{{r.platform}} · {{r.handle}}</em></td>
        <td>{{date(r.updated_at)}}<em>版本 {{r.version}}</em><em v-if="r.expires_at">{{date(r.expires_at)}} 到期</em></td>
        <td><button :disabled="isExpired(r)" @click="inspect(r.id)">详情</button><button @click="emit('related',r)">媒体</button><button class="danger" @click="remove(r)">删除</button></td>
      </tr></tbody>
    </table>
    </div>
    <ElPagination v-model:current-page="page" :total="total" :page-size="20" layout="prev, pager, next" :pager-count="5"/>
  </template>
</section>
<GrantDialog ref="grant" kind="contents" @done="load"/>
<ImportDialog ref="importer" :accounts="accounts" :subjects="subjects" @done="done"/>
<ElDrawer v-model="showing" title="内容详情" size="min(560px,96vw)" @close="detailSeq++">
  <article v-if="revision&&detail">
    <div class="versions">
      <ElButton title="上一版本" :disabled="revision.version<=1" @click="inspect(selected,revision.version-1)"><ChevronLeft :size="16"/></ElButton>
      版本 {{revision.version}} / {{detail.latest}}
      <ElButton title="下一版本" :disabled="revision.version>=detail.latest" @click="inspect(selected,revision.version+1)"><ChevronRight :size="16"/></ElButton>
    </div>
    <h2>{{revision.title||detail.external_id}}</h2>
    <div class="text">{{revision.text}}</div>
    <h2>来源追溯</h2>
    <dl>
      <dt>内容 ID</dt><dd>{{detail.external_id}}</dd>
      <dt>导入时对象</dt><dd>{{revision.owner_name}} #{{revision.owner_id}}</dd>
      <dt>导入时账号</dt><dd>{{revision.platform}} · {{revision.handle}}</dd>
      <dt>原始地址</dt><dd>{{revision.source_url||'未提供'}}</dd>
      <dt>发布时间</dt><dd>{{date(revision.published_at)}}</dd>
      <dt>修改时间</dt><dd>{{date(revision.modified_at)}}</dd>
      <dt>授权声明</dt><dd>{{revision.authorization==='own'?'本人创作':'已获授权'}}</dd>
      <dt>导入时间</dt><dd>{{date(revision.imported_at)}}</dd>
      <dt>来源文件</dt><dd>{{revision.filename}} · 第 {{revision.position}} 条</dd>
      <template v-if="revision.field_map">
        <dt>导入字段映射</dt>
        <dd><div v-for="(name,key) in revision.field_map" :key="key">{{name}} → {{key}}</div></dd>
      </template>
      <dt>SHA-256</dt><dd><code>{{revision.file_sha256}}</code></dd>
    </dl>
  </article>
</ElDrawer>
</template>
<style scoped>
.batch{display:flex;gap:16px;align-items:center;padding:0 24px 18px;color:var(--muted);font-size:13px;flex-wrap:wrap}
.batch span{margin-right:auto}
input[type=checkbox]{accent-color:var(--accent)}
button:disabled{opacity:.45;cursor:default}
.filters,.notice,.versions{display:flex;align-items:center;gap:12px}
.filters{padding:0 24px 22px}
.filters .el-select{max-width:220px}
.notice{background:var(--tint);color:var(--accent);justify-content:space-between;margin-bottom:14px;padding:14px 20px;border-radius:10px}
.library td{padding-block:16px;min-width:120px}
.library td:first-child{width:42%;min-width:220px}
td em,td b{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;line-height:1.6}
.el-pagination{padding:16px;justify-content:flex-end}
article{overflow-wrap:anywhere;line-height:1.75;color:var(--text)}
h2{font-size:17px;margin:22px 0 12px}
.text{white-space:pre-wrap;padding:16px;background:var(--soft);border-radius:8px}
dl{display:grid;grid-template-columns:92px 1fr;row-gap:12px}
dt{color:var(--muted)}
dd{margin:0}
.library button{color:var(--accent)}
.library .danger{color:#e35660}
@media(max-width:700px){.filters{flex-wrap:wrap}.filters .el-select{max-width:100%}}
</style>


