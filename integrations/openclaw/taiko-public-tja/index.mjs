const route = 'http://127.0.0.1:18794/internal/v1/taiko-readonly/tools/resolve_chart';

export function groupFor(ctx) {
  const config = ctx.getRuntimeConfig ? ctx.getRuntimeConfig() : (ctx.runtimeConfig ?? ctx.config);
  const channel = config?.channels?.qqbot;
  const target = /^qqbot:group:([0-9a-f]{32})$/i.exec(ctx.deliveryContext?.to ?? '');
  if (!target || ctx.messageChannel !== 'qqbot' || ctx.agentId !== 'main' ||
      ctx.deliveryContext?.channel !== 'qqbot' || ctx.deliveryContext?.accountId !== 'default' ||
      !ctx.requesterSenderId || ctx.backgroundRun ||
      (ctx.inputProvenance && ctx.inputProvenance.kind !== 'external_user') ||
      channel?.groupPolicy !== 'allowlist' || channel.enabled !== true) return null;
  const id = target[1].toUpperCase();
  if (ctx.sessionKey?.toLowerCase() !== 'agent:main:qqbot:group:' + id.toLowerCase()) return null;
  return channel.groupAllowFrom?.some(group => typeof group === 'string' && group.toUpperCase() === id) ? id : null;
}

export default {
  id: 'taiko-public-tja',
  register(api) {
    api.registerTool({contextVersion: 2, create(ctx) {
      if (!groupFor(ctx)) return null;
      return {
        name: 'resolve_chart', label: '查询 TJA 谱面',
        description: '按歌曲、曲名、文件名或已返回的 fileId 查询谱面身份及可验证的源谱块。',
        parameters: {
          type: 'object', additionalProperties: false, required: ['region', 'gameVersion'],
          properties: {
            query: {type: 'string', maxLength: 256}, songId: {type: 'integer', minimum: 1},
            fileId: {type: 'string', pattern: '^tja:[0-9a-f]{64}:[0-9a-f]{64}$'},
            region: {enum: ['UNKNOWN', 'CN', 'JP']}, gameVersion: {type: ['string', 'null']},
            course: {enum: ['Easy', 'Normal', 'Hard', 'Oni', 'Edit']},
            offset: {type: 'integer', minimum: 0, maximum: 1000000},
            maxCandidates: {type: 'integer', minimum: 1, maximum: 20}
          }, oneOf: ['query','songId','fileId'].map(key => ({required: [key]}))
        },
        async execute(_callId, args) {
          ctx.assertInvocationCurrent();
          const group = groupFor(ctx);
          if (!group) throw new Error('仅限白名单 QQ 群内的当前请求');
          const token = process.env.TAIKO_READONLY_BEARER;
          if (!token) throw new Error('Adapter 凭据未配置');
          const res = await fetch(route, {
            method: 'POST', redirect: 'error', signal: AbortSignal.timeout(30000),
            headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + token,
                      'X-Taiko-Venue': 'qqbot/group', 'X-Taiko-Group': group},
            body: JSON.stringify(args)
          });
          const details = await res.json();
          return {content: [{type: 'text', text: JSON.stringify(details)}], details};
        }
      };
    }}, {name: 'resolve_chart'});
  }
};
