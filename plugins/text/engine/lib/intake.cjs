const fs=require('node:fs'),path=require('node:path'),{createHash}=require('node:crypto'),{read,write}=require('./store.cjs');
function retain(folder,message,trustedRelay=false,noticeReply=false){
 const inputKey=createHash('sha256').update(JSON.stringify([message.chat,message.id])).digest('hex'),file=path.join(folder,inputKey+'.json');
 const old=read(file,null);
 // A decrypted resend replaces a placeholder, never the other way round. Preserve first arrival.
 if(!old || noticeReply || old.message.unreadable && !message.unreadable || old.message.raw?.envelopeOnly && !message.raw?.envelopeOnly)write(file,{message:{...message,receivedAt:old?.message.receivedAt ?? message.receivedAt},trustedRelay,inputKey,...(noticeReply?{noticeReply:true}:{})});
 return {file,inputKey};
}
function complete(file,message){
 const current=read(file,null);
 if(current && !!current.message.unreadable===!!message.unreadable)fs.rmSync(file,{force:true});
}
module.exports={retain,complete};
