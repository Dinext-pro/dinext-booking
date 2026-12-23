<template>
<main class="dn-booking">
  <div class="dn-booking-toolbar">
    <div class="dn-heading">
      <h1>{{ __("Resource booking") }}</h1>
      <p v-if="originLabel">{{ originLabel }}</p>
    </div>
    <nav class="dn-pills" :aria-label="__('Booking views')">
      <button v-for="tab in tabs" :key="tab.id" type="button" :aria-pressed="view === tab.id"
        :class="{active:view === tab.id}" @click="chooseView(tab.id)">{{ tab.label }}</button>
    </nav>
  </div>
  <p v-if="error" class="dn-notice dn-error" role="alert">{{ error }}</p>
  <div v-if="bundleConflict?.alternatives?.length" class="dn-pills">
    <span>{{ __("Replace the unavailable resource") }}</span>
    <button v-for="choice in bundleConflict.alternatives" :key="choice.id" type="button"
      @click="replaceUnavailable(choice)">{{ choice.label }}</button>
  </div>
  <p v-if="notice" class="dn-notice" role="status">{{ notice }}</p>

  <section v-if="isSearch" class="dn-search-panel">
    <div class="dn-filters">
      <label>{{ __("Location") }}
        <select v-model="location" data-cy="booking-location">
          <option value="">{{ __("Select a location") }}</option>
          <option v-for="p in locations" :key="p.id" :value="p.id">{{ p.label }}</option>
        </select>
      </label>
      <label>{{ __("Start") }}<input type="datetime-local" :step="60" v-model="start" data-cy="booking-start"></label>
      <label>{{ __("End") }}<input type="datetime-local" :step="60" v-model="end" data-cy="booking-end"></label>
      <label>{{ __("Resource Type") }}<select v-model="category"><option value="">{{ __("All types") }}</option>
        <option v-for="c in types" :key="c.id" :value="c.id">{{ c.label }}</option></select></label>
      <button type="button" class="dn-primary" :disabled="!location || busy" @click="reload">{{ __("Find resources") }}</button>
    </div>
    <div class="dn-filters dn-secondary" v-if="resources.length">
      <label>{{ __("Search resources") }}<input type="search" v-model.trim="search" :placeholder="__('Name or code')"></label>
      <label v-if="usesCapacity">{{ __("Minimum capacity") }}<input type="number" min="0" v-model.number="capacity"></label>
      <label v-for="field in featureFilters" :key="field.id">{{ field.label }}
        <select v-if="field.type === 'Boolean'" v-model="featureValues[field.id]">
          <option value="">{{ __("Any") }}</option><option value="true">{{ __("Yes") }}</option><option value="false">{{ __("No") }}</option>
        </select>
        <select v-else-if="field.options.length" v-model="featureValues[field.id]">
          <option value="">{{ __("Any") }}</option><option v-for="option in field.options" :key="option.value" :value="option.value">{{ option.label }}</option>
        </select>
        <input v-else v-model="featureValues[field.id]" :type="['Integer','Decimal'].includes(field.type) ? 'number' : 'text'">
      </label>
      <label class="dn-check"><input type="checkbox" v-model="availableOnly">{{ __("Free only") }}</label>
    </div>

    <div v-if="location && !resources.length && !busy" class="dn-empty">{{ __("No resources are available in this location.") }}</div>
    <div v-else-if="location" class="dn-booking-grid">
      <div class="dn-map-pane">
        <div v-if="view==='map' && plan" class="dn-map-tools">
          <button type="button" :aria-label="__('Zoom out')" @click="zoomBy(0.8)">−</button>
          <button type="button" :aria-label="__('Reset zoom')" @click="resetViewport">{{ Math.round(zoom*100) }}%</button>
          <button type="button" :aria-label="__('Zoom in')" @click="zoomBy(1.25)">+</button>
        </div>
        <svg v-if="view==='map' && plan" class="dn-map" :viewBox="viewBox" :aria-label="__('Floor plan')"
          @wheel.prevent="zoomBy($event.deltaY < 0 ? 1.08 : 0.92)" @pointerdown="panStart" @pointermove="panMove"
          @pointerup="panEnd" @pointercancel="panEnd">
          <image :href="plan.background" :width="plan.width" :height="plan.height" x="0" y="0" />
          <g v-for="s in visibleShapes" :key="s.object_key" :class="['dn-shape', s.resource ? ('dn-' + state(s.resource)) : 'dn-area',
            { selected: selected?.id === s.resource }]" :tabindex="s.resource ? 0 : -1"
            :aria-label="s.resource ? resourceLabel(s.resource) : s.label" :role="s.resource ? 'button' : 'presentation'"
            @click.stop="s.resource && selectResource(s.resource)" @keydown.enter.prevent="s.resource && selectResource(s.resource)"
            @keydown.space.prevent="s.resource && selectResource(s.resource)">
            <rect v-if="s.shape==='rectangle'" :x="s.x-s.width/2" :y="s.y-s.height/2" :width="s.width" :height="s.height"
              :transform="'rotate('+s.rotation+' '+s.x+' '+s.y+')'" rx="3"/>
            <polygon v-else-if="s.shape==='polygon'" :points="s.points.map((p)=>p.join(',')).join(' ')"/>
            <circle v-else-if="s.shape==='marker'" :cx="s.x" :cy="s.y" r="12"/>
            <text v-if="s.label || s.shape==='text'" :x="s.x" :y="s.y+4" text-anchor="middle">{{ s.label }}</text>
            <title v-if="s.resource">{{ resourceLabel(s.resource) }}</title>
          </g>
        </svg>
        <div v-if="view==='map' && !plan" class="dn-empty">{{ __("No floor plan has been published.") }}</div>
        <ul v-if="view!=='map' || !plan || unplaced.length || showList" class="dn-resource-list">
          <li v-for="r in (view==='map' && plan && !showList ? unplaced : filtered)" :key="r.id">
            <button type="button" :class="{selected:selected?.id===r.id}" @click="selectResource(r.id)" :data-cy="'resource-'+r.code">
              <strong>{{ r.label }}</strong><span class="dn-state" :class="'dn-'+r.state">{{ stateLabel(r.state) }}</span>
              <time v-if="view==='schedule'">{{ formatTime(displayStart, zone) }} – {{ formatTime(displayEnd, zone) }}</time>
            </button>
          </li>
        </ul>
        <div class="dn-legend" v-if="view==='map' && plan">
          <span v-for="code in states" :key="code" class="dn-state" :class="'dn-'+code">{{ stateLabel(code) }}</span>
          <button type="button" @click="showList=!showList">{{ showList ? __("Hide list") : __("Show list") }}</button>
        </div>
      </div>
      <aside class="dn-details">
        <template v-if="selected">
          <h2>{{ selected.label }}</h2>
          <span class="dn-state" :class="'dn-'+selected.state">{{ stateLabel(selected.state) }}</span>
          <p v-if="selected.description">{{ selected.description }}</p>
          <p v-if="selected.pickup_location">{{ __("Pickup location") }} · {{ selected.pickup_location }}</p>
          <p v-if="selected.capacity">{{ __("Capacity") }} · {{ selected.capacity }}</p>
          <p v-if="selected.occupants?.length">{{ selected.occupants.join(", ") }}</p>
          <dl v-if="selected.features?.length" class="dn-features">
            <template v-for="f in selected.features" :key="f.id"><dt>{{ f.label }}</dt><dd>{{ featureText(f) }}</dd></template>
          </dl>
          <button type="button" @click="favorite">{{ favoriteIds.includes(selected.id) ? __("Remove favorite") : __("Add to favorites") }}</button>
          <button type="button" v-if="selected.state === 'free' && selected.can_book" class="dn-primary" data-cy="booking-add"
            @click="add(selected)">{{ __("Add to booking") }}</button>
          <button type="button" v-if="selected.can_book && selected.capabilities.includes('Waitlist')" @click="joinQueue">
            {{ __("Join waiting list") }}</button>
          <button type="button" v-if="selected.state !== 'free'" @click="suggest">{{ __("Find an alternative") }}</button>
          <button type="button" @click="incidentOpen = !incidentOpen">{{ __("Report a problem") }}</button>
          <form v-if="incidentOpen" @submit.prevent="reportIncident">
            <label>{{ __("Problem description") }}<textarea v-model="incidentText" required></textarea></label>
            <button type="submit">{{ __("Send report") }}</button>
          </form>
          <button type="button" @click="showPolicy">{{ __("Effective policy") }}</button>
          <dl v-if="policy" class="dn-policy"><template v-for="(value,key) in policy.values" :key="key">
            <dt>{{ __(String(key)) }}</dt>
            <dd>
              <span>{{ typeof value === 'boolean' ? (value ? __('Yes') : __('No')) : value }}</span>
              <small v-if="policy.sources?.[key]">
                {{ __("Policy source") }} · {{ policySourceLabel(policy.sources[key]) }}
              </small>
            </dd>
          </template></dl>
        </template>
        <p v-else>{{ __("Select a resource on the plan or in the list.") }}</p>

        <form v-if="bundle.length" class="dn-bundle" @submit.prevent="submit">
          <h3>{{ editing ? __("Move booking") : __("Booking request") }}</h3>
          <div v-for="(line,i) in bundle" :key="line.key" class="dn-line">
            <strong>{{ line.label }}</strong><button type="button" @click="bundle.splice(i,1)" :aria-label="__('Remove resource')">×</button>
            <label v-if="coordinator">{{ __("Recipient") }}<input type="email" v-model="line.beneficiary" list="dn-team"></label>
            <label v-if="line.choices.includes('Relocation')">{{ __("Destination") }}
              <select v-model="line.destination"><option value="">{{ __("Use pickup location") }}</option>
                <option v-for="dest in bundle.filter(d=>d.resource!==line.resource)" :key="dest.key" :value="dest.resource">{{ dest.label }}</option>
              </select>
            </label>
          </div>
          <datalist id="dn-team"><option v-for="member in team" :key="member.id" :value="member.id">{{ member.label }}</option></datalist>
          <button v-if="team.length && coordinator" type="button" @click="suggestTeam">{{ __("Find nearby places for the team") }}</button>
          <label>{{ __("Purpose") }}<input v-model.trim="purpose" maxlength="140"></label>
          <label v-if="usesCapacity">{{ __("Participants") }}<input type="number" v-model.number="participantCount" min="0"></label>
          <label class="dn-check" v-if="calendarEnabled && bundle.some(b=>b.choices.includes('Calendar')) && !eventId && !editing">
            <input type="checkbox" v-model="createEvent">{{ __("Create a calendar event") }}
          </label>
          <label v-if="!eventId && !editing && bundle.every(b=>b.choices.includes('Recurrence'))">{{ __("Repeat") }}
            <select v-model="repeat"><option value="">{{ __("Once") }}</option><option value="DAILY">{{ __("Daily") }}</option>
              <option value="WEEKLY">{{ __("Weekly") }}</option><option value="MONTHLY">{{ __("Monthly") }}</option></select>
          </label>
          <template v-if="repeat">
            <label>{{ __("Occurrences") }}<input type="number" min="2" max="250" v-model.number="repeatCount"></label>
            <label class="dn-check"><input type="checkbox" v-model="skipHolidays">{{ __("Skip holidays") }}</label>
            <button type="button" @click="seriesPreview">{{ __("Preview series") }}</button>
            <ol v-if="occurrences.length">
              <li v-for="row in occurrences" :key="row.starts_at">
                {{ formatTime(row.starts_at,zone) }} <template v-if="row.conflict">· {{ row.conflict.message }}</template>
                <label v-if="row.conflict" class="dn-check"><input v-model="excluded" :value="datetimeParts(row.starts_at,zone).slice(0,10)" type="checkbox">{{ __("Exclude this date") }}</label>
              </li>
            </ol>
          </template>
          <label v-if="editingSeries">{{ __("Change occurrences") }}
            <select v-model="editScope">
              <option value="one">{{ __("This occurrence") }}</option>
              <option value="future">{{ __("This and future occurrences") }}</option>
              <option value="all">{{ __("All future occurrences") }}</option>
            </select>
          </label>
          <button class="dn-primary" :disabled="busy" data-cy="booking-confirm" type="submit">{{ editing ? __("Submit move") : __("Confirm booking") }}</button>
        </form>
      </aside>
    </div>
    <div v-else class="dn-empty">{{ __("Choose a location to see its resources.") }}</div>
  </section>

  <section v-if="['my','calendar'].includes(view)" class="dn-records">
    <h2>{{ view==='calendar' ? __("Booking calendar") : __("My bookings") }}</h2>
    <p v-if="!bookings.length" class="dn-empty">{{ __("You have no bookings to show.") }}</p>
    <article v-for="b in bookings" :key="b.booking" class="dn-record" :data-booking="b.booking">
      <header><strong>{{ b.purpose || __("Booking") }}</strong><span>{{ __(b.status) }}</span></header>
      <p>{{ formatTime(b.starts_at,b.timezone || zone) }} – {{ formatTime(b.ends_at,b.timezone || zone) }}</p>
      <ul><li v-for="i in b.items" :key="i.id">{{ i.label }} · {{ __(i.status) }}
        <template v-if="i.mine">
          <button type="button" v-if="i.status==='Confirmed'" @click="checkIn(i.id)">{{ __("Check in") }}</button>
          <button type="button" v-if="['Checked In','Confirmed'].includes(i.status)" @click="checkOut(i.id)">{{ __("Release now") }}</button>
        </template>
      </li></ul>
      <template v-if="b.project && path.startsWith('/app')">
        <button type="button" :aria-expanded="materials?.booking===b.booking" @click="toggleMaterials(b.booking)">
          {{ __("Meeting notes and documents") }}
        </button>
        <div v-if="materials?.booking===b.booking">
          <ul v-if="materials.meeting_notes.length || materials.documents.length">
            <li v-for="note in materials.meeting_notes" :key="note">
              <a :href="'/app/meeting-notes/'+encodeURIComponent(note)">{{ note }}</a>
            </li>
            <li v-for="document in materials.documents" :key="document.revision">
              <a :href="documentUrl(document)">{{ document.title }}</a>
            </li>
          </ul>
          <p v-else>{{ __("No linked meeting notes or documents.") }}</p>
          <button type="button" v-if="materials.can_link_meeting" @click="linkMeeting(b.booking)">
            {{ __("Link meeting notes") }}
          </button>
        </div>
      </template>
      <div v-if="b.own && ['Confirmed','Pending Approval','In Use','Partially Completed'].includes(b.status)" class="dn-pills">
        <button type="button" v-if="b.status==='Confirmed' && !b.has_move" @click="edit(b)">{{ __("Move booking") }}</button>
        <button type="button" v-if="b.can_extend" @click="openExtension(b)">{{ __("Extend booking") }}</button>
        <button type="button" v-if="b.has_move" @click="withdrawMove(b.booking,b.pending_extension)">
          {{ b.pending_extension ? __("Withdraw pending extension") : __("Withdraw pending move") }}
        </button>
        <button type="button" @click="cancel(b.booking,0)">{{ __("Cancel booking") }}</button>
        <button type="button" v-if="b.event" @click="cancel(b.booking,1)">{{ __("Release resources and keep meeting") }}</button>
        <button type="button" v-if="b.series" @click="cancelSeries(b.booking)">{{ __("Cancel this and future occurrences") }}</button>
      </div>
      <form v-if="extending===b.booking" class="dn-pills" @submit.prevent="extend(b.booking)">
        <label>{{ __("New end time") }}<input type="datetime-local" v-model="extendTo" required></label>
        <button type="submit" :disabled="busy">{{ __("Extend booking") }}</button>
        <button type="button" @click="extending=''">{{ __("Cancel") }}</button>
      </form>
    </article>
  </section>

  <section v-if="view==='queue'" class="dn-records">
    <h2>{{ __("Waiting list") }}</h2>
    <p v-if="!queue.length" class="dn-empty">{{ __("You have no waiting list entries.") }}</p>
    <article v-for="entry in queue" :key="entry.id" class="dn-record">
      <header><strong>{{ entry.resource || entry.location }}</strong><span>{{ __(entry.status) }}</span></header>
      <p>{{ formatTime(entry.starts_at,zone) }} – {{ formatTime(entry.ends_at,zone) }}</p>
      <button type="button" v-if="entry.status==='Offered'" @click="respond(entry.id,1)">{{ __("Accept offer") }}</button>
      <button type="button" v-if="['Offered','Waiting'].includes(entry.status)" @click="respond(entry.id,0)">{{ __("Leave waiting list") }}</button>
    </article>
  </section>
  <section v-if="view==='equipment'" class="dn-records">
    <h2>{{ __("Equipment in my custody") }}</h2>
    <p v-if="!equipment.length" class="dn-empty">{{ __("You have no issued equipment.") }}</p>
    <article v-for="item in equipment" :key="item.item" class="dn-record">
      <header><strong>{{ item.resource }}</strong><span>{{ __(item.status) }}</span></header>
      <p>{{ __("Return by") }} · {{ formatTime(item.return_by,zone) }}</p>
    </article>
  </section>
  <section v-if="view==='assignments'" class="dn-records">
    <h2>{{ __("Assigned resources") }}</h2>
    <p v-if="!assignments.length" class="dn-empty">{{ __("You have no assigned resources.") }}</p>
    <article v-for="item in assignments" :key="item.id" class="dn-record">
      <header><strong>{{ item.label }}</strong><span>{{ item.location }}</span></header>
      <p>{{ formatTime(item.starts_at,zone) }} – {{ formatTime(item.ends_at,zone) || __("Without end date") }}</p>
      <form class="dn-pills" @submit.prevent="releaseAssignment(item)">
        <label>{{ __("Start") }}<input type="datetime-local" v-model="releaseStart" required></label>
        <label>{{ __("End") }}<input type="datetime-local" v-model="releaseEnd" required></label>
        <button type="submit">{{ __("Open for booking") }}</button>
      </form>
      <ul><li v-for="part in item.releases" :key="part.id">
        {{ formatTime(part.starts_at,zone) }} – {{ formatTime(part.ends_at,zone) }}
        <button type="button" @click="revokeAssignment(part.id)">{{ __("Withdraw release") }}</button>
      </li></ul>
    </article>
  </section>
  <section v-if="view==='qr' && qr" class="dn-records">
    <h2>{{ qr.label }}</h2>
    <p v-if="!qr.items.length">{{ __("No active booking was found for this resource.") }}</p>
    <article v-for="i in qr.items" :key="i.id" class="dn-record">
      <p>{{ formatTime(i.starts_at,zone) }}</p>
      <button type="button" class="dn-primary" @click="checkIn(i.id)">{{ __("Confirm arrival") }}</button>
    </article>
  </section>
</main>
</template>

<script setup lang="ts">
import {computed, onMounted, onUnmounted, ref, watch} from "vue";
import {__, call, datetimeParts, formatTime, futureDefault, post, requestId} from "./client";

const props = defineProps<{initial?: {locations: any[]; preferences: any; capabilities: any}}>();
const params = new URL(window.location.href).searchParams;
const eventId = params.get("event");
let linkedBooking = "";
const projectId = params.get("project");
const assetId = params.get("asset");
let initialResource = "";
const path = window.location.pathname;
const token = path.includes("/booking/resource/") ? decodeURIComponent(path.split("/").pop() || "") : "";
const reservationId = path.includes("/booking/reservation/") ? decodeURIComponent(path.split("/").pop() || "") : "";
const views: Record<string, string> = {my:"my", waitlist:"queue", assignments:"assignments", equipment:"equipment", favorites:"favorites", resource:"qr", reservation:"my"};
const view = ref(views[path.split("/")[2]] || "map");
const tabs = [{id:"map",label:__("Map")},{id:"list",label:__("List")},{id:"schedule",label:__("Schedule")},
    {id:"calendar",label:__("Calendar")},{id:"my",label:__("My bookings")},{id:"favorites",label:__("Favorites")},
    {id:"queue",label:__("Waiting list")},{id:"assignments",label:__("Assigned resources")},{id:"equipment",label:__("Equipment")}];
const states = ["free","mine","busy","held","assigned","partial","unavailable"];
const labels: Record<string,string> = {free:__("Free"),mine:__("My booking"),busy:__("Busy"),held:__("On hold"),
    assigned:__("Assigned"),partial:__("Partly busy"),unavailable:__("Unavailable")};
const stateLabel = (key: string) => labels[key] || labels.unavailable;
const bundleConflict = ref<{resource: string, alternatives: {id: string, label: string}[]} | null>(null);
const resources = ref<any[]>([]), locations = ref<any[]>([]), bookings = ref<any[]>([]), bundle = ref<any[]>([]);
const queue = ref<any[]>([]), equipment = ref<any[]>([]), team = ref<any[]>([]), favoriteIds = ref<string[]>([]);
const materials = ref<{
    booking: string,
    meeting_notes: string[],
    documents: {document: string, revision: string, title: string}[],
    can_link_meeting: boolean,
} | null>(null);
const assignments = ref<any[]>([]), releaseStart = ref(""), releaseEnd = ref("");
const occurrences = ref<any[]>([]), excluded = ref<string[]>([]), featureFilters = ref<any[]>([]), featureValues = ref<Record<string,string|number>>({});
const plan = ref<any>(null), selected = ref<any>(null), policy = ref<any>(null), qr = ref<any>(null);
const location = ref(""), category = ref(""), purpose = ref(""), originLabel = ref(""), editing = ref("");
const editingSeries = ref(""), editScope = ref("one"), extending = ref(""), extendTo = ref("");
const zone = ref(Intl.DateTimeFormat().resolvedOptions().timeZone), start = ref(""), end = ref("");
const displayStart = ref(""), displayEnd = ref(""), error = ref(""), notice = ref(""), search = ref("");
const incidentText = ref(""), incidentOpen = ref(false), createEvent = ref(false), calendarEnabled = ref(false), coordinator = ref(false);
const availableOnly = ref(false), showList = ref(false), busy = ref(false), skipHolidays = ref(false);
const repeat = ref(""), repeatCount = ref(4), participantCount = ref(0), capacity = ref(0);
const zoom = ref(1), pan = ref({x:0,y:0});
let pointer: {x:number;y:number;id:number} | undefined;
let refreshTimer: number | undefined;
let generation = 0;
const isSearch = computed(()=>["map","list","schedule","favorites"].includes(view.value));
const types = computed(()=>[...new Map(resources.value.map(r=>[r.type,{id:r.type,label:r.type_label}])).values()]);
const usesCapacity = computed(()=>resources.value.some(r=>r.capabilities.includes("Capacity")));
const filtered = computed(()=>resources.value.filter(r=>
    (!category.value || r.type===category.value) && (!availableOnly.value || r.state === "free") &&
    (view.value!=="favorites" || favoriteIds.value.includes(r.id)) && Number(r.capacity)>=Number(capacity.value || 0) &&
    (!search.value || (r.label+" "+r.code).toLocaleLowerCase().includes(search.value.toLocaleLowerCase())) &&
    Object.entries(featureValues.value).every(([key,value])=>value==="" || r.features?.some((f:any)=>
        f.id === key && (Array.isArray(f.value) ? f.value.includes(value) : String(f.value)===String(value))))
));
const byId = computed(()=>new Map(filtered.value.map(r=>[r.id,r])));
const visibleShapes = computed(()=>plan.value?.objects.filter((s:any)=>!s.resource || byId.value.has(s.resource)) || []);
const unplaced = computed(()=>{
    const mapped = new Set(visibleShapes.value.map((shape:any)=>shape.resource));
    return filtered.value.filter(resource=>!mapped.has(resource.id));
});
const viewBox = computed(()=>[pan.value.x,pan.value.y,(plan.value?.width||1)/zoom.value,(plan.value?.height||1)/zoom.value].join(" "));

async function run<T>(work: ()=>Promise<T>, success?: string) {
    error.value = ""; notice.value = ""; busy.value = true;
    try {const result=await work(); if (success) notice.value=success; return result;}
    catch(e) {error.value=(e as Error).message; return undefined;}
    finally {busy.value=false;}
}

function resetViewport(){zoom.value=1;pan.value={x:0,y:0};}
function zoomBy(n:number){zoom.value=Math.min(5,Math.max(1,zoom.value*n));if(zoom.value===1)resetViewport();}
function panStart(e:PointerEvent){if(!plan.value || zoom.value===1)return;pointer={x:e.clientX,y:e.clientY,id:e.pointerId};}
function panMove(e:PointerEvent){
    if (!pointer || pointer.id!==e.pointerId) return;
    const el=e.currentTarget as SVGElement;
    const scale=(plan.value.width/zoom.value)/Math.max(1,el.getBoundingClientRect().width);
    const cap=(v:number,high:number)=>Math.max(0,Math.min(v,high));
    pan.value={x:cap(pan.value.x-(e.clientX-pointer.x)*scale,plan.value.width*(1-1/zoom.value)),
               y:cap(pan.value.y-(e.clientY-pointer.y)*scale,plan.value.height*(1-1/zoom.value))};
    pointer={x:e.clientX,y:e.clientY,id:e.pointerId};
}
function panEnd(){pointer=undefined;}
function state(id:string){return byId.value.get(id)?.state || "unavailable";}
function resourceLabel(id:string){return (byId.value.get(id)?.label||id)+" · "+stateLabel(state(id));}
function featureText(record:any){
    const value=record.value;
    const label=(v:any)=>record.options.find((item:any)=>item.value===v)?.label || v;
    const text=typeof value==="boolean" ? (value ? __("Yes") : __("No")) :
        Array.isArray(value) ? value.map(label).join(", ") : label(value);
    return record.uom ? text+" "+record.uom : text;
}

async function reload() {
    if (!location.value || !start.value || !end.value) return;
    const id = ++generation;
    await run(async()=>{
        const args={location:location.value,starts_at:start.value,ends_at:end.value};
        const [space, available, catalog] = await Promise.all([
            call("maps.get_published",{location:args.location}).catch((e:any)=>{if(e.status===403)return null; throw e;}),
            call("availability.get",args),
            call("resources.search",{location:args.location})
        ]);
        if(id!==generation || args.location!==location.value) return;
        const previous=selected.value?.id || initialResource;
        const richer=new Map(catalog.resources.map((r:any)=>[r.id,r]));
        resources.value=available.resources.map((r:any)=>({...r,...(richer.get(r.id)||{}),state:r.state,occupants:r.occupants}));
        selected.value=resources.value.find(r=>r.id===previous)||null;
        featureFilters.value=catalog.filters;
        displayStart.value=available.starts_at; displayEnd.value=available.ends_at;
        if(plan.value?.id !== space?.id) resetViewport();
        plan.value=space;
    });
}

async function reloadTab() {
    if(view.value==="my" || view.value==="calendar") {
        const booking=reservationId || linkedBooking;
        bookings.value=booking && view.value==="my" ? [await call("bookings.get",{booking})] :
            await call("bookings.list_my");
    }
    if(view.value==="assignments") assignments.value=await call("assignments.list_my");
    if(view.value==="queue") queue.value=await call("waitlist.list_my");
    if(view.value==="equipment") equipment.value=await call("equipment.list_my");
    if(view.value==="qr" && token) qr.value=await call("bookings.get_qr",{qr_token:token});
}

async function loadMaterials(booking: string) {
    const result = await call("dinext_booking.integrations.projects.booking_materials", {booking});
    materials.value = {booking, ...result};
}
async function toggleMaterials(booking: string) {
    if (materials.value?.booking === booking) materials.value = null;
    else await run(() => loadMaterials(booking));
}
function linkMeeting(booking: string) {
    (window as any).frappe.prompt(
        [{fieldname: "meeting_notes", fieldtype: "Link", options: "Meeting Notes", label: __("Meeting Notes"), reqd: 1}],
        ({meeting_notes}: {meeting_notes: string}) => run(async () => {
            await post("dinext_booking.integrations.projects.link_meeting", {booking, meeting_notes});
            await loadMaterials(booking);
        }),
        __("Link meeting notes"), __("Link"),
    );
}
function documentUrl({document, revision}: {document: string, revision: string}) {
    return "/app/document-management-console?" + new URLSearchParams({document, revision});
}

function remember(){
    post("configuration.save_preferences",{values:{favorites:favoriteIds.value,location:location.value,
        type:category.value,view:isSearch.value ? view.value : undefined}}).catch(()=>{});
}
function chooseView(tab:string){
    const wasSearching=isSearch.value;
    view.value=tab;
    if(isSearch.value){
        remember();
        if(!wasSearching)reload();
    }else run(reloadTab);
}
function selectResource(id:string){selected.value=resources.value.find(r=>r.id===id);policy.value=null;incidentOpen.value=false;}
function favorite(){
    const id=selected.value.id;
    favoriteIds.value=favoriteIds.value.includes(id)?favoriteIds.value.filter(r=>r!==id):[...favoriteIds.value,id]; remember();
}
function add(r:any){
    if(bundle.value.some(x=>x.resource===r.id))return;
    bundle.value.push({key:r.id,resource:r.id,label:r.label,beneficiary:"",destination:"",choices:r.capabilities});
}
async function showPolicy(){
    if(policy.value){policy.value=null;return;}
    const resource=selected.value.id;
    const result=await run(()=>call("configuration.get_effective_policy",{resource}));
    if(result && selected.value?.id===resource){
        policy.value={values:result.values||result,sources:result.sources,labels:result.source_labels};
    }
}
function policySourceLabel(id:string){return id==="default" ? __("Site default") : policy.value?.labels?.[id] || id;}
function payload(){return {starts_at:start.value,ends_at:end.value,timezone:zone.value,purpose:purpose.value,
    subject:purpose.value,event:eventId||undefined,project:projectId||undefined,participant_count:Number(participantCount.value)||0,
    create_event:createEvent.value,items:bundle.value.map(x=>({resource:x.resource,beneficiary:x.beneficiary||undefined,
        destination:x.destination||undefined}))};}
function recurrenceRule(){return "FREQ="+repeat.value+";COUNT="+repeatCount.value;}
async function seriesPreview(){await run(async()=>{
    const result=await post("series.preview",{data:payload(),rule:recurrenceRule(),skip_holidays:Number(skipHolidays.value)});
    occurrences.value=result.occurrences;
});}
function replaceUnavailable(choice: {id: string, label: string}){
    const line = bundle.value.find(item => item.resource === bundleConflict.value?.resource);
    if (!line) return;
    Object.assign(line, {key: choice.id, resource: choice.id, label: choice.label});
    bundleConflict.value = null;
    error.value = "";
}
async function submit(){
    const data=payload();
    bundleConflict.value = null;
    await run(async()=>{
        if(repeat.value && !occurrences.value.length){throw new Error(__("Preview the series before confirming."));}
        const endpoint=editingSeries.value ? "series.update" : editing.value ? "bookings.reschedule" :
            repeat.value ? "series.create" : "bookings.create";
        const result=await post(endpoint,{data,booking:editing.value||undefined,rule:repeat.value?recurrenceRule():undefined,
            mode:editingSeries.value ? editScope.value : undefined,
            exceptions:excluded.value,skip_holidays:Number(skipHolidays.value),request_id:requestId()})
            .catch(problem => {
                if (problem.detail?.alternatives) bundleConflict.value = problem.detail;
                throw problem;
            });
        bundle.value=[];editing.value="";editingSeries.value="";repeat.value="";occurrences.value=[];excluded.value=[];
        view.value="my";await reloadTab();
        notice.value=result.status==="Pending Approval"?__("The booking is waiting for approval."):__("The booking is confirmed.");
    });
}
async function joinQueue(){await run(()=>post("waitlist.join",{location:location.value,resource:selected.value?.id,
    starts_at:start.value,ends_at:end.value,request_id:requestId()}),__("Added to the waiting list."));}
async function suggest(){
    await run(async()=>{
        const result=await call("availability.suggest",{location:location.value,starts_at:start.value,ends_at:end.value,resource_type: selected.value.type});
        if(!result.resources.length){notice.value=__("No alternative was found.");return;}
        start.value=datetimeParts(result.interval[0],zone.value);end.value=datetimeParts(result.interval[1],zone.value);
        await reload();selectResource(result.resources[0].id);
    });
}
async function suggestTeam(){await run(async()=>{
    const result=await post("availability.suggest_group",{location:location.value,starts_at:start.value,ends_at:end.value,
        users:team.value.map(x=>x.id),resource_type:category.value||undefined});
    if(!result.length){notice.value=__("There are not enough eligible places for the team.");return;}
    for(const line of result){const r=resources.value.find(x=>x.id===line.resource);if(r){add(r);bundle.value.find(x=>x.resource===r.id).beneficiary=line.beneficiary;}}
});}
async function reportIncident(){await run(async()=>{
    await post("incidents.create",{resource:selected.value.id,description:incidentText.value,request_id:requestId()});
    incidentText.value="";incidentOpen.value=false;
},__("The problem was recorded."));}
async function edit(b:any){await run(async()=>{
    editing.value=b.booking;editingSeries.value=b.series||"";editScope.value="one";repeat.value="";
    purpose.value=b.purpose||"";participantCount.value=b.participant_count||0;
    if(b.items[0]?.location)location.value=b.items[0].location;
    const locationZone=locations.value.find(l=>l.id===location.value)?.timezone || zone.value;
    start.value=datetimeParts(b.starts_at,locationZone);end.value=datetimeParts(b.ends_at,locationZone);
    bundle.value=b.items.filter(i=>i.status==="Confirmed").map(i=>({key:i.id,resource:i.resource,label:i.label,
        beneficiary:i.beneficiary,destination:i.destination,choices:resources.value.find(r=>r.id===i.resource)?.capabilities||[]}));
    view.value="map";
});}
function openExtension(booking:any){
    extending.value=booking.booking;
    extendTo.value=datetimeParts(booking.ends_at,booking.timezone || zone.value);
}
async function extend(booking:string){
    await run(async()=>{
        const result=await post("bookings.extend",{booking,ends_at:extendTo.value,request_id:requestId()});
        extending.value="";
        await reloadTab();
        notice.value=result.status==="Pending Approval"?__("The extension is waiting for approval."):__("The booking was extended.");
    });
}
async function withdrawMove(booking:string,extension=false){
    await run(async()=>{
        await post("bookings.withdraw_move",{booking,request_id:requestId()});
        await reloadTab();
    },extension ? __("The pending extension was withdrawn.") : __("The pending move was withdrawn."));
}
async function cancel(booking:string,keep_event:number){
    if(!window.confirm(__("Cancel the selected booking?")))return;
    await run(async()=>{await post("bookings.cancel",{booking,keep_event,request_id:requestId()});await reloadTab();},__("The booking was cancelled."));
}
async function cancelSeries(booking:string){
    if(!window.confirm(__("Cancel this and future occurrences?")))return;
    await run(async()=>{await post("series.update",{booking,mode:"future",cancel:1,request_id:requestId()});await reloadTab();});
}
async function checkIn(item:string){await run(async()=>{
    await post("bookings.check_in",{item,qr_token:token||undefined,request_id:requestId()});
    if(view.value==="qr") view.value="my";
    await reloadTab();
},__("Arrival recorded."));}
async function checkOut(item:string){await run(async()=>{
    await post("bookings.check_out",{item,request_id:requestId()});await reloadTab();
},__("The remaining time was released."));}
async function releaseAssignment(item:any){await run(async()=>{
    await post("assignments.release",{assignment:item.id,starts_at:releaseStart.value,ends_at:releaseEnd.value,request_id:requestId()});
    await reloadTab();
},__("The assigned resource is open for booking."));}
async function revokeAssignment(release:string){await run(async()=>{
    await post("assignments.revoke",{release,request_id:requestId()});await reloadTab();
});}
async function respond(entry:string,accept:number){await run(async()=>{
    await post("waitlist.respond",{entry,accept,request_id:requestId()});await reloadTab();
});}
let initializing = true;
function scheduleRefresh(){ clearTimeout(refreshTimer);refreshTimer=window.setTimeout(()=>isSearch.value && reload(),600); }
watch(location,()=>{
    const loc=locations.value.find(l=>l.id===location.value);
    if(loc)zone.value=loc.timezone;
    category.value="";featureValues.value={};selected.value=null;
    if(!start.value || !end.value) [start.value,end.value]=futureDefault(zone.value);
    if(!initializing){remember();scheduleRefresh();}
});
watch([repeat,repeatCount,purpose,skipHolidays,start,end],()=>{occurrences.value=[];excluded.value=[];});
onMounted(async()=>{
    await run(async()=>{
        const boot = props.initial;
        const [permitted, prefs, flags] = boot ? [boot.locations, boot.preferences, boot.capabilities] :
            await Promise.all([call("locations.list_allowed"),call("configuration.get_preferences"),call("configuration.get_capabilities")]);
        locations.value=permitted;favoriteIds.value=prefs.favorites||[];
        calendarEnabled.value=flags.calendar && path.startsWith("/app");
        coordinator.value=flags.administrator || flags.operations.includes("Book for Others");
        const requested = params.get("location");
        location.value = permitted.find((place:any)=>place.id===requested)?.id || prefs.location || permitted[0]?.id || "";
        zone.value=permitted.find((p:any)=>p.id===location.value)?.timezone || zone.value;
        [start.value,end.value]=futureDefault(zone.value);
        if(eventId){
            const info=await call("dinext_booking.integrations.calendar.event_context",{event:eventId});
            originLabel.value=info.subject;purpose.value=info.subject;
            if(info.booking){linkedBooking=info.booking;view.value="my";}
            start.value=datetimeParts(info.starts_at,zone.value); if(info.ends_at)end.value=datetimeParts(info.ends_at,zone.value);
        }
        if(projectId && flags.projects){originLabel.value=projectId;team.value=await call("dinext_booking.integrations.projects.team",{project:projectId});}
        if(assetId){
            const info=await call("dinext_booking.integrations.assets.asset_context",{asset:assetId});
            if(info){location.value=info.location;originLabel.value=info.label;initialResource=info.resource;}
        }
        if(!isSearch.value)await reloadTab();
    });
    initializing = false;
    if(isSearch.value)await reload();
    const realtime=(window as any).frappe?.realtime;
    realtime?.on("dinext_booking_availability_changed",scheduleRefresh);
    realtime?.on("dinext_booking_map_published",scheduleRefresh);
    realtime?.on("connect",scheduleRefresh);
    window.addEventListener("focus",scheduleRefresh);
});
onUnmounted(()=>{
    clearTimeout(refreshTimer);window.removeEventListener("focus",scheduleRefresh);
    const realtime=(window as any).frappe?.realtime;
    realtime?.off("dinext_booking_availability_changed",scheduleRefresh);
    realtime?.off("dinext_booking_map_published",scheduleRefresh);
    realtime?.off("connect",scheduleRefresh);
});
</script>
