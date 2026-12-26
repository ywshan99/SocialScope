<script setup lang="ts">
import {ref,computed,watch} from 'vue'
import {ElDialog,ElButton,ElInput,ElOption,ElSelect,ElMessage} from 'element-plus'
import {request} from './api'

interface Claim {kind:string;text:string;part:number;start:number}
interface Row {id:number;job_id:number;revision:number;claims:Claim[];parts:{kind:string;text:string;offset:number}[]}
interface Event {id:number;time:string;index:number|null;previous:Claim|null;replacement:Claim|null;old_status:string;new_status:string}
const props=defineProps<{row:Row}>()
const emit=defineEmits<{changed:[]}>()
const labels:Record<string,string>={pending:'待审核',approved:'已通过',rejected:'已驳回'}
const editing=ref(false),history=ref(false),busy=ref(false),more=ref(false)
const events=ref<Event[]>([]),index=ref(0),part=ref(0),value=ref(''),failure=ref('')
const current=computed(()=>props.row.claims[index.value])
const source=computed(()=>props.row.parts[part.value])
const valid=computed(()=>value.value.trim()&&source.value?.text.includes(value.value.trim()))
watch(()=>props.row.revision,()=>{editing.value=false;history.value=false;events.value=[]})
function select(i:number){
  index.value=i
  part.value=current.value.part
  value.value=current.value.text
}
async function save(){
  busy.value=true
  const row=props.row
  try{
    await request('semantic/'+row.id+'/claims/'+index.value,'PUT',{
      job_id:row.job_id,revision:row.revision,part:part.value,text:value.value.trim()
    })
    editing.value=false
    ElMessage.success('纠错已保存，请重新审核')
    emit('changed')
  }catch(e){ElMessage.error((e as Error).message)}
  finally{busy.value=false}
}
async function show(append=false){
  if(!append)events.value=[]
  history.value=true;busy.value=true;failure.value=''
  const row=props.row
  try{
    const page=await request<Event[]>('semantic/'+row.id+'/history/'+row.job_id+
      (append?'?before='+events.value[events.value.length-1].id:''))
    events.value.push(...page)
    more.value=page.length===30
  }catch(e){failure.value=(e as Error).message}
  finally{busy.value=false}
}
</script>
<template>
  <button @click="select(0);editing=true">结论纠错</button>
  <button @click="show()">审核历史</button>
  <ElDialog v-model="editing" title="单条结论纠错" width="min(560px,94vw)" destroy-on-close>
    <label>要修正的结论</label>
    <ElSelect :model-value="index" @change="select">
      <ElOption v-for="(c,i) in row.claims" :key="i" :value="i" :label="c.kind+' · '+c.text.slice(0,40)"/>
    </ElSelect>
    <label>来源片段</label>
    <ElSelect v-model="part" filterable>
      <ElOption v-for="(p,i) in row.parts" :key="i" :value="i" :label="(i+1)+' · '+p.kind+' · '+p.text.slice(0,36)"/>
    </ElSelect>
    <div class="excerpt">{{source?.text}}</div>
    <label>从上方证据中摘录连续原文</label>
    <ElInput v-model="value" type="textarea" :rows="3" :maxlength="current?.kind==='摘要'?193:20" show-word-limit/>
    <div class="note">{{valid?'保存后整条内容回到待审核，旧结论保留在历史中。':'请核对所选片段，修改内容须与原文逐字一致。'}}</div>
    <template #footer><ElButton @click="editing=false">取消</ElButton><ElButton type="primary" :disabled="!valid" :loading="busy" @click="save">保存纠错</ElButton></template>
  </ElDialog>
  <ElDialog v-model="history" title="审核历史" width="min(560px,94vw)" destroy-on-close>
    <div v-for="e in events" :key="e.id" class="entry">
      <small>{{new Date(e.time).toLocaleString('zh-CN')}} · {{labels[e.old_status]}} → {{labels[e.new_status]}}</small>
      <div v-if="e.previous&&e.replacement">
        <b>{{e.previous.kind}}纠错</b>
        <div>原片段 {{e.previous.part+1}} · {{e.previous.text}}</div>
        <div>新片段 {{e.replacement.part+1}} · {{e.replacement.text}}</div>
      </div>
    </div>
    <div v-if="failure">{{failure}} <button @click="show()">重试</button></div>
    <div v-else-if="busy">正在读取…</div>
    <div v-else-if="!events.length">暂无审核记录</div>
    <ElButton v-else-if="more" @click="show(true)">加载更早记录</ElButton>
  </ElDialog>
</template>
<style scoped>
button:not(.el-button){color:var(--accent)}
label{display:block;margin:14px 0 7px;color:var(--text)}
.note,small{color:var(--muted);font-size:13px;display:block;margin:8px 0}
.excerpt,.entry{overflow-wrap:anywhere;line-height:1.8;padding:12px 0;border-bottom:1px solid var(--line)}
.excerpt{white-space:pre-wrap;background:var(--soft);padding:12px;margin-top:10px}
</style>
