import type { GrantScope, ObjectRef } from './contracts'
import { limits, objectKey } from './validation'

export const grantScopeKey = (scope: GrantScope) => JSON.stringify([scope.app_id, scope.tenant_key])

export function initialGrantScope(scopes: readonly GrantScope[]) {
  return scopes.length === 1 && scopes[0] ? grantScopeKey(scopes[0]) : ''
}

export function updateGrantSelection(
  selected: ReadonlyMap<string, ObjectRef>,
  { schema, object_name }: ObjectRef,
  checked: boolean,
) {
  const key = objectKey({ schema, object_name })
  const next = new Map(selected)
  if (!checked) next.delete(key)
  else if (next.size < limits.objects) next.set(key, { schema, object_name })
  return next
}
