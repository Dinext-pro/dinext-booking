<template>
<main class="dn-booking dn-personal" :aria-busy="busy">
  <div class="dn-booking-toolbar">
    <h1 v-if="!page">{{ __("My Bookings") }}</h1>
    <nav class="dn-sections" :aria-label="__('Booking views')">
      <button v-for="tab in tabs" :key="tab.id" type="button" :aria-pressed="view === tab.id"
        :class="{active:view === tab.id}" :aria-label="tab.label" @click="chooseView(tab.id)">
        <BookingIcon :name="tab.icon" />
        <span>{{ tab.label }}</span><span class="dn-short" aria-hidden="true">{{ tab.short }}</span>
      </button>
    </nav>
    <span v-if="originLabel" class="dn-origin">{{ originLabel }}</span>
  </div>
  <p v-if="error" class="dn-notice dn-error" role="alert">{{ error }}</p>
  <p v-if="assignmentError" class="dn-notice dn-error" role="alert">{{ assignmentError }}</p>
  <div v-if="bundleConflict?.alternatives?.length" class="dn-pills">
    <span>{{ __("Replace the unavailable resource") }}</span>
    <button v-for="choice in bundleConflict.alternatives" :key="choice.id" type="button"
      @click="replaceUnavailable(choice)"><BookingIcon name="reload" />{{ choice.label }}</button>
  </div>
  <p v-if="notice" class="dn-notice" role="status">{{ notice }}</p>

  <section v-if="view==='main'" class="dn-search-panel">
    <form class="dn-filters" @submit.prevent="reload">
      <label>{{ __("Location") }}
        <select :title="locationLabel" v-model="location" data-cy="booking-location">
          <option value="">{{ __("Select a location") }}</option>
          <option v-for="p in locations" :key="p.id" :value="p.id">{{ p.label }}</option>
        </select>
      </label>
      <label>{{ __("Start") }}<input type="datetime-local" :step="60" v-model="start" data-cy="booking-start"></label>
      <label>{{ __("End") }}<input type="datetime-local" :step="60" v-model="end" data-cy="booking-end"></label>
      <label>{{ __("Resource Type") }}<select v-model="category"><option value="">{{ __("All types") }}</option>
        <option v-for="c in types" :key="c.id" :value="c.id">{{ c.label }}</option></select></label>
      <button type="submit" class="dn-primary btn btn-primary" :disabled="!location || !start || !end || busy"><BookingIcon name="search" />{{ __("Find resources") }}</button>
    </form>
    <div class="dn-booking-grid">
      <div class="dn-map-pane">
        <div v-if="location && resources.length" class="dn-results-bar">
          <nav class="dn-pills dn-switch" :aria-label="__('Resource display')">
            <button type="button" v-for="choice in displays" :key="choice.id"
              :aria-pressed="display===choice.id" :class="{active:display===choice.id}" @click="display=choice.id"><BookingIcon :name="choice.icon" />{{ choice.label }}</button>
          </nav>
          <div class="dn-pills dn-refine">
            <label class="dn-check"><input type="checkbox" v-model="availableOnly">{{ __("Free only") }}</label>
            <label class="dn-check"><input type="checkbox" v-model="favoritesOnly">{{ __("Favorites") }}</label>
            <button type="button" :aria-expanded="filtersOpen" data-cy="more-filters" @click="filtersOpen=!filtersOpen" :aria-label="__('Filters')" :title="__('Filters')"><BookingIcon name="filter" /><span v-if="filterCount">{{ filterCount }}</span></button>
          </div>
        </div>
        <div class="dn-secondary" v-if="filtersOpen && resources.length">
          <label>{{ __("Search resources") }}<input type="search" v-model.trim="search" :placeholder="__('Name or code')"></label>
          <label v-if="usesCapacity">{{ __("Minimum capacity") }}<input type="number" min="0" v-model.number="capacity" placeholder="0"></label>
          <label v-for="field in featureFilters" :key="field.id">{{ field.label }}
            <select v-if="field.type === 'Boolean'" v-model="featureValues[field.id]">
              <option value="">{{ __("Any") }}</option><option value="true">{{ __("Yes") }}</option><option value="false">{{ __("No") }}</option>
            </select>
            <select v-else-if="field.options.length" v-model="featureValues[field.id]">
              <option value="">{{ __("Any") }}</option><option v-for="option in field.options" :key="option.value" :value="option.value">{{ option.label }}</option>
            </select>
            <input v-else v-model="featureValues[field.id]" :type="['Integer','Decimal'].includes(field.type) ? 'number' : 'text'">
          </label>
          <label v-if="assignedOnly || assignments.length" class="dn-check">
            <input type="checkbox" data-cy="assigned-only" v-model="assignedOnly">{{ __("Assigned resources") }}
          </label>
          <button type="button" @click="resetFilters"><BookingIcon name="reload" />{{ __("Reset filters") }}</button>
        </div>

        <div v-if="!location && !loading" class="dn-empty">{{ locations.length ? __("Choose a location to see its resources.") : __("You have no accessible locations.") }}</div>
        <div v-else-if="loading && !resources.length" class="dn-empty" role="status">{{ __("Loading resources…") }}</div>
        <div v-else-if="loadError" class="dn-notice dn-error" role="alert">{{ loadError }}</div>
        <div v-else-if="!resources.length" class="dn-empty">{{ __("No resources are available in this location.") }}</div>
        <div v-else-if="!filtered.length" class="dn-empty">
          {{ __("No resources match these filters.") }}
          <button type="button" @click="resetFilters"><BookingIcon name="reload" />{{ __("Reset filters") }}</button>
        </div>
        <template v-else>
          <div v-if="display==='map' && plan" class="dn-map-tools">
            <button type="button" :aria-label="__('Zoom out')" @click="zoomBy(0.8)" :title="__('Zoom out')"><BookingIcon name="dash" /></button>
            <button type="button" :aria-label="__('Reset zoom')" @click="resetViewport" :title="__('Reset zoom')"><BookingIcon name="expand" />{{ Math.round(zoom*100) }}%</button>
            <button type="button" :aria-label="__('Zoom in')" @click="zoomBy(1.25)" :title="__('Zoom in')"><BookingIcon name="add" /></button>
          </div>
          <svg :style="{aspectRatio:plan.width+'/'+plan.height}" v-if="display==='map' && plan" class="dn-map" ref="mapElement" :class="{zoomed:zoom>1}" :viewBox="viewBox" :aria-label="__('Floor plan')"
            @wheel.prevent="zoomBy($event.deltaY < 0 ? 1.08 : 0.92)" @pointerdown="panStart" @pointermove="panMove"
            @pointerup="panEnd" @pointercancel="panEnd">
            <image :href="plan.background" :width="plan.width" :height="plan.height" x="0" y="0" />
            <g v-for="s in visibleShapes" :key="s.object_key"
              v-memo="[s,byId.get(s.resource),selected?.id===s.resource,assignedIds.has(s.resource),mapScale,mapElement]" :class="['dn-shape', s.resource ? ('dn-' + state(s.resource)) : 'dn-area',
              { selected: selected?.id === s.resource }]" :tabindex="s.resource ? 0 : -1"
              :aria-label="s.resource ? resourceLabel(s.resource) : s.label" :role="s.resource ? 'button' : 'presentation'"
              @click.stop="s.resource && selectResource(s.resource)" @keydown.enter.prevent="s.resource && selectResource(s.resource)"
              @keydown.space.prevent="s.resource && selectResource(s.resource)">
              <rect v-if="s.shape==='rectangle'" :x="s.x-s.width/2" :y="s.y-s.height/2" :width="s.width" :height="s.height"
                :transform="'rotate('+s.rotation+' '+s.x+' '+s.y+')'" rx="3"/>
              <polygon v-else-if="s.shape==='polygon'" :points="s.points.map((p)=>p.join(',')).join(' ')"/>
              <circle v-else-if="s.shape==='marker'" :cx="s.x" :cy="s.y" r="12"/>
              <text v-if="s.label && s.shape==='rectangle' && s.width*mapScale<48"
                text-anchor="middle" dominant-baseline="central" :x="s.x" :y="s.y"
                :style="{fontSize:Math.min(11/mapScale,s.width/3,s.height/1.25)+'px'}">
                {{ mapLabel(s.label,s.width*mapScale) }}
              </text>
              <foreignObject v-else-if="s.label && s.shape==='rectangle' && !s.rotation"
                :x="s.x-s.width/2" :y="s.y-s.height/2" :width="s.width" :height="s.height"
                class="dn-shape-label" aria-hidden="true">
                <div :style="{fontSize:Math.min(12/mapScale,s.height/2.5,Math.max(10/mapScale,s.width/8))+'px'}">
                  <span>{{ mapLabel(s.label, s.width * mapScale) }}</span>
                </div>
              </foreignObject>
              <text v-else-if="s.label || s.shape==='text'" :x="s.x" :y="s.y+4" text-anchor="middle">{{ s.label }}</text>
              <g v-if="assignedIds.has(s.resource)" class="dn-pin" aria-hidden="true"
                :transform="markerTransform(s, true)">
                <circle r="9" />
                <use href="#es-solid-pin" x="-7" y="-7" width="14" height="14" />
              </g>
              <g v-if="byId.get(s.resource)?.avatars?.length" class="dn-avatars" aria-hidden="true"
                :transform="markerTransform(s, false)">
                <foreignObject x="-14" y="-14" width="48" height="28">
                  <BookingAvatar :people="byId.get(s.resource).avatars" />
                </foreignObject>
              </g>
              <title v-if="s.resource">{{ resourceLabel(s.resource) }}</title>
            </g>
          </svg>
          <div v-if="display==='map' && !plan" class="dn-empty">{{ __("No floor plan has been published.") }}</div>
          <ul v-if="display!=='map' || !plan || unplaced.length" class="dn-resource-list">
            <li v-for="r in (display==='map' && plan ? unplaced : filtered)" :key="r.id">
              <button type="button" :class="{selected:selected?.id===r.id}" @click="selectResource(r.id)" :data-cy="'resource-'+r.code">
                <strong><BookingIcon :name="assignedIds.has(r.id) ? 'pin' : 'location'" />{{ r.label }}</strong>
                <span v-if="assignedIds.has(r.id)" class="dn-assigned-badge">{{ __("My assignments") }}</span><span class="dn-state" :class="'dn-'+r.state">{{ stateLabel(r.state) }}</span>
                <time v-if="display==='schedule'">{{ formatPeriod(displayStart, displayEnd, zone) }}</time>
              </button>
            </li>
          </ul>
          <div class="dn-legend" v-if="display==='map' && plan">
            <span v-if="filtered.some(r=>assignedIds.has(r.id))" class="dn-assigned-badge">
              <BookingIcon name="pin" />{{ __("My assignments") }}
            </span>
            <span v-for="code in visibleStates" :key="code" class="dn-state" :class="'dn-'+code">{{ stateLabel(code) }}</span>
          </div>
        </template>
      </div>
      <aside class="dn-details" ref="details">
        <div v-if="selected" class="dn-row">
          <h2>{{ selected.label }}</h2>
          <button type="button" class="dn-close" :aria-label="__('Close')" @click="closeDetails" :title="__('Close')"><BookingIcon name="close" /></button>
        </div>
        <template v-if="selected">
          <span class="dn-state" :class="'dn-'+selected.state">{{ stateLabel(selected.state) }}</span>
          <p v-if="selected.description">{{ selected.description }}</p>
          <p v-if="selected.pickup_location">{{ __("Pickup location") }} · {{ selected.pickup_location }}</p>
          <p v-if="selected.capacity">{{ __("Capacity") }} · {{ selected.capacity }}</p>
          <div v-for="(person, index) in selected.avatars" :key="index" class="dn-person">
            <BookingAvatar :people="[person]" />{{ person.label }}
          </div>
          <dl v-if="selected.features?.length" class="dn-features">
            <template v-for="f in selected.features" :key="f.id"><dt>{{ f.label }}</dt><dd>{{ featureText(f) }}</dd></template>
          </dl>
          <button type="button" v-if="selected.state === 'free' && selected.can_book && !inBundle" :disabled="busy || loading" class="dn-primary btn btn-primary" data-cy="booking-add"
            @click="add(selected)"><BookingIcon name="add" />{{ __("Add to booking") }}</button>
          <button type="button" v-if="selected.can_waitlist" @click="joinQueue"><BookingIcon name="time" />{{ __("Join waiting list") }}</button>
          <button type="button" v-if="selected.state !== 'free'" @click="suggest"><BookingIcon name="search" />{{ __("Find an alternative") }}</button>
          <div class="dn-pills dn-tools">
            <button type="button" @click="favorite" :aria-label="favoriteIds.includes(selected.id) ? __('Remove favorite') : __('Add to favorites')" :title="favoriteIds.includes(selected.id) ? __('Remove favorite') : __('Add to favorites')"><BookingIcon name="star" :solid="favoriteIds.includes(selected.id)" />{{ favoriteIds.includes(selected.id) ? __("Remove favorite") : __("Add to favorites") }}</button>
            <button type="button" @click="showPolicy"><BookingIcon name="article" />{{ __("Effective policy") }}</button>
            <button type="button" @click="incidentOpen = !incidentOpen"><BookingIcon name="alert-triangle" />{{ __("Report a problem") }}</button>
          </div>
          <form v-if="incidentOpen" @submit.prevent="reportIncident">
            <label>{{ __("Problem description") }}<textarea v-model="incidentText" required></textarea></label>
            <button type="submit"><BookingIcon name="share" />{{ __("Send report") }}</button>
          </form>
          <details v-for="item in selectedAssignments" :key="item.id" class="dn-assignment" :open="assignedOnly">
            <summary><BookingIcon name="pin" />{{ item.group ? __("Assigned to my group") : __("Assigned to me") }}</summary>
            <p>{{ item.ends_at ? formatPeriod(item.starts_at,item.ends_at,item.timezone) :
              formatTime(item.starts_at,item.timezone)+" · "+__("Without end date") }}</p>
            <form @submit.prevent="releaseAssignment(item)">
              <label>{{ __("Start") }}<input type="datetime-local" v-model="item.releaseStart" required></label>
              <label>{{ __("End") }}<input type="datetime-local" v-model="item.releaseEnd" required></label>
              <button type="submit" :disabled="busy"><BookingIcon name="unlock" />{{ __("Open for booking") }}</button>
            </form>
            <div v-for="part in item.releases" :key="part.id">
              <p>{{ formatPeriod(part.starts_at,part.ends_at,item.timezone) }}</p>
              <button type="button" :disabled="busy" @click="revokeAssignment(part.id)"><BookingIcon name="lock" />{{ __("Withdraw release") }}</button>
            </div>
          </details>
          <dl v-if="policy" class="dn-policy"><template v-for="(value,key) in policy.values" :key="key">
            <dt>{{ policyLabel(String(key)) }}</dt>
            <dd>
              <span>{{ policyValue(String(key), value) }}</span>
              <small v-if="policy.sources?.[key]">
                {{ __("Policy source") }} · {{ policySourceLabel(policy.sources[key]) }}
              </small>
            </dd>
          </template></dl>
        </template>


        <form v-if="bundle.length" class="dn-bundle" @submit.prevent="submit">
          <div class="dn-row">
            <h3>{{ editing ? __("Move booking") : __("Booking request") }}</h3>
            <button type="button" class="dn-close" :aria-label="__('Discard selection')" @click="discard" :title="__('Discard selection')"><BookingIcon name="close" /></button>
          </div>
          <div v-for="(line,i) in bundle" :key="line.key" class="dn-line">
            <strong>{{ line.label }}</strong><button type="button" @click="removeResource(i)" :aria-label="__('Remove resource')" :title="__('Remove resource')"><BookingIcon name="close" /></button>
            <BookingRecipient v-if="byId.get(line.resource)?.can_book_for_others"
              :value="line.beneficiary || ''" :resource="line.resource" :project="projectId || undefined"
              @change="line.beneficiary = $event" />
            <label v-if="line.choices.includes('Relocation')">{{ __("Destination") }}
              <select v-model="line.destination"><option value="">{{ __("Use pickup location") }}</option>
                <option v-for="dest in bundle.filter(d=>d.resource!==line.resource)" :key="dest.key" :value="dest.resource">{{ dest.label }}</option>
              </select>
            </label>
          </div>
          <button v-if="team.length && coordinator" type="button" @click="suggestTeam"><BookingIcon name="people" />{{ __("Find nearby places for the team") }}</button>
          <label>{{ __("Purpose") }}<input v-model.trim="purpose" maxlength="140"></label>
          <label v-if="bundle.some(line=>line.choices.includes('Capacity'))">{{ __("Participants") }}<input type="number" v-model.number="participantCount" min="0"></label>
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
            <button type="button" @click="seriesPreview"><BookingIcon name="preview" />{{ __("Preview series") }}</button>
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
          <button class="dn-primary btn btn-primary" :disabled="busy || loading || !location || !start || !end" data-cy="booking-confirm" type="submit"><BookingIcon name="check" />{{ editing ? __("Submit move") : __("Confirm booking") }}</button>
        </form>

        <div v-if="!selected && !bundle.length" class="dn-personal-records">
          <p v-if="recordsError" class="dn-error dn-notice" role="alert">{{ recordsError }}</p>
          <p v-else-if="!recordsReady" role="status">{{ __("Loading bookings…") }}</p>
          <template v-else>
              <section class="dn-records" ref="myRecords">
                <div class="dn-row">
                  <h2>{{ __("My bookings") }}</h2>
                  <button type="button" v-if="focusedBooking" @click="showAllBookings"><BookingIcon name="bullet-list" />{{ __("Show all") }}</button>
                </div>
                <p v-if="!bookings.length" class="dn-empty">{{ __("You have no bookings to show.") }}</p>
                <article v-for="b in orderedBookings" :key="b.booking" class="dn-record" :data-booking="b.booking">
                  <header><strong>{{ formatPeriod(b.starts_at, b.ends_at, b.timezone || zone) }}</strong><span>{{ __(b.status) }}</span></header>
                  <p v-if="b.purpose">{{ b.purpose }}</p>
                  <ul><li v-for="i in b.items" :key="i.id">{{ i.label }}<template v-if="i.status!==b.status"> · {{ __(i.status) }}</template>
                    <template v-if="i.mine">
                      <button type="button" v-if="i.can_check_in" @click="checkIn(i.id)"><BookingIcon name="success" />{{ __("Check in") }}</button>
                      <button type="button" v-if="i.can_check_out" @click="checkOut(i.id)"><BookingIcon name="log-out" />{{ __("Release now") }}</button>
                    </template>
                  </li></ul>
                  <template v-if="b.project && path.startsWith('/app')">
                    <button type="button" :aria-expanded="materials?.booking===b.booking" @click="toggleMaterials(b.booking)"><BookingIcon name="notes" />{{ __("Meeting notes and documents") }}</button>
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
                      <button type="button" v-if="materials.can_link_meeting" @click="linkMeeting(b.booking)"><BookingIcon name="link" />{{ __("Link meeting notes") }}</button>
                    </div>
                  </template>
                  <div v-if="b.own && ['Confirmed','Pending Approval','In Use','Partially Completed'].includes(b.status)" class="dn-pills">
                    <button type="button" v-if="b.status==='Confirmed' && !b.has_move" @click="edit(b)"><BookingIcon name="move" />{{ __("Move booking") }}</button>
                    <button type="button" v-if="b.can_extend" @click="openExtension(b)"><BookingIcon name="time" />{{ __("Extend booking") }}</button>
                    <button type="button" v-if="b.has_move" @click="withdrawMove(b.booking,b.pending_extension)"><BookingIcon name="reply" />{{ b.pending_extension ? __("Withdraw pending extension") : __("Withdraw pending move") }}</button>
                    <button type="button" @click="cancel(b.booking,0)"><BookingIcon name="close-circle" />{{ __("Cancel booking") }}</button>
                    <button type="button" v-if="b.event" @click="cancel(b.booking,1)"><BookingIcon name="unlock" />{{ __("Release resources and keep meeting") }}</button>
                    <button type="button" v-if="b.series" @click="cancelSeries(b.booking)"><BookingIcon name="close-circle" />{{ __("Cancel this and future occurrences") }}</button>
                  </div>
                  <form v-if="extending===b.booking" class="dn-pills" @submit.prevent="extend(b.booking)">
                    <label>{{ __("New end time") }}<input type="datetime-local" v-model="extendTo" required></label>
                    <button type="submit" :disabled="busy"><BookingIcon name="time" />{{ __("Extend booking") }}</button>
                    <button type="button" @click="extending=''"><BookingIcon name="close" />{{ __("Cancel") }}</button>
                  </form>
                </article>
              </section>

              <section v-if="!focusedBooking" class="dn-records" data-cy="booking-queue" ref="waiting">
                <h2>{{ __("Waiting list") }}</h2>
                <p v-if="!queue.length" class="dn-empty">{{ __("You have no waiting list entries.") }}</p>
                <article v-for="entry in queue" :key="entry.id" class="dn-record">
                  <header><strong>{{ entry.label }}</strong><span>{{ __(entry.status) }}</span></header>
                  <p>{{ formatPeriod(entry.starts_at,entry.ends_at,entry.timezone) }}</p>
                  <p v-if="entry.offer_until && entry.status==='Offered'">{{ __("Offer expires") }} · {{ formatTime(entry.offer_until, entry.timezone) }}</p>
                  <button type="button" v-if="entry.status==='Offered'" @click="respond(entry.id,1)"><BookingIcon name="check" />{{ __("Accept offer") }}</button>
                  <button type="button" v-if="['Offered','Waiting'].includes(entry.status)" @click="respond(entry.id,0)"><BookingIcon name="log-out" />{{ __("Leave waiting list") }}</button>
                </article>
              </section>
          </template>
        </div>
      </aside>
    </div>
  </section>

  <section v-if="view==='equipment'" class="dn-records">
    <h2>{{ __("Equipment in my custody") }}</h2>
    <p v-if="!busy && !error && !equipment.length" class="dn-empty">{{ __("You have no issued equipment.") }}</p>
    <article v-for="item in equipment" :key="item.item" class="dn-record">
      <header><strong>{{ item.label }}</strong><span>{{ __(item.status) }}</span></header>
      <p>{{ __("Return by") }} · {{ formatTime(item.return_by,item.timezone) }}</p>
    </article>
  </section>
  <section v-if="view==='qr' && qr" class="dn-records">
    <h2>{{ qr.label }}</h2>
    <p v-if="!qr.items.length">{{ __("No active booking was found for this resource.") }}</p>
    <article v-for="i in qr.items" :key="i.id" class="dn-record">
      <p>{{ formatTime(i.starts_at,qr.timezone) }}</p>
      <button v-if="i.can_check_in" type="button" class="dn-primary" @click="checkIn(i.id)"><BookingIcon name="success" />{{ __("Confirm arrival") }}</button>
      <span v-else>{{ __(i.status) }}</span>
    </article>
  </section>
</main>
</template>

<script setup lang="ts">
import BookingIcon from "./BookingIcon.vue";
import {computed, nextTick, onMounted, onUnmounted, ref, shallowRef, watch} from "vue";
import BookingAvatar from "./BookingAvatar.vue";
import BookingRecipient from "./BookingRecipient.vue";
import {mapLabel} from "./map_math.mjs";
import {__, call, datetimeParts, formatPeriod, formatTime, futureDefault, post, requestId} from "./client";

const props = defineProps<{page?: any; initial?: {locations: any[]; preferences: any; capabilities: any}}>();
const params = new URL(window.location.href).searchParams;
const eventId = params.get("event");
const projectId = params.get("project");
const assetId = params.get("asset");
let initialResource = "";
const path = window.location.pathname;
const parts = path.split("/");
const entry = props.page ? params.get("view") : parts[2];
const token = props.page ? params.get("resource") : entry === "resource" ? decodeURIComponent(parts[3] || "") : "";
const focusedBooking = ref(props.page ? params.get("reservation") : entry === "reservation" ? decodeURIComponent(parts[3] || "") : "");
const view = ref(token ? "qr" : entry === "equipment" ? entry : "main");
const tabs = [
    {id:"main", icon:"calender", label:__("Booking"), short:__("Resources")},
    {id:"equipment", icon:"laptop", label:__("Equipment in my custody"), short:__("In my custody")},
];
const displays = [{id:"map",icon:"location",label:__("Map")}, {id:"list",icon:"bullet-list",label:__("List")}, {id:"schedule",icon:"time",label:__("Schedule")}];
const display = ref("map");
const favoritesOnly = ref(entry === "favorites");
const assignedOnly = ref(entry === "assignments");
const filtersOpen = ref(assignedOnly.value);
const loading = ref(true);
const loadError = ref("");
const recordsReady = ref(false);
const recordsError = ref("");
const details = ref<HTMLElement>();
const waiting = ref<HTMLElement>();
const myRecords = ref<HTMLElement>();
const states = ["free","mine","busy","held","assigned","partial","unavailable"];
const labels: Record<string,string> = {free:__("Free"),mine:__("My booking"),busy:__("Busy"),held:__("On hold"),
    assigned:__("Assigned"),partial:__("Partly busy"),unavailable:__("Unavailable")};
const stateLabel = (key: string) => labels[key] || labels.unavailable;
const bundleConflict = ref<{resource: string, alternatives: {id: string, label: string}[]} | null>(null);
const resources = shallowRef<any[]>([]), locations = ref<any[]>([]), bookings = ref<any[]>([]), bundle = ref<any[]>([]);
const queue = ref<any[]>([]), equipment = ref<any[]>([]), team = ref<any[]>([]), favoriteIds = ref<string[]>([]);
const materials = ref<{
    booking: string,
    meeting_notes: string[],
    documents: {document: string, revision: string, title: string}[],
    can_link_meeting: boolean,
} | null>(null);
const assignments = ref<any[]>([]);
const assignedIds = computed(()=>new Set(assignments.value.map(item=>item.resource)));
const selectedAssignments = computed(()=>assignments.value.filter(item=>item.resource===selected.value?.id));
const assignmentError = ref("");
let assignmentRevision = 0;
const occurrences = ref<any[]>([]), excluded = ref<string[]>([]), featureFilters = ref<any[]>([]), featureValues = ref<Record<string,string|number>>({});
const plan = shallowRef<any>(null), selected = ref<any>(null), policy = ref<any>(null), qr = ref<any>(null);
const location = ref(""), category = ref(""), purpose = ref(""), originLabel = ref(""), editing = ref("");
const editingSeries = ref(""), editScope = ref("one"), extending = ref(""), extendTo = ref("");
const zone = ref(Intl.DateTimeFormat().resolvedOptions().timeZone), start = ref(""), end = ref("");
const displayStart = ref(""), displayEnd = ref(""), error = ref(""), notice = ref(""), search = ref("");
const incidentText = ref(""), incidentOpen = ref(false), createEvent = ref(false), calendarEnabled = ref(false), coordinator = ref(false);
const availableOnly = ref(false), busy = ref(false), skipHolidays = ref(false);
const repeat = ref(""), repeatCount = ref(4), participantCount = ref(0), capacity = ref<number | string>("");
const zoom = ref(1), pan = ref({x:0,y:0});
const mapElement = ref<SVGSVGElement>();
const mapScale = ref(1);
watch([mapElement, plan, zoom], ([svg, currentPlan, factor], _, onCleanup)=>{
    if (!svg || !currentPlan) return;
    const resize = new ResizeObserver(([entry])=>{
        const {width, height} = entry.contentRect;
        if (width && height) mapScale.value = factor * Math.min(width/currentPlan.width, height/currentPlan.height);
    });
    resize.observe(svg);
    onCleanup(()=>resize.disconnect());
}, {flush:"post"});
let pointer: {x:number;y:number;id:number} | undefined;
let refreshTimer: number | undefined;
let generation = 0;
const locationLabel = computed(()=>locations.value.find(place=>place.id===location.value)?.label);
const filterCount = computed(()=>[assignedOnly.value, search.value, capacity.value, ...Object.values(featureValues.value)].filter(Boolean).length);
const inBundle = computed(()=>bundle.value.some(line=>line.resource===selected.value?.id));
const orderedBookings = computed(()=>{
    const now = Date.now();
    const upcoming = (record:any) => Date.parse(record.ends_at) > now &&
        ["Confirmed", "Pending Approval", "In Use", "Partially Completed"].includes(record.status);
    return [...bookings.value].sort((a,b)=>{
        const first = upcoming(a), second = upcoming(b);
        if (first !== second) return first ? -1 : 1;
        return (first ? 1 : -1) * (Date.parse(a.starts_at) - Date.parse(b.starts_at));
    });
});
const types = computed(()=>[...new Map(resources.value.map(r=>[r.type,{id:r.type,label:r.type_label}])).values()]);
const usesCapacity = computed(()=>resources.value.some(r=>r.capabilities.includes("Capacity")));
const filtered = computed(()=>resources.value.filter(r=>
    (!category.value || r.type===category.value) && (!availableOnly.value || r.state === "free") &&
    (!assignedOnly.value || assignedIds.value.has(r.id)) &&
    (!favoritesOnly.value || favoriteIds.value.includes(r.id)) && Number(r.capacity)>=Number(capacity.value || 0) &&
    (!search.value || (r.label+" "+r.code).toLocaleLowerCase().includes(search.value.toLocaleLowerCase())) &&
    Object.entries(featureValues.value).every(([key,value])=>value==="" || r.features?.some((f:any)=>
        f.id === key && (Array.isArray(f.value) ? f.value.includes(value) : String(f.value)===String(value))))
));
const visibleStates = computed(()=>{
    const used = new Set(filtered.value.map(resource=>resource.state));
    return states.filter(state=>used.has(state));
});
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
function zoomBy(n:number){
    const old=zoom.value;
    zoom.value=Math.min(5,Math.max(1,old*n));
    const shift=(coordinate:number, size:number)=>Math.min(size*(1-1/zoom.value),
        Math.max(0,coordinate+size*(1/old-1/zoom.value)/2));
    pan.value={x:shift(pan.value.x,plan.value.width),y:shift(pan.value.y,plan.value.height)};
}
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
function resourceLabel(id:string){
    const resource=byId.value.get(id);
    return [resource?.label || id, assignedIds.value.has(id) ? __("My assignments") : "",
        ...(resource?.occupants||[]), stateLabel(state(id))].filter(Boolean).join(" · ");
}
function markerTransform(shape:any, pin:boolean){
    const scale=mapScale.value;
    const half=shape.shape==="rectangle" ? shape.height/2 : 12;
    const size=pin ? 9 : 14;
    const factor=Math.min(1, Math.max(.68, half*scale/26)) / scale;
    // Reserve space for the count on the right and the line of text below small markers.
    const extra=!pin && byId.value.get(shape.resource)?.avatars?.length>1 ? 20 : 0;
    const shift=extra*(assignedIds.value.has(shape.resource) ? 0.8 : 0.5);
    const x=shape.x+(pin && shape.shape==="rectangle" ? shape.width/2 : -shift*factor);
    const offset=Math.max(half, size*factor+7/scale);
    const y=shape.y+(pin && shape.shape!=="rectangle" ? offset : -offset);
    const clamp=(center:number,limit:number)=>Math.max(size*factor, Math.min(center, limit-size*factor));
    return "translate("+clamp(x,plan.value.width-extra*factor)+" "+clamp(y,plan.value.height)+") scale("+factor+")";
}
function featureText(record:any){
    const value=record.value;
    const label=(v:any)=>record.options.find((item:any)=>item.value===v)?.label || v;
    const text=typeof value==="boolean" ? (value ? __("Yes") : __("No")) :
        Array.isArray(value) ? value.map(label).join(", ") : label(value);
    return record.uom ? text+" "+record.uom : text;
}

async function reload() {
    clearTimeout(refreshTimer);
    const id = ++generation;
    loadError.value = "";
    if (!location.value || !start.value || !end.value) {
        loading.value = false;
        return;
    }
    loading.value = true;
    try {
        const args={location:location.value,starts_at:start.value,ends_at:end.value};
        const [space, available, catalog] = await Promise.all([
            call("maps.get_published",{location:args.location}).catch((e:any)=>{if(e.status===403)return null; throw e;}),
            call("availability.get",args),
            call("resources.search",{location:args.location})
        ]);
        if(id!==generation || args.location!==location.value) return;
        const previous=selected.value?.id || initialResource;
        initialResource="";
        const richer=new Map(catalog.resources.map((r:any)=>[r.id,r]));
        resources.value=available.resources.map((r:any)=>({...r,...(richer.get(r.id)||{}),state:r.state,occupants:r.occupants}));
        selected.value=resources.value.find(r=>r.id===previous)||null;
        featureFilters.value=catalog.filters;
        displayStart.value=available.starts_at; displayEnd.value=available.ends_at;
        if(plan.value?.id !== space?.id) resetViewport();
        plan.value=space;
    } catch (problem) {
        if (id!==generation) return;
        resources.value=[];
        closeDetails();
        plan.value=null;
        loadError.value=(problem as Error).message;
    } finally {
        if (id===generation) loading.value=false;
    }
}

let recordsRevision=0;
async function refreshRecords() {
    const id=++recordsRevision;
    recordsError.value="";
    const booking=focusedBooking.value;
    try {
        const [mine,entries] = await Promise.all([
            booking ? call("bookings.get",{booking}).then(record=>[record]) : call("bookings.list_my"),
            booking ? [] : call("waitlist.list_my"),
        ]);
        if(id!==recordsRevision) return;
        bookings.value=mine;
        queue.value=entries;
    } catch (problem) {
        if(id!==recordsRevision) return;
        bookings.value=[];
        queue.value=[];
        recordsError.value=(problem as Error).message;
    } finally {
        if(id===recordsRevision) recordsReady.value=true;
    }
}

async function refreshAssignments(){
    const revision=++assignmentRevision;
    try {
        const rows=await call("assignments.list_my");
        if(revision!==assignmentRevision) return;
        const previous=new Map(assignments.value.map(row=>[row.id,row]));
        assignments.value=rows.map((row:any)=>({...previous.get(row.id),...row}));
        assignmentError.value="";
    } catch(problem) {
        if(revision!==assignmentRevision) return;
        assignments.value=[];
        assignmentError.value=(problem as Error).message;
    }
}
async function reloadTab() {
    if(view.value==="main") await Promise.all([refreshRecords(), refreshAssignments(), reload()]);
    if(view.value==="equipment") equipment.value=await call("equipment.list_my");
    if(view.value==="qr" && token) qr.value=await call("bookings.get_qr",{qr_token:token});
}

async function showAllBookings() {
    focusedBooking.value="";
    await refreshRecords();
}

function reveal(element?: HTMLElement) {
    if(element && window.matchMedia("(max-width: 860px)").matches) {
        element.scrollIntoView({block:"start"});
    }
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
    return post("configuration.save_preferences",{values:{favorites:favoriteIds.value,location:location.value,
        type:category.value,view:display.value}});
}
async function chooseView(tab:string){
    view.value=tab;
    if(tab==="main" && focusedBooking.value) focusedBooking.value="";
    await run(reloadTab);
}
function resetFilters(){
    category.value="";
    search.value="";
    capacity.value="";
    featureValues.value={};
    availableOnly.value=false;
    favoritesOnly.value=false;
    assignedOnly.value=false;
}
function closeDetails(){
    selected.value=null;
    policy.value=null;
    incidentOpen.value=false;
    incidentText.value="";
}
async function selectResource(id:string){
    closeDetails();
    selected.value=byId.value.get(id);
    await nextTick();
    reveal(details.value);
}
async function favorite(){
    const id=selected.value.id;
    const previous=favoriteIds.value;
    favoriteIds.value=previous.includes(id)?previous.filter(r=>r!==id):[...previous,id];
    try {
        await remember();
    } catch (problem) {
        favoriteIds.value=previous;
        error.value=(problem as Error).message;
    }
}
function add(r:any){
    if(bundle.value.some(x=>x.resource===r.id))return;
    bundle.value.push({key:r.id,resource:r.id,label:r.label,beneficiary:"",destination:"",choices:r.capabilities});
    closeDetails();
}
function discard(){
    bundle.value=[];
    bundleConflict.value=null;
    editing.value="";
    editingSeries.value="";
    repeat.value="";
    occurrences.value=[];
    excluded.value=[];
    participantCount.value=0;
    createEvent.value=false;
    purpose.value=eventId ? originLabel.value : "";
    closeDetails();
}
function removeResource(index:number){
    const [removed]=bundle.value.splice(index,1);
    for(const line of bundle.value){
        if(line.destination===removed.resource) line.destination="";
    }
    if(!bundle.value.length) discard();
}
function policyLabel(key:string){
    const label=__(key);
    return label===key ? key.replaceAll("_"," ").replace(/^./, c=>c.toUpperCase()) : label;
}
function policyValue(key:string, value:any) {
    if (typeof value === "boolean") return value ? __("Yes") : __("No");
    if (key==="hours") return value.map(([day,from,to]:string[])=>[__(day),from.slice(0,-3)+"–"+to.slice(0,-3)].join(" ")).join(", ");
    if (Array.isArray(value)) return value.join(", ");
    return value;
}
async function showPolicy(){
    if(policy.value){policy.value=null;return;}
    const resource=selected.value.id;
    const result=await run(()=>call("configuration.get_effective_policy",{resource}));
    if(result && selected.value?.id===resource){
        const values = Object.entries(result.values||result).filter(([,v])=>
            v!==null && v!=="" && (!Array.isArray(v) || v.length)
        );
        policy.value={values:Object.fromEntries(values),sources:result.sources,labels:result.source_labels};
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
        discard();
        focusedBooking.value="";
        await reloadTab();
        notice.value=result.status==="Pending Approval"?__("The booking is waiting for approval."):__("The booking is confirmed.");
    });
}
async function joinQueue(){
    await run(async()=>{
        await post("waitlist.join",{location:selected.value.location,resource:selected.value.id,
            starts_at:displayStart.value,ends_at:displayEnd.value,request_id:requestId()});
        closeDetails();
        focusedBooking.value="";
        await refreshRecords();
    },__("Added to the waiting list."));
}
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
    display.value="map";
    await reload();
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
async function confirmAction(message:string) {
    if (!props.page) return window.confirm(message);
    return new Promise<boolean>(resolve=>(window as any).frappe.confirm(message,()=>resolve(true),()=>resolve(false)));
}
async function cancel(booking:string,keep_event:number){
    if(!await confirmAction(__("Cancel the selected booking?")))return;
    await run(async()=>{await post("bookings.cancel",{booking,keep_event,request_id:requestId()});await reloadTab();},__("The booking was cancelled."));
}
async function cancelSeries(booking:string){
    if(!await confirmAction(__("Cancel this and future occurrences?")))return;
    await run(async()=>{await post("series.update",{booking,mode:"future",cancel:1,request_id:requestId()});await reloadTab();});
}
async function checkIn(item:string){await run(async()=>{
    await post("bookings.check_in",{item,qr_token:view.value==="qr" ? token : undefined,request_id:requestId()});
    if(view.value==="qr") view.value="main";
    await reloadTab();
},__("Arrival recorded."));}
async function checkOut(item:string){await run(async()=>{
    await post("bookings.check_out",{item,request_id:requestId()});await reloadTab();
},__("The remaining time was released."));}
async function releaseAssignment(item:any){await run(async()=>{
    await post("assignments.release",{assignment:item.id,starts_at:item.releaseStart,ends_at:item.releaseEnd,request_id:requestId()});
    item.releaseStart=item.releaseEnd="";
    await reloadTab();
},__("The assigned resource is open for booking."));}
async function revokeAssignment(release:string){await run(async()=>{
    await post("assignments.revoke",{release,request_id:requestId()});await reloadTab();
});}
async function respond(entry:string,accept:number){await run(async()=>{
    await post("waitlist.respond",{entry,accept,request_id:requestId()});await reloadTab();
});}
let initializing = true;
let disposed = false;
function scheduleRefresh(){
    clearTimeout(refreshTimer);
    refreshTimer=window.setTimeout(()=>{
        if(disposed || view.value!=="main") return;
        if(busy.value) scheduleRefresh();
        else void reloadTab();
    },600);
}
watch(location,()=>{
    const loc=locations.value.find(l=>l.id===location.value);
    if(loc)zone.value=loc.timezone;
    if(initializing) return;
    generation++;
    const keepAssignments=assignedOnly.value;
    resetFilters();
    assignedOnly.value=keepAssignments;
    closeDetails();
    resources.value=[];
    featureFilters.value=[];
    plan.value=null;
    loadError.value="";
    loading.value=Boolean(loc);
    if(!editing.value) discard();
    if(!start.value || !end.value) [start.value,end.value]=futureDefault(zone.value);
    remember().catch(problem=>{error.value=problem.message;});
    scheduleRefresh();
},{flush:"sync"});
watch([start,end],()=>{
    if(initializing) return;
    generation++;
    loading.value=true;
    scheduleRefresh();
},{flush:"sync"});
watch([repeat,repeatCount,purpose,skipHolidays,start,end,bundle],()=>{occurrences.value=[];excluded.value=[];},{deep:true});
watch(byId, visible=>{
    if(selected.value && !visible.has(selected.value.id)) closeDetails();
});
function setupDesk(flags:any) {
    if (!props.page) return;
    const page=props.page;
    const frappe=(window as any).frappe;
    const permits=(...actions:string[])=>flags.administrator || actions.some(action=>flags.operations.includes(action));
    if (permits("Manage Bookings","Operate","View Reports")) {
        page.add_menu_item(__("Booking Operations"),()=>frappe.set_route("booking-operations"));
    }
    if (permits("View Reports")) {
        page.add_menu_item(__("Resource Utilization"),()=>frappe.set_route("query-report","Resource Utilization"));
    }
    if (permits("Edit Map","Manage Resources")) {
        page.add_menu_item(__("Booking Configuration"),()=>frappe.set_route("booking-configuration"));
    }
    page.add_menu_item(__("Refresh"),()=>run(reloadTab));
}
onMounted(async()=>{
    await run(async()=>{
        const boot = props.initial;
        const [permitted, prefs, flags] = boot ? [boot.locations, boot.preferences, boot.capabilities] :
            await Promise.all([call("locations.list_allowed"),call("configuration.get_preferences"),call("configuration.get_capabilities")]);
        if(disposed) return;
        locations.value=permitted;favoriteIds.value=prefs.favorites||[];
        setupDesk(flags);
        calendarEnabled.value=flags.calendar && path.startsWith("/app");
        coordinator.value=flags.administrator || flags.operations.includes("Book for Others");
        let requested = params.get("location");
        const lookUpAssignment=entry==="assignments" && !requested;
        if(lookUpAssignment) {
            await refreshAssignments();
            requested=assignments.value.find(item=>permitted.some((p:any)=>p.id===item.location))?.location;
        }
        location.value = permitted.find((place:any)=>place.id===requested)?.id || permitted.find((place:any)=>place.id===prefs.location)?.id || permitted[0]?.id || "";
        zone.value=permitted.find((p:any)=>p.id===location.value)?.timezone || zone.value;
        [start.value,end.value]=futureDefault(zone.value);
        if(eventId){
            const info=await call("dinext_booking.integrations.calendar.event_context",{event:eventId});
            originLabel.value=info.subject;purpose.value=info.subject;
            if(info.booking) focusedBooking.value=info.booking;
            start.value=datetimeParts(info.starts_at,zone.value); if(info.ends_at)end.value=datetimeParts(info.ends_at,zone.value);
        }
        if(projectId && flags.projects){originLabel.value=projectId;team.value=await call("dinext_booking.integrations.projects.team",{project:projectId});}
        if(assetId){
            const info=await call("dinext_booking.integrations.assets.asset_context",{asset:assetId});
            if(info){location.value=info.location;originLabel.value=info.label;initialResource=info.resource;}
        }
        if(disposed) return;
        initializing=false;
        if(lookUpAssignment) await Promise.all([refreshRecords(),reload()]);
        else await reloadTab();
    });
    if(disposed) return;
    if(initializing) {
        initializing=false;
        loading.value=false;
        recordsReady.value=true;
    }
    await nextTick();
    if(entry==="waitlist") waiting.value?.scrollIntoView({block:"nearest"});
    if(entry==="my" || focusedBooking.value) reveal(myRecords.value);
    const realtime=(window as any).frappe?.realtime;
    realtime?.on("dinext_booking_availability_changed",scheduleRefresh);
    realtime?.on("dinext_booking_map_published",scheduleRefresh);
    realtime?.on("connect",scheduleRefresh);
    window.addEventListener("focus",scheduleRefresh);
});
onUnmounted(()=>{
    disposed=true;
    generation++;
    recordsRevision++;
    assignmentRevision++;
    clearTimeout(refreshTimer);window.removeEventListener("focus",scheduleRefresh);
    const realtime=(window as any).frappe?.realtime;
    realtime?.off("dinext_booking_availability_changed",scheduleRefresh);
    realtime?.off("dinext_booking_map_published",scheduleRefresh);
    realtime?.off("connect",scheduleRefresh);
});
</script>
