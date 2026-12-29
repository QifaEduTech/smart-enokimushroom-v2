<template><view class="section-tabs" role="tablist"><button v-for="item in items" :key="item.value" class="section-tab" :class="{ selected: modelValue === item.value }" role="tab" :aria-selected="modelValue === item.value" @click="$emit('update:modelValue',item.value)">{{ item.label }}</button></view></template>
<script setup>
defineProps({ modelValue: String, items: { type: Array, default: () => [] } })
defineEmits(['update:modelValue'])
</script>
<style scoped>
.section-tabs{display:flex;align-items:center;gap:4px;padding:4px;border:1px solid #e7ece9;border-radius:13px;background:#edf1ee;margin-bottom:4px}.section-tab{flex:1;min-width:0;min-height:38px;margin:0;padding:9px 5px;font-size:12px;font-weight:550;color:#77847c;background:transparent;border-radius:9px;line-height:20px;white-space:nowrap}.section-tab.selected{background:#fff;color:#193f2e;box-shadow:0 2px 5px #1b3c2810;font-weight:700}.section-tab::after{border:0}@media(max-width:340px){.section-tab{font-size:11px;padding:9px 3px}}
</style>
