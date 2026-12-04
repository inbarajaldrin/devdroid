require('../../../test-support/home.cjs');
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const os=require('node:os'),{execFileSync}=require('node:child_process');

test('stdin forms keep native fields, Edit shortcuts, Done default and reply outcomes',{skip:process.platform!=='darwin'},t=>{
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'usage-alert-form-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
  const renderer=fs.readFileSync(path.resolve(__dirname,'../scripts/usage-alert.applescript'),'utf8');
  const prefix=renderer.slice(0,renderer.indexOf("  -- Present the window only after construction."));
  const file=path.join(dir,'form.applescript');
  const spec={title:'Usage fixture',question:'Paste code',body:'https://example.invalid',links:[],fields:[{label:'Code',value:'fixture-code'}],buttons:[{id:'done',label:'Done'},{id:'cancel',label:'Cancel'}],deliberate:false,seconds:600,front:true};
  for(const [answer,expired,status] of [[1000,false,'accepted'],[1001,false,'cancel'],[-1001,true,'timeout']]){
    // Stop before activation: construction and reply encoding never show a window.
    fs.writeFileSync(file,prefix+`  set editMenu to theApp's mainMenu()'s itemAtIndex:1
  if (editMenu's submenu()'s itemAtIndex:3)'s keyEquivalent() as text is not "v" then error "Missing Paste shortcut"
  if (alert's buttons()'s objectAtIndex:0)'s keyEquivalent() as text is not return then error "Missing Done default"
  return my replyFor(${answer}, buttons, fields, (current application's NSDate's timeIntervalSinceReferenceDate()) - 2, spec, ${expired})
end run\n`);
    const result=JSON.parse(execFileSync('osascript',[file],{input:JSON.stringify(spec),encoding:'utf8',timeout:10000}));
    assert.equal(result.status,status);assert.deepEqual(result.values,status==='accepted'?['fixture-code']:[]);
  }
});
