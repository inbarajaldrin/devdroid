// Recorded DOM API inputs for the exact read-only source scripts. Not a browser.
// Unrecorded selector calls fail instead of silently returning an empty inventory.
export function recordedDOM({open=false,value='–Select–',captcha=false}={}) {
  const reads=[];
  const nodes=new Map();
  function element(key,tag,attributes={},text='',parent=null,shown=true) {
    const attrs={...attributes};
    const node={key,tagName:tag.toUpperCase(),id:attrs.id || '',innerText:text,textContent:text,
      parentElement:parent,value:'',type:attrs.type || '',options:[],queries:new Map(),
      getAttribute(name){return attrs[name] ?? null;},hasAttribute(name){return name in attrs;},
      getBoundingClientRect(){return {width:shown?200:0,height:shown?32:0,bottom:32,top:0};},
      closest(selector){
        if(selector!=='form')throw Error('Unrecorded closest: '+selector);
        for(let n=this;n;n=n.parentElement)if(n.tagName==='FORM')return n;
        return null;
      },
      querySelectorAll(selector){
        reads.push({root:key,selector});
        if(!this.queries.has(selector))throw Error('Unrecorded selector: '+key+' '+selector);
        return this.queries.get(selector);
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
  const unknown=element('unknown','custom-required',{id:'unrelated-unknown','aria-required':'true'},'',form);
  const submit=element('submit','button',{id:'submit',type:'submit'},'Submit Application',form);
  const popup=element('popup','div',{id:'degree-menu',role:'menu'},'',body,open);
  const items=['College - Bachelor of Science','College - Master of Arts','College - Master of Science','College - Doctorate'].map((text,index)=>
    element('item'+index,'button',{id:'degree-'+index,type:'button',role:'menuitem'},text,popup,open));
  const recaptcha=element('captcha','iframe',{id:'captcha',title:'reCAPTCHA'},'',body,captcha);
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
      if(selector.startsWith('#'))return [...nodes.values()].filter(n=>n.id===selector.slice(1));
      if(!queries.has(selector))throw Error('Unrecorded document selector: '+selector);
      return queries.get(selector);
    },querySelector(selector){return this.querySelectorAll(selector)[0] || null;},
    getElementById(id){reads.push({root:'document',id});return [...nodes.values()].find(n=>n.id===id) || null;}
  };
  const globals={document,location:{href:'https://fixture.example.invalid/careers/17'},innerHeight:900,
    CSS:{escape(value){if(!/^[a-zA-Z][a-zA-Z0-9_-]*$/.test(value))throw Error('Unrecorded CSS escape');return value;}},
    getComputedStyle(node){return {visibility:'visible',display:node===hidden?'none':'block',opacity:'1'};}};
  return {globals,reads,nodes,root,label,button,popup,items,hidden,email,extra,unknown,submit};
}
