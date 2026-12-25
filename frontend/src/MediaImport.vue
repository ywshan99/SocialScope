<script setup lang="ts">
import {ref} from 'vue'
import {ElDialog,ElSelect,ElOption,ElButton,ElCheckbox,ElRadioGroup,ElRadio,ElMessage} from 'element-plus'
import {UploadCloud} from 'lucide-vue-next'
import {request,type Account} from './api'
import type {Summary} from './content'
import {enqueue,bytes} from './media'
defineProps<{accounts:Account[]}>()
const emit=defineEmits<{start:[];changed:[]}>()
const visible=ref(false),account=ref<number>(),item=ref<number>(),options=ref<Summary[]>([])
const files=ref<File[]>([]),basis=ref(''),until=ref(''),confirmed=ref(false)
let serial=0
async function lookup(q=''){
  const seq=++serial
  if(!account.value)return
  try{
    const data=await request<{items:(Summary&{expired:boolean})[]}>('contents?account_id='+account.value+'&size=100&q='+encodeURIComponent(q))
    if(seq===serial)options.value=data.items.filter(r=>!r.expired)
  }catch{ElMessage.error('关联内容读取失败')}
}
function open(row?:Summary){
  ++serial
  visible.value=true
  account.value=row?.account_id
  item.value=row?.id
  files.value=[]
  options.value=row?[row]:[]
  basis.value=until.value=''
  confirmed.value=false
}
defineExpose({open})
function choose(e:Event){
  files.value=Array.from((e.target as HTMLInputElement).files||[])
  confirmed.value=false
}
function start(){
  if(!confirmed.value||!files.value.length||!basis.value||!account.value)return
  if(files.value.some(f=>f.size>128*1024*1024||!f.size)){ElMessage.warning('请选择非空且每个不超过 128 MiB 的文件');return}
  const params=new URLSearchParams()
  if(item.value)params.set('item_id',String(item.value))
  if(until.value){
    if(Date.parse(until.value)<=Date.now()){ElMessage.warning('请选择未来的授权到期时间');return}
    params.set('expires_at',new Date(until.value).toISOString())
  }
  enqueue(files.value,'/api/accounts/'+account.value+'/media?'+params,basis.value,()=>emit('changed'))
  visible.value=false
  files.value=[]
  emit('start')
}
</script>
<template>
<ElDialog v-model="visible" title="导入本地媒体" destroy-on-close width="min(510px,94vw)" :close-on-click-modal="false" top="6vh">
  <form @submit.prevent="start">
    <label>平台账号 *</label>
    <ElSelect v-model="account" filterable placeholder="选择平台账号" @change="item=undefined;options=[];confirmed=false;lookup()">
      <ElOption v-for="a in accounts" :key="a.id" :value="a.id" :label="a.platform+' · '+a.handle+' / 对象 #'+a.subject_id"/>
    </ElSelect>
    <label>关联内容（选填）</label>
    <ElSelect v-model="item" clearable filterable remote :remote-method="lookup" :disabled="!account" placeholder="按标题或内容 ID 查找" @change="confirmed=false" @visible-change="v=>v&&lookup()">
      <ElOption v-for="o in options" :key="o.id" :label="o.external_id+' · '+(o.title||o.preview.slice(0,28))" :value="o.id"/>
    </ElSelect>
    <label class="choose"><UploadCloud/>{{files.length?files.length+' 个文件 · '+bytes(files.reduce((v,f)=>v+f.size,0)):'选择文件（可多选）'}}
      <input type="file" multiple accept=".png,.jpeg,.jpg,.webp,.mp4,.webm,.wav,.mp3,.m4a,.ogg" @change="choose"/>
    </label>
    <p>PNG、JPEG、WebP、MP4、WebM、WAV、MP3、M4A、OGG。每个最多 128 MiB。</p>
    <label>授权到期时间（本地时间，留空长期有效）</label>
    <input type="datetime-local" v-model="until" @change="confirmed=false"/>
    <ElRadioGroup v-model="basis" @change="confirmed=false">
      <ElRadio value="own">本人创作</ElRadio><ElRadio value="permitted">已获授权</ElRadio>
    </ElRadioGroup>
    <div><ElCheckbox v-model="confirmed">我确认有权导入这些文件，且关联信息正确</ElCheckbox></div>
    <footer><ElButton @click="visible=false">取消</ElButton><ElButton type="primary" native-type="submit" :disabled="!confirmed||!basis||!files.length||!account">开始导入</ElButton></footer>
  </form>
</ElDialog>
</template>
<style scoped>
form .choose{position:relative;display:flex;gap:10px;align-items:center;justify-content:center;background:var(--tint);color:var(--accent);padding:22px;border-radius:10px;border:1px dashed var(--accent)}
.choose input{position:absolute;inset:0;opacity:0;width:100%;cursor:pointer}
.choose:focus-within{outline:2px solid var(--accent)}
p{line-height:1.6}
</style>
