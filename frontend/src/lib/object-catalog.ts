import type { ObjectRef } from './contracts'

export const catalogObjectKey = ({ schema, object_name }: ObjectRef) =>
  JSON.stringify([schema, object_name])
