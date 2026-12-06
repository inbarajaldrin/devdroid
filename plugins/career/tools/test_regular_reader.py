"""Opt-in descriptor reads, including replacements after a successful stat. No Chrome."""
import environment
import multiprocessing
import os

import pytest

import runtime
from runtime import Refused, RegularReader, read_json


def bounded(call, *, expected='refused'):
    context = multiprocessing.get_context('fork')
    result = context.Queue()
    def run():
        try:
            call()
        except Refused as error:
            result.put(('refused', error.code))
        except BaseException as error:
            result.put(('other', type(error).__name__))
        else:
            result.put(('accepted', None))
    process = context.Process(target=run, daemon=True)
    process.start()
    process.join(1.5)
    blocked = process.is_alive()
    if blocked:
        process.terminate()
        process.join(2)
    assert not blocked, 'Local evidence read blocked.'
    assert process.exitcode == 0
    status = result.get(timeout=1)
    assert status[0] == expected, status
    return status


def test_same_json_parser_missing_default_and_default_reader_behavior(tmp_path):
    path = tmp_path/'record.json'
    path.write_text('{"version":1}')
    reader = RegularReader(tmp_path)
    assert reader.json(path) == read_json(path, reader=reader) == read_json(path) == {'version':1}
    assert reader.json(tmp_path/'missing', {'absent':True}) == {'absent':True}
    link = tmp_path/'link'; link.symlink_to(path)
    assert read_json(link) == {'version':1}  # Ordinary callers retain their existing behavior.
    with pytest.raises(Refused):reader.json(link)
    path.write_text('not json')
    with pytest.raises(ValueError):reader.json(path)


@pytest.mark.parametrize('kind', ['fifo','directory','link','parent-link','outside'])
def test_scoped_reader_refuses_special_or_unowned_paths(tmp_path, kind):
    root = tmp_path/'allowed'; root.mkdir()
    other = tmp_path/'other'; other.mkdir()
    target = root/'record.json'
    if kind == 'fifo':os.mkfifo(target)
    elif kind == 'directory':target.mkdir()
    elif kind == 'link':
        (other/'record').write_text('{}'); target.symlink_to(other/'record')
    elif kind == 'parent-link':
        (other/'record').write_text('{}'); target.symlink_to(other, target_is_directory=True); target /= 'record'
    else:target = other/'record'; target.write_text('{}')
    assert bounded(lambda:RegularReader(root).json(target))[1] == 'LOCAL_RECORD'


def test_successful_stat_then_fifo_at_actual_open_is_nonblocking(tmp_path, monkeypatch):
    target = tmp_path/'record.json'; target.write_text('{}')
    reader = RegularReader(tmp_path)
    assert reader.is_file(target)
    original = os.open
    def swapped(name, flags, *args, **kwargs):
        if name == target.name and kwargs.get('dir_fd') is not None:
            target.unlink(); os.mkfifo(target)
            assert flags & os.O_NONBLOCK and flags & os.O_NOFOLLOW
        return original(name, flags, *args, **kwargs)
    monkeypatch.setattr(runtime.os, 'open', swapped)
    assert bounded(lambda:reader.json(target))[1] == 'LOCAL_RECORD'


@pytest.mark.parametrize('stage', ['before-read','after-read','parent-after-read'])
def test_named_association_detects_replacement_of_open_file_or_parent(tmp_path, monkeypatch, stage):
    directory = tmp_path/'owned'; directory.mkdir()
    target = directory/'record.json'; target.write_text('{}')
    original = os.stat
    calls = []
    def swapped(name, *args, **kwargs):
        if name == target.name and kwargs.get('dir_fd') is not None:
            calls.append(name)
            if len(calls) == (1 if stage == 'before-read' else 2):
                if stage == 'parent-after-read':
                    directory.rename(tmp_path/'detached'); directory.mkdir(); target.write_text('{}')
                else:
                    target.unlink(); target.write_text('{}')
        return original(name, *args, **kwargs)
    monkeypatch.setattr(runtime.os, 'stat', swapped)
    assert bounded(lambda:RegularReader(tmp_path).json(target))[1] == 'LOCAL_RECORD'


def test_replaced_parent_at_directory_open_cannot_follow_symlink(tmp_path, monkeypatch):
    parent = tmp_path/'owned'; parent.mkdir(); target = parent/'record.json'; target.write_text('{}')
    foreign = tmp_path/'foreign'; foreign.mkdir(); (foreign/target.name).write_text('{}')
    original = os.open
    def swapped(name, flags, *args, **kwargs):
        if name == parent.name and kwargs.get('dir_fd') is not None:
            parent.rename(tmp_path/'detached'); parent.symlink_to(foreign, target_is_directory=True)
        return original(name, flags, *args, **kwargs)
    monkeypatch.setattr(runtime.os, 'open', swapped)
    assert bounded(lambda:RegularReader(tmp_path).json(target))[1] == 'LOCAL_RECORD'
