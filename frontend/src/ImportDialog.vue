<script setup lang="ts">
import { computed,ref,watch,nextTick } from 'vue'
import { ElDialog, ElSelect, ElOption, ElButton, ElCheckbox, ElRadioGroup, ElRadio } from 'element-plus'
import { FileUp,FileCheck2 } from 'lucide-vue-next'
import type { Account, Subject } from './api'
import { fields,inspectFile,stagedImport,type FieldMap,type Plan } from './offline'

const props=defineProps<{accounts:Account[];subjects:Subject[]}>()
const emit=defineEmits<{done:[message:string]}>()
const visible=ref(false),busy=ref(false),confirmed=ref(false),reading=ref(false)
const account=ref<number>(),file=ref<File>(),basis=ref(''),error=ref(''),fileError=ref('')
const mapping=ref<FieldMap>({}),custom=ref(false),names=ref<string[]>([])
const previewPanel=ref<HTMLElement>()
const policy=ref('new'),plan=ref<Plan>(),acceptChanges=ref(false)
const target=computed(()=>props.accounts.find(a=>a.id===account.value))
const selected=computed(()=>Object.fromEntries(Object.entries(mapping.value).filter(([,v])=>!!v)) as FieldMap)
const ignored=computed(()=>names.value.filter(n=>!Object.values(selected.value).includes(n)))
const invalid=computed(()=>{
  if(!custom.value)return ''
  if(!selected.value.external_id||!selected.value.text)return '请指定内容 ID 和正文列'
  const list=Object.values(selected.value)
  if(new Set(list).size!==list.length)return '同一来源列只能用于一个字段'
  return ''
})
const ready=computed(()=>!!(target.value&&file.value&&confirmed.value&&basis.value&&!fileError.value&&
  !invalid.value&&!reading.value&&!busy.value))
const needsApproval=computed(()=>!!plan.value&&(plan.value.updated>0||plan.value.ignored_fields>0))
const counts=computed(()=>{
  const p=plan.value
  return p?[['新增',p.added],['更新',p.updated],['重复',p.skipped],['已保护',p.protected],['过期版本',p.stale]]:[]
})
let sequence=0
function invalidate(){
  plan.value=undefined;acceptChanges.value=false;error.value=''
}
watch([custom,policy,mapping],invalidate,{deep:true})
watch([account,basis,()=>target.value?.updated_at],()=>{confirmed.value=false;invalidate()})
function open(id?:number){
  ++sequence
  account.value=id;file.value=undefined;basis.value='';confirmed.value=false
  reading.value=false;fileError.value='';custom.value=false;names.value=[];mapping.value={}
  policy.value='new';invalidate();visible.value=true
}
defineExpose({open})
async function choose(e:Event){
  const el=e.target as HTMLInputElement
  const chosen=el.files?.[0]
  el.value=''
  if(!chosen)return
  const seq=++sequence
  confirmed.value=false;invalidate();fileError.value='';names.value=[];file.value=chosen;reading.value=true
  try{
    const info=await inspectFile(chosen)
    if(seq===sequence){names.value=info.names;mapping.value=info.mapping;custom.value=info.custom}
  }catch(e){
    if(seq===sequence)fileError.value=e instanceof SyntaxError||e instanceof TypeError?'请检查 UTF-8 编码及 JSON 文件格式':(e as Error).message
  }finally{if(seq===sequence)reading.value=false}
}
async function submit(){
  const f=file.value,a=target.value,p=plan.value
  if(!ready.value||!a||!f||(needsApproval.value&&!acceptChanges.value))return
  busy.value=true;error.value=''
  try{
    const r=await stagedImport(f,a,basis.value,policy.value,custom.value?selected.value:undefined,p?.token)
    if(!p){
      if(target.value?.updated_at!==a.updated_at||!confirmed.value)throw new Error('账号已变化，请核对后重新预检')
      plan.value=r;acceptChanges.value=false
      await nextTick()
      previewPanel.value?.scrollIntoView({block:'nearest'})
    }else{
      emit('done','导入完成　新增 '+r.added+' · 更新 '+r.updated+' · 重复 '+r.skipped+' · 已保护 '+r.protected+' · 过期版本 '+r.stale)
      visible.value=false
    }
  }catch(e){invalidate();error.value=(e as Error).message}
  finally{busy.value=false}
}
</script>
<template>
<ElDialog v-model="visible" title="导入授权内容" width="min(660px,95vw)" top="5vh" destroy-on-close
  :close-on-click-modal="false" :show-close="!busy" :close-on-press-escape="!busy" @closed="file=undefined;names=[];mapping={};sequence++">
  <form class="import-form" @submit.prevent="submit">
    <div class="steps"><b>01　选择文件与归属</b><span>›</span><b :class="{active:plan}">02　预检与确认</b></div>
    <label>归属账号</label>
    <ElSelect v-model="account" filterable placeholder="选择平台账号" :disabled="busy">
      <ElOption v-for="a in accounts" :key="a.id" :value="a.id"
        :label="a.platform+' · '+a.handle+' / '+props.subjects.find(s=>s.id===a.subject_id)?.name+' #'+a.subject_id"/>
    </ElSelect>
    <label class="drop">
      <FileUp :size="23"/>{{reading?'正在读取字段…':file?.name||'选择 JSON、JSONL 或 CSV 文件'}}
      <input type="file" accept=".json,.jsonl,.csv" :disabled="busy" @change="choose"/>
    </label>
    <p v-if="fileError" role="alert" class="error">{{fileError}}</p>
    <p>仅处理本机授权文件。UTF-8，最多 5 MiB、2,000 条，每个文件限一个账号。请先移除凭据。</p>
    <details v-if="!names.length"><summary>字段说明与文件示例</summary>
      <p>必填字符串 external_id（内容 ID）与 text（正文）。可选 title、source_url、published_at、modified_at。日期时间须含时区。JSONL 每行一个对象。</p>
      <pre>[{"external_id":"01","text":"示例正文"}]</pre>
      <pre>external_id,text,modified_at
01,示例正文,2026-01-01T12:00:00+08:00</pre>
    </details>
    <template v-else>
      <ElCheckbox v-model="custom" :disabled="busy">自定义字段映射</ElCheckbox>
      <span class="hint">共 {{names.length}} 列</span>
      <details v-if="custom" :open="!plan" class="mapping-details">
        <summary>核对字段映射</summary>
        <div class="mapping">
        <label v-for="(field,i) in fields" :key="field[0]">{{field[1]}}{{i<2?' *':''}}
          <ElSelect v-model="mapping[field[0]]" :aria-label="field[1]" filterable clearable :disabled="busy" :placeholder="i<2?'请选择来源列':'不导入'">
            <ElOption v-for="name in names" :key="name" :value="name" :label="name"/>
          </ElSelect>
        </label>
      </div>
      </details>
      <p class="error" v-if="invalid">{{invalid}}</p>
      <p v-if="custom&&ignored.length">未映射列不会写入数据库。请核对 {{ignored.join('、')}}</p>
    </template>
    <div class="option">同 ID 处理
      <ElRadioGroup v-model="policy" :disabled="busy">
        <ElRadio value="new">仅新增</ElRadio><ElRadio value="update">允许更新</ElRadio>
      </ElRadioGroup>
    </div>
    <p v-if="policy==='update'">按整条记录更新，未提供的可选字段会清空。建议提供修改时间。</p>
    <div class="option">授权依据
      <ElRadioGroup v-model="basis" :disabled="busy">
        <ElRadio value="own">本人创作</ElRadio><ElRadio value="permitted">已获授权</ElRadio>
      </ElRadioGroup>
    </div>
    <ElCheckbox v-model="confirmed" :disabled="busy" @change="invalidate">我确认有权导入此文件，且账号归属正确</ElCheckbox>
    <section v-if="plan" class="preview" ref="previewPanel" aria-live="polite">
      <strong><FileCheck2 :size="17"/>预检完成 · 尚未写入</strong>
      <div class="metrics"><div v-for="pair in counts" :key="pair[0]">{{pair[0]}}<b>{{pair[1]}}</b></div></div>
      <p>忽略 {{plan.ignored_fields}} 列 · {{plan.missing_dates}} 条唯一记录缺少发布时间 · 文件摘要 {{plan.file_sha256.slice(0,12)}}</p>
      <p v-if="plan.updated">将更新第 {{plan.updated_positions.join('、')}} {{plan.updated>20?'等':''}} 条，其中 {{plan.cleared}} 条会清空已有字段。将使 {{plan.affected_analyses}} 条语义索引及 {{plan.affected_rules}} 条归并规则失效。</p>
      <p v-if="!plan.added&&!plan.updated">没有需要写入的记录。</p>
      <ElCheckbox v-if="needsApproval" v-model="acceptChanges" :disabled="busy">我已核对更新和忽略字段的影响</ElCheckbox>
    </section>
    <p v-if="error" role="alert" class="error">{{error}}</p>
    <footer>
      <ElButton :disabled="busy" @click="visible=false">取消</ElButton>
      <ElButton type="primary" native-type="submit" :loading="busy" :disabled="!ready||(needsApproval&&!acceptChanges)||!!(plan&&!plan.added&&!plan.updated)">{{plan?'确认导入':'预检文件'}}</ElButton>
    </footer>
  </form>
</ElDialog>
</template>
<style scoped>
.steps,.option,.drop,.preview strong{display:flex;align-items:center;flex-wrap:wrap;gap:12px}
.steps{font-size:13px;color:var(--muted);border-bottom:1px solid var(--line);padding:5px 0 14px}
.active,.steps b:first-child,.preview strong{color:var(--accent)}
form .drop{display:flex;position:relative;justify-content:center;cursor:pointer;background:var(--tint);border:1px dashed var(--accent);border-radius:10px;color:var(--accent);padding:18px 8px;overflow-wrap:anywhere}
.drop input{opacity:0;position:absolute;inset:0;width:100%;cursor:pointer}
.drop:focus-within{outline:2px solid var(--accent)}
summary{color:var(--accent);cursor:pointer}
p,pre{font-size:13px;line-height:1.6;overflow-wrap:anywhere;white-space:pre-wrap;color:var(--muted)}
p.error{color:var(--el-color-danger)}
pre,.preview,.mapping{background:var(--soft);padding:14px;border-radius:10px}
.mapping{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px 16px}
.mapping label{font-size:13px;line-height:2;min-width:0}
.hint{color:var(--muted);font-size:12px;margin-left:14px}
.option{margin-top:9px;column-gap:22px;row-gap:2px}
.preview{margin-top:12px;scroll-margin-bottom:88px}
.preview strong{font-size:15px}
.mapping-details{margin:5px 0 10px}
.mapping-details summary{font-size:13px;margin-bottom:7px}
.import-form footer{margin-top:16px}
.preview .metrics{margin-bottom:10px}
.metrics{display:grid;grid-template-columns:repeat(5,1fr);margin-top:16px;gap:5px}
.metrics div{font-size:12px;color:var(--muted)}
.metrics b{display:block;font-size:21px;color:var(--text);margin-top:4px}
.import-form :deep(.el-checkbox){max-width:100%;height:auto;min-height:32px}
.import-form :deep(.el-checkbox__label){white-space:normal;line-height:1.5}
@media(max-width:600px){.mapping{grid-template-columns:minmax(0,1fr)}.metrics{grid-template-columns:repeat(3,1fr)}}
</style>
