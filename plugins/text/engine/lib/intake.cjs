const fs=require('node:fs'),path=require('node:path'),{createHash}=require('node:crypto'),{write}=require('./store.cjs');
function retain(folder,message,trustedRelay=false,noticeReply=false){
 const inputKey=createHash('sha256').update(JSON.stringify([message.chat,message.id])).digest('hex'),file=path.join(folder,inputKey+'.json');
 if(!fs.existsSync(file)||noticeReply)write(file,{message,trustedRelay,inputKey,...(noticeReply?{noticeReply:true}:{})});
 return {file,inputKey};
}
module.exports={retain};
