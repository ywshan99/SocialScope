<script setup lang="ts">
import {computed,ref,onUnmounted,nextTick} from 'vue'
import {ElButton,ElDialog,ElInput,ElMessage} from 'element-plus'
import {Bookmark,Play} from 'lucide-vue-next'
import {request} from './api'
import {date} from './content'
import {type Detail,type Evidence,seconds} from './ai'

const emit=defineEmits<{changed:[]}>()
const visible=ref(false),result=ref<Detail>(),selected=ref<Evidence>(),note=ref(''),error=ref(''),cited=ref(false)
const player=ref<HTMLAudioElement>(),video=ref<HTMLVideoElement>(),saving=ref(false)
const loc=computed(()=>selected.value?.locator)
const files=computed(()=>result.value?.evidence.filter(e=>!cited.value||e.note!==null)||[])
const currentUrl=computed(()=>selected.value?.output_id?'/api/outputs/'+selected.value.output_id+'/file':'/api/media/'+result.value?.media_id+'/file')
let seq=0
function select(e?:Evidence){
  player.value?.pause()
  selected.value=e
  note.value=e?.note||''
  if(e?.locator.frame_ms!=null)void nextTick(jump)
  if(e&&player.value)player.value.currentTime=e.locator.start_ms/1000
}
async function open(id:number,only=false,evidenceId?:number){
  const token=++seq
  result.value=undefined
  error.value=''
  visible.value=true
  cited.value=only
  select()
  try{
    const data=await request<Detail>('ai/runs/'+id)
    if(seq!==token)return
    result.value=data
    select(evidenceId?files.value.find(e=>e.id===evidenceId):files.value[0])
  }catch(e){if(token===seq)error.value=(e as Error).message}
}
defineExpose({open})
const timer=setInterval(()=>{
  if(result.value?.expires_at&&Date.parse(result.value.expires_at)<=Date.now()){
    result.value=undefined
    select()
    error.value='授权已到期'
  }
},500)
onUnmounted(()=>clearInterval(timer))
async function cite(remove=false){
  const e=selected.value
  if(!e||saving.value)return
  saving.value=true
  try{
    await request('ai/evidence/'+e.id+'/citation',remove?'DELETE':'PUT',remove?undefined:{note:note.value})
    e.note=remove?null:note.value.trim()
    if(remove&&cited.value)select(files.value[0])
    emit('changed')
    ElMessage.success(remove?'已取消引用':'已保存引用')
  }catch(e){ElMessage.error((e as Error).message)}
  finally{saving.value=false}
}
async function play(){
  await nextTick()
  if(!player.value||!loc.value)return
  player.value.currentTime=loc.value.start_ms/1000
  try{await player.value.play()}catch{ElMessage.error('无法播放音频，请检查授权与文件状态')}
}
function stop(){
  if(player.value&&loc.value&&player.value.currentTime*1000>=loc.value.end_ms)player.value.pause()
}
function jump(){
  if(video.value&&loc.value?.frame_ms!=null)video.value.currentTime=Math.max(0,loc.value.frame_ms/1000)
}
</script>
<template>
<ElDialog v-model="visible" title="证据定位" width="min(960px,96vw)" top="4vh" destroy-on-close @close="seq++;result=undefined;select()">
  <p v-if="error" class="error">{{error}}</p>
  <p v-else-if="!result">正在读取证据…</p>
  <section class="viewer" v-else>
    <b>{{result.filename}}</b>
    <p>任务 #{{result.id}} · {{result.model}} · {{result.device?.toUpperCase()}} · {{date(result.completed_at)}}</p>
    <details><summary>模型参数与来源</summary>
      <p>{{result.version}} · 第 {{result.attempt}} 次执行 · CPU 线程 {{result.config.threads}}</p>
      <p>{{result.kind==='ocr'?'置信度阈值 '+result.config.threshold:'语言 '+result.config.language+' · 设备策略 '+result.config.device}}</p>
      <p>对象 #{{result.subject_id}} · 账号 #{{result.account_id}} · 内容 {{result.external_id||'未关联'}}</p>
      <p>原件 SHA-256　{{result.source_sha}}</p>
      <p v-if="selected">输入 SHA-256　{{selected.input_sha}}</p>
    </details>
    <div class="split" v-if="selected&&loc">
      <div>
        <template v-if="result.kind==='ocr'">
          <div class="stage-scroll"><div class="stage">
            <img :src="currentUrl" alt="文字来源"/>
            <span class="rect" :style="{left:loc.x/loc.image_width*100+'%',top:loc.y/loc.image_height*100+'%',width:loc.width/loc.image_width*100+'%',height:loc.height/loc.image_height*100+'%'}"></span>
          </div></div>
          <p>识别区域 {{loc.x}}, {{loc.y}} · {{loc.width}} × {{loc.height}} px</p>
          <details v-if="selected.output_id" @toggle="jump"><summary>定位到原视频 · {{loc.frame_ms==null?'时间未知':seconds(loc.frame_ms)}}</summary>
            <video ref="video" :src="'/api/media/'+result.media_id+'/file'" controls @loadedmetadata="jump"/>
          </details>
        </template>
        <template v-else>
          <audio ref="player" :src="currentUrl" controls @timeupdate="stop"/>
          <ElButton @click="play"><Play :size="14"/>播放片段 {{seconds(loc.start_ms)}} – {{seconds(loc.end_ms)}}</ElButton>
        </template>
        <p v-if="selected.warning" class="risk">发现疑似指令文本，仅作为原始证据展示。</p>
        <h4>证据 #{{selected.id}}</h4>
        <div class="excerpt">{{selected.text}}</div>
        <ElInput type="textarea" maxlength="300" :rows="2" v-model="note" placeholder="引用备注（选填）"/>
        <footer><ElButton type="primary" :loading="saving" @click="cite()">{{selected.note===null?'保存引用':'更新引用'}}</ElButton>
          <ElButton v-if="selected.note!==null" @click="cite(true)">取消引用</ElButton></footer>
      </div>
      <div class="entries">
        <button v-for="e in files" :key="e.id" :class="{chosen:selected.id===e.id}" @click="select(e)">
          <small>#{{e.id}} · {{result.kind==='ocr'?((e.locator.frame_ms==null?'原图':seconds(e.locator.frame_ms))+' · '+Math.round(e.locator.score*100)+'%'):seconds(e.locator.start_ms)+' – '+seconds(e.locator.end_ms)}}
          <Bookmark v-if="e.note!==null" :size="14"/></small>
          {{e.text}}
        </button>
      </div>
    </div>
    <p v-else>{{cited?'暂无已引用证据':'未识别到有效内容'}}</p>
  </section>
</ElDialog>
</template>
<style scoped>
.viewer{color:var(--text);overflow-wrap:anywhere}
.viewer p{display:block;line-height:1.6}
details{margin-top:12px}
summary{color:var(--accent);cursor:pointer}
.split{margin-top:20px;display:grid;grid-template-columns:minmax(0,1.2fr) minmax(0,1fr);gap:20px}
.stage-scroll{max-height:38vh;overflow:auto}.stage{position:relative}
img,video,audio{display:block;width:100%;margin:0}
audio,video{margin:12px 0}
video{max-height:225px}
.rect{position:absolute;outline:2px solid #f59421;background:#ffb02422;pointer-events:none}
.entries{max-height:58vh;overflow:auto}
.entries button{display:block;width:100%;padding:13px;text-align:left;line-height:1.65;border:1px solid var(--line);border-radius:10px;margin-bottom:9px;overflow-wrap:anywhere}
.entries small{display:flex;align-items:center;justify-content:space-between;padding:0;letter-spacing:0}
.chosen{background:var(--tint);border-color:var(--accent)!important}
h4{margin:18px 0 8px}
.excerpt{white-space:pre-wrap;margin:0 0 14px;max-height:140px;overflow:auto}
.risk{color:#cd7a1a}
footer{margin-top:12px}
@media(max-width:700px){.split{grid-template-columns:100%}}
</style>

