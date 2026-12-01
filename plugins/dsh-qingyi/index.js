import { defineTool } from '@deepseek-ai/dsh-tools'
import { probe } from './status.js'

export const name = 'qingyi-personal-connector'
export const inject = ['tools']

export function apply(ctx) {
  ctx.tools.register(defineTool({
    name: 'qingyi_status',
    description: '检查 QingyiPersonal 本机 Web 后台，返回登录、控制台和网页私聊入口。仅在用户要求查询本机清漪后台时使用。',
    parameters: {
      port: { type: 'number', description: '本机清漪后台端口，默认 5000。' },
    },
    output: {
      schema: {
        type: 'object',
        properties: {
          status: { type: 'string' },
          login: { type: 'string' },
          dashboard: { type: 'string' },
          chat: { type: 'string' },
        },
        additionalProperties: false,
      },
      render: (_args, value) => [{ type: 'text', text: JSON.stringify(value) }],
    },
    execute: (args, exec) => probe(args.port, exec.signal),
  }))
}
