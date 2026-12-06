// Read-only DOM API stand-in for the pinned source scripts and shared discovery.
// It is not Chrome or a claim that a live Workday page has this anatomy.
export function givenDOM(input={}) {
  const nodes=[],reads=[],writes=[];
  let document;
  function failWrite(name){writes.push(name);throw Error('DOM_WRITE_FORBIDDEN:'+name);}
  function element(tag,attrs={},text='',parent=null,value='') {
    const node={localName:tag,tagName:tag.toUpperCase(),parentElement:parent,parentNode:parent,
      ownerDocument:null,attrs:{...attrs},_text:text,_value:value,isConnected:true,
      get id(){return this.attrs.id || '';},get type(){return tag==='textarea'?'textarea':this.attrs.type || (tag==='button'?'submit':tag==='input'?'text':'');},
      get value(){return this._value;},set value(v){failWrite('value');},
      get name(){return this.attrs.name || '';},get autocomplete(){return this.attrs.autocomplete || '';},
      get disabled(){return this.hasAttribute('disabled');},get readOnly(){return this.hasAttribute('readonly');},
      get hidden(){return this.hasAttribute('hidden');},get inert(){return this.hasAttribute('inert');},
      get children(){return nodes.filter(n=>n.parentElement===this);},
      get previousElementSibling(){const all=this.parentElement?.children || [];return all[all.indexOf(this)-1] || null;},
      get innerText(){return [this._text,...this.children.map(n=>n.innerText)].filter(Boolean).join('\n');},
      get textContent(){return this.innerText;},get form(){return this.closest('form');},
      getAttribute(key){return this.attrs[key] ?? null;},hasAttribute(key){return Object.hasOwn(this.attrs,key);},
      getRootNode(){return document;},contains(other){for(let n=other;n;n=n.parentElement)if(n===this)return true;return false;},
      getBoundingClientRect(){const shown=!this.closest('[hidden]');return {width:shown?100:0,height:shown?20:0,top:0,bottom:20};},
      getClientRects(){return this.getBoundingClientRect().width?[this.getBoundingClientRect()]:[];},
      matches(selector){return matches(this,selector);},
      closest(selector){for(let n=this;n;n=n.parentElement)if(n.matches(selector))return n;return null;},
      querySelectorAll(selector){reads.push({root:this.id || tag,selector});return nodes.filter(n=>n!==this && this.contains(n) && n.matches(selector));},
      querySelector(selector){return this.querySelectorAll(selector)[0] || null;},
      click(){failWrite('click');},focus(){failWrite('focus');},dispatchEvent(){failWrite('event');},
      setAttribute(){failWrite('setAttribute');},removeAttribute(){failWrite('removeAttribute');},
      appendChild(){failWrite('appendChild');},remove(){failWrite('remove');},cloneNode(){throw Error('Unneeded clone API in scalar recording');}
    };
    nodes.push(node);return node;
  }
  function matches(node,selector) {
    return selector.split(',').some(part=>{
      let s=part.trim();if(s==='*')return true;
      if(s.includes(' > ')){const p=s.split(' > ');return matches(node,p.at(-1)) && !!node.parentElement && matches(node.parentElement,p.slice(0,-1).join(' > '));}
      const nth=/:nth-of-type\((\d+)\)/.exec(s);
      if(nth){s=s.replace(nth[0],'');if((node.parentNode?.children || []).filter(n=>n.localName===node.localName).indexOf(node)+1!==Number(nth[1]))return false;}
      const not=[...s.matchAll(/:not\(([^)]+)\)/g)].map(m=>m[1]);s=s.replace(/:not\([^)]+\)/g,'');
      if(not.some(sel=>matches(node,sel)))return false;
      if(s.includes(':disabled')){if(!node.disabled)return false;s=s.replace(':disabled','');}
      const attrs=[...s.matchAll(/\[([\w-]+)(?:(\^=|\$=|~=|=)["']?([^\]"']*)["']?)?\]/g)];
      s=s.replace(/\[[^\]]*\]/g,'');
      const name=/^([\w-]+)?(?:#([\w-]+))?(?:\.([\w-]+))?$/.exec(s);
      if(!name)throw Error('Unsupported recorded CSS: '+part);
      return (!name[1] || name[1]===node.localName) && (!name[2] || name[2]===node.id) &&
        (!name[3] || (node.attrs.class || '').split(/\s+/).includes(name[3])) && attrs.every(([,key,op,value])=>{
          const actual=node.getAttribute(key);if(!op)return actual!==null;
          if(actual===null)return false;
          return op==='='?actual===value:op==='^='?actual.startsWith(value):op==='$='?actual.endsWith(value):actual.split(/\s+/).includes(value);
        });
    });
  }
  const html=element('html'),body=element('body',{},'',html),heading=element('h1',{id:'heading'},'My Experience',body);
  const form=element('form',{id:'application'},'',body);
  function inputField(id,aid,name,value,parent=form,type='text') {
    const wrapper=element('div',{'data-automation-id':aid,'aria-label':name},'',parent);
    return element(type==='textarea'?'textarea':'input',{id,...(type==='textarea'?{}:{type}),'aria-label':name},'',wrapper,value);
  }
  const li=inputField('li','formField-linkedInAccount','LinkedIn','');
  const scope=element('fieldset',{id:'websites','aria-label':'Websites'},'',form);
  const first=element('fieldset',{id:'row1','aria-label':'Website 1'},'',scope);
  const url1=inputField('url1','formField-websiteAddress','Website 1','https://portfolio.invalid/me',first,input.dom_kind || 'text');
  if(input.omit_dom_type)delete url1.attrs.type;
  const second=element('fieldset',{id:'row2','aria-label':'Website 2'},'',scope);
  const url2=inputField('url2','formField-websiteUrl','Website 2','https://unrelated.invalid/keep',second);
  const add=element('button',{id:'add',type:'button','data-automation-id':'add-button','aria-label':'Add another website'},'Add another website',scope);
  const other=inputField('outside','formField-other','Other question','Retain outside');
  const submit=element('button',{id:'submit',type:'submit'},'Submit application',form);
  if(input.change==='duplicate-id')element('input',{id:'url1',type:'text'},'',first,'Different');
  if(input.change==='formaction')add.attrs.formaction='/unexpected';
  if(input.change==='submit-add')add.attrs.type='submit';
  if(input.change==='disabled-add')add.attrs.disabled='';
  if(input.change==='extra-entry-field')element('input',{id:'unowned',type:'text'},'',first,'Unowned');
  if(input.change==='save')element('button',{id:'save',type:'button'},'Save entry',first);
  if(input.change==='hidden')scope.attrs.hidden='';
  if(input.change==='inert')scope.attrs.inert='';
  if(input.change==='aria-hidden')scope.attrs['aria-hidden']='true';
  if(input.change==='opacity')scope.attrs.style='opacity:0';
  if(input.change==='credential-dom'){other.attrs.type='password';other._value='PRIVATE_SENTINEL_NOT_FOR_METADATA';}
  if(input.change==='foreign-add')add.parentElement=add.parentNode=form;
  if(input.change==='mixed-dom'){
    const extra=element('fieldset',{id:'work','aria-label':'Work history'},'',form);
    const entry=element('fieldset',{id:'work1','aria-label':'Work 1'},'',extra);
    element('input',{id:'work-title',type:'text'},'',entry,'');
    element('button',{id:'work-add',type:'button'},'Add another job',extra);
  }
  if(input.open){
    const popup=element('div',{role:'listbox',id:'options'},'',body);
    element('div',{role:'option','data-automation-id':'promptLeafNode',id:'option1'},'Choice A',popup);
    element('div',{role:'option',id:'option2'},'Choice B',popup);
  }
  if(input.extra_row){
    const third=element('fieldset',{id:'row3','aria-label':'Website 3'},'',scope);
    inputField('url3','formField-url','Website 3','',third);
  }
  document={body,title:'Synthetic source DATA',visibilityState:'visible',
    querySelectorAll(selector){reads.push({root:'document',selector});return nodes.filter(n=>n.matches(selector));},
    querySelector(selector){return this.querySelectorAll(selector)[0] || null;},
    getElementById(id){return nodes.find(node=>node.id===id) || null;}};
  document.children=[html];html.parentNode=document;
  for(const node of nodes)node.ownerDocument=document;
  const style=node=>({display:node.hasAttribute('hidden')?'none':'block',visibility:'visible',opacity:node.attrs.style==='opacity:0'?'0':'1'});
  const globals={document,location:{href:'https://fixture.invalid/application'},getComputedStyle:style,
    innerHeight:1000,CSS:{escape:value=>String(value)},structuredClone};
  return {globals,nodes,reads,writes,body};
}
