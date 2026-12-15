const { insist } = require('../lib/errors.cjs');
// Baileys permission hints. Unclassified actions and content wait for the user’s approval.
const PERMISSIONS = {
  groupMetadata: ['read', 'read a group'], groupFetchAllParticipating: ['read', 'list groups'], groupGetInviteInfo: ['read', 'look up an invite'],
  groupRequestParticipantsList: ['read', 'list join requests'], groupInviteCode: ['read', 'read the invite link'], onWhatsApp: ['read', 'check numbers are on WhatsApp'],
  profilePictureUrl: ['read', 'read a profile photo'], fetchStatus: ['read', 'read an About'], fetchBlocklist: ['read', 'read the block list'],
  fetchPrivacySettings: ['read', 'read privacy settings'], getBusinessProfile: ['read', 'read a business profile'], fetchDisappearingDuration: ['read', 'read disappearing-message timers'],
  presenceSubscribe: ['read', 'watch presence'], fetchMessageHistory: ['read', 'read older messages'],
  chatModify: ['own', 'pin, mute, archive or mark a chat'], star: ['own', 'star messages'], readMessages: ['own', 'mark messages read'], sendPresenceUpdate: ['own', 'show typing or presence'],
  sendMessage: ['send', 'send a message'],
  groupCreate: ['word', 'create a group with'], groupParticipantsUpdate: ['word', 'change group members'], groupUpdateSubject: ['word', 'rename a group'],
  groupUpdateDescription: ['word', "change a group's description"], groupSettingUpdate: ['word', "change a group's settings"], groupMemberAddMode: ['word', 'change who may add members'],
  groupJoinApprovalMode: ['word', 'change join approval'], groupToggleEphemeral: ['word', 'change disappearing messages in a group'], groupRevokeInvite: ['word', 'revoke the invite link'],
  groupLeave: ['word', 'leave a group'], groupAcceptInvite: ['word', 'join a group by invite'], groupAcceptInviteV4: ['word', 'join a group by invite'],
  groupRequestParticipantsUpdate: ['word', 'approve or reject join requests'], updateBlockStatus: ['word', 'block or unblock'],
  updateProfileName: ['word', 'change the profile name'], updateProfilePicture: ['word', 'change a profile photo'], removeProfilePicture: ['word', 'remove a profile photo'],
  updateProfileStatus: ['word', 'change the About'],
};
// What a sendMessage puts in a chat. Deleting, pinning for everyone, disappearing timers, sharing the number and Status posts are words.
const CONTENT = { text: 'send', image: 'send', video: 'send', audio: 'send', sticker: 'send', document: 'send', poll: 'send', location: 'send', contacts: 'send',
  react: 'send', forward: 'send', event: 'send', album: 'send', groupInvite: 'send',
  delete: 'word', pin: 'word', disappearingMessagesInChat: 'word', limitSharing: 'word', sharePhoneNumber: 'word' };
const JID = /^[^\s@]+@(g\.us|s\.whatsapp\.net|lid|broadcast)$/;
// The chat an action is about, for its permission and for the user’s question.
function chatOf(action, args) {
  if (action === 'sendPresenceUpdate') return args[1];
  if (action === 'chatModify') return args[1];
  if (['onWhatsApp', 'fetchStatus', 'groupFetchAllParticipating', 'fetchBlocklist', 'fetchPrivacySettings', 'groupAcceptInvite', 'groupAcceptInviteV4', 'groupGetInviteInfo', 'updateProfileName', 'updateProfileStatus', 'groupCreate'].includes(action)) return undefined;
  return typeof args[0] === 'string' && JID.test(args[0]) ? args[0] : undefined;
}
function classify(action, args) {
  insist(typeof action === 'string' && action.length > 0, 'INVALID_REQUEST', 'action is a Baileys method name');
  insist(Array.isArray(args), 'INVALID_REQUEST', 'args is the list of the action\'s arguments');
  let [need, words] = Object.hasOwn(PERMISSIONS, action) ? PERMISSIONS[action] : ['word', action];
  const chat = chatOf(action, args);
  if (action === 'sendMessage') {
    const content = args[1];
    insist(typeof args[0] === 'string' && JID.test(args[0]) && content && typeof content === 'object' && !Array.isArray(content), 'INVALID_REQUEST', 'sendMessage takes an exact chat and the message content');
    insist(args[2] === undefined || args[2] && typeof args[2] === 'object', 'INVALID_REQUEST', 'sendMessage options are an object');
    const kinds = Object.keys(content).filter(k => Object.hasOwn(CONTENT, k));
    need = args[0] === 'status@broadcast' || kinds.length !== 1 ? 'word' : CONTENT[kinds[0]];
    words = args[0] === 'status@broadcast' ? 'post to Status' : content.edit ? 'edit a sent message' : { delete: 'delete a message for everyone', pin: 'pin a message for everyone', disappearingMessagesInChat: 'change disappearing messages', limitSharing: 'limit sharing', sharePhoneNumber: 'share the phone number', react: 'react', forward: 'forward a message' }[kinds[0]] || (kinds.length === 1 ? 'send ' + (kinds[0] === 'text' ? 'a message' : 'a ' + kinds[0]) : 'send a message');
  }
  return { need, words, chat, text: action === 'sendMessage' ? String(args[1].text ?? args[1].caption ?? args[1].poll?.name ?? '').trim() : '' };
}
module.exports = { classify };
