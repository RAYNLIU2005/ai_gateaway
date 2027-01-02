const encoder = new TextEncoder()

export function parseSchemaRules(text: string): { values: string[] } | { error: string } {
  const values = [...new Set(text.split(/\r\n|\r|\n/).filter((line) => line.trim()))]
  if (values.length > 100) return { error: '最多可填写 100 条规则。' }
  const invalid = values.findIndex(
    (value) => value.includes('\u0000') || encoder.encode(value).length > 63,
  )
  if (invalid >= 0) return { error: '每条规则最多支持 63 个 UTF-8 字节，且不能包含空字符。' }
  return { values }
}
