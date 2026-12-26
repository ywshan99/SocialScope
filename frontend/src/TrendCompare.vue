<script setup lang="ts">
import {computed,ref} from 'vue'
import {ElRadioGroup,ElRadioButton,ElPagination} from 'element-plus'
import {percent,type Publication,type Report} from './trends'

const props=defineProps<{report:Report}>()
const emit=defineEmits<{inspect:[label:string,rows:Publication[]]}>()
const group=ref<'topics'|'platforms'>('topics'),page=ref(1)
const prior=computed(()=>props.report.previous!)
const diff=computed(()=>props.report.changes!)
const items=computed(()=>diff.value[group.value])
const signed=(n:number)=>n>0?'+'+n:String(n)
function inspect(previous:boolean,name?:string){
  const rows=previous?prior.value.records:props.report.records
  const field=group.value==='topics'?'topic':'platform'
  emit('inspect',(previous?'基期':'本期')+' · '+(name||'全部发布'),name?rows.filter(r=>r[field]===name):rows)
}
</script>
<template>
<section class="box panel">
  <header><b>等长周期对比</b>
    <span>发布量 {{signed(diff.delta)}} 条 · {{diff.percent===null?'基期为零，不计算变化率':signed(diff.percent)+'%'}}</span>
    <ElRadioGroup v-model="group" size="small" @change="page=1">
      <ElRadioButton value="topics">主题</ElRadioButton><ElRadioButton value="platforms">平台</ElRadioButton>
    </ElRadioGroup>
  </header>
  <div class="pair">
    <button v-for="(d,i) in [prior,report]" :key="i" :disabled="!d.stats.count" @click="inspect(!i)">
      <span>{{i?'本期':'基期'}} · {{d.start}} 至 {{d.end}}</span>
      <strong>{{d.stats.count}} 条</strong>
      <span>活跃 {{d.stats.active_days}} 天 · 正文中位数 {{d.stats.median_chars??'—'}} 字 · 含问号 {{percent(d.stats.questions,d.stats.count)}}</span>
      <span>未通过或未分析 {{d.excluded.unapproved}} 条 · 失效 {{d.excluded.stale}} 条</span>
    </button>
  </div>
  <p v-if="diff.platforms.some(x=>!x.before||!x.after)">两期覆盖的平台不同。可在上方筛选共同平台后再比较。</p>
  <div class="scroll" v-if="items.length">
    <table><thead><tr><th>{{group==='topics'?'主题':'平台'}}</th><th>基期</th><th>本期</th><th>条数变化</th><th>占比变化</th></tr></thead>
    <tbody><tr v-for="x in items.slice((page-1)*8,page*8)" :key="x.name">
      <td>{{x.name}}</td>
      <td v-for="(n,i) in [x.before,x.after]" :key="i">
        <button class="track" :disabled="!n" @click="inspect(!i,x.name)">
          <i :style="{width:percent(n,(i?report:prior).stats.count)}"/>{{n}} 条 · {{percent(n,(i?report:prior).stats.count)}}
        </button>
      </td>
      <td>{{signed(x.delta)}}</td><td>{{x.points==null?'—':signed(x.points)+' 个百分点'}}</td>
    </tr></tbody></table>
  </div>
  <span v-else>两期均无可比项目</span>
  <ElPagination v-if="items.length>8" v-model:current-page="page" layout="prev,pager,next" :page-size="8" :total="items.length"/>
  <span>占比分母为各期全部发布，按条数变化绝对值排序。点击条数核对证据。</span>
</section>
</template>
<style scoped>
header,.pair{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
header :deep(.el-radio-group){margin-left:auto}
.pair{margin:14px 0}
.pair button{flex:1;min-width:min(240px,100%);display:grid;gap:6px;text-align:left;background:var(--soft);padding:14px;border-radius:10px}
p{font-size:13px;padding:10px;background:var(--tint);border-radius:6px}
strong{font-size:21px}
span{color:var(--muted);font-size:12px}
td,th{padding:9px 14px 9px 0}
.track{position:relative;isolation:isolate;width:100%;min-width:120px;padding:6px}
.track i{position:absolute;inset:0 auto 0 0;z-index:-1;background:#8997ab33;border-radius:4px}
td:nth-child(3) i{background:var(--tint)}
button:enabled:hover{color:var(--accent)}
</style>
