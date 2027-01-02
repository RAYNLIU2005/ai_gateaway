import type { CatalogObject, DirectGrantInput } from '../../lib/contracts'
import { limits, objectKey } from '../../lib/validation'

export function canSelectGrantObject(item: CatalogObject) {
  return (
    !item.granted &&
    (item.direct_grant_state === 'registered' || item.direct_grant_state === 'review_required')
  )
}

export function updateGrantSelection(
  selected: ReadonlyMap<string, CatalogObject>,
  item: CatalogObject,
  checked: boolean,
) {
  const key = objectKey(item)
  const next = new Map(selected)
  if (!checked) next.delete(key)
  else if (next.size < limits.objects && canSelectGrantObject(item)) next.set(key, item)
  return next
}

export function updateGrantPageSelection(
  selected: ReadonlyMap<string, CatalogObject>,
  page: readonly CatalogObject[],
  checked: boolean,
) {
  const next = new Map(selected)
  for (const item of page) {
    const key = objectKey(item)
    if (!checked) next.delete(key)
    else if (next.size < limits.objects && !next.has(key) && canSelectGrantObject(item))
      next.set(key, item)
  }
  return next
}

export function grantReviewCount(selected: ReadonlyMap<string, CatalogObject>) {
  return [...selected.values()].filter((item) => item.direct_grant_state === 'review_required')
    .length
}

export function buildDirectGrantInput(
  selected: ReadonlyMap<string, CatalogObject>,
  confirmed: boolean,
): DirectGrantInput | undefined {
  if (!selected.size || selected.size > limits.objects) return
  if ([...selected.values()].some((item) => !canSelectGrantObject(item))) return
  const requiresReview = grantReviewCount(selected) > 0
  if (requiresReview && !confirmed) return
  return {
    objects: [...selected.values()].map(({ schema, object_name }) => ({ schema, object_name })),
    ...(requiresReview ? { confirm_catalog_review: true } : {}),
  }
}
