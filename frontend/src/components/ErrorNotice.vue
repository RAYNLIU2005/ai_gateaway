<script setup lang="ts">
import { CircleAlert } from '@lucide/vue'
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/alert'
import { AdminApiError } from '@/lib/api'

defineProps<{ error: unknown; title?: string }>()

const messages: Record<string, string> = {
  authentication_required: '会话已失效，请重新登录。',
  invalid_credentials: '账号、密码或后台访问权限未通过验证。',
  invalid_origin: '后台访问来源不匹配，请通过正确的后台地址重试。',
  invalid_csrf_token: '会话校验未通过，请刷新页面后重试。',
  rate_limited: '登录尝试过于频繁，请稍后重试。',
  admin_permission_denied: '当前角色无权执行此操作。',
  directory_unavailable: '目录服务暂时不可用，请稍后重试。',
  directory_user_not_found: 'LDAP 目录中未找到此账号。',
  administrator_exists: '此账号已登记为管理员。',
  app_category_exists: '此 App 分类已存在。',
  app_category_not_found: 'App 分类不存在，请刷新分类列表后重试。',
  app_category_in_use: '此分类仍被应用使用，请先调整应用分类。',
  app_category_default: '“未分类”是系统默认分类，不能重命名或删除。',
  last_owner: '不能停用或降权最后一位启用的所有者。',
  feishu_name_unavailable: '飞书没有返回可用的用户名，已保留当前名称。',
  feishu_name_source_unavailable:
    '此主体暂无可用的飞书应用连接，请先通过已启用的 Agent 完成主体登记。',
  feishu_name_refresh_conflict: '刷新期间主体或应用已变更，请重新刷新。',
  feishu_conversation_unverified: '飞书没有返回可核验的群信息，已保留当前名称。',
  feishu_conversation_unavailable: '暂时无法读取飞书群信息，请稍后重试。',
  feishu_identity_unverified: '飞书身份核验失败，已保留当前名称。',
  feishu_contact_unavailable: '暂时无法读取飞书用户信息，请稍后重试。',
  mapping_identity_conflict: '飞书返回的身份与已登记主体不一致，已保留当前名称。',
  feishu_credentials_rejected: '飞书未通过凭据校验，请核对 App ID 和 App Secret。',
  settings_too_large: '扩展配置总量不能超过 64 KiB。',
  feishu_credentials_missing: '此应用尚未配置飞书凭据，请在编辑连接中填写 App Secret。',
  feishu_auth_unavailable: '暂时无法连接飞书校验凭据，请稍后重试。',
  feishu_app_not_installed: '该应用尚未安装到飞书租户，请检查应用的发布和安装状态。',
  feishu_permissions_unavailable: '暂时无法查询飞书应用权限，请稍后重试。',
  feishu_secret_storage_unavailable: '网关凭据存储不可用，请联系管理员检查加密密钥。',
  group_exists: '该应用和租户下的飞书群已登记。',
  duplicate_object: '授权对象不能重复。',
  unregistered_object: '部分对象未登记或已不在当前目录中，请刷新后重新选择。',
  catalog_review_required: '部分对象尚未登记，请刷新目录并确认已复核后再保存。',
  unsupported_catalog_object: '部分对象不支持直接授权，请刷新目录并重新选择。',
  self_approval_forbidden: '申请人不能审批自己的申请。',
  already_decided: '此申请已有审批决定，请刷新记录。',
  oa_disabled: '后台未启用飞书 OA。没有创建申请，请联系管理员。',
  oa_scope_not_enabled: '应用或租户与后台飞书 OA 配置不一致，请核对后重试。',
  invalid_oa_applicant: '该个人主体没有有效的飞书 open_id，请核对主体登记。',
  regex_oa_group_applicant_unavailable:
    '该群没有可用的代提人。请先在该群通过可信 Agent 成功执行一次查询，再提交。',
  oa_group_requires_agent: '后台只支持发起个人主体的飞书审批；群授权请通过 Agent 申请。',
  oa_decision_required: '此申请由飞书审批，不能在后台手工作出决定。',
  invalid_request: '请求未通过服务端校验，请检查输入后重试。',
  not_found: '未找到该记录，请刷新列表。',
  management_unavailable: '管理服务暂时不可用，请稍后重试。',
}
function message(error: unknown) {
  if (!(error instanceof AdminApiError)) return '发生意外错误，请重试。'
  return Object.hasOwn(messages, error.code) ? messages[error.code] : error.message
}
</script>

<template>
  <Alert v-if="error" variant="destructive" role="alert" class="whitespace-normal break-all">
    <CircleAlert />
    <AlertTitle>{{ title || '操作未完成' }}</AlertTitle>
    <AlertDescription>
      <p>{{ message(error) }}</p>
      <p v-if="error instanceof AdminApiError" class="text-xs">
        错误码：{{ error.code
        }}<template v-if="error.requestId"> · 请求 ID：{{ error.requestId }}</template>
      </p>
    </AlertDescription>
  </Alert>
</template>
