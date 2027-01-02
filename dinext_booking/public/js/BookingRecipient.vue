<template>
  <label>
    {{ __("Recipient") }}
    <input type="email" :value="value" :list="listId" autocomplete="off"
      :placeholder="__('Search by name or email')" @input="change">
    <datalist :id="listId" data-cy="booking-recipients">
      <option v-for="member in options" :key="member.id" :value="member.id">{{ member.label }}</option>
    </datalist>
  </label>
</template>

<script setup lang="ts">
import {ref, watch} from "vue";
import {__, call, requestId} from "./client";

const props = defineProps<{value: string; resource: string; project?: string}>();
const emit = defineEmits<{change: [value: string]}>();
const listId = "dn-recipient-" + requestId();
const options = ref<{id: string; label: string}[]>([]);
const text = ref("");

function change(event: Event) {
    text.value = (event.target as HTMLInputElement).value;
    emit("change", text.value);
}

watch([() => props.resource, () => props.project, text], ([resource, project, query], _, onCleanup) => {
    options.value = [];
    const q = query.trim();
    if (!resource || (q.length < 2 && (q || !project))) return;
    let current = true;
    const timer = window.setTimeout(async () => {
        try {
            const result = await call("choices.booking_recipients", {resource, q, project});
            if (current) options.value = result;
        } catch {
            if (current) options.value = [];
        }
    }, 250);
    onCleanup(() => {
        current = false;
        clearTimeout(timer);
    });
}, {immediate: true});
</script>
