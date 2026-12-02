import {copyFileSync} from 'node:fs';

// Plugins install independently; only development uses the canonical source.
const source=new URL('../shared/mac-alert.applescript',import.meta.url);
for(const destination of ['../plugins/sign-in/lib/mac-alert.applescript','../plugins/text/scripts/usage-alert.applescript'])
  copyFileSync(source,new URL(destination,import.meta.url));
