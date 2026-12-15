import './environment.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {macAlert} from '../lib/mac-alert.mjs';
const exec=promisify(execFile);

// Another app the person is typing in: a window that takes focus and returns what reached it.
const OTHER_APP=`use AppleScript version "2.4"
use framework "AppKit"
use framework "Foundation"
use scripting additions
on run argv
  set theApp to current application's NSApplication's sharedApplication()
  theApp's setActivationPolicy:0
  theApp's finishLaunching()
  set win to current application's NSWindow's alloc()'s initWithContentRect:(current application's NSMakeRect(80, 120, 420, 90)) styleMask:1 backing:2 defer:false
  win's setTitle:"Sign-in test: typing goes here"
  set typed to current application's NSTextView's alloc()'s initWithFrame:(current application's NSMakeRect(10, 10, 400, 70))
  win's contentView()'s addSubview:typed
  win's makeKeyAndOrderFront:(missing value)
  win's makeFirstResponder:typed
  theApp's activateIgnoringOtherApps:true
  set endAt to (current application's NSDate's timeIntervalSinceReferenceDate()) + ((item 1 of argv) as real)
  repeat while (current application's NSDate's timeIntervalSinceReferenceDate()) < endAt
    set nextEvent to theApp's nextEventMatchingMask:(current application's NSEventMaskAny) untilDate:(current application's NSDate's dateWithTimeIntervalSinceNow:0.1) inMode:(current application's NSDefaultRunLoopMode) dequeue:true
    if nextEvent is not missing value then theApp's sendEvent:nextEvent
    theApp's updateWindows()
  end repeat
  win's orderOut:(missing value)
  return typed's |string|() as text
end run`;
// Keys go to whichever app is in front, as typing does, but only while that is one of this test's two apps.
const TYPIST=`ObjC.import('Cocoa');ObjC.import('ApplicationServices');
function run(argv){
  const own=JSON.parse(argv[0]),keys=JSON.parse(argv[1]),sent=[];
  for(const k of keys){
    delay(k.wait);
    const front=$.NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier;
    if(!own.includes(front))return JSON.stringify({stopped:front,sent});
    for(const down of [true,false])$.CGEventPostToPid(front,$.CGEventCreateKeyboardEvent($(),k.code,down));
    sent.push(front);
  }
  return JSON.stringify({sent});
}`;
const frontmost=async()=>Number((await exec('osascript',['-l','JavaScript','-e',"ObjC.import('Cocoa');$.NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier"])).stdout);

test('typing in another app while an approval window is open records no answer of either kind',{skip:process.platform!=='darwin'||!process.env.SIGN_IN_SCREEN_TEST&&'shows windows and types on this Mac; set SIGN_IN_SCREEN_TEST=1 at the Mac, then leave it alone for 15 seconds'},async()=>{
  // h, i, space, then Return (the default button's key) or Escape (Cancel's key), after the 1.5 s settling time.
  for(const finalKey of [36,53]){
    const other=execFile('osascript',['-e',OTHER_APP,'9']);let typed='';other.stdout.on('data',d=>{typed+=d;});
    const closed=new Promise(resolve=>other.on('exit',resolve));
    for(let i=0;i<50&&await frontmost()!==other.pid;i++)await new Promise(r=>setTimeout(r,100));
    assert.equal(await frontmost(),other.pid,'the other app could not come to the front');
    let alertPid;
    const execute=(bin,args,options)=>new Promise((resolve,reject)=>{alertPid=execFile(bin,args,options,(error,stdout,stderr)=>error?reject(Object.assign(error,{stdout,stderr})):resolve({stdout,stderr})).pid;});
    const answer=macAlert('Sign-in test','Your agent asks, using your "example" sign-in:\n\nNothing happens whichever button is clicked.',{buttons:[{id:'allowed',label:'Allow'},{id:'cancel',label:"Don't allow"}],seconds:5,deliberate:true,placement:'center',execute});
    const keys=[{wait:2,code:4},{wait:0.15,code:34},{wait:0.15,code:49},{wait:0.15,code:finalKey}];
    const typing=JSON.parse((await exec('osascript',['-l','JavaScript','-e',TYPIST,JSON.stringify([other.pid,alertPid]),JSON.stringify(keys)])).stdout);
    const result=await answer;await closed;
    assert.equal(typing.stopped,undefined,'another app came to the front during the test; run it again without touching the Mac');
    assert.equal(result.status,'timeout');
    assert.deepEqual(typing.sent,keys.map(()=>other.pid));
    assert.ok(typed.startsWith('hi '),`the other app received ${JSON.stringify(typed)}`);
  }
});
