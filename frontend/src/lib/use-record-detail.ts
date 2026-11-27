import {
  computed,
  onScopeDispose,
  ref,
  shallowRef,
  toValue,
  watch,
  type MaybeRefOrGetter,
} from 'vue'
import { AdminApiError, detail } from './api'
import type { DetailCollection, Details, Identifier } from './contracts'
import { session } from './session'

export function useRecordDetail<K extends DetailCollection>(collection: MaybeRefOrGetter<K>) {
  const source = computed(() => toValue(collection))
  const id = ref<Identifier | null>(null)
  const isOpen = computed(() => id.value !== null)
  const item = shallowRef<Details[K] | null>(null)
  const fault = shallowRef<unknown>(null)
  const loading = ref(false)
  let controller: AbortController | undefined

  function clear() {
    controller?.abort()
    controller = undefined
    item.value = null
    fault.value = null
    loading.value = false
  }

  async function reload() {
    clear()
    const recordId = id.value
    if (recordId === null || !session.identity.value) return
    const pending = new AbortController()
    controller = pending
    loading.value = true
    try {
      const result = await session.read(
        () => detail(source.value, recordId, pending.signal),
        pending.signal,
      )
      if (pending.signal.aborted) return
      if (!result || typeof result !== 'object')
        throw new AdminApiError(200, 'INVALID_DETAIL', '管理服务未返回有效的记录详情。')
      item.value = result
    } catch (error) {
      if (!pending.signal.aborted) fault.value = error
    } finally {
      if (controller === pending) loading.value = false
    }
  }

  watch(id, () => void reload(), { flush: 'sync' })
  watch(
    [source, session.identity],
    () => {
      id.value = null
    },
    { flush: 'sync' },
  )
  onScopeDispose(clear)

  return {
    isOpen,
    item,
    loading,
    fault,
    reload,
    open: (value: Identifier) => {
      id.value = value
    },
    close: () => {
      id.value = null
    },
  }
}
