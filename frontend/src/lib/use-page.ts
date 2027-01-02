import {
  computed,
  onScopeDispose,
  ref,
  shallowRef,
  toValue,
  watch,
  type MaybeRefOrGetter,
  type Ref,
  type ShallowRef,
} from 'vue'
import { list } from './api'
import type {
  ApprovalView,
  CatalogObject,
  Collection,
  CollectionPage,
  Collections,
  ObjectGrantFilter,
  ObjectRef,
  GrantSubject,
  GrantCatalogFilter,
  Page,
  PermissionFilter,
  SqlRequestFilter,
  SubjectType,
} from './contracts'
import { session } from './session'

export type PageSource<T, P extends Page<T> = Page<T>> = {
  page: Readonly<{ value: P | null }>
  loading: Readonly<{ value: boolean }>
  fault: Readonly<{ value: unknown }>
  pageSize?: Ref<number>
  previous: () => void
  next: () => void
  reload: () => Promise<void>
}

export function usePage<K extends Collection>(
  collection: MaybeRefOrGetter<K>,
  options: {
    limit?: MaybeRefOrGetter<number>
    filter?: MaybeRefOrGetter<string>
    recordId?: MaybeRefOrGetter<string | undefined>
    tokenAppId?: MaybeRefOrGetter<string | undefined>
    pending?: MaybeRefOrGetter<boolean>
    approvalView?: MaybeRefOrGetter<ApprovalView>
    catalogSearch?: MaybeRefOrGetter<string>
    catalogSchema?: MaybeRefOrGetter<string>
    catalogKind?: MaybeRefOrGetter<CatalogObject['kind'] | undefined>
    grantSubject?: MaybeRefOrGetter<GrantSubject | undefined>
    grantCatalog?: MaybeRefOrGetter<GrantCatalogFilter | undefined>
    grantSearch?: MaybeRefOrGetter<string>
    permissionFilter?: MaybeRefOrGetter<PermissionFilter | undefined>
    sqlRequestFilter?: MaybeRefOrGetter<SqlRequestFilter | undefined>
    subjectType?: MaybeRefOrGetter<SubjectType | undefined>
    subjectSearch?: MaybeRefOrGetter<string>
    enabled?: MaybeRefOrGetter<boolean>
    objectGrants?: MaybeRefOrGetter<ObjectGrantFilter | undefined>
    historyObject?: MaybeRefOrGetter<ObjectRef | undefined>
  } = {},
): PageSource<Collections[K], CollectionPage<K>> {
  const page: ShallowRef<CollectionPage<K> | null> = shallowRef(null)
  const fault = shallowRef<unknown>(null)
  const loading = ref(false)
  const source = computed(() => toValue(collection))
  const requestId = computed(() => toValue(options.filter)?.trim() ?? '')
  const tokenAppId = computed(() => toValue(options.tokenAppId))
  const recordId = computed(() => toValue(options.recordId)?.trim())
  const catalogSchema = computed(() => toValue(options.catalogSchema)?.trim())
  const catalogKind = computed(() => toValue(options.catalogKind))
  const grantSubject = computed(() => toValue(options.grantSubject))
  const grantCatalog = computed(() => toValue(options.grantCatalog))
  const grantSearch = computed(() => toValue(options.grantSearch)?.trim())
  const permissionFilter = computed(() => toValue(options.permissionFilter))
  const sqlRequestFilter = computed(() => toValue(options.sqlRequestFilter))
  const approvalView = computed(() => toValue(options.approvalView))
  const pendingOnly = computed(() => toValue(options.pending))
  const catalogSearch = computed(() => toValue(options.catalogSearch)?.trim())
  const objectGrants = computed(() => toValue(options.objectGrants))
  const subjectType = computed(() => toValue(options.subjectType))
  const subjectSearch = computed(() => toValue(options.subjectSearch)?.trim())
  const historyObject = computed(() => toValue(options.historyObject))
  const enabled = computed(() => toValue(options.enabled) ?? true)
  const pageSize = ref(20)
  const limit = computed(() => toValue(options.limit) ?? pageSize.value)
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
      const result = await session.read(
        () =>
          list(
            source.value,
            {
              limit: limit.value,
              offset,
              request_id: requestId.value || undefined,
              record_id: recordId.value || undefined,
              token_app_id: tokenAppId.value,
              pending: pendingOnly.value,
              approval_view: approvalView.value,
              catalog_search: catalogSearch.value,
              catalog_schema: catalogSchema.value,
              catalog_kind: catalogKind.value,
              grant_subject: grantSubject.value,
              grant_catalog: grantCatalog.value,
              grant_search: grantSearch.value,
              permission_filter: permissionFilter.value,
              sql_request_filter: sqlRequestFilter.value,
              subject_type: subjectType.value,
              subject_search: subjectSearch.value,
              object_grants: objectGrants.value,
              history_object: historyObject.value,
            },
            pending.signal,
          ),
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

  watch(
    [
      source,
      limit,
      requestId,
      recordId,
      tokenAppId,
      pendingOnly,
      approvalView,
      catalogSearch,
      catalogSchema,
      catalogKind,
      grantSubject,
      grantCatalog,
      grantSearch,
      permissionFilter,
      sqlRequestFilter,
      objectGrants,
      historyObject,
      subjectType,
      subjectSearch,
      enabled,
      session.identity,
    ],
    () => void load(0),
    {
      immediate: true,
    },
  )
  onScopeDispose(() => controller?.abort())
  return {
    page,
    loading,
    fault,
    pageSize: options.limit === undefined ? pageSize : undefined,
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
