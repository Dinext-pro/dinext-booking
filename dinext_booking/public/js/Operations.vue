<template>
<main class="dn-booking">
  <header class="dn-booking-toolbar"><div class="dn-heading"><h1>{{ __("Booking Operations") }}</h1></div></header>
  <p v-if="error" class="dn-notice dn-error" role="alert">{{ error }}</p>
  <p v-if="notice" class="dn-notice" role="status">{{ notice }}</p>
  <div class="dn-filters">
    <label>{{ __("Location") }}<select v-model="location" data-cy="operations-location">
      <option value="">{{ __("Select a location") }}</option>
      <option v-for="l in locations" :key="l.id" :value="l.id">{{ l.label }}</option>
    </select></label>
    <label>{{ __("From Date") }}<input type="date" v-model="start"></label>
    <label>{{ __("To Date") }}<input type="date" v-model="end"></label>
    <label>{{ __("Report") }}<select v-model="kind" data-cy="operations-report">
      <option v-for="entry in kinds" :key="entry.id" :value="entry.id">{{ entry.label }}</option>
    </select></label>
    <label v-if="kind==='usage'">{{ __("Resource Type") }}<select v-model="category" data-cy="operations-type">
      <option value="">{{ __("All types") }}</option>
      <option v-for="entry in types" :key="entry.id" :value="entry.id">{{ entry.label }}</option>
    </select></label>
    <button type="button" class="dn-primary" :disabled="!location" @click="refresh"><BookingIcon name="chart" />{{ __("Show report") }}</button>
    <button type="button" v-if="rows.length" @click="exportReport"><BookingIcon name="download" />{{ __("Download CSV") }}</button>
  </div>
  <div v-if="!rows.length" class="dn-empty">{{ __("No records for the selected period.") }}</div>
  <div v-else-if="kind==='usage'" class="dn-operating">
    <svg v-if="plan" class="dn-heatmap" :viewBox="'0 0 '+plan.width+' '+plan.height" :aria-label="__('Utilization map')">
      <image :href="plan.background" :width="plan.width" :height="plan.height"/>
      <g v-for="s in plan.objects.filter((r)=>usage.has(r.resource))" :key="s.object_key" :opacity="opacity(s.resource)">
        <rect v-if="s.shape==='rectangle'" :x="s.x-s.width/2" :y="s.y-s.height/2" :width="s.width" :height="s.height"
          :transform="'rotate('+s.rotation+' '+s.x+' '+s.y+')'"/>
        <polygon v-else-if="s.shape==='polygon'" :points="s.points.map((p)=>p.join(',')).join(' ')"/>
        <circle v-else :cx="s.x" :cy="s.y" r="12"/>
        <title>{{ s.label }} · {{ percent(usage.get(s.resource)?.planned_percent) }}</title>
      </g>
    </svg>
    <table><thead><tr><th>{{ __("Resource") }}</th><th>{{ __("Capacity in Minutes") }}</th><th>{{ __("Planned Utilization") }}</th><th>{{ __("Recorded Utilization") }}</th></tr></thead>
      <tbody><tr v-for="row in rows" :key="row.resource"><th>{{ row.label }}</th><td>{{ row.capacity }}</td>
        <td>{{ percent(row.planned_percent) }}</td><td>{{ percent(row.recorded_percent) }}</td></tr></tbody></table>
  </div>
  <div v-else class="dn-operating">
    <table><thead><tr><th>{{ __("Resource") }}</th><th>{{ __("Start") }}</th><th>{{ __("End") }}</th><th>{{ __("Status") }}</th>
      <th>{{ __("Recipient") }}</th><th v-if="kind==='equipment'">{{ __("Actions") }}</th></tr></thead>
    <tbody><tr v-for="row in rows" :key="row.item"><th>{{ row.label }}</th><td>{{ formatTime(row.starts_at,zone) }}</td>
      <td>{{ formatTime(row.ends_at,zone) }}</td><td>{{ __(row.status) }}</td><td>{{ row.beneficiary }}</td>
      <td v-if="kind==='equipment'">
        <button v-if="row.status==='Confirmed'" type="button" @click="equipment('issue',row.item)"><BookingIcon name="arrow-right" />{{ __("Issue") }}</button>
        <template v-if="['Issued','Overdue'].includes(row.status)">
          <button type="button" @click="equipment('return_items',row.item)"><BookingIcon name="reply" />{{ __("Return") }}</button>
          <button type="button" @click="transfer(row.item,true)"><BookingIcon name="people" />{{ __("Transfer") }}</button>
          <button type="button" @click="transfer(row.item,false)"><BookingIcon name="move" />{{ __("Move") }}</button>
          <button type="button" @click="equipment('return_items',row.item,'Damage')"><BookingIcon name="alert-triangle" />{{ __("Return damaged") }}</button>
        </template>
      </td></tr></tbody></table>
  </div>
</main>
</template>

<script setup lang="ts">
import BookingIcon from "./BookingIcon.vue";
import {computed,onMounted,ref,watch} from "vue";
import {__,call,datetimeParts,formatTime,post,requestId} from "./client";

const kinds=[
  {id:"all",label:__("Bookings")},{id:"arrivals",label:__("Expected arrivals")},{id:"no-show",label:__("No shows")},
  {id:"approvals",label:__("Pending approvals")},{id:"equipment",label:__("Equipment handover")},
  {id:"assignments",label:__("Assigned resources")},{id:"closures",label:__("Closures")},
  {id:"queue",label:__("Waiting list")},{id:"incidents",label:__("Resource issues")},{id:"usage",label:__("Resource Utilization")}
];
const requestedReport = new URLSearchParams(window.location.search).get("report");
const kind = ref(kinds.find(report => report.id === requestedReport)?.id || "all");
const locations=ref<any[]>([]),location=ref(""),rows=ref<any[]>([]),plan=ref<any>();
const error=ref(""),notice=ref("");
const category=ref(""),types=ref<{id:string;label:string}[]>([]);
const zone=computed(()=>locations.value.find(x=>x.id===location.value)?.timezone||Intl.DateTimeFormat().resolvedOptions().timeZone);
const start=ref(datetimeParts(new Date(),zone.value).slice(0,10)),end=ref(start.value);
const usage=computed(()=>new Map(rows.value.map(r=>[r.resource,r])));
function percent(value:number|null){return value==null?"—":new Intl.NumberFormat(document.documentElement.lang||undefined,
    {style:"percent",maximumFractionDigits:2}).format(value/100);}
function opacity(resource:string){const value=usage.value.get(resource)?.planned_percent;return value==null?0:0.15+0.8*value/100;}
let reportGeneration=0;
watch([location,kind,start,end,category],()=>{
    reportGeneration++;
    rows.value=[];
    plan.value=undefined;
});
watch(location,async(value,_,onCleanup)=>{
    category.value="";
    types.value=[];
    if(!value)return;
    let current=true;
    onCleanup(()=>{current=false;});
    try {
        const catalog=await call("resources.search",{location:value});
        if(current)types.value=[...new Map<string,{id:string;label:string}>(catalog.resources.map((r:any)=>
            [r.type,{id:r.type,label:r.type_label}])).values()];
    } catch(e) {
        if(current)error.value=(e as Error).message;
    }
});
async function refresh(){
    error.value="";notice.value="";
    if(!location.value)return false;
    const generation=++reportGeneration;
    const usageReport=kind.value==="usage";
    const opts={location:location.value,from_date:start.value,to_date:end.value};
    try{
        const result=usageReport ? await call("reports.summary",{...opts,resource_type:category.value}) :
            await call("reports.operating",{...opts,kind:kind.value});
        const floor=usageReport&&result.length ? await call("maps.get_published",{location:opts.location}).catch(e=>{
            if(e.status===403)return null;
            throw e;
        }) : null;
        if(generation!==reportGeneration)return false;
        rows.value=result;
        plan.value=floor;
        return true;
    }catch(e){
        if(generation===reportGeneration){error.value=(e as Error).message;rows.value=[];plan.value=undefined;}
        return false;
    }
}
async function equipment(action:string,item:string,condition="Return"){
    try{
        await post("equipment."+action,{[action==="issue"?"item":"items"]:action==="issue"?item:[item],condition,request_id:requestId()});
        await refresh();notice.value=__("Equipment operation recorded.");
    }catch(e){error.value=(e as Error).message;}
}
async function transfer(item:string,toUser:boolean){
    const answer=window.prompt(toUser ? __("Recipient user ID") : __("Destination location ID"));
    if(!answer)return;
    try{
        await post("equipment.transfer",{item,request_id:requestId(),[toUser?"beneficiary":"location"]:answer});
        await refresh();notice.value=__("Equipment operation recorded.");
    } catch(e){error.value=(e as Error).message;}
}
async function exportReport(){
    if(!(await refresh())||!rows.value.length)return;
    const columns=kind.value==="usage"?[["label",__("Resource")],["capacity",__("Capacity in Minutes")],
        ["planned_percent",__("Planned Utilization")],["recorded_percent",__("Recorded Utilization")]]:
        [["label",__("Resource")],["starts_at",__("Start")],["ends_at",__("End")],["status",__("Status")],
        ["beneficiary",__("Recipient")]];
    const escape=(value:unknown)=>{
        let text=String(value??"");
        if (/^[=+@-]/.test(text) || /^[\t\r]/.test(text)) text="'"+text;
        return '"'+text.replaceAll('"','""')+'"';
    };
    const content=[columns.map((c)=>escape(c[1])).join(","),...rows.value.map(r=>columns.map(([key])=>
        escape(key==="status"?__(r[key]):r[key])).join(","))].join("\r\n");
    const link=document.createElement("a");
    const url=URL.createObjectURL(new Blob(["\uFEFF",content],{type:"text/csv;charset=utf-8"}));
    link.href=url;link.download="bookings.csv";link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
onMounted(async()=>{try{locations.value=await call("locations.list_allowed");if(locations.value.length===1)location.value=locations.value[0].id;}
    catch(e){error.value=(e as Error).message;}});
</script>
