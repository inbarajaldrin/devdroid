// One native alert carries the message, its links and every editable field. Data travels only as arguments.
export const MAC_ALERT = `use AppleScript version "2.4"
use framework "AppKit"
use framework "Foundation"
use scripting additions
property didExpire : false
on alertExpired:sender
  set my didExpire to true
  current application's NSApplication's sharedApplication()'s abortModal()
end alertExpired:
on replyFor(answer, buttons, fields, openedAt, spec, expired)
  set replyData to current application's NSMutableDictionary's dictionary()
  replyData's setObject:"cancel" forKey:"status"
  set values to current application's NSMutableArray's array()
  if expired then
    replyData's setObject:"timeout" forKey:"status"
  else
    set buttonIndex to (answer as integer) - (current application's NSAlertFirstButtonReturn as integer)
    if buttonIndex >= 0 and buttonIndex < (buttons's |count|()) then
      set picked to buttons's objectAtIndex:buttonIndex
      set choice to (picked's objectForKey:"id") as text
      if choice is not "cancel" then
        if ((spec's objectForKey:"deliberate") as boolean) and (current application's NSDate's timeIntervalSinceReferenceDate()) - openedAt < 1.5 then
          replyData's setObject:"too-fast" forKey:"status"
        else
          replyData's setObject:"accepted" forKey:"status"
          replyData's setObject:choice forKey:"choice"
          repeat with fieldView in fields
            values's addObject:(fieldView's stringValue())
          end repeat
        end if
      end if
    end if
  end if
  replyData's setObject:values forKey:"values"
  set outputData to current application's NSJSONSerialization's dataWithJSONObject:replyData options:0 |error|:(missing value)
  return (current application's NSString's alloc()'s initWithData:outputData encoding:(current application's NSUTF8StringEncoding)) as text
end replyFor
-- A script has no menu bar, and Cmd-X/C/V/A/Z reach a text field only through an Edit menu's shortcuts.
on addEditMenu(theApp)
  set mainMenu to current application's NSMenu's alloc()'s initWithTitle:""
  set appItem to current application's NSMenuItem's alloc()'s init()
  mainMenu's addItem:appItem
  appItem's setSubmenu:(current application's NSMenu's alloc()'s initWithTitle:"")
  set editItem to current application's NSMenuItem's alloc()'s init()
  mainMenu's addItem:editItem
  set editMenu to current application's NSMenu's alloc()'s initWithTitle:"Edit"
  repeat with entry in {{"Undo", "undo:", "z"}, {"Cut", "cut:", "x"}, {"Copy", "copy:", "c"}, {"Paste", "paste:", "v"}, {"Select All", "selectAll:", "a"}}
    (editMenu's addItemWithTitle:(item 1 of entry) action:(item 2 of entry) keyEquivalent:(item 3 of entry))
  end repeat
  editItem's setSubmenu:editMenu
  theApp's setMainMenu:mainMenu
end addEditMenu
on run argv
  set theApp to current application's NSApplication's sharedApplication()
  theApp's setActivationPolicy:1
  my addEditMenu(theApp)
  set inputData to (current application's NSString's stringWithString:(item 3 of argv))'s dataUsingEncoding:(current application's NSUTF8StringEncoding)
  set spec to current application's NSJSONSerialization's JSONObjectWithData:inputData options:0 |error|:(missing value)
  set alert to current application's NSAlert's alloc()'s init()
  alert's setMessageText:(item 1 of argv)
  alert's setInformativeText:(spec's objectForKey:"question")
  -- An empty image suppresses the process icon if system symbols are unavailable.
  set docIcon to current application's NSImage's alloc()'s initWithSize:(current application's NSMakeSize(48, 48))
  try
    set symbol to current application's NSImage's imageWithSystemSymbolName:"doc.text" accessibilityDescription:"Document"
    if symbol is not missing value then
      set config to current application's NSImageSymbolConfiguration's configurationWithPointSize:48 weight:(current application's NSFontWeightRegular)
      set configuredIcon to symbol's imageWithSymbolConfiguration:config
      if configuredIcon is not missing value then set docIcon to configuredIcon
    end if
  end try
  alert's setIcon:docIcon
  set bodyFont to current application's NSFont's systemFontOfSize:(current application's NSFont's smallSystemFontSize())
  set messageText to current application's NSString's stringWithString:(spec's objectForKey:"body")
  set attributed to current application's NSMutableAttributedString's alloc()'s initWithString:messageText
  set whole to current application's NSMakeRange(0, attributed's |length|())
  attributed's addAttribute:(current application's NSFontAttributeName) value:bodyFont range:whole
  attributed's addAttribute:(current application's NSForegroundColorAttributeName) value:(current application's NSColor's labelColor()) range:whole
  set detector to current application's NSDataDetector's dataDetectorWithTypes:(current application's NSTextCheckingTypeLink) |error|:(missing value)
  set matches to detector's matchesInString:messageText options:0 range:whole
  repeat with match in matches
    set detectedURL to match's valueForKey:"URL"
    attributed's addAttribute:(current application's NSLinkAttributeName) value:detectedURL range:(match's range())
  end repeat
  repeat with linkSpec in (spec's objectForKey:"links")
    attributed's addAttribute:(current application's NSLinkAttributeName) value:(current application's NSURL's URLWithString:(linkSpec's objectForKey:"url")) range:(current application's NSMakeRange((linkSpec's objectForKey:"start") as integer, (linkSpec's objectForKey:"length") as integer))
  end repeat
  set attributes to current application's NSDictionary's dictionaryWithObject:bodyFont forKey:(current application's NSFontAttributeName)
  set bodyRect to messageText's boundingRectWithSize:(current application's NSMakeSize(300, 10000)) options:3 attributes:attributes
  set bodyHeight to (item 2 of item 2 of bodyRect) + 4
  if messageText's |length|() = 0 then set bodyHeight to 0
  set needsScroll to bodyHeight > 280
  if needsScroll then set bodyHeight to 280
  set fieldSpecs to spec's objectForKey:"fields"
  set fieldHeight to (fieldSpecs's |count|()) * 58
  set accessory to current application's NSView's alloc()'s initWithFrame:(current application's NSMakeRect(0, 0, 300, bodyHeight + fieldHeight))
  set textView to current application's NSTextView's alloc()'s initWithFrame:(current application's NSMakeRect(0, 0, 300, bodyHeight))
  textView's textStorage()'s setAttributedString:attributed
  textView's setEditable:false
  textView's setSelectable:true
  textView's setDrawsBackground:false
  textView's textContainer()'s setLineFragmentPadding:0
  textView's setTextContainerInset:(current application's NSMakeSize(0, 0))
  textView's setVerticallyResizable:true
  textView's textContainer()'s setContainerSize:(current application's NSMakeSize(300, 10000))
  textView's textContainer()'s setWidthTracksTextView:true
  if needsScroll then
    set scrollView to current application's NSScrollView's alloc()'s initWithFrame:(current application's NSMakeRect(0, fieldHeight, 300, bodyHeight))
    scrollView's setDrawsBackground:false
    scrollView's setHasVerticalScroller:true
    scrollView's setDocumentView:textView
    textView's sizeToFit()
    accessory's addSubview:scrollView
  else
    textView's setFrameOrigin:(current application's NSMakePoint(0, fieldHeight))
    accessory's addSubview:textView
  end if
  set fields to current application's NSMutableArray's array()
  set rowY to fieldHeight - 58
  repeat with fieldSpec in fieldSpecs
    set labelView to current application's NSTextField's labelWithString:(fieldSpec's objectForKey:"label")
    labelView's setFrame:(current application's NSMakeRect(0, rowY + 30, 300, 18))
    set fieldView to current application's NSTextField's alloc()'s initWithFrame:(current application's NSMakeRect(0, rowY, 300, 26))
    fieldView's setStringValue:(fieldSpec's objectForKey:"value")
    fieldView's setAccessibilityLabel:(fieldSpec's objectForKey:"label")
    accessory's addSubview:labelView
    accessory's addSubview:fieldView
    fields's addObject:fieldView
    set rowY to rowY - 58
  end repeat
  if bodyHeight + fieldHeight > 0 then alert's setAccessoryView:accessory
  set buttons to spec's objectForKey:"buttons"
  repeat with buttonSpec in buttons
    alert's addButtonWithTitle:(buttonSpec's objectForKey:"label")
  end repeat
  alert's layout()
  alert's |window|()'s setLevel:(current application's NSFloatingWindowLevel)
  theApp's activateIgnoringOtherApps:true
  set my didExpire to false
  set openedAt to current application's NSDate's timeIntervalSinceReferenceDate()
  set expiryTimer to current application's NSTimer's timerWithTimeInterval:((spec's objectForKey:"seconds") as real) target:me selector:"alertExpired:" userInfo:(missing value) repeats:false
  current application's NSRunLoop's mainRunLoop()'s addTimer:expiryTimer forMode:(current application's NSModalPanelRunLoopMode)
  try
    set answer to alert's runModal()
  on error errorText number errorNumber
    expiryTimer's invalidate()
    alert's |window|()'s orderOut:(missing value)
    error errorText number errorNumber
  end try
  expiryTimer's invalidate()
  alert's |window|()'s orderOut:(missing value)
  return my replyFor(answer, buttons, fields, openedAt, spec, my didExpire)
end run`;

// A friendly label replaces its following URL; UTF-16 offsets match NSString's link ranges.
export function alertContent(message){
  const lines=String(message).replace(/\r\n?/g,'\n').trim().split('\n'),question=lines.shift()||'',rest=lines.join('\n').trim().split('\n'),links=[];
  let body='';
  for(let i=0;i<rest.length;i++){
    const label=rest[i],next=rest[i+1]?.trim();let url;
    if(label.trim()&&next&&/^https?:\/\/\S+$/i.test(next)&&!/^https?:\/\//i.test(label.trim()))try{url=new URL(next).href;}catch{}
    if(body)body+='\n';
    if(url){links.push({url,start:body.length,length:label.length});body+=label;i++;}else body+=label;
  }
  return {question,body,links};
}

export async function macAlert(title,message,{buttons,fields=[],seconds,deliberate=true,execute,signal}){
  const {stdout}=await execute('osascript',['-e',MAC_ALERT,title,message,JSON.stringify({buttons,fields,seconds,deliberate,...alertContent(message)})],{timeout:(seconds+30)*1000,signal});
  let result;try{result=JSON.parse(stdout);}catch{throw Error('Unreadable native alert result');}
  if(!result||!['accepted','cancel','timeout','too-fast'].includes(result.status)||!Array.isArray(result.values)||result.values.some(v=>typeof v!=='string')||result.status==='accepted'&&(!buttons.some(b=>b.id===result.choice&&b.id!=='cancel')||result.values.length!==fields.length))throw Error('Invalid native alert result');
  return result;
}
