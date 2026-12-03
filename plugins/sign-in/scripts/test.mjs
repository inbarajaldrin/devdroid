#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';import os from 'node:os';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {audit} from '../../../test-support/processes.cjs';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..'),base=path.join(process.env.SIGN_IN_TEST_DIR||os.tmpdir(),'sign-in-tests');
fs.mkdirSync(base,{recursive:true,mode:0o700});
const scratch=fs.mkdtempSync(path.join(base,'run-')),registry=path.join(scratch,'processes');fs.mkdirSync(registry,{mode:0o700});
const home=path.join(scratch,'home'),tmp=path.join(scratch,'tmp');for(const dir of [home,tmp])fs.mkdirSync(dir,{recursive:true,mode:0o700});
const tests=fs.readdirSync(path.join(root,'tests')).filter(n=>n.endsWith('.test.mjs')).map(n=>path.join(root,'tests',n));
const inputs=Object.fromEntries(['SIGN_IN_TEST_OPENCLI','SIGN_IN_TEST_CHROME'].filter(key=>process.env[key]).map(key=>[key,process.env[key]]));
const result=spawnSync(process.execPath,['--test',...process.argv.slice(2),...tests],{stdio:'inherit',env:{PATH:process.env.PATH,LANG:'en_US.UTF-8',HOME:home,TMPDIR:tmp,SIGN_IN_HOME:path.join(home,'.devdroid/browser'),DEVDROID_TEST_PROCESS_REGISTRY:registry,...inputs}});
process.exitCode=result.status??1;
try{await audit(registry);console.log('Test process audit: no surviving test processes');}
catch(error){console.error(error.message);process.exitCode=1;}
finally{fs.rmSync(scratch,{recursive:true,force:true});}
