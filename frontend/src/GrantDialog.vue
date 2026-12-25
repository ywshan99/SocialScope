<script setup lang="ts">
import { ref } from 'vue'
import { ElDialog, ElButton, ElCheckbox, ElMessage, ElRadio, ElRadioGroup } from 'element-plus'
import { request } from './api'
const props=defineProps<{kind:'media'|'contents'}>()
const emit=defineEmits<{done:[]}>()
const ids=ref<number[]>([]),visible=ref(false),confirmed=ref(false),mode=ref('until'),value=ref(''),busy=ref(false)
function open(selection:number[]){
  ids.value=[...selection]
  visible.value=true
  confirmed.value=false
  value.value=''
  mode.value='until'
}
defineExpose({open})
async function save(){
  if(!confirmed.value||busy.value)return
  if(mode.value==='until'&&(!value.value||new Date(value.value).getTime()<=Date.now())){
    ElMessage.warning('请选择未来的到期时间')
    return
  }
  busy.value=true
  try{
    const expires_at=mode.value==='none'?null:mode.value==='now'?new Date().toISOString():new Date(value.value).toISOString()
    await request(props.kind+'/authorization','PATCH',{ids:ids.value,expires_at,confirmed:true})
    visible.value=false
    ElMessage.success('授权已更新')
    emit('done')
  }catch(e){ElMessage.error((e as Error).message)}
  finally{busy.value=false}
}
</script>
<template>
  <ElDialog v-model="visible" title="管理授权" width="min(460px,94vw)">
    <p>已选 {{ids.length}} 条{{kind==='media'?'媒体':'内容'}}。到期后保留记录并停止提供预览。</p>
    <p v-if="kind==='media'">关联内容已到期时，须同时恢复内容授权。</p>
    <ElRadioGroup v-model="mode" @change="confirmed=false">
      <ElRadio value="until">指定到期时间</ElRadio><ElRadio value="none">长期有效</ElRadio><ElRadio value="now">立即到期</ElRadio>
    </ElRadioGroup>
    <input v-if="mode==='until'" v-model="value" type="datetime-local" aria-label="授权到期时间" @change="confirmed=false"/>
    <div><ElCheckbox v-model="confirmed">我确认以上变更符合实际授权范围</ElCheckbox></div>
    <template #footer><ElButton @click="visible=false">取消</ElButton><ElButton :loading="busy" :disabled="!confirmed" type="primary" @click="save">确定变更</ElButton></template>
  </ElDialog>
</template>
