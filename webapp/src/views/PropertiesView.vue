<script setup>
import { ref } from "vue"
import {z} from 'zod'
import { useProperties } from "@/composables/useProperties"
import { useToast } from "primevue"

import SmartDialog from "@/components/SmartDialog.vue"
import SmartTable from "@/components/SmartTable.vue"

import { numberRegex } from "@/services/formats" 

const { properties, columns, deleteProperty, submitProperty, toggleProperty } = useProperties()
const showPropertyModal = ref(false)

const toast = useToast()

const questions = [
{
    name: "name",
    label:"Property Name",
    type: "text",
    schema: z.string().min(1, {message: "Guest name is required!"}),
    attributes: {
      mask: "autofocus"
    }
  },
{
    name: "address",
    label:"Condo Address",
    type: "text",
    schema: z.string({invalid_type_error: "Invalid address!"}),
    attributes: {
      mask: "autofocus"
    }
  },
{
    name: "dtmf",
    label:"Dial Tone",
    type: "number",
    schema: z.number().int().nonnegative().lt(10),
    attributes: {
      min: 0,
      max: 9,
      inputId: "integeronly",
    }
  },
{
    name: "dtmf_delay_seconds",
    label: "Wait before dial tone (seconds)",
    type: "number",
    schema: z.number().int().min(0).max(5),
    attributes: { min: 0, max: 5 },
  },
{
    name: "dtmf_repeat_count",
    label: "Dial tone presses (1 second apart)",
    type: "number",
    schema: z.number().int().min(1).max(3),
    attributes: { min: 1, max: 3 },
  },
{
    name: "number",
    label:"Condo Phone Number",
    type: "mask",
    schema: z.string().regex(new RegExp(numberRegex), "Invalid phone number!"),
    attributes: {
      mask: "+9 (999) 999-9999"
    }
  },
]

const initialPropertyValue = ref({})

const openProperty = ({data = {}} = {}) => {
  initialPropertyValue.value = {
    ...data,
    dtmf_delay_seconds: data.dtmf_delay_seconds ?? 0,
    dtmf_repeat_count: data.dtmf_repeat_count ?? 1,
  }
  showPropertyModal.value = true
}

const onSubmitProperty = async ({ valid, values }) => {
  if (!valid) return
  try {
    const saved = await submitProperty(values)
    if (saved) showPropertyModal.value = false
  } catch (err) {
    toast.add({
        severity: "error",
        detail: err,
        summary: "Failed submitting property",
        life: 3000
    })
  }
}
</script>

<template>
    <!-- Header -->
    <div class="w-[80%] ml-auto mr-auto mt-[5rem] flex items-center">
      <span class="text-xl font-bold">Properties</span>
    </div>

  <!-- Body -->
  <div class="w-[80%] ml-auto mr-auto my-[2rem]">
    <SmartTable :values="properties" :columns="columns" editable toggleable :open-form="openProperty" :del="deleteProperty" :toggle="toggleProperty" />
  </div>

  <SmartDialog :onSubmit="onSubmitProperty" :initial-values="initialPropertyValue" :questions="questions" v-model:visible="showPropertyModal" header="Property"/>
</template>
