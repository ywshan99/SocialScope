<script setup lang="ts">
import {computed,ref,onUnmounted} from 'vue'
import {ElSelectV2,ElButton,ElMessage,ElMessageBox} from 'element-plus'
import type {Report,Publication,Anchor,Locator} from './trends'
import {request} from './api'
const props=defineProps<{report:Report}>()
const emit=defineEmits<{refresh:[];evidence:[row:Publication]}>()
const from=ref<number>(),to=ref<number>(),busy=ref(false)
const detail=ref(''),focus=ref<number>()
interface Pair {source:number;target:number;score:number;source_count:number;target_count:number}
const suggestions=ref<{pairs:Pair[];model:string;total:number;compared:number;page:number;pages:number;focus_job:number|null}>()
const loading=ref(false),failure=ref(''),expand=ref(false)
const shown=computed(()=>suggestions.value?.pairs.filter(p=>expand.value||p.score>=0.75)||[])
const anchors=computed(()=>new Map(options.value.map(o=>[o.value,o.r])))
async function recommend(page=1){
  loading.value=true;failure.value='';suggestions.value=undefined;expand.value=false
  try{
    const {scope,token}=props.report
    suggestions.value=await request<NonNullable<typeof suggestions.value>>('trends/suggestions','POST',{scope,token,page,focus_job:focus.value||null})
  }catch(e){failure.value=(e as Error).message}
  finally{loading.value=false}
}
function choose(p:Pair){
  from.value=p.source;to.value=p.target
  detail.value='已填入原词及保留主题。请核对两侧证据后再保存。'
}
function check(job:number){
  const row=anchors.value.get(job)
  if(row)emit('evidence',row)
}
let active=true
onUnmounted(()=>{active=false})
const options=computed(()=>{
  const words=new Map<string,Publication>()
  for(const rows of [props.report.records,props.report.previous?.records||[]]){
    for(const r of rows)if(r.raw_topic&&!words.has(r.raw_topic))words.set(r.raw_topic,r)
  }
  return Array.from(words,([name,r])=>({label:name+' · #'+r.id,value:r.job_id,r}))
})
const focusOptions=computed(()=>{
  const excluded=new Set(props.report.aliases.flatMap(r=>[r.original.name,r.canonical.name]))
  const counts=new Map<string,number>()
  for(const rows of [props.report.records,props.report.previous?.records||[]]){
    for(const r of rows)if(r.raw_topic)counts.set(r.raw_topic,(counts.get(r.raw_topic)||0)+1)
  }
  return options.value.filter(o=>!excluded.has(o.r.raw_topic!)).map(o=>{
    const name=o.r.raw_topic!,count=counts.get(name)!
    return {value:o.value,label:name+' · '+count+' 条',count}
  }).sort((a,b)=>a.count-b.count)
})
function resetFocus(){
  suggestions.value=undefined;failure.value='';detail.value=''
}
async function inspect(a:Anchor){
  detail.value=''
  try{
    const {topic,source}=await request<{topic:string|null;source:Locator|null}>('trends/source/'+a.id,'POST',{
      subject_id:props.report.scope.subject_id,version:a.version,job_id:a.job_id,revision:a.revision})
    detail.value='#'+a.id+' · '+a.platform+' · '+topic+' · '+source?.kind+' 偏移 '+source?.offset+(source?.run?' · 任务 #'+source.run+' 证据 #'+source.evidence:'')
  }catch(e){ElMessage.error((e as Error).message);emit('refresh')}
}
async function change(id?:number){
  const subject_id=props.report.scope.subject_id
  const a=options.value.find(o=>o.value===from.value)?.r
  const b=options.value.find(o=>o.value===to.value)?.r
  if(!id&&(!a||!b))return
  try{
    await ElMessageBox.confirm(id?'恢复原词统计？':'将「'+a?.raw_topic+'」归入「'+b?.raw_topic+'」，对该对象所有平台及日期生效，保留原始结论。','主题归并',
      {confirmButtonText:id?'确认撤销':'确认归并',cancelButtonText:'取消'})
  }catch{return}
  if(!active)return
  busy.value=true
  try{
    if(id)await request('trends/aliases/'+id+'/remove','POST',{subject_id})
    else await request('trends/aliases','POST',{subject_id,source_job:a!.job_id,target_job:b!.job_id,
      source_revision:a!.revision,target_revision:b!.revision})
    ElMessage.success(id?'已撤销归并':'已保存归并规则')
  }catch(e){ElMessage.error((e as Error).message)}
  finally{busy.value=false;emit('refresh')}
}
</script>
<template>
<div class="aliases">
  <div class="line">
    <ElSelectV2 v-model="focus" filterable clearable class="focus-word" aria-label="指定原词" :disabled="loading"
      :options="focusOptions" placeholder="指定原词 · 低频优先（可选）" style="width:250px" @change="resetFocus"/>
    <ElButton :loading="loading" :disabled="options.length<2" @click="recommend()">{{focus?'查找相似主题':'推荐归并候选'}}</ElButton>
    <span>本地向量模型 · 仅比较主题原词，相似度不代表同义概率。</span>
  </div>
  <p v-if="focus">指定词固定为待归并原词，其他主题按频次分批比较，每批最多 512 个。</p>
  <p v-if="failure" role="alert">{{failure}}，请刷新报告或重试。</p>
  <section v-if="suggestions" class="suggest">
    <div class="line">
      <b>相似主题</b>
      <span :title="suggestions.model">{{suggestions.focus_job?'本批比较':'按频次比较'}} {{suggestions.compared}} / {{suggestions.total}} 个原词 · 最多 12 对</span>
      <button v-if="suggestions.pairs.some(p=>p.score<0.75)" @click="expand=!expand">{{expand?'仅看 ≥ 0.75':'显示较低相似度'}}</button>
    </div>
    <div class="line" v-if="suggestions.pages>1">
      <ElButton size="small" :disabled="suggestions.page===1" @click="recommend(suggestions.page-1)">上一批</ElButton>
      第 {{suggestions.page}} / {{suggestions.pages}} 批 · 分数在本批内排序
      <ElButton size="small" :disabled="suggestions.page===suggestions.pages" @click="recommend(suggestions.page+1)">下一批</ElButton>
    </div>
    <p v-if="!shown.length">当前没有符合条件的候选，可手动选择。</p>
    <div v-for="pair in shown" :key="pair.source+'-'+pair.target" class="pair">
      <strong>{{pair.score.toFixed(3)}}</strong>
      <button @click="check(pair.source)">{{anchors.get(pair.source)?.raw_topic}} · {{pair.source_count}} 条 ↗</button>
      <span>→</span>
      <button @click="check(pair.target)">{{anchors.get(pair.target)?.raw_topic}} · {{pair.target_count}} 条 ↗</button>
      <ElButton size="small" @click="choose(pair)">填入</ElButton>
    </div>
    <p>默认展示相似度 ≥ 0.75 的词对。点击主题核对代表发布。填入仅修改下方选项，保存并确认才会生效。</p>
  </section>
  <p>从两期可见的已审核原词中选择。编号为代表发布，任一代表失效后停止应用规则。</p>
  <div class="line">
    <ElSelectV2 filterable v-model="from" :options="options" placeholder="待归并原词" style="width:200px"/>
    <span>归入</span>
    <ElSelectV2 filterable v-model="to" :options="options" placeholder="保留主题" style="width:200px"/>
    <ElButton type="primary" :disabled="!from||!to||from===to" :loading="busy" @click="change()">保存归并</ElButton>
  </div>
  <div v-for="r in report.aliases" :key="r.id" class="line">
    <button @click="inspect(r.original)">{{r.original.name}} #{{r.original.id}}</button> →
    <button @click="inspect(r.canonical)">{{r.canonical.name}} #{{r.canonical.id}}</button>
    <ElButton link type="primary" :disabled="busy" @click="change(r.id)">撤销</ElButton>
  </div>
  <p v-if="detail">{{detail}}</p>
</div>
</template>
<style scoped>
.aliases{font-size:13px;padding:10px 0 0;color:var(--muted)}
.line{display:flex;align-items:center;flex-wrap:wrap;gap:10px;margin-top:10px}
button{color:var(--accent);overflow-wrap:anywhere}
.suggest{padding:6px 15px;background:var(--soft);margin-top:12px;border-radius:10px}
.pair{display:grid;grid-template-columns:64px 1fr 22px 1fr 60px;gap:10px;align-items:center;border-bottom:1px solid var(--line);padding:10px 0}
.pair strong{color:var(--text);font-variant-numeric:tabular-nums}
.pair button{text-align:left}
@media(max-width:650px){.pair{grid-template-columns:1fr 16px 1fr;gap:6px}.pair strong{grid-column:1/-1}.pair :deep(.el-button){grid-column:1/-1}}
</style>
