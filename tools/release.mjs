#!/usr/bin/env node
import { realpathSync } from 'node:fs';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {version} from '../plugins/devdroid/scripts/common.mjs';

function manifests(root) {
  const catalog=JSON.parse(fs.readFileSync(path.join(root,'.claude-plugin/marketplace.json'),'utf8'));
  return catalog.plugins.flatMap(entry=>{
    if(Object.hasOwn(entry,'version'))throw Error('Keep version out of marketplace entry: '+entry.name);
    return ['claude','codex'].map(host=>{const file=path.join(root,entry.source,`.${host}-plugin/plugin.json`);return {file,data:JSON.parse(fs.readFileSync(file,'utf8'))};});
  });
}
export function check(root) {
  const expected=version(fs.readFileSync(path.join(root,'VERSION'),'utf8').trim());
  for(const {file,data}of manifests(root))if(data.version!==expected)throw Error(`${path.relative(root,file)} is ${data.version}; expected ${expected}`);
  return expected;
}
export function releaseNotes(root,selected) {
  version(selected);
  const text=fs.readFileSync(path.join(root,'CHANGELOG.md'),'utf8');
  for(const section of text.split(/(?=^## \[?v?\d+\.\d+\.\d+)/m)){
    const heading=section.match(/^## \[?v?([^\]\s]+).*\n/);
    if(heading?.[1]===selected){const notes=section.slice(heading[0].length).trim();if(notes)return notes;}
  }
  throw Error('No release notes for '+selected);
}
export function bump(root,next) {
  version(next);const files=manifests(root);
  const writes=files.map(({file,data})=>[file,JSON.stringify({...data,version:next},null,2)+'\n']);
  const checksum=path.join(root,'plugins/sign-in/browser/runtime.sha256.json');
  if(fs.existsSync(checksum)){
    const hashes=JSON.parse(fs.readFileSync(checksum,'utf8'));
    const manifest=writes.find(([file])=>file===path.join(root,'plugins/sign-in/.claude-plugin/plugin.json'));
    if(manifest)hashes['.claude-plugin/plugin.json']=crypto.createHash('sha256').update(manifest[1]).digest('hex');
    writes.push([checksum,JSON.stringify(hashes,null,2)+'\n']);
  }
  writes.push([path.join(root,'VERSION'),next+'\n']);
  for(const [file,contents]of writes)fs.writeFileSync(file,contents);
  return check(root);
}
if(process.argv[1]&&realpathSync(fileURLToPath(import.meta.url))===realpathSync(path.resolve(process.argv[1]))){
  try{
    const root=fileURLToPath(new URL('../',import.meta.url)),[command,next,...extra]=process.argv.slice(2);
    if(extra.length||!(['bump','check','notes'].includes(command))||command!=='check'&&!next||command==='check'&&next)throw Error('Usage: node tools/release.mjs bump VERSION | check | notes VERSION');
    console.log(command==='bump'?bump(root,next):command==='notes'?releaseNotes(root,next):check(root));
  }catch(error){console.error(error.message);process.exitCode=1;}
}
