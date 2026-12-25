<script setup lang="ts">
import { ref } from 'vue'
import { ElDialog, ElSelect, ElOption, ElButton, ElCheckbox, ElRadioGroup, ElRadio } from 'element-plus'
import { FileUp } from 'lucide-vue-next'
import type { Account, Subject } from './api'
import { upload } from './content'

const props=defineProps<{accounts:Account[];subjects:Subject[]}>()
const emit=defineEmits<{done:[message:string]}>()
const visible=ref(false), busy=ref(false), confirmed=ref(false)
const account=ref<number>(), file=ref<File>(), basis=ref(''), error=ref('')
function open(id?:number){
  account.value=id
  file.value=undefined
  basis.value=''
  error.value=''
  confirmed.value=false
  visible.value=true
}
defineExpose({open})
function choose(e:Event){
  file.value=(e.target as HTMLInputElement).files?.[0]
  error.value=''
  confirmed.value=false
}
async function submit(){
  if(!file.value||!account.value||!confirmed.value||!basis.value||busy.value)return
  if(file.value.size>5*1024*1024){error.value='文件超过 5 MiB，请拆分后导入';return}
  busy.value=true
  error.value=''
  try{
    const r=await upload(file.value,account.value,basis.value)
    emit('done','导入完成　新增 '+r.added+' · 更新 '+r.updated+' · 重复 '+r.skipped+' · 过期 '+r.stale)
    visible.value=false
  }catch(e){error.value=(e as Error).message}
  finally{busy.value=false}
}
</script>
<template>
<ElDialog v-model="visible" title="导入授权内容" width="min(520px,94vw)" destroy-on-close
  :close-on-click-modal="false" :show-close="!busy" :close-on-press-escape="!busy">
  <form @submit.prevent="submit">
    <label>归属账号</label>
    <ElSelect v-model="account" filterable placeholder="选择平台账号" :disabled="busy" @change="confirmed=false">
      <ElOption v-for="a in accounts" :key="a.id" :value="a.id"
        :label="a.platform+' · '+a.handle+' / '+props.subjects.find(s=>s.id===a.subject_id)?.name+' #'+a.subject_id"/>
    </ElSelect>
    <label class="drop">
      <FileUp :size="26"/>{{file?.name||'选择 JSON 或 CSV 文件'}}
      <input type="file" accept=".json,.csv" :disabled="busy" @change="choose"/>
    </label>
    <p>UTF-8 编码，最多 5 MiB、2,000 条。每个文件只含一个账号。</p>
    <details><summary>字段说明与文件示例</summary>
      <p>必填字符串 external_id（平台内容 ID）与 text（正文）。可选 title、source_url、published_at、modified_at。日期时间须含时区。</p>
      <pre>[{"external_id":"01","text":"示例正文"}]</pre>
      <pre>external_id,text,modified_at
01,示例正文,2026-01-01T12:00:00+08:00</pre>
    </details>
    <p>同一账号相同 ID 将按整条记录更新，缺省字段会清空。建议提供修改时间，防止旧文件覆盖新内容。</p>
    <ElRadioGroup v-model="basis" :disabled="busy" @change="confirmed=false">
      <ElRadio value="own">本人创作</ElRadio><ElRadio value="permitted">已获授权</ElRadio>
    </ElRadioGroup>
    <div><ElCheckbox v-model="confirmed" :disabled="busy">我确认有权导入此文件，且账号归属正确</ElCheckbox></div>
    <p v-if="error" role="alert" class="error">{{error}}</p>
    <footer>
      <ElButton :disabled="busy" @click="visible=false">取消</ElButton>
      <ElButton type="primary" native-type="submit" :loading="busy" :disabled="!confirmed||!basis||!account||!file">确认导入</ElButton>
    </footer>
  </form>
</ElDialog>
</template>
<style scoped>
form .drop{display:flex;position:relative;align-items:center;justify-content:center;gap:10px;cursor:pointer;background:var(--tint);border:1px dashed var(--accent);border-radius:10px;color:var(--accent);padding:22px 8px;overflow-wrap:anywhere}
.drop input{opacity:0;position:absolute;inset:0;width:100%;cursor:pointer}
.drop:focus-within{outline:2px solid var(--accent)}
details,.el-radio-group{margin-top:14px}
summary{color:var(--accent);cursor:pointer}
p,pre{line-height:1.6;overflow-wrap:anywhere;white-space:pre-wrap}
pre{background:var(--soft);padding:8px;border-radius:6px}
</style>
