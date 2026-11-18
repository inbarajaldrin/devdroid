from runtime import CODE, write_json
SOURCE=(CODE/'tools/fixtures/page-reader.js').read_text()
def install(system,pid="job-one"):
    folder=system.root/'recipes';folder.mkdir(exist_ok=True)
    (folder/'fixture.js').write_text(SOURCE)
    rec=system.record(pid);rec['page_script']='recipes/fixture.js';system.save(rec)
