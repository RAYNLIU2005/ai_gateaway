import type { Application, ObjectRef } from './contracts'

export type FieldErrors = Record<string, string>
type Field = [value: string, label: string, maximum?: number]

export const limits = {
  username: 128,
  password: 1024,
  id: 128,
  name: 100,
  reason: 500,
  days: 90,
  objects: 50,
} as const
const identifier = /^[A-Za-z0-9_.:-]{1,128}$/
export const requestIdPattern = /^[a-f0-9]{32}$/

export function requiredFields(fields: Record<string, Field>): FieldErrors {
  const errors: FieldErrors = {}
  for (const [name, [value, label, maximum]] of Object.entries(fields)) {
    if (!value.trim()) errors[name] = `请填写${label}。`
    else if (value.includes('\0')) errors[name] = `${label}含有无效字符。`
    else if (maximum && [...value.trim()].length > maximum)
      errors[name] = `${label}不能超过 ${maximum} 个字符。`
  }
  return errors
}

export function scopeErrors(fields: Record<string, [value: string, label: string]>): FieldErrors {
  const errors = requiredFields(fields)
  for (const [name, [value, label]] of Object.entries(fields)) {
    if (!errors[name] && !identifier.test(value.trim())) {
      errors[name] = `${label}须为 1–${limits.id} 位，仅支持英文字母、数字及 _ . : -。`
    }
  }
  return errors
}

export function parseDays(value: string): number | null {
  const days = Number(value)
  return /^\d+$/.test(value.trim()) && Number.isSafeInteger(days) && days > 0 && days <= limits.days
    ? days
    : null
}

export const objectKey = (value: ObjectRef) => JSON.stringify([value.schema, value.object_name])
export const objectLabel = ({ schema, object_name }: ObjectRef) => `${schema}.${object_name}`

export function validateApplication(input: Application): FieldErrors {
  const errors = {
    ...scopeErrors({
      app_id: [input.app_id, '应用 ID'],
      tenant_key: [input.tenant_key, '租户标识'],
      subject_id: [input.subject_id, '授权主体'],
    }),
    ...requiredFields({ reason: [input.reason, '申请理由', limits.reason] }),
  }
  if (input.subject_type !== 'group' && input.subject_type !== 'person')
    errors.subject_type = '请选择有效的主体类型。'
  if (!input.objects.length) errors.objects = '请从对象目录选择至少一个表或视图。'
  else if (input.objects.length > limits.objects)
    errors.objects = `一次最多可选择 ${limits.objects} 个对象。`
  else if (new Set(input.objects.map(objectKey)).size !== input.objects.length)
    errors.objects = '请选择不重复的对象。'
  return errors
}
