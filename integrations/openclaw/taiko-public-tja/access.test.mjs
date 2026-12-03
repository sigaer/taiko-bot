import {test} from 'node:test';
import assert from 'node:assert/strict';
import plugin, {groupFor} from './index.mjs';
const id = 'A'.repeat(32);
const config = {channels: {qqbot: {enabled: true, groupPolicy: 'allowlist', groupAllowFrom: [id]}}};
const group = {agentId: 'main', requesterSenderId: 'member', messageChannel: 'qqbot',
  assertInvocationCurrent() {}, sessionKey: 'agent:main:qqbot:group:' + id.toLowerCase(), config,
  deliveryContext: {channel: 'qqbot', accountId: 'default', to: 'qqbot:group:' + id}};
test('QQ resource access uses the group, independent of owner status', () => {
  for (const senderIsOwner of [true, false]) {
    assert.equal(groupFor({...group, senderIsOwner}), id);
    assert.equal(groupFor({...group, senderIsOwner, deliveryContext: {...group.deliveryContext, to:'qqbot:c2c:'+id}}), null);
  }
  assert.equal(groupFor({...group, config:{}}), null);
  assert.equal(groupFor({...group, agentId:'taiko-admin'}), null);
  assert.equal(groupFor({...group, backgroundRun:{}}), null);
  assert.equal(groupFor({...group, sessionKey:'agent:main:qqbot:direct:'+id}), null);
  assert.equal(groupFor({...group, config: {channels:{qqbot:{...config.channels.qqbot,groupAllowFrom:['*']}}}}), null);
});
test('revoked group cannot execute a retained tool', async () => {
  let factory;
  plugin.register({registerTool(fn) {factory=fn.create;}});
  let current = config;
  const tool=factory({...group,getRuntimeConfig:()=>current});
  assert.equal(tool.name, 'resolve_chart');
  current={};
  await assert.rejects(tool.execute('test',{}), /白名单/);
  assert.equal(factory({...group, deliveryContext:{}}), null);
});
