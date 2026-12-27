<template>
  <span class="dn-avatar" :title="people.map(person=>person.label).join(', ')">
    <span class="dn-face">
      <img v-if="person.image && failed !== person.image" :src="person.image" alt="" @error="failed=person.image">
      <template v-else>{{ initials }}</template>
    </span>
    <small v-if="people.length>1">+{{ people.length-1 }}</small>
  </span>
</template>

<script setup lang="ts">
import {computed, ref} from "vue";

const props = defineProps<{people: {label: string; image?: string}[]}>();
const person = computed(()=>props.people[0]);
const failed = ref("");
const initials = computed(()=>{
    const words = person.value.label.trim().split(/\s+/);
    return (words[0].slice(0,1)+(words.length>1 ? words[words.length-1][0] : "")).toUpperCase();
});
</script>
