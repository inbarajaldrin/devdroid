// Synthetic DOM boundary, never a browser or a replacement writer/parser.
import fs from 'node:fs';
const spec=JSON.parse(fs.readFileSync(0,'utf8')),config=spec.dom||{};
const request=spec.request||{type:config.type||'text',locator:'#field'};
let setters=0,events=[],limitReads=0;
let attribute={present:true,raw:'20',property:20,...config.limit};
globalThis.Node={TEXT_NODE:3,ELEMENT_NODE:1};
globalThis.Event=class {constructor(type,options){this.type=type;Object.assign(this,options);}};
globalThis.FocusEvent=globalThis.Event;
class Element {
  constructor(tag,type){this.tagName=tag;this.type=type;this._value=config.value??'';
    this.id='field';this.name='';this.autocomplete='off';this.isConnected=true;
    this.readOnly=!!config.readonly;this.isContentEditable=!!config.editable;this.previousElementSibling=null;
    this.labels=[{nodeType:1,matches:()=>false,childNodes:[{nodeType:3,textContent:config.label||'Given name'}]}];}
  hasAttribute(name){return name==='maxlength' && attribute.present;}
  getAttribute(name){if(name==='maxlength')return attribute.present?attribute.raw:null;
    if(name==='role')return config.role||null;return null;}
  get maxLength(){return attribute.property;}
  getClientRects(){return config.hidden?[]:[{}];}
  matches(selector){return selector.split(',').some(part=>{
    if(part===':disabled')return !!config.disabled;
    const input=/^input\[type=([^\]]+)\]$/.exec(part);
    return input?this.tagName==='INPUT'&&this.type===input[1]:part.toUpperCase()===this.tagName;
  });}
  dispatchEvent(event){events.push(event.type);
    if(event.type==='input'&&config.after_event_limit)attribute={...attribute,...config.after_event_limit};
    if(event.type==='input'&&Object.hasOwn(config,'after_event_value'))this._value=config.after_event_value;
    return true;}
}
class Input extends Element {constructor(){super('INPUT',config.type||request.type);}}
class Textarea extends Element {constructor(){super('TEXTAREA','textarea');}}
class Select extends Element {constructor(){super('SELECT','select');this.options=[];}}
for(const cls of [Input,Textarea,Select])Object.defineProperty(cls.prototype,'value',{
  get(){return this._value;},set(value){setters++;this._value=value;
    if(config.setter_error){const error=Error('Synthetic setter exception');error.code=config.setter_error;throw error;}}});
globalThis.HTMLInputElement=Input;globalThis.HTMLTextAreaElement=Textarea;globalThis.HTMLSelectElement=Select;
globalThis.getComputedStyle=()=>({display:'block',visibility:'visible',opacity:'1'});
const actualType=config.type||request.type;
const target=actualType==='textarea'?new Textarea():actualType==='select'?new Select():new Input();
const scope={host:null,getElementById:()=>null};
// Instantiate the production shared helper without invoking real DOM resolution.
const shared=eval('('+spec.roots+')')({});
const dom={resolve(locator){if(JSON.stringify(locator)!==JSON.stringify(request.locator))throw Error('Wrong component locator');return target;},
  root:()=>scope,parent:()=>null,closest:()=>null,all:()=>[],
  textLimit(el){limitReads++;return shared.textLimit(el);}};
let receipt;
if(spec.mode==='observe'){
  try{receipt={observed:dom.textLimit(target)};}catch(error){receipt={code:error.code};}
}else receipt=await eval('('+spec.action+')')(dom,request);
let after;
try{after={text_limit:shared.textLimit(target)};}catch(error){after={observation_error:error.code};}
process.stdout.write(JSON.stringify({receipt,setters,events,value:target.value,limit_reads:limitReads,...after}));
