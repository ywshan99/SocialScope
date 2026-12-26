<script setup lang="ts">
import {computed,ref,watch,onUnmounted} from 'vue'
import {ElButton,ElSelect,ElOption,ElInput,ElPagination,ElDialog,ElMessage,ElMessageBox,ElSwitch,ElInputNumber,ElDatePicker} from 'element-plus'
import {Search,Settings2,Layers,Network,RefreshCw} from 'lucide-vue-next'
import {request,type Account,type Subject} from './api'
import type {Config} from './ai'
import ReviewPanel from './ReviewPanel.vue'
import EvidenceViewer from './EvidenceViewer.vue'

interface Part {kind:string;text:string;offset:number;run?:number;evidence?:number;warning:boolean;sha:string}
interface Item {
  revision:number;hit?:Part;id:number;version:number;job_id:number;platform:string;published:string;device:string;review:string
  parts:Part[];claims:{kind:string;text:string;part:number;start:number}[];truncated:boolean;score?:number
}
interface Results {
  audit:{approved:number;rejected:number;pending:number;corrected:number}
  pending_chunks:number;approximate:boolean;duplicate_threshold:number;total:number;items:Item[];active:number;missing:number;failed:number;clusters:number;matches:number
  topics:[string,number][];pairs:{left:number;right:number;score:number;cross:boolean;reason:string}[]
  expires_at:string|null
}
interface Models {config:Config;providers:{name:string;version:string;ready:boolean}[]}
const props=defineProps<{subjects:Subject[];accounts:Account[]}>()
const owner=ref<number>(),platform=ref(''),dates=ref<string[]>(),query=ref(''),submitted=ref('')
const page=ref(1),busy=ref(false),error=ref(''),result=ref<Results>(),similar=ref<number>()
const models=ref<Models>(),settings=ref(false),viewer=ref<InstanceType<typeof EvidenceViewer>>()
const source=ref(''),mark=ref(''),prefix=ref(''),visible=ref(false),saving=ref(false)
const platforms=computed(()=>[...new Set(props.accounts.filter(a=>a.subject_id===owner.value).map(a=>a.platform))])
const ready=computed(()=>models.value?.config.enabled&&models.value.providers.every(p=>p.ready))
const labels:Record<string,string>={pending:'待审核',approved:'已通过',rejected:'已驳回'}
let seq=0
async function load(){
  const token=++seq
  busy.value=true
  error.value=''
  try{
    const m=await request<Models>('semantic/models')
    if(token!==seq)return
    if(!settings.value)models.value=m
    const data=owner.value?await request<Results>('semantic/search','POST',{
      subject_id:owner.value,platform:platform.value,query:submitted.value,page:page.value,
      start:dates.value?.[0]||'',end:dates.value?.[1]||'',similar:similar.value
    }):undefined
    if(token===seq){
      result.value=data
      if(data&&page.value>1&&!data.items.length){page.value=1;void load()}
    }
  }catch(e){if(token===seq){error.value=(e as Error).message;result.value=undefined}}
  finally{if(token===seq)busy.value=false}
}
defineExpose({load})
function search(id?:number){
  similar.value=id
  if(id)query.value=''
  submitted.value=query.value.trim()
  page.value=1
  result.value=undefined
  visible.value=false
  void load()
}
watch(()=>props.subjects.map(s=>s.id),ids=>{
  if(!ids.includes(owner.value||0))owner.value=ids[0]
},{immediate:true})
watch(owner,()=>{
  platform.value='';dates.value=undefined;query.value='';search()
},{immediate:true})
const timer=setInterval(()=>{
  if(result.value?.expires_at&&Date.parse(result.value.expires_at)<=Date.now()){
    result.value=undefined;visible.value=false;void load()
  }else if(result.value?.active&&!busy.value)void load()
},1500)
onUnmounted(()=>{clearInterval(timer);seq++})
async function act(path:string,method:string,body?:object){
  saving.value=true
  try{
    const data=await request<{ids?:number[]}>('semantic/'+path,method,body)
    if(path==='jobs')ElMessage.success('新增 '+data.ids?.length+' 项任务，进度见任务中心')
    if(path==='models')settings.value=false
    await load()
  }catch(e){ElMessage.error((e as Error).message)}
  finally{saving.value=false}
}
function scrollMark(){document.querySelector('.original mark')?.scrollIntoView({block:'center'})}
async function remove(row:Item){
  try{await ElMessageBox.confirm('清除这条内容的向量、分析任务及审核历史？原始内容和媒体将保留。','清除索引')}catch{return}
  await act(row.id+'/'+row.job_id,'DELETE')
}
async function locate(row:Item,i:number,start=0,word=''){
  const part=i<0?row.hit:row.parts[i]
  if(!part)return
  if(part.run)return viewer.value?.open(part.run,false,part.evidence)
  const current=seq
  try{
    const data=await request<{revision:{title:string;text:string}}>('contents/'+row.id+'?version='+row.version)
    if(seq!==current)return
    source.value=data.revision.title+'\n\n'+data.revision.text
    const offset=Array.from(source.value).slice(0,part.offset+start+(part.kind==='正文'?Array.from(data.revision.title).length+2:0)).join('').length
    mark.value=word||part.text
    prefix.value=source.value.slice(0,offset)
    source.value=source.value.slice(offset+mark.value.length)
    visible.value=true
  }catch(e){ElMessage.error((e as Error).message)}
}
</script>
<template>
<div class="semantic">
  <section class="box controls">
    <div class="line">
      <ElSelect v-model="owner" placeholder="选择分析对象" style="width:180px" filterable>
        <ElOption v-for="s in subjects" :key="s.id" :label="s.name" :value="s.id"/>
      </ElSelect>
      <ElSelect v-model="platform" placeholder="全部平台" clearable style="width:145px" @change="search()">
        <ElOption v-for="p in platforms" :key="p" :label="p" :value="p"/>
      </ElSelect>
      <ElDatePicker v-model="dates" type="daterange" value-format="YYYY-MM-DD" start-placeholder="发布起日" end-placeholder="发布止日" style="max-width:270px" @change="search()"/>
      <ElButton class="push" :disabled="!models" @click="settings=true"><Settings2 :size="16"/>模型设置</ElButton>
      <ElButton type="primary" :disabled="!ready||!owner||saving" @click="act('jobs','POST',{subject_id:owner})">增量分析</ElButton>
    </div>
    <div class="line">
      <ElInput v-model="query" class="grow" maxlength="200" clearable placeholder="输入一句话，按分块与全文综合排序" @keyup.enter="search()" @clear="search()"/>
      <ElButton :disabled="!owner||busy" @click="search()"><Search :size="16"/>搜索</ElButton>
      <ElButton @click="load" :loading="busy" aria-label="刷新结果"><RefreshCw v-if="!busy" :size="15"/></ElButton>
    </div>
    <div class="hint" v-if="models&&!ready">模型未启用或权重缺失。请检查模型设置，必要时运行 python backend/install_semantic.py。</div>
    <div v-if="result?.pending_chunks" class="hint">有 {{result.pending_chunks}} 条旧索引需要补建分块，点击增量分析即可保留原审核状态并升级。</div>
    <div v-if="result" class="hint">当前对象 · 队列中 {{result.active}} · 未索引 {{result.missing}}（含授权或归属不符） · 失败 {{result.failed}}　每次最多提交 200 条</div>
  </section>
  <section v-if="error" class="box empty">{{error}}　<button @click="similar=undefined;load()">重试</button></section>
  <section v-else-if="!owner" class="box empty">请先登记分析对象并导入已授权内容</section>
  <template v-else-if="result">
    <div v-if="result.audit&&result.total" class="audit box">
      <b>当前范围审核</b><span>待审核 {{result.audit.pending}}</span>
      <span>已通过 {{result.audit.approved}}</span><span>已驳回 {{result.audit.rejected}}</span>
      <span>曾纠错 {{result.audit.corrected}} 条</span>
      <span class="push">审核覆盖 {{Math.round(100*(result.audit.approved+result.audit.rejected)/(result.audit.approved+result.audit.rejected+result.audit.pending))}}%</span>
    </div>
    <div class="panels">
      <section class="box">
        <h3><Layers :size="18"/>主题分布 <em>排除已驳回</em></h3>
        <div v-for="[word,n] in result.topics" :key="word" class="bar">
          <span>{{word}}</span><div><i :style="{width:100*n/result.topics[0][1]+'%'}"/></div>{{n}}
        </div>
        <div v-if="!result.topics.length" class="empty">暂无可核查主题</div>
      </section>
      <section class="box">
        <h3><Network :size="18"/>相似分组 <em>{{result.clusters}} 组 · {{result.matches}} 对</em></h3>
        <div class="matches">
          <div v-for="pair in result.pairs" :key="pair.right" class="line">
            <button @click="search(pair.left)">#{{pair.left}}</button>与
            <button @click="search(pair.right)">#{{pair.right}}</button>
            <span>{{pair.cross?'跨平台':''}}{{pair.reason}}</span>
            <b class="push">{{pair.score.toFixed(3)}}</b>
          </div>
          <div v-if="!result.matches" class="empty">暂无相似发布线索</div>
        </div>
        <div v-if="result.matches" class="hint">{{result.approximate?'近似分组 · ':''}}疑似重复阈值 {{result.duplicate_threshold}} · 显示前 50 对，点击编号查找相似内容。</div>
      </section>
    </div>
    <section class="box">
      <h3>{{similar?'与 #'+similar+' 相似的内容':'分析结果'}} <em>{{result.total}} 条</em>
        <button v-if="similar||submitted" @click="query='';search()">清除检索</button>
      </h3>
      <div v-if="!result.items.length" class="empty">{{result.active?'后台正在处理，请稍候':'暂无结果。请检查筛选条件，或在导入及媒体识别后点击增量分析。'}}</div>
      <article v-for="r in result.items" :key="r.job_id">
        <div class="line meta">
          <b>{{r.platform}} · #{{r.id}} v{{r.version}}</b>{{r.published.slice(0,10)}} · {{r.device}} · {{labels[r.review]}}
          <span v-if="r.truncated">媒体或摘要采样</span><strong v-if="r.parts.some(p=>p.warning)">含疑似指令</strong>
          <b class="push" v-if="r.score!=null">{{submitted?'综合分':'相似度'}} {{r.score.toFixed(3)}}</b>
        </div>
        <div v-if="r.hit" class="quote hit"><button @click="locate(r,-1)">命中段 ↗</button>{{r.hit.text}}</div>
        <div v-for="(c,ci) in r.claims.filter(x=>x.kind==='摘要')" :key="ci" class="quote">
          <button @click="locate(r,c.part)">{{r.parts[c.part].kind}} ↗</button>{{c.text}}
        </div>
        <div class="line">
          <button class="chip" v-for="(c,ci) in r.claims.filter(x=>x.kind!=='摘要')" :key="ci" @click="locate(r,c.part,c.start,c.text)">{{c.kind}} · {{c.text}}</button>
        </div>
        <details><summary>核对 {{r.parts.length}} 条输入证据</summary>
          <div v-for="(p,i) in r.parts" :key="i" class="quote">
            <button @click="locate(r,i)">{{p.kind}} {{p.evidence?'#'+p.evidence:'+'+p.offset}}</button>{{p.text}}
          </div>
        </details>
        <div class="line actions">
          <button @click="search(r.id)">查找相似</button>
          <ReviewPanel :row="r" @changed="load"/>
          <button @click="remove(r)">清除索引</button>
          <span class="push">整条审核</span>
          <ElButton size="small" v-for="(label,k) in labels" :key="k" :disabled="saving||k===r.review" @click="act(r.id+'/review','PUT',{job_id:r.job_id,revision:r.revision,status:k})">{{label}}</ElButton>
        </div>
      </article>
      <ElPagination v-if="result.total>12" v-model:current-page="page" :total="result.total" :page-size="12" layout="prev,pager,next" @current-change="load"/>
    </section>
  </template>
  <ElDialog v-model="settings" title="本地语义模型" width="min(520px,92vw)" @closed="load">
    <template v-if="models">
      <div v-for="m in models.providers" :key="m.name" class="line">{{m.name}} · {{m.ready?'已就绪':'缺少权重'}}</div>
      <div class="line">启用推理 <ElSwitch v-model="models.config.enabled"/></div>
      <div class="line">语言模型设备 <ElSelect v-model="models.config.device" style="width:135px"><ElOption v-for="d in ['auto','cpu','cuda']" :key="d" :value="d" :label="d==='auto'?'自动':d.toUpperCase()"/></ElSelect></div>
      <div class="line">空闲显存下限（MiB）<ElInputNumber v-model="models.config.min_free_mb" :min="512" :max="65536" :step="256"/></div>
      <div class="hint">向量模型使用 CPU，语言模型空闲 45 秒后释放。停用后仍可查阅已生成的结果。</div>
      <ElButton type="primary" :loading="saving" @click="act('models','PUT',models.config)">保存配置</ElButton>
    </template>
  </ElDialog>
  <ElDialog v-model="visible" title="原始版本" @opened="scrollMark" @closed="source='';prefix='';mark=''"><div class="original">{{prefix}}<mark>{{mark}}</mark>{{source}}</div></ElDialog>
  <EvidenceViewer ref="viewer"/>
</div>
</template>
<style scoped>
.semantic{display:grid;gap:18px;min-width:0}
.box{min-width:0;padding:0 22px 18px}
.controls{padding-top:18px}
.audit{padding:15px 22px;display:flex;align-items:center;gap:18px;flex-wrap:wrap;font-size:13px;color:var(--muted)}
.audit b{color:var(--text)}
.audit .push{color:var(--accent);font-weight:600}
.line,.quote,.bar{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.line+.line,.hint,.actions{margin-top:14px}
.push{margin-left:auto}
.grow{flex:1;min-width:150px}
.hint,.meta,.actions,details,.matches{font-size:13px;color:var(--muted)}
.panels{display:grid;grid-template-columns:1fr 1.25fr;gap:18px}
h3{padding:0;height:62px}
.matches{max-height:176px;overflow:auto}
.empty{text-align:center;color:var(--muted);padding:32px 10px}
.bar{display:grid;grid-template-columns:110px 1fr 26px;line-height:27px;font-size:13px}
.bar span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.bar div,.bar i{height:7px;background:var(--tint);border-radius:6px}
.bar i{display:block;background:var(--accent)}
article{border-top:1px solid var(--line);padding:20px 0;overflow-wrap:anywhere}
.meta b{color:var(--text)}
strong{color:var(--el-color-warning)}
.hit{background:var(--soft);border-left:3px solid var(--accent);padding:12px}
.quote{display:grid;grid-template-columns:105px 1fr;margin:12px 0;line-height:1.75;align-items:start}
button:not(.el-button){color:var(--accent);font-size:13px}
.chip{background:var(--tint);padding:4px 10px;border-radius:6px}
details{margin-top:14px}
summary{cursor:pointer}
mark{background:var(--tint);color:var(--accent);font-weight:bold}
.original{white-space:pre-wrap;overflow-wrap:anywhere;max-height:55vh;overflow:auto}
.line :deep(.el-button span){gap:6px}
.el-button+.el-button{margin-left:0}
@media(max-width:1050px){.panels{grid-template-columns:1fr}}
</style>
