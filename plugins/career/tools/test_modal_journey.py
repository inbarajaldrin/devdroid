"""Open a proven non-final modal control through the normal fill entrance."""
import environment
import hashlib
from pathlib import Path

import pytest

from integrations import OpenCLIBrowser
from runtime import Refused, read_json, write_json
from test_form_reader import reader
from test_workflow import make_system

HTML = '''<h1>Job application</h1>
<button type="button" id="open" onclick="document.querySelector('#application').showModal();window.opens++">Apply</button>
<dialog id="application"><form onsubmit="window.finalClicks++;event.preventDefault()">
<label for="email">Email</label><input type="email" id="email" required>
<button id="submit" type="submit">Submit application</button>
</form></dialog><script>window.opens=0;window.finalClicks=0;</script>'''

READER = '''async(hashes,catalog,core)=>{
 const button=document.querySelector('#open');
 if(!document.querySelector('#application').open){
  const observed=core.controls.find(c=>c.selector==='#open');
  if(observed && button.type==='button' && button.getAttribute('onclick')===
    "document.querySelector('#application').showModal();window.opens++"){
   core.apply_control={...observed,non_submitting:true,evidence:'Recorded handler only opens the application dialog and increments its fixture counter'};
   core.submit_control=null;
  }
 }return core;
}'''

@pytest.mark.parametrize('proven',[True,False])
def test_actual_fill_opens_only_a_proven_nonfinal_modal_button(tmp_path,monkeypatch,reader,proven):
    home=tmp_path/'home';monkeypatch.setattr(Path,'home',classmethod(lambda cls:home))
    entry=tmp_path/'sign-in.mjs';entry.write_text('// Fixture-owned context receipt supplied by reader.runner.')
    monkeypatch.setenv('SIGN_IN_SCRIPT',str(entry))
    adapter=home/'.opencli/clis/modal-fixture';adapter.mkdir(parents=True)
    source=READER if proven else READER.replace("non_submitting:true", "non_submitting:false")
    (adapter/'reader.js').write_text(source)
    write_json(adapter/'career.json',dict(version=1,site='modal-fixture',platform=dict(version=1,commands={},
        reader=dict(path='reader.js',sha256=hashlib.sha256(source.encode()).hexdigest()))))
    owner=make_system(tmp_path)
    reader(HTML)
    rec=owner.record('job-one');rec.update(url=reader.url,adapter='modal-fixture');owner.save(rec)
    settings=read_json(tmp_path/'settings.json');settings.update(live_browser_writes='Enabled',notifications='Disabled')
    write_json(tmp_path/'settings.json',settings)
    owner.browser=OpenCLIBrowser(settings,root=tmp_path,runner=reader.runner)
    owner.dispatch('pick','job-one',decision='approved')
    if not proven:
        with pytest.raises(Refused):owner.dispatch('fill','job-one')
        assert reader.command('eval','[window.opens,window.finalClicks]')==[0,0]
        assert not reader.posts
        return
    owner.dispatch('fill','job-one')
    fill=owner.fill('job-one')
    assert fill['complete'] and next(row for row in fill['rows'] if row['name']=='Email')['verified']
    assert reader.command('eval','[window.opens,window.finalClicks,document.querySelector("#application").open]')==[1,0,True]
    assert not reader.posts and not (tmp_path/'.private/current-requests').exists()


def test_blocking_surface_inventory_distinguishes_the_application_dialog(reader):
    application='<dialog open id="application"><form><label>Name<input name="name"></label><button>Submit application</button></form></dialog>'
    page=reader(application)
    assert page['blocked'] is False and page['blocking_surfaces']==[]
    page=reader(application+'<div id="cookie" data-ui="cookie-consent" role="alertdialog">Cookie choices<button type="button">Decline</button></div>')
    assert page['blocked'] is True and page['blocking_surfaces']==['#cookie']
