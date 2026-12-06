// Recorded component DOM; only the production action expression is evaluated.
import fs from 'node:fs';
import vm from 'node:vm';
const request=JSON.parse(fs.readFileSync(0,'utf8')),world=structuredClone(request.world),nodes=new Map(),actions=[];
function element(id,tag,parent=null,text='',type=null){
  const attrs={};
  const node={id,tagName:tag.toUpperCase(),parentElement:parent,innerText:text,textContent:text,type,
    ownerDocument:null,disabled:false,inert:false,hidden:false,
    contains(other){for(let n=other;n;n=n.parentElement)if(n===this)return true;return false;},
    closest(css){for(let n=this;n;n=n.parentElement)if(n.matches(css))return n;return null;},
    matches(css){return css.split(',').some(part=>{const s=part.trim();if(s===':disabled')return this.disabled;
      const match=/^([a-z]+)(?:\[type=([a-z]+)\])?$/.exec(s);
      if(!match)throw Error('Unmodeled selector '+s);return tag===match[1]&&(!match[2]||this.type===match[2]);});},
    getAttribute(key){return key==='type'?this.type:attrs[key]??null;},hasAttribute(key){return key in attrs;},
    getClientRects(){return this.hidden?[]:[{width:200,height:30}];},
    setAttribute(key,value){attrs[key]=value;}};
  nodes.set('#'+id,node);return node;
}
const body=element('body','body'),form=element('application','form',body),scope=element('entries','section',form);
for(let i=1;i<=world.entries;i++){
  const entry=element('entry-'+i,'fieldset',scope);
  element('school-'+i,'input',entry,'','text');element('save-'+i,'button',entry,'Save','button');
}
const add=element('add','button',scope,'Add Another','button');
element('contact','input',form,'','email');element('submit','button',form,'Submit application','submit');
const document={querySelectorAll(css){if(!/^#[a-z0-9-]+$/.test(css))throw Error('Unmodeled query '+css);return nodes.has(css)?[nodes.get(css)]:[];}};
for(const node of nodes.values()){node.ownerDocument=document;node.form=node.closest('form');}
const target=nodes.get(request.action==='save'?'#save-1':'#add');
if(world.fault==='before-type')target.type='submit';
if(world.fault==='before-owner')target.parentElement=body;
if(world.fault==='before-form')target.form=element('foreign-form','form',body);
if(world.fault==='before-disabled')target.disabled=true;
if(world.fault==='before-inert')scope.inert=true;
if(world.fault==='before-formaction')target.setAttribute('formaction','/submit');
if(world.fault==='before-field')nodes.get('#school-1').parentElement=body;
let receipt=null,error=null;
const HTMLElement={prototype:{click(){
  actions.push({selector:'#'+this.id,type:this.type});world.effects++;
  if(this.id==='add')world.entries++;
  else if(this.id==='save-1')world.saved=true;
  else throw Error('Unexpected action owner');
  if(world.fault==='partial-error'){world.contact='collateral';throw Error('After effect');}
  if(world.fault==='bad-readback')world.entries++;
}}};
try{receipt=vm.runInNewContext(request.expression,{document,HTMLElement,getComputedStyle:()=>({display:'block',visibility:'visible',opacity:'1'})},{timeout:1000});}
catch(caught){error={name:caught.name,message:caught.message};}
process.stdout.write(JSON.stringify({receipt,error,actions,world}));
