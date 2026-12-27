<template>
  <svg class="dn-icon" width="16" height="16" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
    <use :href="'#es-'+(solid ? 'solid-' : 'line-')+name" />
  </svg>
</template>

<script setup lang="ts">
defineProps<{name: string; solid?: boolean}>();
</script>
