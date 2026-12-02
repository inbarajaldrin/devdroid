import {copyFileSync,readFileSync,realpathSync,existsSync} from 'node:fs';
import {fileURLToPath} from 'node:url';

// Plugins install independently; only development uses the canonical sources.
const copies={
  'ask_location.py':['session-tools/skills/ask/scripts','text/engine/lib','sign-in/lib','career/tools'],
  'ask-location.cjs':['text/engine/lib','sign-in/lib']
};
export function verifyAskLocationCopies(){
  for(const [name,dirs]of Object.entries(copies)){
    const canonical=readFileSync(new URL('../shared/'+name,import.meta.url));
    for(const dir of dirs)if(!readFileSync(new URL('../plugins/'+dir+'/'+name,import.meta.url)).equals(canonical))
      throw Error(dir+'/'+name+' differs from shared/'+name+'; run node scripts/vendor-ask-location.mjs and refresh sign-in checksums');
  }
}
if(process.argv[1]&&existsSync(process.argv[1])&&realpathSync(process.argv[1])===realpathSync(fileURLToPath(import.meta.url))){
  if(process.argv.includes('--check'))verifyAskLocationCopies();
  else for(const [name,dirs]of Object.entries(copies))for(const dir of dirs)
    copyFileSync(new URL('../shared/'+name,import.meta.url),new URL('../plugins/'+dir+'/'+name,import.meta.url));
}
