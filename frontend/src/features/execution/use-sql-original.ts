import { onScopeDispose, ref, watch, type Ref } from 'vue'
import { adminApi, AdminApiError } from '../../lib/api'
import { may, session } from '../../lib/session'

export function useSqlOriginal(requestId: Readonly<Ref<string | undefined>>) {
  const text = ref<string | null>(null)
  const loading = ref(false)
  const error = ref<string | null>(null)
  let controller: AbortController | undefined

  function hide() {
    controller?.abort()
    controller = undefined
    text.value = null
    error.value = null
    loading.value = false
  }

  async function reveal() {
    const id = requestId.value
    if (!id || !may('readSqlOriginal') || loading.value) return
    hide()
    const pending = new AbortController()
    controller = pending
    loading.value = true
    try {
      const result = await session.read(
        () => adminApi.sqlOriginal(id, pending.signal),
        pending.signal,
      )
      if (controller === pending && typeof result?.sql === 'string') text.value = result.sql
      else if (controller === pending) error.value = '管理服务未返回有效的 SQL 原文。'
    } catch (failure) {
      if (controller !== pending) return
      error.value =
        failure instanceof AdminApiError && failure.code === 'sql_original_unavailable'
          ? '没有可用的 SQL 原文（可能已过期，或该请求未留存原文）。'
          : '无法读取 SQL 原文，请稍后重试。'
    } finally {
      if (controller === pending) loading.value = false
    }
  }

  watch([requestId, session.identity], hide, { flush: 'sync' })
  onScopeDispose(hide)
  return { text, loading, error, hide, reveal }
}
