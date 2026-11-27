import { readonly, shallowRef } from 'vue'
import { adminApi, AdminApiError, isAuthError } from './api'
import { can, roleLabels, type Ability } from './access'
import type { Identity, LoginInput, SessionResponse } from './contracts'

export function createSession() {
  const identity = shallowRef<Identity | null>(null)
  let epoch = 0

  function clear() {
    epoch++
    identity.value = null
  }

  function accept(value: SessionResponse) {
    if (
      !value ||
      !Object.hasOwn(roleLabels, value.role) ||
      value.id == null ||
      typeof value.username !== 'string'
    ) {
      clear()
      throw new AdminApiError(200, 'INVALID_SESSION', '管理服务返回了无法识别的管理员身份。')
    }
    const { id, username, role } = value
    if (
      identity.value?.id !== id ||
      identity.value?.role !== role ||
      identity.value?.username !== username
    ) {
      epoch++
      identity.value = { id, username, role }
    }
  }

  async function me(signal?: AbortSignal) {
    const started = epoch
    try {
      const result = await adminApi.me(signal)
      signal?.throwIfAborted()
      if (started !== epoch) throw new DOMException('会话已变更', 'AbortError')
      accept(result)
      return result
    } catch (error) {
      if (
        !signal?.aborted &&
        started === epoch &&
        (isAuthError(error) || (error instanceof AdminApiError && error.status === 403))
      )
        clear()
      throw error
    }
  }

  async function refresh() {
    await me()
  }

  async function login(input: LoginInput, signal?: AbortSignal) {
    const started = epoch
    await adminApi.login(input, signal)
    signal?.throwIfAborted()
    if (started !== epoch) throw new DOMException('会话已变更', 'AbortError')
    await me(signal)
  }

  async function read<T>(operation: () => Promise<T>, signal?: AbortSignal): Promise<T> {
    const started = epoch
    try {
      const result = await operation()
      signal?.throwIfAborted()
      if (started !== epoch) throw new DOMException('会话已变更', 'AbortError')
      return result
    } catch (error) {
      if (!signal?.aborted && started === epoch) {
        if (isAuthError(error)) clear()
        else if (error instanceof AdminApiError && error.status === 403)
          await refresh().catch(() => {})
      }
      throw error
    }
  }

  async function change<T>(
    operation: (csrf: string) => Promise<T>,
    signal?: AbortSignal,
    ability?: Ability,
  ): Promise<T> {
    const before = identity.value
    const { csrf_token } = await me(signal)
    signal?.throwIfAborted()
    if (
      before !== null &&
      (identity.value?.id !== before.id || (ability && before.role !== identity.value.role))
    ) {
      throw new AdminApiError(403, 'SESSION_CHANGED', '当前登录账号已变更，请重新打开表单。')
    }
    if (ability && !can(identity.value?.role, ability)) {
      throw new AdminApiError(403, 'FORBIDDEN', '当前角色无权执行此操作。')
    }
    return read(() => operation(csrf_token), signal)
  }

  async function logout() {
    try {
      await change(adminApi.logout)
      clear()
    } catch (error) {
      if (!isAuthError(error)) throw error
    }
  }

  return { identity: readonly(identity), refresh, login, read, change, logout }
}

export const session = createSession()
export const may = (ability: Ability) => can(session.identity.value?.role, ability)
