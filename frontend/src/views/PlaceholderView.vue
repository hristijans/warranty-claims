<script setup lang="ts">
import { useRoute } from 'vue-router'

const route = useRoute()
</script>

<template>
  <main class="screen">
    <h1>{{ route.meta.title }}</h1>
  </main>
</template>
