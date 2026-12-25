<script setup lang="ts">
import {computed,ref,watch,onUnmounted} from 'vue'
import {ElDialog,ElButton,ElMessageBox,ElMessage} from 'element-plus'
import {request} from './api'
import {bytes} from './media'

interface FileInfo {id:number;kind:string;timestamp_ms:number|null;size:number;ordinal:number}
interface Result {metadata:Record<string,string|number>|null;files:FileInfo[];expires_at:string|null}
const emit=defineEmits<{changed:[]}>()
const show=ref(false),media=ref(0),name=ref(''),data=ref<Result>(),failed=ref(''),now=ref(Date.now())
const cover=computed(()=>data.value?.files.find(f=>f.kind==='cover'))
const thumbnail=computed(()=>data.value?.files.find(f=>f.kind==='thumbnail'))
const audio=computed(()=>data.value?.files.find(f=>f.kind==='audio'))
const frames=computed(()=>data.value?.files.filter(f=>f.kind==='keyframe')||[])
const labels:Record<string,string>={width:'宽度（像素）',height:'高度（像素）',duration_ms:'时长（毫秒）',fps:'帧率',sample_rate:'采样率（Hz）',channels:'声道数',video_codec:'视频编码',audio_codec:'音频编码',mode:'颜色模式',keyframes:'提取关键帧',mime:'媒体类型',sha256:'原件 SHA-256'}
const url=(file:FileInfo)=>'/api/outputs/'+file.id+'/file'
let seq=0
async function load(){
  const id=++seq
  try{
    const result=await request<Result>('media/'+media.value+'/outputs')
    if(id===seq){data.value=result;failed.value=''}
  }catch(e){if(id===seq){data.value=undefined;failed.value=(e as Error).message}}
}
function open(id:number,title:string){
  media.value=id
  name.value=title
  data.value=undefined
  failed.value=''
  show.value=true
  load()
}
defineExpose({open})
const timer=setInterval(()=>{now.value=Date.now()},500)
const refresh=setInterval(()=>{if(show.value)load()},5000)
onUnmounted(()=>{clearInterval(timer);clearInterval(refresh)})
watch(show,v=>{if(!v){++seq;data.value=undefined}})
async function clear(){
  try{await ElMessageBox.confirm('将移除所选媒体的元数据、预览图、关键帧、分离音轨以及 AI 分析、证据和引用。原始媒体保留，可重新处理。','清理处理结果',{confirmButtonText:'清理',cancelButtonText:'取消',type:'warning'})}catch{return}
  try{
    await request('storage/clear','POST',{ids:[media.value]})
    show.value=false
    emit('changed')
    ElMessage.success('已清理处理结果')
  }catch(e){ElMessage.error((e as Error).message)}
}
</script>
<template>
<ElDialog v-model="show" title="处理结果" width="min(740px,94vw)" top="5vh" destroy-on-close>
  <section v-if="show" class="outputs">
    <b>{{name}}</b>
    <p v-if="failed" class="error">{{failed}}</p>
    <p v-else-if="!data">读取中…</p>
    <p v-else-if="data.expires_at&&now>=Date.parse(data.expires_at)" class="error">授权已到期</p>
    <p v-else-if="!data.metadata">暂无处理结果，请在媒体库提交预处理任务。</p>
    <template v-else>
      <div class="summary">
        <img v-if="cover||thumbnail" :src="url((cover||thumbnail)!)" :alt="cover?'视频封面':'缩略图'"/>
        <dl><template v-for="(value,key) in data.metadata" :key="key">
          <dt>{{labels[key]||key}}</dt><dd>{{value}}</dd>
        </template></dl>
      </div>
      <template v-if="audio">
        <h4>分离音轨 · WAV · 16 kHz · 单声道 · {{bytes(audio.size)}}</h4>
        <audio controls preload="metadata" :src="url(audio)"/>
      </template>
      <p v-else-if="String(data.metadata.mime).startsWith('video/')">原视频没有可用音轨</p>
      <template v-if="frames.length">
        <h4>视频关键帧 · {{frames.length}} 张</h4>
        <div class="frames">
          <figure v-for="frame in frames" :key="frame.id">
            <img :src="url(frame)" :alt="'关键帧 '+frame.ordinal"/>
            <figcaption>#{{frame.ordinal}}　{{frame.timestamp_ms===null?'时间未知':(frame.timestamp_ms/1000).toFixed(3)+' 秒'}}</figcaption>
          </figure>
        </div>
      </template>
      <footer><ElButton type="danger" plain @click="clear">清理处理结果</ElButton></footer>
    </template>
  </section>
</ElDialog>
</template>
<style scoped>
.outputs{overflow-wrap:anywhere;color:var(--text)}
.summary{display:flex;flex-wrap:wrap;align-items:center;gap:18px;margin-top:18px}
.summary img{width:42%;max-height:240px;object-fit:contain;background:var(--soft);border-radius:10px}
dl{display:grid;grid-template-columns:108px 1fr;gap:7px;flex:1;min-width:235px;font-size:13px}
dt,figcaption{color:var(--muted)}
dd,figure{margin:0}
h4{margin:20px 0 12px}
audio{width:100%}
.frames{display:grid;grid-template-columns:repeat(auto-fill,minmax(138px,1fr));gap:14px}
.frames img{width:100%;aspect-ratio:16/10;object-fit:contain;background:var(--soft);border-radius:8px}
figcaption{font-size:12px;margin-top:4px}
footer{text-align:right;margin-top:20px}
</style>

