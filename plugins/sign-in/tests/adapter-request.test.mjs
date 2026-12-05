import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequestGateway} from '../browser/adapter-request.mjs';
import {protectedPage} from '../browser/adapter-runner.mjs';

const origin='https://portal.example.invalid',token='fixture-request-secret-ABC123';
const options={method:'GET',headers:{'x-restli-protocol-version':'2.0.0'},csrfCookie:{name:'JSESSIONID',header:'csrf-token',stripQuotes:true}};
function fixture(overrides={}){
  const calls={cookies:[],requests:[],pages:0};
  const gateway=createRequestGateway({origin,
    assertPage:async()=>{calls.pages++;},
    readCookies:async url=>{calls.cookies.push(url);return [{name:'JSESSIONID',value:'"'+token+'"'}];},
    perform:async request=>{calls.requests.push(request);return {url:request.url,status:200,redirected:false,text:'{"title":"Fixture engineer"}'};},
    ...overrides});
  return {gateway,calls};
}

test('only a same-origin GET gets an internal request token; result contains no headers or cookie',async()=>{
  const {gateway,calls}=fixture();
  assert.deepEqual(await gateway.request('/api/jobs',options),{status:200,ok:true,data:{title:'Fixture engineer'}});
  assert.deepEqual(calls.cookies,[origin+'/api/jobs']);
  assert.equal(calls.requests.length,1);assert.equal(calls.pages,3);
  assert.deepEqual(calls.requests[0],{url:origin+'/api/jobs',method:'GET',headers:{'x-restli-protocol-version':'2.0.0','csrf-token':token},credentials:'same-origin',mode:'same-origin',redirect:'error',cache:'no-store'});
});

test('unsafe URLs, methods, headers or cookie options fail before cookies or requests',async()=>{
  const {gateway,calls}=fixture();
  for(const input of ['https://evil.invalid/jobs','//evil.invalid/jobs','http://portal.example.invalid/jobs','https://person:password@portal.example.invalid/jobs']){
    await assert.rejects(gateway.request(input,options),{code:'ADAPTER_REQUEST_ORIGIN'});
  }
  for(const patch of [{method:'POST'},{method:'HEAD'},{method:'get'},{body:'x'},{headers:{authorization:'anything'}},
    {headers:{'x-restli-protocol-version':'arbitrary'}},{csrfCookie:{name:'JSESSIONID',header:'Authorization'}},
    {csrfCookie:{name:'JSESSIONID',header:'csrf-token',value:'injected'}},{csrfCookie:{name:'bad\nname',header:'csrf-token'}}]){
    await assert.rejects(gateway.request('/api/jobs',{...options,...patch}));
  }
  assert.equal(calls.cookies.length,0);assert.equal(calls.requests.length,0);
});

test('missing and ambiguous request cookies send nothing',async()=>{
  for(const cookies of [[],[{name:'JSESSIONID',value:token},{name:'JSESSIONID',value:'another-fixture-value'}]]){
    const {gateway,calls}=fixture({readCookies:async()=>cookies});
    await assert.rejects(gateway.request('/api/jobs',options),{code:'ADAPTER_CSRF_MISSING'});
    assert.equal(calls.requests.length,0);
  }
});

test('redirects and unrequested response URLs refuse without a retry',async()=>{
  for(const change of [{redirected:true},{url:'https://evil.invalid/leak'},{url:origin+'/elsewhere'}]){
    let requests=0;
    const {gateway}=fixture({perform:async request=>{requests++;return {url:request.url,status:200,redirected:false,text:'{}',...change};}});
    await assert.rejects(gateway.request('/api/jobs',options),{code:'ADAPTER_REQUEST_REDIRECT'});
    assert.equal(requests,1);
  }
});

test('response and capture reflections redact raw, quoted, encoded and nested request tokens',async()=>{
  const reflected={plain:token,quoted:'"'+token+'"',url:'https://portal.example.invalid/?x='+encodeURIComponent('"'+token+'"'),
    nested:[{arbitrary:token}],encoded:Buffer.from(token).toString('base64'),
    unicode:token.split('').map(c=>'\\u'+c.charCodeAt(0).toString(16).padStart(4,'0')).join(''),unchanged:'Fixture engineer'};
  const {gateway}=fixture({perform:async request=>({url:request.url,status:200,redirected:false,text:JSON.stringify(reflected)})});
  const result=await gateway.request('/api/jobs',options);
  const text=JSON.stringify(result);
  for(const value of [token,encodeURIComponent('"'+token+'"'),Buffer.from(token).toString('base64')])assert.equal(text.includes(value),false);
  assert.equal(result.data.unchanged,'Fixture engineer');
  assert.equal(result.data.unicode,'[redacted]');
  assert.equal(gateway.sanitize({headers:{'csrf-token':token},opaque:token}).opaque,'[redacted]');
});

test('request configuration is snapshotted before asynchronous cookie reads',async()=>{
  const supplied={...options,headers:{...options.headers},csrfCookie:{...options.csrfCookie}};
  const {gateway,calls}=fixture({assertPage:async()=>{
    supplied.headers.authorization='unapproved';supplied.headers['x-restli-protocol-version']='changed';
    supplied.csrfCookie.name='changed';
  }});
  await gateway.request('/api/jobs',supplied);
  assert.deepEqual(calls.requests[0].headers,{'x-restli-protocol-version':'2.0.0','csrf-token':token});
});

test('failures never reveal request tokens or exception details',async()=>{
  const {gateway}=fixture({perform:async()=>{throw Error('internal '+token);}});
  await assert.rejects(gateway.request('/api/jobs',options),error=>error.code==='ADAPTER_REQUEST_FAILED'&&!error.message.includes(token));
});

test('page boundary provides the gateway and scrubs network captures while raw cookie access stays forbidden',async()=>{
  const {gateway}=fixture();
  const raw={evaluate:async()=>origin+'/application',goto:async()=>{},readNetworkCapture:async()=>[{body:token,headers:{'csrf-token':token}}]};
  const page=protectedPage(raw,{origin,mode:async()=>'read',observe:async()=>{},build:x=>x,
    request:gateway.request,sanitize:gateway.sanitize,userCode:true});
  await page.request('/api/jobs',options);
  assert.equal(JSON.stringify(await page.readNetworkCapture()).includes(token),false);
  assert.throws(()=>page.getCookies(),{code:'ADAPTER_BOUNDARY'});
});
