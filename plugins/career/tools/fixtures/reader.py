"""Install anonymous reader knowledge through the real OpenCLI layer format."""
import hashlib
from pathlib import Path
import yaml
from runtime import CODE,read_json,write_json
from site_adapters import OPENCLI_VERSION
SOURCE=(CODE/'tools/fixtures/page-reader.js').read_text()


def install_reader(root,pid,source,monkeypatch):
    home=root/'fixture-opencli-home'
    folder=home/'.opencli/clis/fixture'
    folder.mkdir(parents=True,exist_ok=True)
    (folder/'reader.js').write_text(source)
    write_json(folder/'career.json',dict(version=1,opencli=OPENCLI_VERSION,site='fixture',platform=dict(version=1,
        commands={name:dict(name=name,help=name+' anonymous fixture')for name in ('form','formfill','submit')},
        reader=dict(path='reader.js',sha256=hashlib.sha256(source.encode()).hexdigest()))))
    monkeypatch.setattr(Path,'home',lambda:home)
    path=root/'data/postings'/f'{pid}.json'
    record=read_json(path,{'id':pid,'company':'Example Company'})
    record['adapter']='fixture'
    write_json(path,record)
    return folder


def install(system,pid='job-one',*,monkeypatch):
    return install_reader(system.root,pid,SOURCE,monkeypatch)
