import {copyFileSync,readFileSync,realpathSync,existsSync} from 'node:fs';
import {fileURLToPath} from 'node:url';

// Plugins install independently; only development uses the canonical source.
const source=new URL('../shared/mac-alert.applescript',import.meta.url);
const destinations=['../plugins/sign-in/lib/mac-alert.applescript','../plugins/text/scripts/usage-alert.applescript'];
export function verifyMacAlertCopies(){
  const canonical=readFileSync(source);
  for(const destination of destinations)if(!readFileSync(new URL(destination,import.meta.url)).equals(canonical))
    throw new Error(destination+' differs from shared/mac-alert.applescript; run node scripts/vendor-mac-alert.mjs, update sign-in checksums and commit the results');
}
if(process.argv[1] && existsSync(process.argv[1]) && realpathSync(process.argv[1])===realpathSync(fileURLToPath(import.meta.url))){
  if(process.argv.includes('--check'))verifyMacAlertCopies();
  else for(const destination of destinations)copyFileSync(source,new URL(destination,import.meta.url));
}
