// Canonical Node adapter; vendor with node scripts/vendor-ask-location.mjs.
const {execFileSync}=require('node:child_process');
const path=require('node:path');
function locateAsk(env=process.env){
  try{
    return execFileSync('python3',[path.join(__dirname,'ask_location.py')],{env,encoding:'utf8',stdio:['ignore','pipe','pipe']}).trimEnd();
  }catch(error){
    throw Object.assign(new Error(String(error.stderr || error.message).trim().replace(/^ERROR: /,'')),{code:'ASK_MISSING'});
  }
}
module.exports={locateAsk};
