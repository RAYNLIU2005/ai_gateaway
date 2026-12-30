import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'

export interface SqlRequestFilters {
  request_id: string
  app_id: string
  chat_type: '' | 'group' | 'p2p'
  error_code: string
}

const queryValue = (value: unknown) => (typeof value === 'string' ? value : '')

export function useSqlRequestFilter() {
  const route = useRoute()
  const router = useRouter()
  return computed<SqlRequestFilters>({
    get: () => {
      const chatType = queryValue(route.query.chat_type)
      const normalizedChatType: SqlRequestFilters['chat_type'] =
        chatType === 'group' || chatType === 'p2p' ? chatType : ''
      return {
        request_id: queryValue(route.query.request_id),
        app_id: queryValue(route.query.app_id),
        chat_type: normalizedChatType,
        error_code: queryValue(route.query.error_code),
      }
    },
    set: (value) => {
      void router.replace({
        query: {
          ...route.query,
          request_id: value.request_id || undefined,
          app_id: value.app_id || undefined,
          chat_type: value.chat_type || undefined,
          error_code: value.error_code || undefined,
        },
      })
    },
  })
}
