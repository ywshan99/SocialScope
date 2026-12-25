<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { init, use, type ECharts } from 'echarts/core'
import { PieChart } from 'echarts/charts'
import { CanvasRenderer } from 'echarts/renderers'
import type { Account } from './api'

use([PieChart, CanvasRenderer])
const props = defineProps<{ accounts:Account[]; dark:boolean }>()
const colors = ['#396bf7','#20b99a','#9268ef','#f9ae48','#ee7190','#54b4ed']
const rows = computed(()=>{
  const counts = new Map<string,number>()
  for(const a of props.accounts) counts.set(a.platform,(counts.get(a.platform)||0)+1)
  return [...counts].sort((a,b)=>b[1]-a[1]).map(([name,value],i)=>({name,value,itemStyle:{color:colors[i%colors.length]}}))
})
const host=ref<HTMLElement>()
let chart:ECharts
const observer=new ResizeObserver(()=>chart?.resize())
function draw(){
  chart.setOption({series:[{type:'pie', radius:['71%','91%'],label:{show:false},
    padAngle:rows.value.length>1?2:0, emptyCircleStyle:{color:props.dark?'#30394b':'#edf1f8'},
    data:rows.value}]})
}
onMounted(()=>{chart=init(host.value!); observer.observe(host.value!); draw()})
watch([rows,()=>props.dark],draw)
onUnmounted(()=>{observer.disconnect();chart.dispose()})
</script>
<template>
  <section class="box distribution">
    <h3>平台分布</h3>
    <div class="ring"><div ref="host" class="chart"></div><div><strong>{{accounts.length}}</strong>账号总数</div></div>
    <div class="legend">
      <div v-for="r in rows" :key="r.name"><i :style="{background:r.itemStyle.color}"></i>{{r.name}}<b>{{r.value}}</b></div>
      <center v-if="!rows.length">添加平台账号后查看分布</center>
    </div>
  </section>
</template>
