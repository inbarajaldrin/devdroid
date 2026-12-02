// Shared test-only dependency discovery. No installed sign-in runtime or browser profile is read.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';

const pins=JSON.parse(fs.readFileSync(new URL('../browser/versions.json',import.meta.url))).opencli;
const executable=file=>{try{fs.accessSync(file,fs.constants.X_OK);return fs.statSync(file).isFile();}catch{return false;}};

export function discoverChrome(override){
  if(process.env.DEVDROID_TEST_ROOT)return {reason:'Real browser integration is disabled in isolated suites; use browser fakes'};
  let candidates;
  if(override)candidates=[path.resolve(override)];
  else if(process.platform==='darwin')candidates=['/Applications/Google Chrome.app',path.join(os.userInfo().homedir,'Applications/Google Chrome.app')].map(app=>path.join(app,'Contents/MacOS/Google Chrome'));
  else if(process.platform==='win32')candidates=[process.env.PROGRAMFILES,process.env['PROGRAMFILES(X86)'],process.env.LOCALAPPDATA].filter(Boolean).map(dir=>path.join(dir,'Google/Chrome/Application/chrome.exe'));
  else candidates=[...(process.env.PATH||'').split(path.delimiter).filter(Boolean).flatMap(dir=>['google-chrome-stable','google-chrome'].map(name=>path.join(dir,name))),'/opt/google/chrome/chrome'];
  const chrome=candidates.find(executable);
  return chrome?{chrome}:{reason:override?'Google Chrome override is not executable: '+override:'Google Chrome is unavailable at its usual install locations; install Chrome or set a browser override'};
}

function inspectOpencli(source){
  try{
    const root=path.resolve(source),manifest=JSON.parse(fs.readFileSync(path.join(root,'package.json')));
    if(manifest.name!==pins.package||manifest.version!==pins.version)return {reason:`Pinned OpenCLI ${pins.package}@${pins.version} is unavailable at ${root}`};
    const commander=[path.join(root,'node_modules/commander'),path.resolve(root,'../../commander')].find(dir=>fs.existsSync(path.join(dir,'esm.mjs')));
    if(!commander)return {reason:'OpenCLI test dependency has no nested or hoisted Commander package: '+root};
    for(const file of ['dist/src/discovery.js','dist/src/registry.js','dist/src/commands/browser.js','dist/src/browser/cdp.js'])fs.accessSync(path.join(root,file));
    fs.accessSync(path.join(commander,'esm.mjs'));
    return {opencli:root,commander};
  }catch(error){
    if(!(error instanceof SyntaxError)&&!['ENOENT','ENOTDIR','EACCES','EPERM','ELOOP'].includes(error.code))throw error;
    return {reason:'OpenCLI test dependency is unavailable at '+source+': '+error.message};
  }
}

export function discoverOpencli(root,override){
  if(process.env.DEVDROID_TEST_ROOT)return {reason:'Real CLI integration and package installation are disabled in isolated suites; use CLI fakes'};
  if(override)return inspectOpencli(override);
  fs.mkdirSync(root,{recursive:true,mode:0o700});
  const source=path.join(root,'node_modules',...pins.package.split('/'));
  // Only this caller's disposable directory may be reused, never an installed runtime.
  if(fs.existsSync(path.join(source,'package.json')))return inspectOpencli(source);
  const env={...process.env,HOME:root,USERPROFILE:root,npm_config_cache:path.join(root,'.npm-cache'),npm_config_userconfig:path.join(root,'.npmrc'),npm_config_globalconfig:path.join(root,'global.npmrc')};
  const result=spawnSync(process.platform==='win32'?'npm.cmd':'npm',['install','--prefix',root,'--install-strategy=nested','--ignore-scripts','--no-audit','--no-fund','--package-lock=false','--fetch-retries=0','--fetch-timeout=30000',pins.package+'@'+pins.version],{env,encoding:'utf8',timeout:60000,shell:process.platform==='win32',maxBuffer:1024*1024});
  if(result.error||result.status!==0){
    const log=path.join(root,'npm-install.log');fs.writeFileSync(log,(result.stdout||'')+(result.stderr||'')+(result.error?.message||''));
    const code=result.error?.code||/(?:npm error code|npm ERR! code)\s+([A-Z0-9_]+)/.exec(result.stderr||'')?.[1]||'exit '+result.status;
    return {reason:`Pinned OpenCLI ${pins.package}@${pins.version} is unavailable: npm install failed (${code})`};
  }
  return inspectOpencli(source);
}

// Career's pytest fixture uses the same resolver, with its own temporary install home.
if(process.argv[1]&&path.resolve(process.argv[1])===fileURLToPath(import.meta.url)){
  const [root,chromeVariable,opencliVariable]=process.argv.slice(2);
  if(!root||!chromeVariable||!opencliVariable)throw Error('Expected a disposable install directory and two override variable names');
  const browser=discoverChrome(process.env[chromeVariable]);
  console.log(JSON.stringify(browser.reason?browser:{...browser,...discoverOpencli(root,process.env[opencliVariable])}));
}
