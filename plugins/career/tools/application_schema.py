"""Bind public definition metadata to fields observed in one application journey.

Definitions never supply controls, locators, native required flags or options.
Disabling the adapter's schema_resolver disables this optional source policy.
"""
from collections import Counter
from copy import deepcopy
import hashlib
import json
import re

from runtime import Refused


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()


def label(value):
    return re.sub(r'\s+',' ',re.sub(r'\(required\)|\(optional\)|\*',' ',value.replace('\xa0',' ').lower())).strip()


class ApplicationSchema:
    def __init__(self,knowledge,rec,url,*,adapters=None):
        from site_adapters import SiteAdapters
        self.resolver=deepcopy(knowledge['schema_resolver'])
        self.coverage={}
        self.approved_coverage=None
        data={key:value for key,value in self.resolver.get('input_defaults',{}).items() if value is not None}
        data['url']=url
        record_url=(rec.get('posting') or {}).get('apply_url') or rec.get('url')
        if record_url:data['record_url']=record_url
        receipt=(adapters or SiteAdapters()).invoke(knowledge['site'],'detail',
            [*self.resolver['arguments'],'--input',json.dumps(data)],company=self.resolver['company'])
        value=receipt.get('result')
        if isinstance(value,dict) and value.get('ok') is True:value=value.get('data')
        if (not isinstance(value,dict) or value.get('status') not in ('available','unavailable','unsupported') or
                not isinstance(value.get('source'),dict) or not isinstance(value.get('evidence'),dict)):
            raise Refused('ADAPTER_SCHEMA_RECEIPT','The schema resolver must distinguish a complete definition from an unavailable or unsupported read.')
        if value['status']=='unavailable':
            raise Refused('APPLICATION_SCHEMA_UNAVAILABLE','The enabled application definition could not be read; inspect its adapter or disable that source policy explicitly.')
        fields=value.get('fields')
        if value['status']=='unsupported':
            if fields is not None:raise Refused('ADAPTER_SCHEMA_RECEIPT','Unsupported definitions must have fields:null.')
        elif (not isinstance(fields,list) or any(not isinstance(field,dict) or
                set(field)-{'key','label','required','options','ats_type'} or
                not isinstance(field.get('key'),str) or not field['key'] or
                not isinstance(field.get('label'),str) or type(field.get('required')) is not bool or
                not isinstance(field.get('options'),list) or any(not isinstance(option,str) for option in field['options']) or
                'ats_type' in field and not isinstance(field['ats_type'],str) for field in fields) or
                len({field['key'] for field in fields})!=len(fields)):
            raise Refused('ADAPTER_SCHEMA_RECEIPT','Definition fields need unique keys, labels, required booleans and exact string options.')
        self.definition=deepcopy(value)
        self.binding=dict(posting_id=rec['id'],record_url=record_url,adapter=knowledge['site'],resolver=self.resolver)
        self.signature=fingerprint(dict(binding=self.binding,status=value['status'],source=value['source'],fields=fields))

    def observe(self,page):
        result=deepcopy(page)
        if self.definition['status']!='available':return result
        fields=result.get('fields')
        if not isinstance(fields,list) or any(not isinstance(field,dict) for field in fields):
            raise Refused('APPLICATION_SCHEMA_FIELDS','Observe the native application fields before binding a definition.')
        definitions=self.definition['fields']
        by_key={field['key']:field for field in definitions}
        api_labels=Counter(label(field['label']) for field in definitions if label(field['label']))
        native_labels=Counter(label(field.get('visible_name') or field.get('name','')) for field in fields)
        chosen={}
        # Actual ids/explicit data keys have precedence over accessible label metadata.
        # An aid or the accessible field name is not a native control name/ATS key.
        for index,field in enumerate(fields):
            keys={field[key] for key in ('key','id') if isinstance(field.get(key),str) and field[key] in by_key}
            if len(keys)>1:raise Refused('APPLICATION_SCHEMA_AMBIGUOUS','Native field ids refer to different API definitions.')
            if keys:chosen[index]=by_key[next(iter(keys))]
        reserved={definition['key'] for definition in chosen.values()}
        for index,field in enumerate(fields):
            if index in chosen:continue
            name=label(field.get('visible_name') or field.get('name',''))
            candidates=[definition for definition in definitions if name and label(definition['label'])==name]
            if candidates and (api_labels[name]!=1 or native_labels[name]!=1):
                raise Refused('APPLICATION_SCHEMA_AMBIGUOUS','A repeated API or native label cannot prove field coverage.')
            if candidates and candidates[0]['key'] not in reserved:
                chosen[index]=candidates[0]
                reserved.add(candidates[0]['key'])
        if len({definition['key'] for definition in chosen.values()})!=len(chosen):
            raise Refused('APPLICATION_SCHEMA_AMBIGUOUS','Multiple native fields cannot claim one definition.')
        step=(page.get('step') or {}).get('id','application')
        current={}
        for index,definition in chosen.items():
            field=fields[index]
            identity=dict(step=step,name=field.get('name'),selector=field.get('locator',field.get('selector')),
                          id=field.get('id',''),key=field.get('key',''))
            if self.approved_coverage is not None and self.approved_coverage.get(definition['key'])!=identity:
                raise Refused('FORM_CHANGED','The approved definition now binds a different native field or step.')
            previous=self.coverage.get(definition['key'])
            if previous is not None and previous!=identity:
                raise Refused('APPLICATION_SCHEMA_AMBIGUOUS','A definition changed its observed native field or step.')
            current[definition['key']]=identity
            field.update(schema_key=definition['key'],schema_required=definition['required'],schema_binding=deepcopy(identity))
        if self.approved_coverage is not None:
            expected={key:value for key,value in self.approved_coverage.items() if value['step']==step}
            if current!=expected:
                raise Refused('FORM_CHANGED','The current step no longer contains its approved definition bindings.')
        self.coverage={**{key:value for key,value in self.coverage.items() if value['step']!=step},**current}
        return result

    def require_coverage(self):
        if self.approved_coverage is not None and self.approved_coverage!=self.coverage:
            raise Refused('FORM_CHANGED','The observed definition bindings no longer cover the approved application.')
        missing=[field['label'] or field['key'] for field in self.definition.get('fields') or []
                 if field['required'] and field['key'] not in self.coverage]
        if missing:
            raise Refused('APPLICATION_SCHEMA_UNOBSERVED','Required definition fields have no observed native controls: '+', '.join(missing))

    def receipt(self):
        return dict(version=1,digest=self.signature,binding=deepcopy(self.binding),
                    definition=deepcopy(self.definition),coverage=deepcopy(self.coverage))

    def compare(self,saved):
        if not isinstance(saved,dict) or saved.get('digest')!=self.signature:
            raise Refused('FORM_CHANGED','The public application definition or its configured resolver changed; rebuild the reviewed fill.')
        if not isinstance(saved.get('coverage'),dict):
            raise Refused('FORM_CHANGED','Rebuild the application with its exact native definition bindings.')
        self.approved_coverage=deepcopy(saved['coverage'])


def require_values(fill):
    """Check only read-back rows from this fill, never old observations or plans."""
    if fill is None:return
    if not isinstance(fill,dict):
        raise Refused('APPLICATION_SCHEMA_RECEIPT','Rebuild the application from its readable fill contract.')
    saved=fill.get('schema')
    if saved is None:return
    if not isinstance(saved,dict) or saved.get('version')!=1:
        raise Refused('APPLICATION_SCHEMA_RECEIPT','Rebuild the fill with its current definition receipt.')
    fields=(saved.get('definition') or {}).get('fields') or []
    required={field['key']:field for field in fields if field['required']}
    for key,definition in required.items():
        rows=[row for row in fill.get('rows',[]) if row.get('schema_key')==key]
        if (len(rows)!=1 or not rows[0].get('verified') or rows[0].get('missing') or
                rows[0].get('schema_binding') is None or
                rows[0]['schema_binding']!=saved.get('coverage',{}).get(key) or
                not str(rows[0].get('value') or '').strip()):
            raise Refused('APPLICATION_SCHEMA_INCOMPLETE','The required definition answer is not verified in this fill: '+(definition['label'] or key))
