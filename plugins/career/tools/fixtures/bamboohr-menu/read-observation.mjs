// Execute only frozen read-only JavaScript constants, never a source Python module.
import fs from 'node:fs';
import vm from 'node:vm';
import {recordedDOM} from './recorded-dom.mjs';

const source=JSON.parse(fs.readFileSync(new URL('./source.json',import.meta.url),'utf8'));
const input=JSON.parse(fs.readFileSync(0,'utf8'));
const recorded=recordedDOM(input);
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
