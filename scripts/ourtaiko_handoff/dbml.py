"""Render a scoped physical DBML from PostgreSQL catalog metadata (no player data)."""
from collections import defaultdict
import json
from pathlib import Path
import re


def quote(text):
    return "'" + text.replace('\\', '\\\\').replace("'", "\\'").replace('\n', '\\n') + "'"


def render(metadata, project):
    columns, constraints = defaultdict(list), defaultdict(list)
    for row in metadata['columns']:
        columns[row['schema']+'.'+row['name']].append(row)
    for row in metadata['constraints']:
        constraints[row['schema']+'.'+row['name']].append(row)
    lines = [f"Project {project} {{", "  database_type: 'PostgreSQL'", "}", '']
    refs = []
    for table, fields in columns.items():
        lines.append(f'Table {table} {{')
        for field in fields:
            kind = field['type']
            if ' ' in kind or '(' in kind or '[' in kind:
                kind = '"'+kind+'"'
            lines.append('  "'+field['column']+'" '+kind+(' [not null]' if field['not_null'] else ''))
        indices = []
        notes = []
        for constraint in constraints[table]:
            definition = constraint['definition']
            if constraint['kind'] in ('p','u'):
                match = re.search(r'\(([^)]+)\)', definition)
                indices.append('    ('+match[1]+') ['+('pk' if constraint['kind']=='p' else 'unique')+']')
            elif constraint['kind']=='f':
                match = re.search(r'FOREIGN KEY \(([^)]+)\) REFERENCES ([\w.]+)(?:\(([^)]+)\))?', definition)
                if match:
                    names, target, targets = match.groups()
                    if '.' not in target:
                        target = table.split('.')[0]+'.'+target
                    if target in columns:
                        if targets is None:
                            pk = next(c for c in constraints[target] if c['kind']=='p')
                            targets = re.search(r'\(([^)]+)\)',pk['definition'])[1]
                        refs.append(f'Ref: {table}.({names}) > {target}.({targets})')
                    else:
                        notes.append(definition)
            else:
                notes.append(definition)
        if indices:
            lines.extend(['  indexes {', *indices, '  }'])
        if notes:
            lines.append('  Note: '+quote(' | '.join(notes)))
        lines.extend(['}', ''])
    return '\n'.join(lines+refs)+'\n'


if __name__=='__main__':
    import sys
    metadata = json.loads(Path(sys.argv[1]).read_text())
    Path(sys.argv[2]).write_text(render(metadata, sys.argv[3]), encoding='utf-8')
