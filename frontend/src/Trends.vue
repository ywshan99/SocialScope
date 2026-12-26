<script setup lang="ts">
import {computed,shallowRef,ref,watch,onUnmounted} from 'vue'
import {ElButton,ElCheckbox,ElDatePicker,ElSelect,ElOption,ElMessage,ElMessageBox} from 'element-plus'
import {ChartColumn,Clock3,Download,CalendarDays,NotepadText,Copy,ChevronRight,RefreshCw} from 'lucide-vue-next'
import {request,type Account,type Subject} from './api'
import {type Report,type Publication,canStream,download,weekdays,unitNames,percent,hourLabel} from './trends'
import TrendCompare from './TrendCompare.vue'
import TopicAliases from './TopicAliases.vue'
import TrendSources from './TrendSources.vue'

const props=defineProps<{subjects:Subject[];accounts:Account[]}>()
const owner=ref<number>(),platforms=ref<string[]>([]),dates=ref<string[]>(),unit=ref('auto'),offset=ref(8)
const compare=ref(false),baseline=ref(''),merged=ref(true),manage=ref(false)
const data=shallowRef<Report>(),error=ref(''),busy=ref(false),saving=ref(false),allTopics=ref(false),share=ref(false)
const sources=ref<InstanceType<typeof TrendSources>>()
const choices=computed(()=>[...new Set(props.accounts.filter(a=>a.subject_id===owner.value).map(a=>a.platform))])
const colors=['#426ef0','#11a992','#e69533','#9268df','#e0698a','#598da5']
const paint=(i:number)=>colors[i]||'hsl('+Math.round(i*137.5%360)+' 57% 53%)'
const peak=computed(()=>Math.max(1,...(data.value?.counts||[])))
watch(choices,list=>{
  const valid=platforms.value.filter(p=>list.includes(p))
  if(valid.length!==platforms.value.length){platforms.value=valid;void load(true)}
})
const maxHeat=computed(()=>Math.max(1,...(data.value?.heat.flat()||[])))
const dayName=(s:string)=>data.value?.unit==='month'?s.slice(0,7):s.slice(5)
const topics=computed(()=>data.value?.topics.slice(0,allTopics.value?100:6)||[])
const cells=computed(()=>({gridTemplateColumns:'minmax(105px,1.3fr) repeat('+data.value?.periods.length+',minmax(61px,1fr))'}))
const shade=(n:number,max:number)=>n?{background:'color-mix(in srgb,var(--accent) '+(15+85*n/max)+'%,var(--surface))',color:n/max>.53?'var(--surface)':'var(--text)'}:{}
const cards=computed(()=>{
  const d=data.value
  if(!d)return []
  return [
    {title:'纳入发布',n:d.stats.count,unit:'条',icon:ChartColumn,hint:d.platforms.length+' 个平台'},
    {title:'活跃天数',n:d.stats.active_days,unit:'天',icon:CalendarDays,hint:'周末发布 '+d.stats.weekend+' 条'},
    {title:'正文中位数',n:d.stats.median_chars,unit:'字',icon:NotepadText,hint:'含问号 '+percent(d.stats.questions,d.stats.count)},
    {title:'跨平台同文',n:d.cross_groups,unit:'组',icon:Copy,hint:'按去空白正文匹配'}
  ]
})
function toggle(){
  if(!compare.value&&!dates.value?.length){
    const end=data.value?.end
    if(!end){ElMessage.info('请先选择本期日期');return}
    const start=new Date(end+'T00:00:00Z')
    start.setUTCDate(start.getUTCDate()-27)
    dates.value=[start.toISOString().slice(0,10),end]
  }
  compare.value=!compare.value
  baseline.value=''
  void load(true)
}
function rangeChanged(){
  if(!dates.value?.length)compare.value=false
  baseline.value=''
  void load(true)
}
function inspect(label:string,rows:Publication[]){sources.value?.open(label,rows)}
let seq=0
async function load(clear=false){
  const token=++seq
  if(clear){data.value=undefined;allTopics.value=false}
  error.value=''
  if(!owner.value){busy.value=false;return}
  busy.value=true
  try{
    const result=await request<Report>('trends/report?compact=true','POST',{subject_id:owner.value,
      compare:compare.value,baseline_start:baseline.value||'',merged:merged.value,
      platforms:platforms.value,start:dates.value?.[0]||'',end:dates.value?.[1]||'',unit:unit.value,offset:offset.value})
    if(token===seq)data.value=result
  }catch(e){if(token===seq){error.value=(e as Error).message;data.value=undefined}}
  finally{if(token===seq)busy.value=false}
}
defineExpose({load})
watch(()=>props.subjects.map(s=>s.id),ids=>{
  if(!ids.includes(owner.value||0))owner.value=ids[0]
},{immediate:true})
watch(owner,()=>{compare.value=false;manage.value=false;merged.value=true;baseline.value='';platforms.value=[];dates.value=undefined;void load(true)},{immediate:true})
const timer=setInterval(()=>{
  if(data.value?.expires_at&&Date.parse(data.value.expires_at)<=Date.now())void load(true)
},500)
const direct=ref(false)
let transfer:AbortController|undefined
onUnmounted(()=>{clearInterval(timer);transfer?.abort();seq++})
function show(label:string,test:(r:Publication)=>boolean=()=>true){
  const rows=data.value?.records.filter(test)
  if(rows?.length)sources.value?.open(label,rows)
}
function finding(label:string,ids:number[]){
  const set=new Set(ids)
  show(label,r=>set.has(r.id))
}
async function save(format:string){
  const d=data.value
  if(!d||saving.value)return
  try{await ElMessageBox.confirm('报告包含主题与来源定位信息。下载副本无法随授权到期自动撤回，请妥善保管。','导出本地报告',{confirmButtonText:'确认下载',cancelButtonText:'取消'})}catch{return}
  if(data.value?.token!==d.token)return
  saving.value=true
  transfer=new AbortController()
  try{
    await download(d,format,direct.value,transfer)
    if(direct.value)ElMessage.success('报告已保存')
  }catch(e){
    if((e as Error).name==='AbortError')ElMessage.info('已取消下载')
    else{ElMessage.error((e as Error).message);void load(true)}
  }finally{saving.value=false;transfer=undefined}
}
</script>
<template>
<div class="trends">
  <section class="box filters">
    <div class="controls">
      <ElSelect aria-label="分析对象" v-model="owner" placeholder="选择对象" filterable style="width:175px">
        <ElOption v-for="s in subjects" :key="s.id" :value="s.id" :label="s.name"/>
      </ElSelect>
      <ElSelect aria-label="平台筛选" v-model="platforms" placeholder="全部平台" multiple collapse-tags clearable style="width:163px" @change="load(true)">
        <ElOption v-for="p in choices" :key="p" :value="p" :label="p"/>
      </ElSelect>
      <ElDatePicker v-model="dates" type="daterange" value-format="YYYY-MM-DD" start-placeholder="开始日期" end-placeholder="结束日期" style="max-width:260px" @change="rangeChanged"/>
      <ElSelect aria-label="周期" v-model="unit" style="width:105px" @change="load(true)">
        <ElOption v-for="(name,k) in unitNames" :key="k" :value="k" :label="k==='auto'?'自动周期':'按'+name"/>
      </ElSelect>
      <ElSelect aria-label="时区" v-model="offset" style="width:115px" @change="load(true)">
        <ElOption :value="8" label="北京时间"/><ElOption :value="0" label="UTC"/>
      </ElSelect>
      <ElButton aria-label="刷新报告" :loading="busy" @click="load()"><RefreshCw v-if="!busy" :size="15"/></ElButton>
    </div>
    <div class="controls options9" v-if="owner">
      <ElButton size="small" :type="compare?'primary':'default'" @click="toggle">{{compare?'关闭对比':'等长周期对比'}}</ElButton>
      <ElDatePicker v-if="compare" v-model="baseline" type="date" size="small" style="width:190px" placeholder="基期起点 · 默认紧邻前期" value-format="YYYY-MM-DD" @change="load(true)"/>
      <ElButton size="small" @click="manage=!manage">主题归并 · {{data?.aliases.length||0}}</ElButton>
      <button v-if="data?.aliases.length" @click="merged=!merged;load(true)">{{merged?'查看原词':'应用归并'}}</button>
      <span class="hint9">{{compare?'日期范围指定本期，基期按相同天数计算':'未选日期时，对比以最后一条发布为截止日，取 28 天'}}</span>
    </div>
    <TopicAliases v-if="manage&&data" :key="data.token" :report="data" @refresh="load(true)" @evidence="r=>inspect(r.raw_topic||'代表发布',[r])"/>
    <div v-if="data" class="note">仅计授权有效且审核通过的当前版本 · 未分析或未通过 {{data.excluded.unapproved}} 条 · 来源失效 {{data.excluded.stale}} 条 · 所选平台无日期 {{data.excluded.undated}} 条</div>
  </section>
  <TrendCompare v-if="data?.previous" :key="data.token" :report="data" @inspect="inspect"/>
  <div class="box blank" v-if="error">{{error}}　<button @click="load()">重试</button></div>
  <div class="box blank" v-else-if="!owner">请先登记分析对象并关联平台账号</div>
  <div class="box blank" v-else-if="!data?.stats.count">{{busy?'正在核验证据…':'暂无符合条件的发布。请检查日期和平台，并在语义分析中审核带发布时间的内容。'}}</div>
  <template v-else>
    <div class="numbers">
      <button v-for="(c,i) in cards" :key="c.title" class="box stat" :disabled="i===3&&!c.n"
        @click="show(c.title,r=>i!==3||!!r.cross)">
        <span class="badge"><component :is="c.icon" :size="19"/></span>
        <span>{{c.title}}<strong>{{c.n}} <small>{{c.unit}}</small></strong><em>{{c.hint}}</em></span>
      </button>
    </div>
    <div class="split">
      <section class="box panel">
        <h3>发布趋势 <em>按{{unitNames[data.unit]}} · {{data.start}} 至 {{data.end}}</em></h3>
        <div class="legend8">
          <button v-for="(p,j) in data.platforms" :key="p.platform" @click="show(p.platform,r=>r.platform===p.platform)">
            <i :style="{background:paint(j)}"/>{{p.platform}} {{p.count}}
          </button>
        </div>
        <div class="scroll">
          <div class="plot" :style="{minWidth:data.periods.length*58+'px'}">
            <div class="col" v-for="(period,i) in data.periods" :key="period">
              <div class="stack">
                <button class="count" :disabled="!data.counts[i]" @click="show(period,r=>r.period===period)">{{data.counts[i]}}</button>
                <template v-for="(p,j) in data.platforms" :key="p.platform">
                  <button v-if="p.series[i]" class="bar" :style="{height:145*p.series[i]/peak+'px',background:paint(j)}"
                    :title="period+' · '+p.platform+' '+p.series[i]+' 条'" @click="show(period+' · '+p.platform,r=>r.period===period&&r.platform===p.platform)"/>
                </template>
              </div>
              <button class="tick" :title="period" :disabled="!data.counts[i]" @click="show(period,r=>r.period===period)">{{dayName(period)}}</button>
            </div>
          </div>
        </div>
        <div class="note">点击柱段查看发布证据。{{data.unit==='week'?'每周从周一开始。':''}}首末周期可能不完整。</div>
      </section>
      <section class="box panel">
        <h3><Clock3 :size="18"/> 发布时段 <em>{{offset?'UTC+8':'UTC'}}</em></h3>
        <div class="heat">
          <div class="hour"><span/><span v-for="i in 24" :key="i">{{(i-1)%4===0?i-1:''}}</span></div>
          <div class="hour" v-for="(line,w) in data.heat" :key="w">
            <span>周{{weekdays[w]}}</span>
            <button v-for="(v,h) in line" :key="h" :style="shade(v,maxHeat)" :disabled="!v"
              :title="'周'+weekdays[w]+' '+hourLabel(h)+' · '+v+' 条'"
              @click="show('周'+weekdays[w]+' '+hourLabel(h),r=>r.weekday===w&&r.hour===h)"/>
          </div>
        </div>
        <div class="note">发布高峰 · {{data.stats.peak_hours.map(hourLabel).join('、')}} 起的 1 小时内{{data.stats.peak_hours.length>1?'各':''}} {{data.stats.peak_count}} 条</div>
        <div class="scale">少 <i v-for="n in 5" :key="n" :style="shade(n,5)"/> 多</div>
      </section>
    </div>
    <section class="box panel">
      <h3>主题演化 <em>{{data.stats.with_topic}} 条有主题 · {{data.topic_count}} 个主题</em>
        <button @click="share=!share">{{share?'查看条数':'查看周期占比'}}</button></h3>
      <div class="scroll" v-if="topics.length">
        <div class="matrix" :style="cells">
          <div class="head">主题 / 累计</div>
          <div v-for="t in data.periods" class="head" :key="t" :title="t">{{dayName(t)}}</div>
          <template v-for="t in topics" :key="t.name">
            <button class="topic" @click="show(t.name,r=>r.topic===t.name)">{{t.name}} · {{t.count}}</button>
            <button v-for="(n,i) in t.series" :key="i" class="cell" :style="shade(n,share?data.counts[i]:peak)" :disabled="!n"
              :title="data.periods[i]+' · '+t.name+' '+n+' 条'" @click="show(t.name+' · '+data.periods[i],r=>r.topic===t.name&&r.period===data?.periods[i])">
              {{!data.counts[i]?'—':share?percent(n,data.counts[i]):n}}
            </button>
          </template>
        </div>
      </div>
      <div v-else class="note">当前范围没有可核查主题</div>
      <div class="note">{{merged&&data.aliases.length?'已应用人工归并。':'按审核后的主题原词统计。'}}占比分母为该周期全部纳入发布。— 表示无发布。
        <button v-if="data.topics.length>6" @click="allTopics=!allTopics">{{allTopics?'收起':'展开前 '+Math.min(100,data.topics.length)+' 项'}}</button>
      </div>
    </section>
    <section class="box panel">
      <h3>跨平台创作特征 <em>同文分别计数</em></h3>
      <div class="scroll">
        <table><thead><tr><th>平台</th><th>发布量</th><th>活跃天数</th><th>间隔中位数</th><th>正文中位数</th><th>含问号</th><th>周末占比</th><th>高频主题</th></tr></thead>
          <tbody><tr v-for="p in data.platforms" :key="p.platform">
            <td><button @click="show(p.platform,r=>r.platform===p.platform)">{{p.platform}} <ChevronRight :size="14"/></button></td>
            <td>{{p.count}}</td><td>{{p.active_days}}</td><td>{{p.median_gap==null?'—':p.median_gap+' 小时'}}</td><td>{{p.median_chars}} 字</td>
            <td>{{percent(p.questions,p.count)}}</td><td>{{percent(p.weekend,p.count)}}</td>
            <td>{{p.topics.map(t=>t[0]+' × '+t[1]).join('、')||'—'}}</td>
          </tr></tbody>
        </table>
      </div>
    </section>
  </template>
  <template v-if="data&&(data.stats.count||data.previous?.stats.count)">
    <section class="box panel">
      <h3>正文与标题特征 <em>点击平台查看该期证据</em></h3>
      <div class="scroll"><table><thead><tr><th>范围</th><th>平台</th><th>发布量</th><th>有标题</th><th>多行正文</th><th>含标签</th><th>含叹号</th><th>含问号</th></tr></thead>
        <tbody v-for="(d,i) in (data.previous?[data,data.previous]:[data])" :key="i">
          <tr v-for="p in [{...d.stats,platform:''},...d.platforms]" :key="p.platform">
            <td>{{i?'基期':'本期'}}</td><td><button :disabled="!p.count" @click="inspect((i?'基期':'本期')+' · '+(p.platform||'全部'),d.records.filter(r=>!p.platform||p.platform===r.platform))">{{p.platform||'全部'}} ›</button></td>
            <td>{{p.count}}</td><td>{{percent(p.titled,p.count)}}</td><td>{{percent(p.multiline,p.count)}}</td>
            <td>{{percent(p.hashtag,p.count)}}</td><td>{{percent(p.exclamation,p.count)}}</td><td>{{percent(p.questions,p.count)}}</td>
          </tr>
        </tbody>
      </table></div>
      <div class="note">各项以该行全部发布为分母。多行指至少两行非空正文，标签匹配独立的 # 或 ＃ 后接文字、数字或下划线。仅统计书写形式。</div>
    </section>
    <section class="box panel">
      <h3>分析报告 <em>快照 {{data.token.slice(0,10)}}</em></h3>
      <div class="controls"><ElButton type="primary" :loading="saving" @click="save('txt')"><Download :size="15"/>导出文本报告</ElButton>
        <ElButton :disabled="saving" @click="save('json')">导出 JSON</ElButton>
        <ElCheckbox v-if="canStream" v-model="direct" :disabled="saving">直接写入文件（适合大报告）</ElCheckbox>
        <ElButton v-if="saving" @click="transfer?.abort()">取消下载</ElButton>
        <button v-if="data.stats.count" @click="show('完整证据目录')">本期证据 · {{data.stats.count}} 条</button></div>
      <button class="finding" v-for="f in data.findings" :key="f.label" @click="finding(f.label,f.ids)">
        <b>{{f.label}}</b><span>{{f.summary}}</span><span>{{f.ids.length}} 条依据 ›</span>
      </button>
      <div class="note">统计仅描述已纳入样本。零值表示没有符合条件的记录，不能据此判断停更、转载方向或平台整体表现。</div>
    </section>
    <TrendSources :key="data.token" :report="data" ref="sources"/>
  </template>
</div>
</template>
<style scoped>
.options9{margin-top:12px;font-size:12px}
.hint9{color:var(--muted)}
.trends{display:grid;grid-template-columns:minmax(0,1fr);gap:18px;font-variant-numeric:tabular-nums}
.filters,.panel{padding:18px 22px;min-width:0}
.controls,.legend8,.scale{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.controls :deep(.el-button span){gap:6px}
.note,.scale,.legend8,.tick,.head,.hour{font-size:12px;color:var(--muted)}
.note{margin-top:13px;line-height:1.8;overflow-wrap:anywhere}
.note button,.controls button:not(.el-button),td button,.blank button{color:var(--accent)}
.numbers,.split{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px}
.stat{display:flex;text-align:left;align-items:flex-start;padding:20px;gap:14px;color:var(--muted);font-size:13px}
.stat:hover:not(:disabled){border-color:var(--accent)}
button:disabled{cursor:default}
.badge{padding:10px;border-radius:12px;background:var(--tint);color:var(--accent);display:grid}
.stat:nth-child(2) .badge{background:#18b4911c;color:#14aa8d}
.stat:nth-child(3) .badge{background:#925aff18;color:#9769ec}
.stat:nth-child(4) .badge{background:#f6a03e1c;color:#e59325}
.stat strong{display:block;font-size:27px;color:var(--text);margin:5px 0}
.stat small{padding:0;letter-spacing:0;font-size:12px;font-weight:400}
.split{grid-template-columns:minmax(0,1.38fr) minmax(370px,1fr)}
h3{height:auto;padding:0 0 17px;flex-wrap:wrap}
.legend8 button{max-width:100%;overflow-wrap:anywhere}
.legend8 i,.scale i{display:inline-block;background:var(--line);width:10px;height:10px;border-radius:3px;flex:none}
.scroll{overflow:auto}
.plot{display:flex;margin-top:12px}
.col{flex:1;text-align:center}
.stack{height:180px;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;background:repeating-linear-gradient(to top,var(--line) 0 1px,transparent 1px 45px)}
.bar{width:56%;max-width:48px;display:block}
.bar:nth-child(2){border-radius:5px 5px 0 0}
.bar:hover,.cell:not(:disabled):hover,.hour button:not(:disabled):hover{outline:2px solid var(--text);z-index:1}
.count,.tick{font-size:12px;line-height:24px}
.heat{padding-top:7px}
.hour{display:grid;grid-template-columns:32px repeat(24,minmax(0,1fr));gap:3px;align-items:center;margin-bottom:4px;font-size:11px}
.hour button{height:21px;border-radius:3px;background:var(--soft)}
.scale{justify-content:flex-end;gap:5px;margin-top:8px}
.matrix{display:grid;gap:4px;padding:2px}
.head,.cell,.topic{font-size:12px;padding:7px 4px;justify-content:center;text-align:center}
.topic,.head:first-child{justify-content:flex-start;text-align:left;overflow-wrap:anywhere;position:sticky;left:0;background:var(--surface);z-index:2}
.cell{border-radius:5px;background:var(--soft);color:var(--muted)}
.finding{display:grid;grid-template-columns:90px 1fr 80px;width:100%;padding:16px 0;line-height:1.7;border-bottom:1px solid var(--line);text-align:left;gap:10px;overflow-wrap:anywhere}
.finding span:last-child{font-size:12px;color:var(--accent);text-align:right}
.blank{text-align:center;padding:52px;color:var(--muted)}
td,th{padding:12px 16px 12px 0}
@media(max-width:1150px){.split{grid-template-columns:minmax(0,1fr)}.numbers{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:650px){.filters,.panel{padding:14px}.stat{padding:14px}.badge{display:none}.finding{grid-template-columns:1fr}.hour{gap:2px}.numbers{gap:10px}}
</style>
