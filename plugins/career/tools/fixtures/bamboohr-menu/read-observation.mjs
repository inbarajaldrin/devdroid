// Execute only frozen read-only JavaScript constants, never a source Python module.
import fs from 'node:fs';
import vm from 'node:vm';
import {recordedDOM} from './recorded-dom.mjs';

const source=JSON.parse(fs.readFileSync(new URL('./source.json',import.meta.url),'utf8'));
const input=JSON.parse(fs.readFileSync(0,'utf8'));
const recorded=recordedDOM(input);
if(input.program) {
  const observation=vm.runInNewContext(input.program+'()', {...recorded.globals,catalog:input.catalog || {}},{timeout:1000});
  if(input.alter_binding==='metadata-submit')observation.menu_bindings[0].non_submitting=true;
  if(input.alter_binding==='wrong-ref')observation.menu_bindings[0].root=observation.menu_bindings[0].button;
  const page=vm.runInNewContext('('+input.normalizer+')(core,observation)',
    {...recorded.globals,core:input.core,observation},{timeout:1000});
  let checked=null,check_error=null;
  // A stand-in for the browser's native HTMLElement method. The actual
  // production expression invokes it; only these recorded nodes receive it.
  recorded.globals.HTMLElement={prototype:{click(){
    this.componentClicks=(this.componentClicks || 0)+1;
    if(input.action_error)throw Error('Recorded failure after native invocation');
  }}};
  if(input.check)try{checked=vm.runInNewContext(input.check,recorded.globals,{timeout:1000});}
    catch(error){check_error={name:error.name,message:error.message};}
  const component_actions=[...recorded.nodes.values()].filter(node=>node.componentClicks).map(node=>({
    target:'#'+node.id,count:node.componentClicks,tag:node.localName,type:node.type}));
  let guarded=null;
  if(input.guard)guarded=await vm.runInNewContext(input.guard,{...recorded.globals,
    __componentPage:input.guard_page || page,structuredClone},{timeout:1000});
  process.stdout.write(JSON.stringify({observation,page,checked,check_error,component_actions,guarded,component_submit_clicks:recorded.submit.componentClicks || 0}));
  process.exit(0);
}
const {BASE,BAMBOO_JS,STATE,MENU,MENU_VALUE}=source.scripts;
const observation=vm.runInNewContext('(()=>{'+BASE+BAMBOO_JS+`
  const state=(${STATE})();
  const menus=state.menus.map(m=>({source:m,popup:(${MENU})(m.menu),display:(${MENU_VALUE})(m.menu)}));
  return {state,menus};
})()`,recorded.globals,{timeout:1000});

// These supplied component inventories are retained in full, not a core DOM run.
const fields=structuredClone(input.source_fields || []);
for(const {source:m,popup} of observation.menus) {
  // menu_rows' exact source field identity, augmented with its actual button Ref.
  fields.push({label:m.label,widget:'select',required:m.required,fid:'menu:'+m.menu,
    aid:m.menu,options:popup.items.map(item=>({text:item.text})),value:m.value || '',refs:{button:m.button}});
}
process.stdout.write(JSON.stringify({platform:'bamboohr',state:observation.state,fields,
  menus:observation.menus,reads:recorded.reads,
  supplied_native_fields:input.native_fields || [],supplied_native_controls:input.native_controls || [],
  supplied_unknown:input.unknown || [],
  native_shape:{button_tag:recorded.button.tagName,button_type:recorded.button.type,
    hidden_select_tag:recorded.hidden.tagName,hidden_select_options:recorded.hidden.options,
    hidden_select_aria_hidden:recorded.hidden.getAttribute('aria-hidden')}}));
