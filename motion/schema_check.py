#!/usr/bin/env python3
"""schema_check.py SCHEMA.json DOC.json [DOC2.json ...]: validate JSON documents against a JSON Schema (stdlib only).

Uses the `jsonschema` package when installed; otherwise a small built-in validator for the subset playthru schemas use:
type (incl. lists, null, integer), required, properties, additionalProperties (bool or schema), items, prefixItems, enum, const,
pattern, minimum, maximum, minItems, maxItems, $ref (local #/...), allOf, anyOf, oneOf. 'format' and 'default' are ignored.
Exit code 1 on any error. Keys starting with '$' in documents (e.g. "$schema") are allowed.
"""
import json, re, sys

TYPES = {'object': dict, 'array': list, 'string': str, 'boolean': bool, 'null': type(None)}


def _is(v, t):
    if t == 'integer': return isinstance(v, int) and not isinstance(v, bool)
    if t == 'number': return isinstance(v, (int, float)) and not isinstance(v, bool)
    return isinstance(v, TYPES[t])


def validate(doc, schema, root=None, path='$'):
    root = root or schema; errs = []
    if '$ref' in schema:
        node = root
        for part in schema['$ref'].lstrip('#/').split('/'):
            if part: node = node[part]
        errs += validate(doc, node, root, path)
    t = schema.get('type')
    if t is not None:
        ts = t if isinstance(t, list) else [t]
        if not any(_is(doc, x) for x in ts): return errs + [f'{path}: expected {t}, got {type(doc).__name__}']
    if 'const' in schema and doc != schema['const']: errs.append(f'{path}: must be {schema["const"]!r}')
    if 'enum' in schema and doc not in schema['enum']: errs.append(f'{path}: {doc!r} not in {schema["enum"]}')
    if isinstance(doc, str) and 'pattern' in schema and not re.search(schema['pattern'], doc): errs.append(f'{path}: {doc!r} !~ {schema["pattern"]}')
    if isinstance(doc, (int, float)) and not isinstance(doc, bool):
        if 'minimum' in schema and doc < schema['minimum']: errs.append(f'{path}: {doc} < {schema["minimum"]}')
        if 'maximum' in schema and doc > schema['maximum']: errs.append(f'{path}: {doc} > {schema["maximum"]}')
    if isinstance(doc, dict):
        for k in schema.get('required', []):
            if k not in doc: errs.append(f'{path}: missing required "{k}"')
        props = schema.get('properties', {}); ap = schema.get('additionalProperties', True)
        for k, v in doc.items():
            if k in props: errs += validate(v, props[k], root, f'{path}.{k}')
            elif k.startswith('$'): continue
            elif ap is False: errs.append(f'{path}: unexpected key "{k}"')
            elif isinstance(ap, dict): errs += validate(v, ap, root, f'{path}.{k}')
    if isinstance(doc, list):
        if 'minItems' in schema and len(doc) < schema['minItems']: errs.append(f'{path}: fewer than {schema["minItems"]} items')
        if 'maxItems' in schema and len(doc) > schema['maxItems']: errs.append(f'{path}: more than {schema["maxItems"]} items')
        pre = schema.get('prefixItems', [])
        for i, v in enumerate(doc):
            if i < len(pre): errs += validate(v, pre[i], root, f'{path}[{i}]')
            elif isinstance(schema.get('items'), dict): errs += validate(v, schema['items'], root, f'{path}[{i}]')
    for s in schema.get('allOf', []): errs += validate(doc, s, root, path)
    if 'anyOf' in schema and not any(not validate(doc, s, root, path) for s in schema['anyOf']): errs.append(f'{path}: matches none of anyOf')
    if 'oneOf' in schema and sum(not validate(doc, s, root, path) for s in schema['oneOf']) != 1: errs.append(f'{path}: must match exactly one of oneOf')
    return errs


def check(schema_path, doc_path):
    schema = json.load(open(schema_path)); doc = json.load(open(doc_path))
    try:
        import jsonschema
        v = jsonschema.Draft202012Validator(schema)
        return [f'{"/".join(map(str, e.path)) or "$"}: {e.message}' for e in v.iter_errors(doc)], 'jsonschema'
    except ImportError:
        return validate(doc, schema), 'builtin'


if __name__ == '__main__':
    if len(sys.argv) < 3: sys.exit(__doc__)
    bad = 0
    for d in sys.argv[2:]:
        errs, how = check(sys.argv[1], d)
        print(('OK  ' if not errs else 'FAIL'), d, f'({how} validator, {len(errs)} errors)')
        for e in errs[:50]: print('   ', e)
        bad += bool(errs)
    sys.exit(1 if bad else 0)
