import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'

export interface SqlRequestFilters {
  status?: string
  started_at?: string
  ended_at?: string
  object_ref?: string
  subject_key?: string
  sender_key?: string
  category?: string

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
    get: (previous) => {
      const chatType = queryValue(route.query.chat_type)
      const normalizedChatType: SqlRequestFilters['chat_type'] =
        chatType === 'group' || chatType === 'p2p' ? chatType : ''
      const filters: SqlRequestFilters = {
        status: queryValue(route.query.status) || undefined,
        started_at: queryValue(route.query.started_at) || undefined,
        ended_at: queryValue(route.query.ended_at) || undefined,
        object_ref: queryValue(route.query.object_ref) || undefined,
        subject_key: queryValue(route.query.subject_key) || undefined,
        sender_key: queryValue(route.query.sender_key) || undefined,
        category: queryValue(route.query.app_category) || undefined,
        request_id: queryValue(route.query.request_id),
        app_id: queryValue(route.query.app_id),
        chat_type: normalizedChatType,
        error_code: queryValue(route.query.error_code),
      }
      return previous &&
        (Object.keys(filters) as (keyof SqlRequestFilters)[]).every(
          (key) => filters[key] === previous[key],
        )
        ? previous
        : filters
    },
    set: (value) => {
      void router.replace({
        query: {
          ...route.query,
          status: value.status || undefined,
          started_at: value.started_at || undefined,
          ended_at: value.ended_at || undefined,
          object_ref: value.object_ref || undefined,
          subject_key: value.subject_key || undefined,
          sender_key: value.sender_key || undefined,
          app_category: value.category || undefined,

          request_id: value.request_id || undefined,
          app_id: value.app_id || undefined,
          chat_type: value.chat_type || undefined,
          error_code: value.error_code || undefined,
        },
      })
    },
  })
}
