<script setup lang="ts">
import {ref,onMounted,onUnmounted} from 'vue'
import {ElSelect,ElOption,ElButton,ElSwitch,ElInputNumber,ElMessage,ElMessageBox,ElPagination} from 'element-plus'
import {ScanText,AudioLines,Bookmark} from 'lucide-vue-next'
import {request} from './api'
import {date} from './content'
import {type Provider,type Run,title} from './ai'
import EvidenceViewer from './EvidenceViewer.vue'
const providers=ref<Provider[]>([]),tab=ref(0),page=ref(1),total=ref(0),items=ref<Run[]>([]),error=ref(false)
const viewer=ref<InstanceType<typeof EvidenceViewer>>()
const labels:Record<string,string>={queued:'等待中',running:'处理中',paused:'已暂停',done:'已完成',failed:'失败',cancelled:'已取消'}
let timer:number,seq=0
async function load(){
  const token=++seq
  try{
    if(tab.value===2)providers.value=await request<Provider[]>('ai/providers')
    else{
      const data=await request<{total:number;items:Run[]}>('ai/runs?page='+page.value+'&cited='+(tab.value===1))
      if(token!==seq)return
      items.value=data.items
      total.value=data.total
      if(page.value>1&&!items.value.length){page.value=1;return load()}
    }
    error.value=false
  }catch{error.value=true}
}
defineExpose({load})
onMounted(()=>{load();timer=window.setInterval(()=>{if(tab.value!==2)load()},3000)})
onUnmounted(()=>clearInterval(timer))
async function save(p:Provider){
  try{
    await request('ai/providers/'+p.kind,'PUT',p.config)
    ElMessage.success('配置已保存，新任务将使用此配置')
  }catch(e){ElMessage.error((e as Error).message)}
}
async function remove(id:number){
  try{await ElMessageBox.confirm('删除该次分析及其全部证据和引用？原始媒体及预处理文件将保留。','删除分析',{confirmButtonText:'删除',cancelButtonText:'取消',type:'warning'})}catch{return}
  try{await request('ai/runs/'+id,'DELETE');await load()}catch(e){ElMessage.error((e as Error).message)}
}
</script>
<template>
<section class="box ai">
  <div class="tabs"><button v-for="(name,i) in ['分析记录','我的引用','模型配置']" :key="i" :class="{chosen:tab===i}" @click="tab=i;page=1;load()">{{name}}</button></div>
  <div v-if="error" class="empty"><b>分析数据加载失败</b><button @click="load">重试</button></div>
  <div v-else-if="tab===2" class="models">
    <article v-for="p in providers" :key="p.kind">
      <h3><ScanText v-if="p.kind==='ocr'"/><AudioLines v-else/>{{p.name}}<ElSwitch v-model="p.config.enabled"/></h3>
      <p>{{p.version}}</p>
      <p :class="{error:!p.ready}">{{p.ready?'本地权重就绪':'缺少权重，请查看本地模型安装说明'}}</p>
      <label>计算设备<ElSelect v-model="p.config.device"><ElOption v-if="p.devices.length>1" label="自动调度" value="auto"/><ElOption v-for="d in p.devices" :key="d" :value="d" :label="d.toUpperCase()"/></ElSelect></label>
      <label>CPU 线程数<ElInputNumber v-model="p.config.threads" :min="1" :max="8"/></label>
      <label v-if="p.kind==='ocr'">置信度阈值<ElInputNumber v-model="p.config.threshold" :min="0" :max="1" :step=".05"/></label>
      <template v-else>
        <label>语言<ElSelect v-model="p.config.language"><ElOption v-for="(l,k) in {auto:'自动识别',zh:'中文',en:'英语',ja:'日语',ko:'韩语'}" :key="k" :label="l" :value="k"/></ElSelect></label>
        <label v-if="p.config.device!=='cpu'">可用显存下限（MiB）<ElInputNumber v-model="p.config.min_free_mb" :min="512" :max="65536" :step="256"/></label>
      </template>
      <ElButton type="primary" @click="save(p)">保存配置</ElButton>
    </article>
  </div>
  <div v-else-if="!items.length" class="empty">
    <div class="portrait"><Bookmark v-if="tab"/><ScanText v-else/></div>
    <b>{{tab?'尚未保存引用':'暂无分析记录'}}</b>
    <p>{{tab?'打开证据定位，选择文字区域或语音片段保存引用':'在媒体库勾选已授权文件，提交文字识别或语音转写'}}</p>
  </div>
  <div v-else class="scroll">
    <table><thead><tr><th>媒体 / 任务</th><th>模型</th><th>执行状态</th><th>操作</th></tr></thead>
      <tbody><tr v-for="r in items" :key="r.id">
        <td><b>{{r.filename}}</b><em>#{{r.id}} · {{title(r.kind)}} · {{date(r.created_at)}}</em></td>
        <td>{{r.model}} · {{r.device?.toUpperCase()||'待分配'}}<em>{{r.version}}</em></td>
        <td>{{r.locked?'授权或归属受限':labels[r.state]}}<em>{{r.message}}</em></td>
        <td><button v-if="r.state==='done'&&!r.locked" @click="viewer?.open(r.id,tab===1)">定位证据</button><button v-if="['done','failed','cancelled'].includes(r.state)" class="danger" @click="remove(r.id)">删除</button></td>
      </tr></tbody>
    </table>
    <ElPagination v-if="total>20" v-model:current-page="page" :total="total" :page-size="20" layout="prev,pager,next" @current-change="load"/>
  </div>
</section>
<EvidenceViewer ref="viewer" @changed="load"/>
</template>
<style scoped>
.tabs{display:flex;gap:22px;padding:0 24px;border-bottom:1px solid var(--line)}
.tabs button{height:62px;color:var(--muted);font-weight:600;border-bottom:2px solid transparent}
.tabs .chosen{color:var(--accent);border-color:var(--accent)}
.models{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(320px,100%),1fr));padding:22px;gap:18px}
article{border:1px solid var(--line);padding:22px;border-radius:12px}
h3{height:auto;padding:0}
.el-switch{margin-left:auto}
label{margin-top:18px;display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:13px}
.el-input-number,.el-select{width:150px}
.el-button{margin-top:22px}
td{padding-block:16px;min-width:120px}
td button{color:var(--accent)}
.danger{color:#e25860}
.el-pagination{justify-content:center;margin:16px}
</style>

