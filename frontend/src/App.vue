<script setup lang="ts">
import { defineAsyncComponent, nextTick, computed, ref, watchEffect, onMounted, onUnmounted } from 'vue'
import { ElButton, ElInput, ElMessageBox, ElMessage, ElConfigProvider } from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import { ChartNoAxesCombined, LayoutDashboard, ScanText, ListChecks, Images, Files, Users, AtSign, Layers, Plus, Moon, Sun, RefreshCw, PanelLeft, Database, ChevronRight, ArrowRight, Search, UserRoundPlus, CalendarDays, Link2, UserRound } from 'lucide-vue-next'
import Distribution from './Distribution.vue'
import Editor from './Editor.vue'
import Library from './Library.vue'
import Jobs from './Jobs.vue'
const Trends=defineAsyncComponent(()=>import('./Trends.vue'))
const trends=ref<InstanceType<typeof Trends>>()
const Semantic=defineAsyncComponent(()=>import('./Semantic.vue'))
const semantic=ref<InstanceType<typeof Semantic>>()
import Analysis from './Analysis.vue'
const analysis=ref<InstanceType<typeof Analysis>>()
const jobs=ref<InstanceType<typeof Jobs>>()
import MediaLibrary from './MediaLibrary.vue'
const media=ref<InstanceType<typeof MediaLibrary>>()
const library=ref<InstanceType<typeof Library>>()
import { request, type Subject, type Account } from './api'

const pages=['工作台','分析对象','平台账号','内容库','媒体库','任务中心','本地分析','语义分析','趋势分析']
const icons=[LayoutDashboard, Users, AtSign, Files, Images, ListChecks, ScanText, Layers, ChartNoAxesCombined]
const page=ref(0), owner=ref(0), search=ref(''), collapsed=ref(false)
const dark=ref(localStorage.theme==='dark')
watchEffect(()=>{
  document.documentElement.classList.toggle('dark',dark.value)
  localStorage.theme=dark.value?'dark':'light'
})
const subjects=ref<Subject[]>([]), accounts=ref<Account[]>([])
const online=ref<boolean>(), loading=ref(false)
const editor=ref<InstanceType<typeof Editor>>()
const today=new Date().toLocaleDateString('zh-CN',{year:'numeric',month:'long',day:'numeric',weekday:'long'})
const metrics=computed(()=>[
  {name:'分析对象',value:subjects.value.length,icon:Users,unit:'个'},
  {name:'平台账号',value:accounts.value.length,icon:AtSign,unit:'个'},
  {name:'覆盖平台',value:new Set(accounts.value.map(a=>a.platform)).size,icon:Layers,unit:'个'}
])
const subjectName=(id:number)=>subjects.value.find(s=>s.id===id)?.name||'—'
const linked=(id:number)=>accounts.value.filter(a=>a.subject_id===id)
const matches=(...values:string[])=>values.join(' ').toLowerCase().includes(search.value.trim().toLowerCase())
const rows=computed(()=>page.value===0?subjects.value.slice(0,5):subjects.value.filter(s=>matches(s.name,s.note)))
const filtered=computed(()=>accounts.value.filter(a=>(!owner.value||owner.value===a.subject_id)&&matches(a.handle,a.platform,a.nickname,subjectName(a.subject_id))))
const time=(iso:string)=>new Date(iso).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'})
function go(index:number,id=0){
  page.value=index
  void nextTick(scrollNav)
  search.value=''
  owner.value=id
}
function scrollNav(){
  if(window.innerWidth<=700)document.querySelector('aside button.active')?.scrollIntoView({block:'nearest',inline:'nearest'})
}
onMounted(()=>window.addEventListener('resize',scrollNav))
onUnmounted(()=>window.removeEventListener('resize',scrollNav))
let generation=0
async function reload(){
  trends.value?.load()
  semantic.value?.load()
  jobs.value?.load()
  analysis.value?.load()
  const current=++generation
  loading.value=true
  try{
    const [s,a]=await Promise.all([request<Subject[]>('subjects'),request<Account[]>('accounts')])
    if(current!==generation)return
    subjects.value=s
    accounts.value=a
    if(!s.some(item=>item.id===owner.value)) owner.value=0
    online.value=true
  }catch{if(current===generation)online.value=false}
  finally{if(current===generation)loading.value=false}
}
onMounted(reload)
const timer=setInterval(reload,60000)
onUnmounted(()=>clearInterval(timer))
async function remove(row:Account|Subject){
  const isSubject='name' in row
  try{
    await ElMessageBox.confirm(isSubject?'删除「'+row.name+'」及其全部关联账号、内容、历史版本、关联媒体及 AI 证据引用？此操作无法撤销。':'删除账号「'+row.handle+'」及其全部内容、历史版本、关联媒体及 AI 证据引用？此操作无法撤销。','确认删除',{type:'warning',confirmButtonText:'删除',cancelButtonText:'取消'})
  }catch{return}
  try{
    await request((isSubject?'subjects/':'accounts/')+row.id,'DELETE')
    ElMessage.success('已删除')
    await reload()
  }catch(e){ElMessage.error((e as Error).message)}
}
function add(){
  if(page.value===4){
    if(accounts.value.length)media.value?.open()
    else go(2)
    return
  }
  if(page.value===3){
    if(accounts.value.length)library.value?.open()
    else go(2)
    return
  }
  editor.value?.open(page.value===2&&!!subjects.value.length,undefined,owner.value||undefined)
}
</script>
<template>
<ElConfigProvider :locale="zhCn">
<div class="shell" :class="{collapsed}">
  <aside>
    <div class="brand"><svg width="34" height="34" viewBox="0 0 34 34"><rect width="34" height="34" rx="10" fill="#396bf7"/><path d="M9 20v4m8-10v10m8-16v16" stroke="white" stroke-width="4" stroke-linecap="round"/></svg><span>SocialScope</span></div>
    <small>工作空间</small>
    <button v-for="(name,i) in pages" :key="i" :class="{active:page===i}" :title="name" @click="go(i)"><component :is="icons[i]"/><span>{{name}}</span></button>
    <div class="local"><Database/><span>本地数据库<br><em>SQLite</em></span></div>
  </aside>
  <div class="body">
    <header>
      <button title="折叠导航" class="toggle" @click="collapsed=!collapsed"><PanelLeft/></button>
      <span class="breadcrumb">工作空间 <ChevronRight :size="14"/></span>{{pages[page]}}
      <div class="status" :class="{offline:online===false}"><i></i>{{online===undefined?'连接中':online?'服务正常':'连接失败'}}</div>
      <button title="刷新数据" @click="reload"><RefreshCw :class="{spin:loading}"/></button>
      <button title="切换主题" @click="dark=!dark"><Sun v-if="dark"/><Moon v-else/></button>
    </header>
    <main>
      <div class="title">
        <div><h1>{{pages[page]}}</h1>
          <p v-if="!page"><CalendarDays :size="15"/>{{today}}</p>
          <p v-else-if="page===8">按已审核内容比较发布节奏、主题变化与平台差异</p>
          <p v-else-if="page===7">检索手动关联账号的内容，核对主题与跨平台发布线索</p>
          <p v-else-if="page===6">管理模型、分析记录和原始证据引用</p>
          <p v-else-if="page===5">查看后台处理进度，检查数据完整性与存储占用</p>
          <p v-else-if="page===4">管理本地媒体、导入任务与授权期限</p>
          <p v-else-if="page===3">管理已授权的原始内容与历史版本</p>
          <p v-else>{{page===1?'管理创作者、机构及其关联账号':'管理手动登记的账号及其归属'}}</p>
        </div>
        <ElButton v-if="page===8" size="large" @click="go(7)">前往语义分析</ElButton>
        <ElButton v-else-if="page===7" size="large" @click="go(5)">查看任务</ElButton>
        <ElButton v-else-if="page>=5" type="primary" size="large" @click="go(4)">前往媒体库</ElButton>
        <ElButton v-else type="primary" size="large" :disabled="!online" @click="add"><Plus/>{{page===4?(accounts.length?'导入媒体':'管理平台账号'):page===3?(accounts.length?'导入内容':'管理平台账号'):page===2&&subjects.length?'添加平台账号':'新建分析对象'}}</ElButton>
      </div>
      <p v-if="online===false" class="error">本地服务连接失败，数据可能已过期。请检查后端后点击刷新。</p>
      <div v-if="!page" class="metrics">
        <section v-for="m in metrics" :key="m.name" class="box metric">
          <div class="tile"><component :is="m.icon"/></div>
          <div>{{m.name}}<div><strong>{{online===undefined?'—':m.value}}</strong>{{m.unit}}</div></div>
        </section>
      </div>
      <Trends v-if="page===8" ref="trends" :subjects="subjects" :accounts="accounts"/>
      <Semantic v-if="page===7" ref="semantic" :subjects="subjects" :accounts="accounts"/>
      <Analysis v-if="page===6" ref="analysis"/>
      <Jobs v-if="page===5" ref="jobs"/>
      <div v-show="page===4">
        <MediaLibrary @jobs="go(5)" ref="media" :accounts="accounts" :active="page===4"/>
      </div>
      <Library v-if="page===3" @related="row=>{go(4);media?.related(row)}" ref="library" :accounts="accounts" :subjects="subjects" :online="!!online" @setup="go(2)"/>
      <div v-else-if="page<3" :class="{dashboard:!page}">
        <section class="box list">
          <h3 v-if="!page">最近更新的对象<button @click="go(1)">查看全部 <ArrowRight :size="15"/></button></h3>
          <h3 v-else>{{page===1?'对象列表':'账号列表'}}<em>{{page===1?rows.length:filtered.length}}</em>
            <ElInput v-model="search" clearable :prefix-icon="Search" :placeholder="page===1?'搜索名称或备注':'搜索平台、账号或对象'"/>
          </h3>
          <button class="filter" v-if="owner" @click="owner=0">{{subjectName(owner)}} #{{owner}}　×</button>
          <div class="scroll">
          <table v-if="page!==2">
            <thead><tr><th>对象名称</th><th>关联账号</th><th>更新时间</th><th>操作</th></tr></thead>
            <tbody><tr v-for="s in rows" :key="s.id">
              <td><b>{{s.name}}</b><em v-if="page">#{{s.id}} {{s.note}}</em></td>
              <td><button @click="go(2,s.id)"><Link2 :size="15"/>{{linked(s.id).length}} 个</button></td>
              <td>{{time(s.updated_at)}}</td>
              <td><button @click="editor?.open(true,undefined,s.id)">关联</button><button @click="editor?.open(false,s)">编辑</button><button v-if="page" class="danger" @click="remove(s)">删除</button></td>
            </tr></tbody>
          </table>
          <table v-else>
            <thead><tr><th>平台</th><th>账号 ID / 昵称</th><th>关联对象</th><th>操作</th></tr></thead>
            <tbody><tr v-for="a in filtered" :key="a.id">
              <td>{{a.platform}}</td><td><b>{{a.handle}}</b><em>{{a.nickname}}</em></td>
              <td>{{subjectName(a.subject_id)}} #{{a.subject_id}}</td>
              <td><button @click="editor?.open(true,a)">编辑</button><button class="danger" @click="remove(a)">删除</button></td>
            </tr></tbody>
          </table>
          </div>
          <div v-if="page===2?!filtered.length:!rows.length" class="empty">
            <div class="portrait"><UserRound :size="34"/><span>+</span></div>
            <b>{{search?'没有匹配结果':!subjects.length?'还没有分析对象':'暂无关联账号'}}</b>
            <p>{{search?'请尝试其他关键词':!subjects.length?'新建分析对象，开始管理跨平台账号':'添加账号并选择所属的分析对象'}}</p>
            <button v-if="!search&&online" @click="add"><UserRoundPlus :size="16"/>{{subjects.length?'添加平台账号':'新建分析对象'}}</button>
          </div>
        </section>
        <Distribution v-if="!page" :accounts="accounts" :dark="dark"/>
      </div>
    </main>
  </div>
  <Editor ref="editor" :subjects="subjects" @saved="reload"/>
</div>
</ElConfigProvider>
</template>





