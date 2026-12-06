// Synthetic instrumentation. Every observed setter delegates the retained native setter.
(() => {
  const email=document.querySelector('#native-email');
  const first=document.querySelector('#native-first');
  const original=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value');
  const fields=new Map([[email,'email'],[first,'first']]);
  const effects={email:{setters:[],events:[]},first:{setters:[],events:[]},submits:0};
  const stimuli=[];
  Object.defineProperty(HTMLInputElement.prototype,'value',{
    ...original,
    set(value){
      const key=fields.get(this);
      if(key)effects[key].setters.push(value);
      original.set.call(this,value);
    }
  });
  for(const [element,key] of fields){
    for(const name of ['beforeinput','input','change','blur']){
      element.addEventListener(name,event=>effects[key].events.push({type:name,trusted:event.isTrusted}));
    }
  }
  document.querySelector('form').addEventListener('submit',event=>{
    event.preventDefault();effects.submits++;
  });
  window.fixtureStimulus=(kind,value)=>{
    if(kind==='prefill-email')original.set.call(email,value);
    else if(kind==='replace-email'){
      const replacement=email.cloneNode(true);
      replacement.id='replacement-email';
      original.set.call(replacement,email.value);
      document.querySelector('label[for="native-email"]').htmlFor=replacement.id;
      email.replaceWith(replacement);
    }else if(kind==='terms')document.querySelector('#fixture-terms').textContent=value;
    else throw new Error('Unknown explicit fixture stimulus');
    stimuli.push({kind,value:value??null});
    return true;
  };
  window.fixtureSnapshot=()=>({
    fields:Array.from(document.querySelectorAll('form input')).map(element=>({
      id:element.id,aid:element.getAttribute('data-automation-id'),type:element.type,value:element.value
    })),
    terms:document.querySelector('#fixture-terms').textContent,
    effects:structuredClone(effects),stimuli:structuredClone(stimuli)
  });
})();
