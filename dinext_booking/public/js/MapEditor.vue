<template>
<main class="dn-booking">
  <header class="dn-booking-toolbar"><div class="dn-heading"><h1>{{ __("Booking Plan Editor") }}</h1></div></header>
  <p class="dn-notice dn-error" v-if="error" role="alert">{{ error }}</p>
  <p class="dn-notice" v-if="notice" role="status">{{ notice }}</p>
  <div class="dn-filters">
    <label>{{ __("Location") }}<select v-model="location" data-cy="editor-location">
      <option value="">{{ __("Select a location") }}</option><option v-for="l in locations" :value="l.id" :key="l.id">{{ l.label }}</option>
    </select></label>
    <label>{{ __("Plan version") }}<select v-model="active" data-cy="editor-versions">
      <option value="">{{ __("Select a plan") }}</option><option v-for="row in plans" :key="row.name" :value="row.name">
        {{ row.display_name }} · {{ __(row.status) }} · {{ row.revision }}
      </option>
    </select></label>
    <button type="button" :disabled="!location || busy" data-cy="editor-new" @click="newPlan">{{ __("New draft") }}</button>
    <button type="button" v-if="draft" :disabled="busy || readonly" data-cy="editor-save" @click="savePlan">{{ __("Save draft") }}</button>
    <button type="button" v-if="draft?.status==='Archived'" :disabled="busy" @click="publishPlan(true)">{{ __("Restore version") }}</button>
    <button type="button" class="dn-primary" v-if="draft && !readonly" :disabled="busy || draft.processing_state!=='Ready'" data-cy="editor-publish" @click="publishPlan(false)">{{ __("Publish") }}</button>
  </div>

  <template v-if="draft">
    <div class="dn-editor-layout">
      <aside class="dn-editor-tools">
        <form v-if="!readonly" @submit.prevent="upload">
          <label>{{ __("Background file") }}<input type="file" accept="image/png,image/jpeg,image/webp,application/pdf" @change="fileChange" data-cy="editor-file"></label>
          <label>{{ __("PDF page") }}<input v-model.number="page" type="number" min="1"></label>
          <button type="submit" :disabled="!file || busy" data-cy="editor-upload">{{ __("Upload background") }}</button>
        </form>
        <p v-if="draft.processing_state==='Pending'">{{ __("Preparing the background…") }}</p>
        <p v-if="draft.processing_state==='Failed'">{{ __("The background could not be processed.") }}</p>
        <div v-if="draft.width && !readonly">
          <h2>{{ __("Tools") }}</h2>
          <div class="dn-editor-buttons"><button v-for="entry in tools" :key="entry.id" type="button" :aria-pressed="tool===entry.id"
            @click="changeTool(entry.id)">{{ entry.label }}</button></div>
          <button v-if="tool==='polygon'" type="button" :disabled="polygon.length<3" @click="closePolygon">{{ __("Finish polygon") }}</button>
          <label class="dn-check"><input type="checkbox" v-model="snap">{{ __("Snap to grid") }}</label>
          <label v-if="snap">{{ __("Grid spacing") }}<input v-model.number="step" min="1" type="number"></label>
          <div class="dn-pills"><button type="button" :disabled="!undo.length" @click="historyStep(false)">{{ __("Undo") }}</button>
            <button type="button" :disabled="!redo.length" @click="historyStep(true)">{{ __("Redo") }}</button></div>
          <h2>{{ __("Layers") }}</h2>
          <label v-for="layer in layers" :key="layer.id" class="dn-check">
            <input v-model="layer.visible" type="checkbox" @change="render">{{ layer.label }}
          </label>
          <button type="button" @click="addLayer">{{ __("Add layer") }}</button>
        </div>
      </aside>
      <div class="dn-editor-canvas">
        <div class="dn-pills" v-if="draft.width">
          <button type="button" :aria-label="__('Zoom out')" @click="zoomBy(0.8)">−</button>
          <button type="button" @click="zoom=1;render()">{{ Math.round(zoom*100) }}%</button>
          <button type="button" :aria-label="__('Zoom in')" @click="zoomBy(1.25)">+</button>
          <label class="dn-check"><input type="checkbox" v-model="preview" @change="render">{{ __("Preview plan") }}</label>
        </div>
        <div ref="canvas" class="dn-konva" data-cy="plan-canvas"></div>
      </div>
      <aside class="dn-editor-inspector">
        <template v-if="selected">
          <h2>{{ __("Selected object") }}</h2>
          <label>{{ __("Label") }}<input :value="selected.label" :disabled="readonly" @change="editSelection('label', $event)" data-cy="shape-label"></label>
          <label>{{ __("Resource") }}<select :value="selected.resource || ''" :disabled="readonly" @change="editSelection('resource', $event)" data-cy="shape-resource">
            <option value="">{{ __("None") }}</option><option v-for="r in resources" :value="r.id" :key="r.id">{{ r.label }}</option>
          </select></label>
          <label>{{ __("Layer") }}<select :value="selected.layer_key || ''" :disabled="readonly" @change="editSelection('layer_key', $event)">
            <option value="">{{ __("Default layer") }}</option><option v-for="l in layers" :value="l.id" :key="l.id">{{ l.label }}</option>
          </select></label>
          <div v-if="selected.shape!=='polygon'" class="dn-position">
            <label v-for="field in geometryFields" :key="field.id">{{ field.label }}
              <input type="number" step="any" :value="selected[field.id]" :disabled="readonly" @change="editSelection(field.id, $event)">
            </label>
          </div>
          <button type="button" v-if="!readonly" @click="duplicate">{{ __("Duplicate object") }}</button>
          <button type="button" v-if="!readonly" @click="remove">{{ __("Remove object") }}</button>
        </template>
        <p v-else>{{ __("Select an object or add a shape.") }}</p>
        <form v-if="!readonly && draft.width" @submit.prevent="batch">
          <h2>{{ __("Place existing resources") }}</h2>
          <label>{{ __("Resource Type") }}<select v-model="bulkType">
            <option value="">{{ __("All types") }}</option><option v-for="type in resourceTypes" :key="type.id" :value="type.id">{{ type.label }}</option>
          </select></label>
          <label>{{ __("Columns") }}<input type="number" min="1" max="50" v-model.number="columns"></label>
          <button type="submit">{{ __("Place in a grid") }}</button>
        </form>
        <form v-if="!readonly && draft.width && bulkType" @submit.prevent="batchCreate">
          <h2>{{ __("Create and place resources") }}</h2>
          <label>{{ __("Code prefix") }}<input v-model.trim="codePrefix" maxlength="40" required></label>
          <label>{{ __("Quantity") }}<input type="number" min="1" max="250" v-model.number="count"></label>
          <button type="submit" :disabled="busy">{{ __("Create and place") }}</button>
        </form>
      </aside>
    </div>
  </template>
</main>
</template>

<script setup lang="ts">
import Konva from "konva";
import {gridPositions} from "./map_math.mjs";
import {computed, nextTick, onMounted, onUnmounted, ref, shallowRef, watch} from "vue";
import {__, call, loadMessages, post, requestId} from "./client";

type Shape = {object_key:string; resource:string|null; zone:string|null; shape:string; x:number;y:number; width:number;
    height:number;rotation:number;points:number[][];label:string;layer_key:string|null};
const locations=ref<any[]>([]),plans=ref<any[]>([]),resources=ref<any[]>([]), layers=ref<any[]>([]);
const objects=ref<Shape[]>([]),polygon=ref<number[][]>([]),undo=ref<Shape[][]>([]),redo=ref<Shape[][]>([]);
const location=ref(""),active=ref(""),selectedId=ref(""),tool=ref("pointer"), error=ref(""),notice=ref("");
const bulkType=ref(""),codePrefix=ref(""),count=ref(10),columns=ref(5);
const busy=ref(false),snap=ref(false),step=ref(10),zoom=ref(1),page=ref(1),preview=ref(false);
const file=ref<File|null>(null),draft=ref<any>(null),canvas=ref<HTMLElement>();
const image=shallowRef<HTMLImageElement>();
let stage:Konva.Stage|undefined;
let observer: ResizeObserver|undefined;
let timer:number|undefined;
let ignoreActive = false;
const selected=computed(()=>objects.value.find(o=>o.object_key===selectedId.value));
const readonly=computed(()=>draft.value?.status!=="Draft");
const resourceTypes=computed(()=>[...new Map(resources.value.map(r=>[r.type,{id:r.type,label:r.type_label}])).values()]);
const tools=[{id:"pointer",label:__("Select")},{id:"rectangle",label:__("Rectangle")},{id:"polygon",label:__("Polygon")},
    {id:"marker",label:__("Marker")},{id:"text",label:__("Text")},{id:"pan",label:__("Pan")}];
const geometryFields=[{id:"x",label:__("X")},{id:"y",label:__("Y")},{id:"width",label:__("Width")},
    {id:"height",label:__("Height")},{id:"rotation",label:__("Rotation")}];

async function run<T>(work:()=>Promise<T>,message?:string){
    error.value="";notice.value="";busy.value=true;
    try{const result=await work();if(message)notice.value=message;return result;}
    catch(e){error.value=(e as Error).message;return undefined;}
    finally{busy.value=false;}
}
function fileChange(e:Event){file.value=(e.target as HTMLInputElement).files?.[0]||null;}
async function fetchPlans(){if(location.value)plans.value=await call("maps.list_drafts",{location:location.value});}
watch(location,()=>run(async()=>{
    active.value="";draft.value=null;objects.value=[];plans.value=[];
    await fetchPlans();
    const result=await call("resources.search",{location:location.value});
    resources.value=result.resources.filter((r:any)=>r.capabilities.includes("Map"));
}));
watch(active,()=>{if(active.value&&!ignoreActive)run(async()=>setPlan(await call("maps.get_editor",{plan:active.value})));});
async function setPlan(record:any){
    draft.value=record;objects.value=record.objects;layers.value=record.layers;
    selectedId.value="";polygon.value=[];undo.value=[];redo.value=[];
    if(active.value!==record.id){ignoreActive=true;active.value=record.id;await nextTick();ignoreActive=false;}
    await nextTick();
    image.value=undefined;
    if(record.background){const loaded=new Image();loaded.onload=()=>{image.value=loaded;render();};loaded.src=record.background;}
    render();
}
async function newPlan(){await run(async()=>{
    const r=await post("maps.create_draft",{location:location.value});await setPlan(r);await fetchPlans();
},__("Draft created."));}
async function upload(){await run(async()=>{
    if(!file.value)return;
    const form=new FormData();form.set("file",file.value);form.set("plan",active.value);
    form.set("revision",String(draft.value.revision));form.set("page",String(page.value));
    const r=await call("maps.upload",form as any,"POST");
    draft.value=r; clearTimeout(timer);timer=window.setTimeout(checkRender,600);
});}
async function checkRender(){
    if(!active.value)return;
    await run(async()=>{
        const r=await call("maps.get_editor",{plan:active.value});
        if(r.processing_state==="Pending")timer=window.setTimeout(checkRender,900);
        else await setPlan(r);
    });
}
async function savePlan(){return run(async()=>{
    const r=await post("maps.save_draft",{plan:active.value,revision:draft.value.revision,objects:objects.value,layers:layers.value});
    // Keep selection and undo history across a save.
    draft.value=r;await fetchPlans();return r;
},__("Draft saved."));}
async function publishPlan(restore:boolean){
    if(!restore && !(await savePlan()))return;
    await run(async()=>{
        await post("maps.publish",{plan:active.value,revision:draft.value.revision,restore:Number(restore)});
        await setPlan(await call("maps.get_editor",{plan:active.value}));await fetchPlans();
    },__("Plan published."));
}
const clone=(value:Shape[])=>JSON.parse(JSON.stringify(value));
function remember(){undo.value=[...undo.value.slice(-39),clone(objects.value)];redo.value=[];}
function historyStep(forward:boolean){
    const from=forward?redo:undo,to=forward?undo:redo;
    const data=from.value.pop();if(!data)return;
    to.value.push(clone(objects.value));objects.value=data;render();
}
function editSelection(field:string,event:Event){
    if(!selected.value)return;
    const control=event.target as HTMLInputElement|HTMLSelectElement;
    const value=control instanceof HTMLSelectElement ? control.value || null :
        control.type==="number" ? control.valueAsNumber : control.value;
    if(Number.isNaN(value))return;
    remember();
    Object.assign(selected.value,{[field]:value});
    render();
}
function addLayer(){
    const label=window.prompt(__("Layer name"));if(!label)return;
    layers.value.push({id:requestId(),label,visible:true});render();
}
function number(v:number){return snap.value?Math.round(v/Math.max(1,step.value))*Math.max(1,step.value):Math.round(v*10)/10;}
function fresh(shape:string,x:number,y:number):Shape{return {object_key:requestId(),resource:null,zone:null,shape,x,y,
    width:Math.min(58,draft.value.width/4),height:Math.min(36,draft.value.height/4),rotation:0,points:[],label:"",layer_key:null};}
function changeTool(value:string){tool.value=value;polygon.value=[];render();}
function closePolygon(){
    if(polygon.value.length<3)return;remember();
    const item=fresh("polygon",polygon.value[0][0],polygon.value[0][1]);item.points=polygon.value;
    polygon.value=[];objects.value.push(item);selectedId.value=item.object_key;tool.value="pointer";render();
}
function zoomBy(n:number){zoom.value=Math.min(4,Math.max(1,zoom.value*n));render();}
function duplicate(){
    if(!selected.value)return;remember();const item=JSON.parse(JSON.stringify(selected.value)) as Shape;
    item.object_key=requestId();item.resource=null;item.x+=8;item.y+=8;item.points=item.points.map(([x,y])=>[x+8,y+8]);
    objects.value.push(item);selectedId.value=item.object_key;render();
}
function remove(){remember();objects.value=objects.value.filter(x=>x.object_key!==selectedId.value);selectedId.value="";render();}
function batchShapes(entries:any[]){
    if(!entries.length){notice.value=__("All matching resources are already on the plan.");return;}
    remember();
    const col=Math.max(1,Math.min(50,columns.value));
    const layout=gridPositions(entries.length,col,draft.value.width,draft.value.height);
    for(const [i,entry] of entries.entries()){
        const r=fresh("rectangle",layout[i].x,layout[i].y);
        Object.assign(r,layout[i],{resource:entry.id,label:entry.label});objects.value.push(r);
    }
    render();
}
function batch(){
    const unplaced=resources.value.filter(r=>!objects.value.some(o=>o.resource===r.id)&&(!bulkType.value||r.type===bulkType.value));
    batchShapes(unplaced.slice(0,250));
}
async function batchCreate(){await run(async()=>{
    const items=Array.from({length:Math.max(1,Math.min(250,count.value))},
        (_,i)=>({code:codePrefix.value+"-"+String(i+1).padStart(2,"0")}));
    const made=await post("resources.bulk_create",{location:location.value,resource_type:bulkType.value,items,request_id:requestId()});
    const result=await call("resources.search",{location:location.value});
    resources.value=result.resources.filter((r:any)=>r.capabilities.includes("Map"));
    batchShapes(made.map((r:any)=>({id:r.name,label:r.label})));
});}
function render(){
    if(!canvas.value||!draft.value?.width)return;
    stage?.destroy();
    const width=Math.max(320,canvas.value.clientWidth);
    const smallScale=Math.min(1,width/draft.value.width);
    stage=new Konva.Stage({container:canvas.value,width,height:Math.max(260,draft.value.height*smallScale),
        scaleX:smallScale*zoom.value,scaleY:smallScale*zoom.value,draggable:tool.value==="pan"});
    const layer=new Konva.Layer();
    if(image.value)layer.add(new Konva.Image({image:image.value,width:draft.value.width,height:draft.value.height,listening:false}));
    let focused:Konva.Node|undefined;
    for(const r of objects.value){
        if(layers.value.some(l=>l.id===r.layer_key&&!l.visible))continue;
        const move=!readonly.value&&!preview.value&&tool.value==="pointer";
        const attrs={x:r.x,y:r.y,rotation:r.rotation,fill:"rgba(30,125,110,0.34)",stroke:"#116757",strokeWidth:1.8,draggable:move};
        let object:Konva.Shape;
        if(r.shape==="rectangle")object=new Konva.Rect({...attrs,width:r.width,height:r.height,offsetX:r.width/2,offsetY:r.height/2});
        else if(r.shape==="polygon")object=new Konva.Line({...attrs,x:0,y:0,rotation:0,points:r.points.flat(),closed:true});
        else if(r.shape==="marker")object=new Konva.Circle({...attrs,radius:12});
        else object=new Konva.Text({...attrs,text:r.label,strokeWidth:0,fill:preview.value?"#143e36":"#126f60",fontSize:16});
        if(r.object_key===selectedId.value)focused=object;
        object.on("click tap",(event)=>{event.cancelBubble=true;if(tool.value==="pointer"&&!preview.value){selectedId.value=r.object_key;render();}});
        object.on("dragend",()=>{
            remember();
            if(r.shape==="polygon"){const dx=number(object.x()),dy=number(object.y());r.points=r.points.map(([x,y])=>[x+dx,y+dy]);}
            else {r.x=number(object.x());r.y=number(object.y());}
            selectedId.value=r.object_key;render();
        });
        layer.add(object);
        if(r.label&&r.shape!=="text")layer.add(new Konva.Text({x:r.x-45,y:r.y-6,width:90,align:"center",text:r.label,
            fill:"#143e36",fontSize:11,listening:false}));
    }
    if(polygon.value.length)layer.add(new Konva.Line({points:polygon.value.flat(),stroke:"#116757",strokeWidth:2,listening:false}));
    if(focused instanceof Konva.Rect && !readonly.value && !preview.value){
        const tr=new Konva.Transformer({nodes:[focused],flipEnabled:false,anchorSize:7});
        tr.on("transformend",()=>{
            if(!selected.value||!focused)return;
            remember();const rect=focused as Konva.Rect;
            selected.value.width=number(rect.width()*rect.scaleX());selected.value.height=number(rect.height()*rect.scaleY());
            selected.value.rotation=number(rect.rotation());selected.value.x=number(rect.x());selected.value.y=number(rect.y());render();
        });layer.add(tr);
    }
    stage.on("click tap",(event)=>{
        if(readonly.value||preview.value||event.target!==stage||!stage)return;
        if(tool.value==="pointer"){selectedId.value="";render();return;}
        if(tool.value==="pan")return;
        const pos=stage.getRelativePointerPosition();if(!pos)return;
        const x=number(pos.x),y=number(pos.y);
        if(tool.value==="polygon"){polygon.value.push([x,y]);render();return;}
        remember();const o=fresh(tool.value,x,y);objects.value.push(o);selectedId.value=o.object_key;tool.value="pointer";render();
    });
    stage.add(layer);
}
onMounted(async()=>{
    locations.value=await run(()=>call("locations.list_allowed"))||[];
    if(locations.value.length===1)location.value=locations.value[0].id;
    observer=new ResizeObserver(()=>{if(canvas.value)render();});
    watch(canvas,(node,prior)=>{if(prior)observer?.unobserve(prior);if(node)observer?.observe(node);});
});
onUnmounted(()=>{observer?.disconnect();clearTimeout(timer);stage?.destroy();});
</script>
