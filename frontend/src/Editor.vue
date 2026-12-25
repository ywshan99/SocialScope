<script setup lang="ts">
import { reactive, ref } from 'vue'
import { ElDialog, ElInput, ElButton, ElSelect, ElOption, ElMessage } from 'element-plus'
import { request, type Subject, type Account } from './api'

const props=defineProps<{subjects:Subject[]}>()
const emit=defineEmits<{saved:[]}>()
const visible=ref(false), busy=ref(false), account=ref(false), id=ref(0)
const subject=reactive({name:'',note:''})
const form=reactive({platform:'',handle:'',nickname:'',subject_id:undefined as number|undefined})
const platforms=['微博','小红书','抖音','哔哩哔哩','知乎','微信公众号','YouTube','Instagram','X']
function open(isAccount:boolean, row?:Subject|Account, owner?:number){
  account.value=isAccount
  id.value=row?.id||0
  subject.name=row && 'name' in row?row.name:''
  subject.note=row && 'note' in row?row.note:''
  const a=row && 'handle' in row?row:undefined
  form.platform=a?.platform||''
  form.handle=a?.handle||''
  form.nickname=a?.nickname||''
  form.subject_id=a?.subject_id??owner
  visible.value=true
}
defineExpose({open})
async function save(){
  if(busy.value)return
  if(account.value?(!form.subject_id||!form.platform.trim()||!form.handle.trim()):!subject.name.trim()){
    ElMessage.warning('请填写所有必填项')
    return
  }
  busy.value=true
  try {
    await request((account.value?'accounts':'subjects')+(id.value?'/'+id.value:''),id.value?'PUT':'POST',account.value?form:subject)
    visible.value=false
    ElMessage.success('已保存')
    emit('saved')
  } catch(e){ElMessage.error((e as Error).message)}
  finally{busy.value=false}
}
</script>
<template>
  <ElDialog v-model="visible" :title="(id?'编辑':account?'添加':'新建')+(account?'平台账号':'分析对象')" width="min(450px,92vw)" :close-on-click-modal="false">
    <form @submit.prevent="save">
      <template v-if="account">
        <label>关联对象 *</label>
        <ElSelect v-model="form.subject_id" filterable placeholder="选择分析对象">
          <ElOption v-for="s in props.subjects" :key="s.id" :label="s.name+'  #'+s.id" :value="s.id"/>
        </ElSelect>
        <label>平台 *</label>
        <ElSelect v-model="form.platform" filterable allow-create default-first-option placeholder="选择或输入平台名称">
          <ElOption v-for="p in platforms" :key="p" :value="p"/>
        </ElSelect>
        <label>账号 ID *</label><ElInput v-model="form.handle" maxlength="120" placeholder="填写平台内唯一标识"/>
        <label>账号昵称</label><ElInput v-model="form.nickname" maxlength="80" placeholder="选填"/>
        <p>仅在本地登记，不会登录平台或采集内容。</p>
      </template>
      <template v-else>
        <label>对象名称 *</label><ElInput v-model="subject.name" maxlength="80" placeholder="输入创作者或机构名称"/>
        <label>备注</label><ElInput type="textarea" v-model="subject.note" maxlength="500" show-word-limit :rows="4" placeholder="选填，记录关注方向等信息"/>
      </template>
      <footer><ElButton :disabled="busy" @click="visible=false">取消</ElButton><ElButton type="primary" native-type="submit" :loading="busy">保存</ElButton></footer>
    </form>
  </ElDialog>
</template>
