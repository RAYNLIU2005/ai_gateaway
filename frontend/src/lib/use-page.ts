import {
  computed,
  onScopeDispose,
  ref,
  shallowRef,
  toValue,
  watch,
  type MaybeRefOrGetter,
} from 'vue'
import { list } from './api'
import type { Collection, Collections, Page } from './contracts'
import { session } from './session'

export type PageSource<T> = {
  page: Readonly<{ value: Page<T> | null }>
  loading: Readonly<{ value: boolean }>
  fault: Readonly<{ value: unknown }>
  previous: () => void
  next: () => void
  reload: () => Promise<void>
}

export function usePage<K extends Collection>(
  collection: MaybeRefOrGetter<K>,
  options: {
    limit?: number
    filter?: MaybeRefOrGetter<string>
    enabled?: MaybeRefOrGetter<boolean>
  } = {},
): PageSource<Collections[K]> {
  const page = shallowRef<Page<Collections[K]> | null>(null)
  const fault = shallowRef<unknown>(null)
  const loading = ref(false)
  const source = computed(() => toValue(collection))
  const requestId = computed(() => toValue(options.filter)?.trim() ?? '')
  const enabled = computed(() => toValue(options.enabled) ?? true)
  const limit = options.limit ?? 20
  let controller: AbortController | undefined
  let offset = 0

  async function load(nextOffset = offset) {
    controller?.abort()
    offset = nextOffset
    page.value = null
    fault.value = null
    loading.value = enabled.value && !!session.identity.value
    if (!loading.value) return
    const pending = new AbortController()
    controller = pending
    try {
      const filters = requestId.value ? { request_id: requestId.value } : {}
      const result = await session.read(
        () => list(source.value, { limit, offset, ...filters }, pending.signal),
        pending.signal,
      )
      if (pending.signal.aborted) return
      if (result.offset > 0 && result.offset >= result.total) {
        await load(Math.floor(Math.max(0, result.total - 1) / result.limit) * result.limit)
        return
      }
      offset = result.offset
      page.value = result
    } catch (error) {
      if (!pending.signal.aborted) fault.value = error
    } finally {
      if (controller === pending) loading.value = false
    }
  }

  watch([source, requestId, enabled, session.identity], () => void load(0), { immediate: true })
  onScopeDispose(() => controller?.abort())
  return {
    page,
    loading,
    fault,
    reload: () => load(),
    previous: () => {
      if (page.value) void load(Math.max(0, offset - page.value.limit))
    },
    next: () => {
      if (page.value && offset + page.value.limit < page.value.total)
        void load(offset + page.value.limit)
    },
  }
}
