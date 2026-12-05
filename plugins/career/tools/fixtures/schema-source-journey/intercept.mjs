// Disposable CDP target only. Fulfill declared fixture documents and block all other traffic.
import fs from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
const [pkg, endpoint, target, configPath] = process.argv.slice(2);
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(endpoint)) throw Error('Expected owned loopback CDP');
const config = JSON.parse(fs.readFileSync(configPath));
const {CDPBridge} = await import(pathToFileURL(path.join(pkg, 'dist/src/browser/cdp.js')).href);
const tabs = await (await fetch(endpoint + '/json/list')).json();
const tab = tabs.find(value => value.id === target && value.type === 'page');
if (!tab) throw Error('Expected exact disposable target');
const bridge = new CDPBridge();
await bridge.connect({cdpEndpoint:tab.webSocketDebuggerUrl});
bridge.on('Fetch.requestPaused', paused => {
  const documents = JSON.parse(fs.readFileSync(configPath)).documents;
  const requests = fs.existsSync(config.audit) ? JSON.parse(fs.readFileSync(config.audit)) : [];
  requests.push({url:paused.request.url, method:paused.request.method, type:paused.resourceType});
  fs.writeFileSync(config.audit, JSON.stringify(requests));
  const document = paused.resourceType === 'Document';
  const known = Object.hasOwn(documents, paused.request.url);
  const allow = known && document && paused.request.method === 'GET';
  bridge.send(allow ? 'Fetch.fulfillRequest' : 'Fetch.failRequest', allow ? {
    requestId:paused.requestId, responseCode:200,
    responseHeaders:[{name:'Content-Type', value:'text/html; charset=utf-8'}],
    body:fs.readFileSync(documents[paused.request.url]).toString('base64')
  } : {requestId:paused.requestId, errorReason:'BlockedByClient'}).catch(() => {});
});
await bridge.send('Fetch.enable', {patterns:[{urlPattern:'*', requestStage:'Request'}]});
console.log(JSON.stringify({ready:true, target}));
process.stdin.resume();
await new Promise(resolve => process.stdin.on('end', resolve));
await bridge.send('Fetch.disable');
await bridge.close();
process.stdin.destroy();
