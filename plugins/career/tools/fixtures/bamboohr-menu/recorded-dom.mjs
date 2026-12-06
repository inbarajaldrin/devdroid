// Recorded DOM API inputs for the exact read-only source scripts. Not a browser.
// Only the recorded tree and a small explicit selector grammar are modeled.
// Unsupported syntax fails; this is not a browser or a general DOM library.
export function recordedDOM({open=false,value='–Select–',captcha=false,change=null}={}) {
  const reads=[];
  const nodes=new Map();
  function element(key,tag,attributes={},text='',parent=null,shown=true) {
    const attrs={...attributes};
    const node={key,tagName:tag.toUpperCase(),localName:tag,id:attrs.id || '',innerText:text,textContent:text,
      parentElement:parent,parentNode:parent,value:'',options:[],queries:new Map(),isConnected:true,maxLength:-1,
      get type(){return attrs.type || (tag==='button'?'submit':tag==='input'?'text':'');},
      get disabled(){return 'disabled' in attrs;},get hidden(){return !shown;},get inert(){return 'inert' in attrs;},
      get children(){return [...nodes.values()].filter(n=>n.parentElement===this);},
      getAttribute(name){return attrs[name] ?? null;},hasAttribute(name){return name in attrs;},
      setAttribute(name,value){attrs[name]=value;},
      removeAttribute(name){delete attrs[name];},
      getRootNode(){return document;},
      matches(selector){
        return selector.split(',').some(part=>{
          let s=part.trim();if(s==='*')return true;if(s===':disabled')return this.disabled;
          if(s.endsWith(':invalid'))return false; // This recording has no native invalid controls.
          const attributes=[...s.matchAll(/\[([\w-]+)(?:(~?=)["']?([^\]"']+)["']?)?\]/g)];
          s=s.replace(/\[[^\]]+\]/g,'');
          const match=/^([a-z][a-z0-9-]*)?(?:#([a-zA-Z0-9_-]+))?$/.exec(s);
          if(!match)throw Error('Unrecorded matches: '+part);
          return (!match[1] || match[1]===tag) && (!match[2] || match[2]===this.id) && attributes.every(([,key,op,v])=>
            op==='='?this.getAttribute(key)===v:op==='~='?(this.getAttribute(key)||'').split(/\s+/).includes(v):this.hasAttribute(key));
        });
      },
      getBoundingClientRect(){return {width:shown?200:0,height:shown?32:0,bottom:32,top:0,left:0,right:200};},
      getClientRects(){return shown?[this.getBoundingClientRect()]:[];},
      scrollIntoView(){},click(){this.componentClicks=(this.componentClicks || 0)+1;},
      compareDocumentPosition(other){return [...nodes.values()].indexOf(this)<[...nodes.values()].indexOf(other)?4:2;},
      closest(selector){
        for(let n=this;n;n=n.parentElement)if(n.matches(selector))return n;
        return null;
      },
      querySelectorAll(selector){
        reads.push({root:key,selector});
        if(this.queries.has(selector))return this.queries.get(selector);
        return [...nodes.values()].filter(n=>{for(let p=n.parentElement;p;p=p.parentElement)if(p===this)return n.matches(selector);return false;});
      },
      querySelector(selector){return this.querySelectorAll(selector)[0] || null;}
    };
    nodes.set(key,node);return node;
  }
  const body=element('body','body',{},'Application\nHighest Education Obtained *\n'+value+'\nEmail\nAdditional answer');
  const form=element('form','form',{id:'job-application-form'},'',body);
  const heading=element('heading','h1',{id:'heading'},'Application',body);
  const root=element('education','div',{id:'education-field','data-fabric-component':'SelectField'},'',form);
  const label=element('label','label',{id:'education-label',for:'education-button'},'Highest Education Obtained *',root);
  const button=element('button','button',{id:'education-button',type:'button','data-menu-id':'degree-menu','aria-haspopup':'menu'},value,root);
  const hidden=element('hidden','select',{id:'degree-native','aria-hidden':'true'},'',root,false);
  const email=element('email','input',{id:'email',type:'email',name:'email'},'',form);
  const extra=element('extra','input',{id:'extra',type:'text'},'',form);
  element('email-label','label',{for:'email'},'Email',form);
  element('extra-label','label',{for:'extra'},'Additional answer',form);
  const unknown=element('unknown','custom-required',{id:'unrelated-unknown','aria-required':'true'},'',form);
  const submit=element('submit','button',{id:'submit',type:'submit'},'Submit Application',form);
  const popup=element('popup','div',{id:'degree-menu',role:'menu'},'',body,open);
  const items=['College - Bachelor of Science','College - Master of Arts','College - Master of Science','College - Doctorate'].map((text,index)=>
    element('item'+index,'button',{id:'degree-'+index,type:'button',role:'menuitem'},text,popup,open));
  const recaptcha=element('captcha','iframe',{id:'captcha',title:'reCAPTCHA'},'',body,captcha);
  if(change==='submit-button')button.setAttribute('type','submit');
  if(change==='missing-button-type')button.removeAttribute('type');
  if(change==='extra-root-field')element('root-extra','input',{id:'root-extra',type:'text'},'',root);
  if(change==='extra-root-button')element('root-action','button',{id:'root-action',type:'button'},'Other action',root);
  if(change==='native-select-options')hidden.options.push({text:'Unrelated native value',value:'native'});
  if(change==='extra-popup-button')element('popup-action','button',{id:'popup-action',type:'button'},'Other action',popup,open);
  if(change==='duplicate-owner')element('duplicate','button',{id:'other-owner',type:'button','data-menu-id':'degree-menu'},value,form);
  if(change==='duplicate-popup')element('other-popup','div',{id:'degree-menu',role:'menu'},'',body,open);
  if(change==='duplicate-label')items[1].innerText=items[1].textContent=items[2].innerText;
  if(change==='foreign-item')items[1].parentElement=form;
  if(change==='credential-item')items[1].innerText=items[1].textContent='Verification code';
  if(change==='custom-item')items[1].setAttribute('type','submit');
  if(change==='owner-change')button.setAttribute('data-menu-id','different-menu');
  if(change==='missing-popup')for(const [key,node] of nodes)if(node===popup || node.parentElement===popup)nodes.delete(key);
  root.queries.set('button[data-menu-id]',[button]);root.queries.set('label',[label]);
  form.queries.set('input[type="file"]',[]);form.queries.set('input[name="resumeFileId"]',[]);
  form.queries.set('[data-fabric-component~="SelectField"]',[root]);
  form.queries.set('[role="alert"], [aria-invalid="true"]',[]);
  popup.queries.set('[role="menuitem"], [role="menuitemradio"], [role="option"]',items);
  const queries=new Map([
    ['form#job-application-form',[form]],['button',[button,submit,...(open?items:[])]],['h1, h2',[heading]],
    ['iframe[src*="recaptcha/api2/bframe"], iframe[src*="hcaptcha"], iframe[src*="challenges.cloudflare.com"]',[]],
    ['iframe[title="reCAPTCHA"]',captcha?[recaptcha]:[]],['form#job-application-form label, h1, h2',[heading,label]],
    ['button[data-menu-id="degree-menu"]',[button]]
  ]);
  const document={body,title:'Synthetic Fabric application',visibilityState:'visible',
    querySelectorAll(selector){
      reads.push({root:'document',selector});
      if(queries.has(selector))return queries.get(selector);
      return [...nodes.values()].filter(n=>n.matches(selector));
    },querySelector(selector){return this.querySelectorAll(selector)[0] || null;},
    getElementById(id){reads.push({root:'document',id});return [...nodes.values()].find(n=>n.id===id) || null;},
    elementFromPoint(){return submit;}
  };
  const storage=new Map();
  const globals={document,location:{href:'https://fixture.example.invalid/careers/17'},innerHeight:900,Node:{DOCUMENT_POSITION_FOLLOWING:4},
    MutationObserver:class{observe(){}takeRecords(){return [];}disconnect(){}},
    sessionStorage:{getItem:key=>storage.get(key) ?? null,setItem:(key,value)=>storage.set(key,value),removeItem:key=>storage.delete(key)},
    CSS:{escape(value){if(!/^[a-zA-Z][a-zA-Z0-9_-]*$/.test(value))throw Error('Unrecorded CSS escape');return value;}},
    getComputedStyle(node){return {visibility:'visible',display:node.hidden?'none':'block',opacity:'1'};}};
  return {globals,reads,nodes,root,label,button,popup,items,hidden,email,extra,unknown,submit};
}
