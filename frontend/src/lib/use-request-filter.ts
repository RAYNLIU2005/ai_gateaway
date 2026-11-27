import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'

export function useRequestFilter() {
  const route = useRoute()
  const router = useRouter()
  return computed({
    get: () => (typeof route.query.request_id === 'string' ? route.query.request_id : ''),
    set: (value: string) => {
      void router.replace({ query: { ...route.query, request_id: value || undefined } })
    },
  })
}
