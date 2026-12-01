const fs=require('node:fs'),path=require('node:path');
const {patch}=require('../engine/baileys/durable.cjs');
// Execute the pinned receiver itself, with only its socket/crypto dependencies replaced.
function seedReceiver(root){
  const file=path.join(root,'lib/Socket/messages-recv.js');fs.mkdirSync(path.dirname(file),{recursive:true});
  fs.copyFileSync(path.join(process.env.TEXT_BAILEYS_PACKAGE,'lib/Socket/messages-recv.js'),file);patch(root);
}
function receiver(directory,retainInbound,overrides={}){
  const root=path.join(directory,'baileys'),file=path.join(root,'lib/Socket/messages-recv.js');seedReceiver(root);
  const source=fs.readFileSync(file,'utf8'),start=source.indexOf('const handleMessage = ')+'const handleMessage = '.length,end=source.indexOf('    const handleCall =',start);
  const calls=[],msg={key:{id:'received',remoteJid:'project@g.us',participant:'person@lid'},messageTimestamp:1796059800,message:{conversation:'original text'}};
  const scope={config:{retainInbound},getBinaryNodeChild:()=>null,logger:{debug(){},warn(){},error(){}},
    decodeMessageNode:require(path.join(process.env.TEXT_BAILEYS_PACKAGE,'lib/Utils/decode-wa-message.js')).decodeMessageNode,
    authState:{creds:{me:{id:'bot@s.whatsapp.net'}}},signalRepository:{},messageRetryManager:null,
    decryptMessageNode:()=>({fullMessage:msg,author:'person@lid',decrypt:async()=>{}}),messageMutex:{mutex:fn=>fn()},
    proto:{WebMessageInfo:{StubType:{CIPHERTEXT:2}}},isJidNewsletter:()=>false,isLidUser:()=>false,sendActiveReceipts:true,
    sendReceipt:async()=>calls.push('receipt'),sendMessageAck:async()=>calls.push('ack'),getHistoryMsg:()=>null,cleanMessage(){},upsertMessage:async()=>calls.push('upsert'),binaryNodeToString:()=>'',
    NACK_REASONS:{MissingMessageSecret:1,UnhandledError:2,ParsingError:3},...overrides};
  const handler=new Function('scope','with(scope){return ('+source.slice(start,end).trim().replace(/;$/,'')+');}')(scope);
  const processStart=source.indexOf('const processNode = ')+'const processNode = '.length,processEnd=source.indexOf('    // recv a message',processStart);
  scope.ev={buffer(){},flush(){}};scope.shouldIgnoreJid=()=>false;scope.S_WHATSAPP_NET='s.whatsapp.net';
  scope.processNodeWithBuffer=async(node,_id,exec)=>exec(node);
  const processNode=new Function('scope','with(scope){return ('+source.slice(processStart,processEnd).trim().replace(/;$/,'')+');}')(scope);
  return {handler:(node)=>processNode('message',node,'test',handler),msg,calls,scope,root,file};
}
module.exports={receiver,seedReceiver};
