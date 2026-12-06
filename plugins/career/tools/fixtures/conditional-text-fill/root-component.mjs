// Component boundary only: production _ACTION, synthetic native element APIs.
import fs from 'node:fs';
const spec=JSON.parse(fs.readFileSync(0,'utf8'));
const request=spec.request,config=spec.dom||{};
let setters=0,events=[];
globalThis.Node={TEXT_NODE:3,ELEMENT_NODE:1};
globalThis.Event=class {constructor(type,options){this.type=type;Object.assign(this,options);}};
globalThis.FocusEvent=globalThis.Event;
class Element {
  constructor(tag,type){this.tagName=tag;this.type=type;this._value=config.value??'';
    this.id=config.id||'field';this.name='';this.autocomplete='off';this.isConnected=true;
    this.readOnly=!!config.readonly;this.isContentEditable=!!config.editable;this.previousElementSibling=null;
    this.labels=[{nodeType:1,matches:()=>false,childNodes:[{nodeType:3,textContent:config.label||'Given name'}]}];}
  getAttribute(name){if(name==='role')return config.role||null;return null;}
  getClientRects(){return config.hidden?[]:[{}];}
  matches(selector){return selector.split(',').some(part=>{
    if(part===':disabled')return !!config.disabled;
    const input=/^input\[type=([^\]]+)\]$/.exec(part);
    return input?this.tagName==='INPUT'&&this.type===input[1]:part.toUpperCase()===this.tagName;
  });}
  dispatchEvent(event){events.push(event.type);
    if(event.type==='input'&&Object.hasOwn(config,'after_event_value'))this._value=config.after_event_value;
    if(event.type==='input'&&config.detach_after_event)this.isConnected=false;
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
const dom={resolve(locator){if(JSON.stringify(locator)!==JSON.stringify(request.locator))throw Error('Wrong component locator');return target;},
  root:()=>scope,parent:()=>null,closest:()=>null,all:()=>[]};
const action=eval('('+spec.action+')');
const receipt=await action(dom,request);
process.stdout.write(JSON.stringify({receipt,setters,events,value:target.value}));
