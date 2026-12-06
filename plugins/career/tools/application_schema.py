"""Bind public definition metadata to fields observed in one application journey.

Definitions never supply controls, locators, native required flags or options.
Disabling the adapter's schema_resolver disables this optional source policy.
"""
from collections import Counter
from copy import deepcopy
import hashlib
import json
import math
import re

from runtime import Refused

_NO_PREPARATION = object()


def _preparation_data(value, active=None):
    """Reject values the public JSON transport cannot preserve before any read."""
    if value is None or type(value) in (str, bool):return
    if type(value) is int and abs(value)<=9007199254740991:return
    if type(value) is float and math.isfinite(value) and (not value.is_integer() or abs(value)<=9007199254740991):return
    if type(value) is list or type(value) is dict and all(type(key) is str for key in value):
        active=set() if active is None else active
        if id(value) not in active:
            active.add(id(value))
            try:
                for item in value if type(value) is list else value.values():_preparation_data(item,active)
                return
            finally:active.remove(id(value))
    raise Refused('ADAPTER_SCHEMA_PREPARE','Preparation needs finite, losslessly representable JSON data.')


def _prepared_context(value, original, url):
    # Only the original input decides whether the source assigns api_fields.
    assigns_fields=original.get('api_fields') is None and bool(original.get('live'))
    expected_assignments=['api_fields','api_required'] if assigns_fields else ['api_required']
    packet=value.get('prepare')
    if (not isinstance(packet,dict) or set(packet)!={'version','ctx','assigned_keys','api_required_encoding'} or
            type(packet['version']) is not int or packet['version']!=1 or not isinstance(packet['ctx'],dict) or
            packet['api_required_encoding']!='unordered-set' or
            packet['assigned_keys']!=expected_assignments):
        raise Refused('ADAPTER_SCHEMA_RECEIPT','The preparation receipt needs its exact context and assigned keys.')
    try:_preparation_data(packet['ctx'])
    except Refused:raise Refused('ADAPTER_SCHEMA_RECEIPT','The prepared context is not lossless JSON data.') from None
    actual=packet['ctx'];assigned=set(expected_assignments)
    def json_numbers(data):
        number=lambda text:float(text) or 0.0
        return json.loads(json.dumps(data,allow_nan=False),parse_int=number,parse_float=number)
    if (fingerprint(json_numbers({key:item for key,item in actual.items() if key not in assigned}))!=
            fingerprint(json_numbers({key:item for key,item in original.items() if key not in assigned}))):
        raise Refused('ADAPTER_SCHEMA_RECEIPT','Preparation changed unrelated context data.')
    ids=actual.get('api_required')
    provenance=value['evidence'].get('preparation')
    origin=provenance.get('definition_origin') if isinstance(provenance,dict) else None
    if (not isinstance(ids,list) or any(not isinstance(key,str) or not key for key in ids) or
            len(ids)!=len(set(ids)) or origin not in ('caller-supplied','public-fetch','none')):
        raise Refused('ADAPTER_SCHEMA_RECEIPT','Preparation needs explicit required IDs and definition provenance.')
    attempts=value['evidence'].get('attempts')
    if (not isinstance(attempts,list) or len(attempts)>1 or any(not isinstance(attempt,dict) or
            attempt.get('method')!='GET' or not isinstance(attempt.get('url'),str) or not attempt['url'] for attempt in attempts)):
        raise Refused('ADAPTER_SCHEMA_RECEIPT','Preparation needs zero or one explicit public read.')
    available=actual.get('api_fields') is not None
    if assigns_fields:
        if 'api_fields' not in actual or (not url and attempts) or not attempts and available:
            raise Refused('ADAPTER_SCHEMA_RECEIPT','A live schema assignment needs its public-read or absent-reference evidence.')
        expected_origin='public-fetch' if attempts else 'none'
    else:
        if attempts:
            raise Refused('ADAPTER_SCHEMA_RECEIPT','Supplied or non-live schema context must not fetch.')
        expected_origin='caller-supplied' if original.get('api_fields') is not None else 'none'
    if origin!=expected_origin or value['status']!=('available' if available else 'unavailable'):
        raise Refused('ADAPTER_SCHEMA_RECEIPT','Schema availability and provenance differ from preparation context.')
    rows=actual.get('api_fields') if available else []
    if (not isinstance(rows,list) or any(not isinstance(row,dict) or not isinstance(row.get('id'),str) or not row['id'] or
            type(row.get('required')) is not bool or 'label' in row and not isinstance(row['label'],str) or
            'options' in row and (not isinstance(row['options'],list) or any(not isinstance(option,str) for option in row['options'])) or
            row.get('type') is not None and not isinstance(row['type'],str) for row in rows)):
        raise Refused('ADAPTER_SCHEMA_RECEIPT','The prepared context needs normalized API rows.')
    if len({row['id'] for row in rows})!=len(rows) or set(ids)!={row['id'] for row in rows if row['required']}:
        raise Refused('ADAPTER_SCHEMA_RECEIPT','Prepared required IDs differ from its API context.')
    fields=[dict(key=row['id'],label=row.get('label') or row['id'],required=row['required'],options=row.get('options',[]),
                 **({'ats_type':row['type']} if row.get('type') is not None else {})) for row in rows] if available else None
    if value.get('fields')!=fields:
        raise Refused('ADAPTER_SCHEMA_RECEIPT','The normalized definition differs from the prepared API context.')
    result=deepcopy(actual);result['api_required']=set(ids)
    return result


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()


def label(value):
    return re.sub(r'\s+',' ',re.sub(r'\(required\)|\(optional\)|\*',' ',value.replace('\xa0',' ').lower())).strip()


class ApplicationSchema:
    def __init__(self,knowledge,rec,url,*,adapters=None,phase='definition',prepare_context=_NO_PREPARATION):
        from site_adapters import SiteAdapters
        self.resolver=deepcopy(knowledge['schema_resolver'])
        self.policy=self.resolver.get('policy')
        self.phase=phase if self.policy is not None else None
        self.prepared_context=None
        if prepare_context is not _NO_PREPARATION:
            if knowledge.get('site')!='workable' or phase!='prefill' or self.policy is None or type(prepare_context) is not dict:
                raise Refused('ADAPTER_SCHEMA_PREPARE','Explicit preparation is supported only by Workable prefill context.')
            _preparation_data(prepare_context)
        if self.policy is not None:
            if not isinstance(self.policy,dict):
                raise Refused('ADAPTER_SCHEMA_POLICY','The schema policy must be a data object.')
            prefill=self.policy.get('prefill',{}) if isinstance(self.policy,dict) else {}
            if (type(self.policy.get('version')) is not int or self.policy['version']!=1 or not isinstance(prefill,dict) or phase not in ('prefill','definition') or
                    prefill.get('key_source') not in ('id','field_path','native_name') or
                    prefill.get('match') not in ('key-only','key-then-unique-label') or
                    prefill.get('url') not in ('current','record-or-current') or
                    ('fallback' in prefill and prefill['fallback'] != 'record') or
                    prefill.get('unavailable') not in ('native-only','hold') or
                    prefill.get('api_only') not in ('report','unknown') or
                    not isinstance(prefill.get('metadata'),list) or
                    any(item not in ('required','empty-label-hint','empty-option-hints','ats-type-hint') for item in prefill['metadata']) or
                    self.policy.get('definition_fallback') not in ('none','record','resolved-application') or
                    self.policy.get('definition_key_transform') not in (None,dict(op='strip-suffix',suffix='[]'))):
                raise Refused('ADAPTER_SCHEMA_POLICY','The schema policy must declare its native key, phase and advisory metadata contract.')
        self.coverage={}
        self.approved_coverage=None
        data={key:value for key,value in self.resolver.get('input_defaults',{}).items() if value is not None}
        if 'prepare' in data and prepare_context is _NO_PREPARATION:
            raise Refused('ADAPTER_SCHEMA_PREPARE','Pass preparation context explicitly to bind its complete receipt.')
        data['url']=url
        application_url=(rec.get('posting') or {}).get('apply_url') or rec.get('url')
        record_url=rec.get('url') if self.policy is not None else application_url
        if record_url:data['record_url']=record_url
        if self.policy is not None:
            data['phase']=phase
            if phase=='prefill' and self.policy['prefill']['url']=='record-or-current':
                data['url']=rec.get('url') or url
            if phase=='definition' and self.policy['definition_fallback']=='resolved-application' and application_url:
                data['application_url']=application_url
        if prepare_context is not _NO_PREPARATION:
            data['prepare']=dict(version=1,ctx=deepcopy(prepare_context))
        receipt=(adapters or SiteAdapters()).invoke(knowledge['site'],'detail',
            [*self.resolver['arguments'],'--input',json.dumps(data)],company=self.resolver['company'])
        value=receipt.get('result')
        if isinstance(value,dict) and value.get('ok') is True:value=value.get('data')
        if (not isinstance(value,dict) or value.get('status') not in ('available','unavailable','unsupported') or
                not isinstance(value.get('source'),dict) or not isinstance(value.get('evidence'),dict)):
            raise Refused('ADAPTER_SCHEMA_RECEIPT','The schema resolver must distinguish a complete definition from an unavailable or unsupported read.')
        if prepare_context is not _NO_PREPARATION:
            self.prepared_context=_prepared_context(value,prepare_context,data['url'])
        if value['status']=='unavailable' and not (self.phase=='prefill' and self.policy['prefill']['unavailable']=='native-only'):
            raise Refused('APPLICATION_SCHEMA_UNAVAILABLE','The enabled application definition could not be read; inspect its adapter or disable that source policy explicitly.')
        fields=value.get('fields')
        if value['status'] in ('unsupported','unavailable'):
            if fields is not None:raise Refused('ADAPTER_SCHEMA_RECEIPT','Unavailable and unsupported definitions must have fields:null.')
            if value['status']=='unsupported' and self.policy is not None:
                raise Refused('ADAPTER_SCHEMA_POLICY','An enabled source policy cannot waive its definition as unsupported.')
        elif (not isinstance(fields,list) or any(not isinstance(field,dict) or
                set(field)-{'key','label','required','options','ats_type'} or
                not isinstance(field.get('key'),str) or not field['key'] or
                not isinstance(field.get('label'),str) or type(field.get('required')) is not bool or
                not isinstance(field.get('options'),list) or any(not isinstance(option,str) for option in field['options']) or
                'ats_type' in field and not isinstance(field['ats_type'],str) for field in fields) or
                len({field['key'] for field in fields})!=len(fields)):
            raise Refused('ADAPTER_SCHEMA_RECEIPT','Definition fields need unique keys, labels, required booleans and exact string options.')
        if prepare_context is not _NO_PREPARATION and self.prepared_context['api_required']!={field['key'] for field in fields or [] if field['required']}:
            raise Refused('ADAPTER_SCHEMA_RECEIPT','Prepared required IDs differ from the supplied definition.')
        self.definition=deepcopy(value)
        self.binding=dict(posting_id=rec['id'],record_url=record_url,application_url=application_url,
                          adapter=knowledge['site'],resolver=self.resolver) if self.policy else dict(
                          posting_id=rec['id'],record_url=record_url,adapter=knowledge['site'],resolver=self.resolver)
        if prepare_context is not _NO_PREPARATION:
            self.binding['preparation']=fingerprint(dict(url=data['url'],input=data['prepare'],post=value['prepare']))
        self.signature=fingerprint(dict(binding=self.binding,status=value['status'],source=value['source'],fields=fields))

    def _key(self,value):
        if not isinstance(value,str):
            raise Refused('APPLICATION_SCHEMA_FIELDS','Native and definition keys must be observed strings.')
        if self.phase=='definition' and self.policy.get('definition_key_transform') and value.endswith('[]'):
            return value[:-2]
        return value

    def observe(self,page):
        result=deepcopy(page)
        if self.definition['status']!='available':return result
        fields=result.get('fields')
        if not isinstance(fields,list) or any(not isinstance(field,dict) for field in fields):
            raise Refused('APPLICATION_SCHEMA_FIELDS','Observe the native application fields before binding a definition.')
        definitions=self.definition['fields']
        for field in fields:
            for key in ('schema_key','schema_required','schema_binding','schema_advisory'):field.pop(key,None)
        by_key={self._key(field['key']):field for field in definitions}
        if len(by_key)!=len(definitions):
            raise Refused('APPLICATION_SCHEMA_AMBIGUOUS','Definition keys collide after the declared definition transform.')
        api_labels=Counter(label(field['label']) for field in definitions if label(field['label']))
        native_labels=Counter(label(field.get('visible_name') or field.get('name','')) for field in fields)
        chosen={}
        # Actual ids/explicit data keys have precedence over accessible label metadata.
        # An aid or the accessible field name is not a native control name/ATS key.
        native_keys=[]
        for index,field in enumerate(fields):
            raw_keys=[field.get(self.policy['prefill']['key_source'],'')] if self.policy else [field.get(key,'') for key in ('key','id')]
            if self.policy and any(not isinstance(key,str) for key in raw_keys):
                raise Refused('APPLICATION_SCHEMA_FIELDS','Native definition keys must be observed strings.')
            keys={self._key(key) for key in raw_keys if isinstance(key,str) and key}
            native_keys.extend(keys)
            keys.intersection_update(by_key)
            if len(keys)>1:raise Refused('APPLICATION_SCHEMA_AMBIGUOUS','Native field ids refer to different API definitions.')
            if keys:chosen[index]=by_key[next(iter(keys))]
        if self.policy and len(native_keys)!=len(set(native_keys)):
            raise Refused('APPLICATION_SCHEMA_AMBIGUOUS','Native keys collide within the observed step.')
        reserved={definition['key'] for definition in chosen.values()}
        for index,field in enumerate(fields):
            if index in chosen:continue
            if self.phase=='prefill' and self.policy['prefill']['match']=='key-only':continue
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
            if self.policy:
                key_source=self.policy['prefill']['key_source']
                identity.update(key_source=key_source,native_key=field.get(key_source,''))
            if self.approved_coverage is not None and self.approved_coverage.get(definition['key'])!=identity:
                raise Refused('FORM_CHANGED','The approved definition now binds a different native field or step.')
            previous=self.coverage.get(definition['key'])
            if previous is not None and previous!=identity:
                raise Refused('APPLICATION_SCHEMA_AMBIGUOUS','A definition changed its observed native field or step.')
            current[definition['key']]=identity
            field.update(schema_key=definition['key'],schema_binding=deepcopy(identity))
            if self.phase!='prefill' or 'required' in self.policy['prefill']['metadata']:
                field['schema_required']=definition['required']
            if self.policy:
                hints={}
                metadata=self.policy['prefill']['metadata']
                if 'empty-label-hint' in metadata and not (field.get('visible_name') or field.get('name')):hints['label']=definition['label']
                if 'empty-option-hints' in metadata and not field.get('options') and field.get('type') in ('select','radio','multiselect','dropdown','combobox'):hints['options']=deepcopy(definition['options'])
                if 'ats-type-hint' in metadata and 'ats_type' in definition:hints['ats_type']=definition['ats_type']
                if hints:field['schema_advisory']=hints
        if self.approved_coverage is not None:
            expected={key:value for key,value in self.approved_coverage.items() if value['step']==step}
            if current!=expected:
                raise Refused('FORM_CHANGED','The current step no longer contains its approved definition bindings.')
        self.coverage={**{key:value for key,value in self.coverage.items() if value['step']!=step},**current}
        if self.policy:
            result['schema_api_only']=[deepcopy(field) for field in definitions if field['key'] not in self.coverage]
            result['schema_api_only_mode']=self.policy['prefill']['api_only']
        return result

    def rebind(self,readbacks):
        """Apply final definition metadata to readbacks from this journey only.

        Each row has already passed native write/readback verification. This
        supplies no new answer or verification; callers verify the rebound rows
        against the same observed page before keeping them.
        """
        result=[]
        for page,rows,prefix in readbacks:
            observed=self.observe(page)
            fields={(prefix+' / ' if prefix else '')+field['name']:field for field in observed['fields']}
            rebound=deepcopy(rows)
            for row in rebound:
                field=fields.get(row['name'])
                if field is None:raise Refused('FORM_CHANGED','A final definition row lost its current-journey readback.')
                for key in ('schema_key','schema_required','schema_binding','schema_advisory'):
                    row.pop(key,None)
                    if key in field:row[key]=deepcopy(field[key])
            result.append((observed,rebound,prefix))
        self.require_coverage()
        return result

    def require_coverage(self):
        if self.definition['status']=='unavailable':
            raise Refused('APPLICATION_SCHEMA_UNAVAILABLE','Native preparation does not complete an unavailable application definition.')
        if self.approved_coverage is not None and self.approved_coverage!=self.coverage:
            raise Refused('FORM_CHANGED','The observed definition bindings no longer cover the approved application.')
        missing=[field['label'] or field['key'] for field in self.definition.get('fields') or []
                 if field['required'] and field['key'] not in self.coverage]
        if missing:
            raise Refused('APPLICATION_SCHEMA_UNOBSERVED','Required definition fields have no observed native controls: '+', '.join(missing))

    def receipt(self):
        value=dict(version=1,digest=self.signature,binding=deepcopy(self.binding),
                   definition=deepcopy(self.definition),coverage=deepcopy(self.coverage))
        if self.policy:
            value['api_only']=[deepcopy(field) for field in self.definition.get('fields') or [] if field['key'] not in self.coverage]
            value['api_only_mode']=self.policy['prefill']['api_only']
        return value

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
    if (saved.get('definition') or {}).get('status')=='unavailable':
        raise Refused('APPLICATION_SCHEMA_UNAVAILABLE','The prepared native form still needs its public definition.')
    required={field['key']:field for field in fields if field['required']}
    for key,definition in required.items():
        rows=[row for row in fill.get('rows',[]) if row.get('schema_key')==key]
        if (len(rows)!=1 or not rows[0].get('verified') or rows[0].get('missing') or
                rows[0].get('schema_binding') is None or
                rows[0]['schema_binding']!=saved.get('coverage',{}).get(key) or
                not str(rows[0].get('value') or '').strip()):
            raise Refused('APPLICATION_SCHEMA_INCOMPLETE','The required definition answer is not verified in this fill: '+(definition['label'] or key))
