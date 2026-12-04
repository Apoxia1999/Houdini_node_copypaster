"""Houdini node transport over a plain-text clipboard. No executable text payloads."""
import base64
import hashlib
import json
import os
import tempfile
import zlib

__version__ = "2.4"

PREFIX = 'HOUDINI_PARSEC_NODES_V1:'
MAX_RAW = 32 * 1024 * 1024
MAX_TEXT = 48 * 1024 * 1024


def encode(raw, category, version, license_name="Unknown"):
    if len(raw) > MAX_RAW:
        raise ValueError('La seleccion supera 32 MB. Prueba con menos nodos.')
    envelope = {'category': category, 'version': version,
                'license': license_name, 'size': len(raw), 'sha256': hashlib.sha256(raw).hexdigest(),
                'data': base64.b64encode(zlib.compress(raw, 9)).decode('ascii')}
    return PREFIX + json.dumps(envelope, separators=(',', ':'))


def decode(text):
    text = text.strip()
    if not text.startswith(PREFIX):
        raise ValueError('El portapapeles no contiene nodos de Parsec Nodes. Copia con Copy Nodes en el otro equipo y espera un segundo.')
    if len(text) > MAX_TEXT:
        raise ValueError('El contenido del portapapeles es demasiado grande.')
    try:
        envelope = json.loads(text[len(PREFIX):])
        size = envelope['size']
        if type(size) is not int or not 0 <= size <= MAX_RAW:
            raise ValueError('Tamano no valido.')
        compressed = base64.b64decode(envelope['data'], validate=True)
        stream = zlib.decompressobj()
        raw = stream.decompress(compressed, size + 1)
        if (len(raw) != size or not stream.eof or stream.unused_data
                or hashlib.sha256(raw).hexdigest() != envelope['sha256']):
            raise ValueError('Checksum o longitud incorrectos.')
        if not isinstance(envelope['category'], str):
            raise ValueError('Categoria no valida.')
        return raw, envelope
    except (KeyError, TypeError, ValueError, zlib.error) as exc:
        raise ValueError('Los nodos llegaron incompletos o el formato no es valido. Vuelve a copiar y espera a que Parsec sincronice.') from exc


LICENSES = ('Commercial', 'Indie', 'Education', 'ApprenticeHD', 'Apprentice')
NONCOMMERCIAL = ('Education', 'ApprenticeHD', 'Apprentice')


def _license_gate(envelope):
    """The licence field is written by the sender: a hint, never an authorisation."""
    import hou
    source = envelope.get('license')
    if hou.licenseCategory().name() == 'Apprentice':
        return True
    if isinstance(source, str) and source in LICENSES and source not in NONCOMMERCIAL:
        return True
    declared = source if isinstance(source, str) and source in LICENSES else 'desconocida'
    choice = hou.ui.displayMessage(
        'Licencia de origen declarada: %s. El portapapeles no permite verificar la procedencia.\n\n'
        'El contenido creado en Houdini Apprentice o Education sigue sujeto al EULA de SideFX: '
        'esta herramienta no convierte derechos de licencia.\n\n'
        'Continua solo si conoces el origen de estos nodos.' % declared,
        buttons=('Cancelar', 'Continuar'), default_choice=0, close_choice=0,
        severity=hou.severityType.Warning)
    return choice == 1


def _network(kwargs):
    import hou
    pane = (kwargs or {}).get('pane')
    if isinstance(pane, hou.NetworkEditor):
        return pane
    pane = hou.ui.paneTabUnderCursor()
    if isinstance(pane, hou.NetworkEditor):
        return pane
    panes = [p for p in hou.ui.curDesktop().paneTabs()
             if isinstance(p, hou.NetworkEditor) and p.isCurrentTab()]
    if len(panes) == 1:
        return panes[0]
    raise ValueError('Pon el raton sobre la red de destino y ejecuta la herramienta con su atajo. Hay varias redes abiertas.')


# Reconstruction mode: only node descriptions, never native Houdini archives.
REBUILD_PREFIX = 'HOUDINI_PARSEC_REBUILD_V1:'
FORMATS = ('rebuild-json-v1', 'rebuild-json-v2', 'rebuild-json-v3')


def _standard_type(node_type):
    import hou
    definition = node_type.definition()
    if definition is None:
        return True
    library = os.path.realpath(definition.libraryFilePath())
    installation = os.path.realpath(hou.getenv('HFS'))
    try:
        return os.path.commonpath([library, installation]) == installation
    except ValueError:
        return False


def _hscript_path(path):
    # Temporary Windows paths are converted to forward slashes for HScript.
    return '"' + str(path).replace('\\', '/').replace('"', '\\"').replace('$', '\\$') + '"'


# The whole ACHN text must be exactly one node block holding one channel. Line-by-line
# searches are not enough: the reader accepts "name  {" or a brace on the next line, which
# would let a second block write animation onto a node that already exists.
ACHN_SHAPE = (r'ACHN \d+\n(?:[a-z]+ = [^\n{}]*\n)*'
              r'(/[^\s{}]+) \{\n'
              r'[ \t]*channel ([^\s{}]+) \{\n'
              r'(?:[ \t]*[a-z]+ = [^\n{}]*\n)*'
              r'(?:[ \t]*segment \{(?: options = \{[^{}\n]*\})?[^{}]*\}\n)+'
              r'[ \t]*\}\n[ \t]*\}\n?')


def _channel_shape(text):
    import re
    return re.fullmatch(ACHN_SHAPE, text) if isinstance(text, str) else None


def _describe_channel(parm):
    """ACHN stores exact channel segments, including automatic tangent defaults."""
    import hou
    with tempfile.TemporaryDirectory(prefix='houdini_parsec_channels_') as folder:
        path = os.path.join(folder, 'curve.chn')
        output, error = hou.hscript('chwrite %s %s' % (_hscript_path(parm.path()), _hscript_path(path)))
        if error.strip() or not os.path.exists(path):
            raise ValueError('No se pudo exportar la animacion de %s: %s' % (parm.path(), error))
        with open(path, encoding='utf-8') as handle:
            text = handle.read()
    # Text the receiver would refuse (e.g. braces inside an expression) is not sent:
    # the keys still travel through their public fields.
    return text if _channel_shape(text) else None


def _restore_channel(parm, text):
    import hou
    # Accept exactly one channel and one node; rewrite the only destination.
    # This prevents an archive from writing animation onto pre-existing nodes.
    match = _channel_shape(text)
    if match is None or match.group(2) != parm.name():
        raise ValueError('Formato de canal no valido para %s.' % parm.name())
    text = text[:match.start(1)] + parm.node().path() + text[match.end(1):]
    with tempfile.TemporaryDirectory(prefix='houdini_parsec_channels_') as folder:
        path = os.path.join(folder, 'curve.chn')
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(text)
        output, error = hou.hscript('chread -n %s' % _hscript_path(path))
        if error.strip():
            raise ValueError('No se pudo restaurar la animacion de %s: %s' % (parm.path(), error))


def _describe_key(key):
    """Store the key's data, including unset/tied and automatic tangent states."""
    import hou
    record = {'kind': 'string' if isinstance(key, hou.StringKeyframe) else 'numeric',
              'time': key.time()}
    if key.isExpressionSet():
        record['expression'] = key.expression()
        if key.isExpressionLanguageSet():
            record['language'] = key.expressionLanguage().name()
    if record['kind'] == 'numeric':
        for field in ('value', 'slope', 'accel'):
            title = field[0].upper() + field[1:]
            record['is' + title + 'Set'] = getattr(key, 'is' + title + 'Set')()
            if not record['is' + title + 'Set']:
                continue
            for getter in (field, 'in' + title):
                try:
                    record[getter] = getattr(key, getter)()
                except hou.KeyframeValueNotSet:
                    pass
        for field in ('isValueTied', 'isSlopeTied', 'isAccelTied',
                      'isValueUsed', 'isSlopeUsed', 'isAccelUsed',
                      'isSlopeAuto', 'isInSlopeAuto', 'isAccelInterpretedAsRatio'):
            record[field] = getattr(key, field)()
    return record


def _restore_key(record, allowed=frozenset()):
    import hou
    if record['kind'] not in ('numeric', 'string'):
        raise ValueError('Tipo de clave no compatible.')
    key = hou.StringKeyframe() if record['kind'] == 'string' else hou.Keyframe()
    key.setTime(record['time'])
    if record['kind'] == 'numeric':
        for field in ('value', 'inValue', 'slope', 'inSlope', 'accel', 'inAccel'):
            if field in record:
                getattr(key, 'set' + field[0].upper() + field[1:])(record[field])
        if not record['isAccelInterpretedAsRatio']:
            key.interpretAccelAsRatio(False)
        if record['isSlopeAuto']:
            key.setSlopeAuto(True)
        if record['isInSlopeAuto']:
            key.setInSlopeAuto(True)
    if 'expression' in record:
        if _unsafe_expression(record['expression'], record.get('language', 'Hscript'), allowed):
            raise ValueError('Expresion Python o de sistema no permitida.')
        language = _enum('exprLanguage', record['language']) if 'language' in record else None
        key.setExpression(record['expression'], language=language)
    if record['kind'] == 'numeric':
        for field in ('Value', 'Slope', 'Accel'):
            if not record['is' + field + 'Used']:
                getattr(key, 'use' + field)(False)
    return key


def _describe_parm(parm):
    import hou
    kind = parm.parmTemplate().type()
    if parm.isMultiParmInstance():
        parent = parm.parentMultiParm()
        if parent is not None and parent.parmTemplate().type() == hou.parmTemplateType.Ramp:
            return None  # the ramp's points travel inside the ramp record
    # Buttons and labels hold no value; a FolderSet only remembers which tab is open.
    if kind in (hou.parmTemplateType.Button, hou.parmTemplateType.Label,
                hou.parmTemplateType.Separator, hou.parmTemplateType.FolderSet):
        return None
    record = {'name': parm.name(), 'locked': parm.isLocked()}
    keys = parm.keyframes()
    if keys:
        record['keyframes'] = [_describe_key(key) for key in keys]
        # chwrite only exports float and integer channels; menus and toggles travel as keys.
        if (kind in (hou.parmTemplateType.Float, hou.parmTemplateType.Int)
                and all(isinstance(key, hou.Keyframe) for key in keys)):
            try:
                channel = _describe_channel(parm)
            except ValueError:
                channel = None  # the keys below still carry the animation
            if channel is not None:
                record['channel_text'] = channel
        record['extrapolation'] = [parm.keyframeExtrapolation(before).name()
                                   for before in (True, False)]
        return record
    if kind == hou.parmTemplateType.Ramp:
        ramp = parm.evalAsRamp()
        record['ramp'] = {'basis': [b.name() for b in ramp.basis()],
                          'keys': ramp.keys(), 'values': ramp.values()}
    elif kind == hou.parmTemplateType.String:
        record['value'] = parm.unexpandedString()
    elif kind in (hou.parmTemplateType.Int, hou.parmTemplateType.Float,
                  hou.parmTemplateType.Toggle, hou.parmTemplateType.Menu,
                  hou.parmTemplateType.Folder):
        record['value'] = parm.eval()
    elif parm.isAtDefault():
        return None
    elif (kind == hou.parmTemplateType.Data
          and parm.parmTemplate().dataParmType() == hou.dataParmType.KeyValueDictionary):
        record['dict'] = dict(parm.evalAsJSONMap())  # plain text pairs, never evaluated
    else:
        raise ValueError('datos incrustados (pinceles, pintura, geometria guardada) que no se transportan')
    return record


MAX_DEPTH = 16


def _own_contents(node):
    """True when the network inside the node is the user's, not its type definition's."""
    return bool(node.children()) and (node.type().definition() is None
                                      or not node.matchesCurrentDefinition())


def _editable_paths(node_type):
    """Networks a locked HDA lets the user edit (its EditableNodes section): the inside of a
    Solver SOP (d/s), the force networks of Pyro, FLIP, Vellum and RBD solvers, SOP Create...
    Read from this machine's definition. A path inside another editable path travels with it."""
    definition = node_type.definition()
    if definition is None or 'EditableNodes' not in definition.sections():
        return ()
    paths = definition.sections()['EditableNodes'].contents().split()
    return ('*',) if '*' in paths else tuple(sorted(set(paths), key=len))


def _editable_target(node, path):
    return node if path == '*' else node.node(path)


def _locked_hda(node):
    return node is not None and node.type().definition() is not None and node.matchesCurrentDefinition()


def _editable_networks(node):
    """The editable paths of this node whose contents are copied: an outer editable network
    already carries everything inside it, unless it is itself a locked HDA (Bake Preprocess
    declares paths inside one); then only its own declared paths are editable."""
    kept = []
    for path in _editable_paths(node.type()):
        if any(path.startswith(outer + '/') for outer in kept):
            continue
        if _locked_hda(_editable_target(node, path)) and path != '*':
            continue  # not editable inside; deeper declared paths are
        kept.append(path)
    return kept


def _skip_reason(node):
    if not _standard_type(node.type()):
        return 'HDA externo; solo se copian nodos incluidos con Houdini'
    if hasattr(node, 'isHardLocked') and node.isHardLocked():
        return 'geometria bloqueada (lock), no se copia'
    return None


def _describe_nodes(nodes, issues, prefix='', depth=0):
    """Records for sibling nodes; the networks inside them are described recursively."""
    import hou
    kept = []
    for node in nodes:
        reason = _skip_reason(node)
        if reason:
            issues.append('%s%s: %s' % (prefix, node.name(), reason))
        else:
            kept.append(node)
    index = {n: i for i, n in enumerate(kept)}
    records = []
    for node in kept:
        label = prefix + node.name()
        record = {'name': node.name(), 'type': node.type().name(),
                  'position': list(node.position()), 'color': list(node.color().rgb()),
                  'comment': node.comment(), 'parms': [], 'flags': {}}
        if node.spareParms():
            try:
                record['templates'] = node.parmTemplateGroup().asDialogScript()
            except Exception as exc:
                issues.append('%s: parametros personalizados (%s)' % (label, _short(exc)))
        for parm in node.parms():
            try:
                data = _describe_parm(parm)
            except Exception as exc:
                issues.append('%s.%s: %s' % (label, parm.name(), _short(exc)))
                continue
            if data is not None:
                record['parms'].append(data)
        for getter in FLAG_SETTERS:
            if hasattr(node, getter):
                try:
                    record['flags'][getter] = getattr(node, getter)()
                except Exception:
                    pass  # some contexts expose a flag getter that does not apply to them
        record['inputs'], indirect = [], []
        for c in node.inputConnections():
            item = c.inputItem()
            if isinstance(item, hou.SubnetIndirectInput):
                indirect.append([c.inputIndex(), list(node.parent().indirectInputs()).index(item)])
            elif c.inputNode() in index:
                record['inputs'].append([c.inputIndex(), index[c.inputNode()], c.outputIndex()])
        if indirect:
            record['indirect'] = indirect
        if _own_contents(node):
            if depth >= MAX_DEPTH:
                issues.append('%s: red demasiado profunda, su contenido no se copia' % label)
            else:
                record['children'] = _describe_nodes(node.children(), issues, label + '/', depth + 1)
        elif node.type().definition() is not None:
            # A locked HDA keeps matching its definition while the user edits its editable
            # networks, so those travel on their own.
            editable = []
            for path in _editable_networks(node):
                target = _editable_target(node, path)
                if target is None or target.childTypeCategory() is None:
                    continue
                if depth >= MAX_DEPTH:
                    issues.append('%s/%s: red demasiado profunda, su contenido no se copia' % (label, path))
                    continue
                editable.append({'path': path, 'category': target.childTypeCategory().name(),
                                 'nodes': _describe_nodes(target.children(), issues,
                                                          '%s/%s/' % (label, path), depth + 1)})
            if editable:
                record['editable'] = editable
        records.append(record)
    return records


def _format_level(records):
    """3: editable HDA networks somewhere; 2: networks inside nodes; 1: flat."""
    level = 1
    for r in records:
        if 'editable' in r:
            return 3
        if 'children' in r or 'indirect' in r:
            level = 2
        if 'children' in r:
            level = max(level, _format_level(r['children']))
            if level == 3:
                return 3
    return level


def copy_rebuild(kwargs=None):
    import hou
    nodes = tuple(hou.selectedNodes())
    if not nodes:
        raise ValueError('Selecciona los nodos que quieres copiar.')
    parent = nodes[0].parent()
    if any(n.parent() != parent for n in nodes):
        raise ValueError('Selecciona nodos de una sola red.')
    # Whatever this mode cannot describe is left out and reported; the rest is still copied.
    issues = []
    records = _describe_nodes(nodes, issues)
    if not records:
        raise ValueError('No se pudo copiar ningun nodo:\n\n' + '\n'.join('- ' + i for i in issues[:20]))
    # Each version refuses newer formats instead of pasting their networks empty:
    # v2 adds networks inside nodes (2.3), v3 the editable networks of locked HDAs (2.4).
    fmt = 'rebuild-json-v%d' % _format_level(records)
    raw = json.dumps({'format': fmt, 'fps': hou.fps(), 'nodes': records}, ensure_ascii=False).encode('utf-8')
    text = encode(raw, parent.childTypeCategory().name(), hou.applicationVersionString(), hou.licenseCategory().name())
    text = REBUILD_PREFIX + text[len(PREFIX):]
    hou.ui.copyTextToClipboard(text)
    _report('copiados', len(records), len(nodes), issues, ' (%d caracteres)' % len(text))
    return text


# Payload review: pasted text is untrusted. Code-bearing content is refused or confirmed.
DENIED_TYPES = ('python', 'pythonsnippet', 'pythonscript', 'shell', 'genericgenerator', 'sendcommand')
UNSAFE_CALL = r'\b(system|execute|run|pythonexpr[fsu]?)\s*\('
CODE_PARM = r'(script|command|callback|snippet|kernel|code$|(pre|post)(render|frame|write))'


# Names from the payload are only ever looked up through these allowlists.
ENUMS = {'exprLanguage': ('Hscript', 'Python'),
         'parmExtrapolate': ('Default', 'Hold', 'Cycle', 'Extend', 'Slope', 'CycleOffset', 'Oscillate'),
         'rampBasis': ('Linear', 'Constant', 'CatmullRom', 'MonotoneCubic', 'Bezier', 'BSpline', 'Hermite')}
FLAG_SETTERS = {'isBypassed': 'bypass', 'isDisplayFlagSet': 'setDisplayFlag',
                'isRenderFlagSet': 'setRenderFlag', 'isTemplateFlagSet': 'setTemplateFlag'}


def _enum(kind, name):
    import hou
    if not isinstance(name, str) or name not in ENUMS[kind]:
        raise ValueError('Valor no valido para %s.' % kind)
    return getattr(getattr(hou, kind), name)


def _templates(entries):
    import hou
    for template in entries:
        yield template
        if isinstance(template, hou.FolderParmTemplate):
            for child in _templates(template.parmTemplates()):
                yield child


def _unsafe_expression(text, language='Hscript', allowed=frozenset()):
    """Only HScript expressions that cannot start a process or run Python are accepted,
    plus the exact default expressions the destination's own node type ships with."""
    import re
    if isinstance(text, str) and (text, language) in allowed:
        return False
    return language != 'Hscript' or not isinstance(text, str) or re.search(UNSAFE_CALL, text) is not None


def _default_expressions(template):
    if not hasattr(template, 'defaultExpression'):
        return ()
    expressions, languages = template.defaultExpression(), template.defaultExpressionLanguage()
    if isinstance(expressions, str):
        expressions, languages = (expressions,), (languages,)
    return tuple((e, l.name()) for e, l in zip(expressions, languages) if e)


def _type_defaults(group):
    """Default expressions of a parameter interface taken from this machine, never the clipboard.
    SideFX's own nodes use Python ones on internal parameters (ui_foldername, hasinput...)."""
    if group is None:
        return frozenset()
    return frozenset(pair for t in _templates(group.entries()) for pair in _default_expressions(t))


def _unsafe_string(text):
    import re
    return isinstance(text, str) and '`' in text and re.search(UNSAFE_CALL, text) is not None


def _template_unsafe(template, known):
    """True when a spare parameter carries a script the destination definition does not."""
    import hou
    allowed = known.tags() if known is not None else {}
    unsafe = template.scriptCallback() != (known.scriptCallback() if known is not None else '')
    unsafe = unsafe or any(key.startswith('script_') and allowed.get(key) != value
                           for key, value in template.tags().items())
    if hasattr(template, 'itemGeneratorScript') and template.itemGeneratorScript():
        unsafe = True
    if any(_unsafe_expression(e, l) for e, l in _default_expressions(template)):
        unsafe = True
    if isinstance(template, hou.StringParmTemplate) and any(_unsafe_string(v) for v in template.defaultValue()):
        unsafe = True
    return unsafe


def _same_scripts(mine, theirs):
    """Every script-bearing field of a template is identical."""
    import hou
    def scripts(t):
        return (t.type(), t.scriptCallback(), t.scriptCallbackLanguage(),
                sorted((k, v) for k, v in t.tags().items() if k.startswith('script_')),
                t.itemGeneratorScript() if hasattr(t, 'itemGeneratorScript') else None,
                _default_expressions(t),
                t.defaultValue() if isinstance(t, hou.StringParmTemplate) else None)
    return scripts(mine) == scripts(theirs)


def _review_templates(node_type, text):
    """Spare parameters only: built-in templates always come from the destination type.
    Returns the group and the names of templates carrying scripts. Those are kept only when
    the destination's own node creation produces the very same template (see _trust_spare)."""
    import hou
    if not isinstance(text, str):
        raise TypeError('templates')
    original = node_type.parmTemplateGroup()
    group = hou.ParmTemplateGroup()
    group.setToDialogScript(text)
    suspicious = []
    for template in tuple(_templates(group.entries())):
        known = original.find(template.name())
        folder = isinstance(template, hou.FolderParmTemplate)
        if known is not None and not folder:
            group.replace(template.name(), known)
            continue
        if _template_unsafe(template, known):
            suspicious.append(template.name())
    return group, suspicious


def _trust_spare(node, group, suspicious, label, issues):
    """node was created with the destination's own init scripts. A template with a script is
    kept only when that local creation produced an identical one; otherwise it is dropped."""
    mine = node.parmTemplateGroup()
    for name in suspicious:
        theirs, local = group.find(name), mine.find(name)
        if theirs is None:
            continue
        if local is not None and _same_scripts(local, theirs):
            group.replace(name, local)
        else:
            group.remove(name)
            issues.append('%s: parametro personalizado %s con script, omitido' % (label, name))
    return group


def _short(exc):
    """One readable line from any exception, for the report."""
    text = exc.instanceMessage() if hasattr(exc, 'instanceMessage') else str(exc)
    text = ' '.join((text or str(exc) or exc.__class__.__name__).split())
    return text[:160]


def _check_record(record, total):
    """Shape of one node record. Raises ValueError with a short reason."""
    if not isinstance(record, dict):
        raise ValueError('formato no valido')
    for key, kind in (('name', str), ('type', str), ('comment', str),
                      ('parms', list), ('flags', dict), ('inputs', list)):
        if not isinstance(record.get(key), kind):
            raise ValueError('formato no valido (%s)' % key)
    for key, size in (('position', 2), ('color', 3)):
        value = record.get(key)
        if not (isinstance(value, list) and len(value) == size
                and all(type(v) in (int, float) for v in value)):
            raise ValueError('formato no valido (%s)' % key)
    for link in record['inputs']:
        if not (isinstance(link, list) and len(link) == 3
                and all(type(v) is int and v >= 0 for v in link) and link[1] < total):
            raise ValueError('formato no valido (inputs)')


class LocalCheck(ValueError):
    """The parameter is kept only if this machine's own node creation gives it the very same
    expression (Karma, LOP cameras and Mantra set Python expressions from their init scripts)."""


def _matches_local(parm, p):
    if parm is None:
        return False
    if 'keyframes' not in p:
        return not parm.keyframes() and isinstance(p.get('value'), str) and parm.unexpandedString() == p['value']
    def pairs(keys):
        return [(k.expression(), k.expressionLanguage().name()) for k in keys if k.isExpressionSet()]
    wanted = [(k['expression'], k.get('language', 'Hscript')) for k in p.get('keyframes', ()) if 'expression' in k]
    return bool(wanted) and pairs(parm.keyframes()) == wanted


def _find_template(group, name):
    """Template of a parameter, also for multiparm instances (snippet1 -> snippet#)."""
    import re
    template = group.find(name)
    for pattern in (r'(\d+)$', r'\d+'):
        if template is None:
            template = group.find(re.sub(pattern, '#', name))
    return template


def _check_parm(p, original, spare, allowed=frozenset()):
    """Raises ValueError(reason) when the parameter must be left out.
    Returns True when its value is code the user should confirm."""
    import re
    if not isinstance(p, dict) or not isinstance(p.get('name'), str) or type(p.get('locked')) is not bool:
        raise ValueError('formato no valido')
    keys = p.get('keyframes', [])
    if not isinstance(keys, list) or not all(isinstance(key, dict) for key in keys):
        raise ValueError('formato no valido (keyframes)')
    for key in keys:
        if 'language' in key:
            _enum('exprLanguage', key['language'])
    for name in p.get('extrapolation', ()):
        _enum('parmExtrapolate', name)
    for name in p['ramp']['basis'] if 'ramp' in p else ():
        _enum('rampBasis', name)
    if 'expression' in p:
        _enum('exprLanguage', p.get('language'))
    if 'dict' in p and not (isinstance(p['dict'], dict) and all(
            isinstance(k, str) and isinstance(v, str) for k, v in p['dict'].items())):
        raise ValueError('formato no valido (dict)')
    unsafe = 'expression' in p and _unsafe_expression(p['expression'], p.get('language'), allowed)
    risky_value = False
    value = p.get('value')
    if _unsafe_string(value):
        template = original.find(p['name'])
        if not (template is not None and hasattr(template, 'defaultValue') and value in template.defaultValue()):
            risky_value = True  # kept only if this machine's own creation sets the same text
    risky_keys = any('expression' in key and _unsafe_expression(key['expression'], key.get('language', 'Hscript'), allowed)
                     for key in keys)
    channel = p.get('channel_text')
    if channel is not None and (_channel_shape(channel) is None or re.search(UNSAFE_CALL, channel) or
                                re.search(r'language\s*=\s*(?!\s|hscript\b)', channel, re.IGNORECASE)):
        python_only = (_channel_shape(channel) is not None and not re.search(UNSAFE_CALL, channel)
                       and any(key.get('language') == 'Python' for key in keys))
        shipped = [key for key in keys if (key.get('expression'), key.get('language')) in allowed]
        if not unsafe and python_only and (risky_keys or len(shipped) == len(keys)):
            del p['channel_text']  # Python keys travel on their own and are checked like any key
        else:
            unsafe = True
    if unsafe:
        raise ValueError('expresion Python o de sistema, no se admite')
    if risky_keys or risky_value:
        raise LocalCheck('expresion Python o de sistema, no se admite')
    if isinstance(value, str) and value:
        template = _find_template(original, p['name'])
        if template is None and spare is not None:
            template = _find_template(spare, p['name'])
        tags = template.tags() if template is not None else {}
        if template is not None and hasattr(template, 'defaultValue') and value in template.defaultValue():
            return False  # the destination's own default, not code from the clipboard
        return bool('editor' in tags or 'editorlang' in tags or re.search(CODE_PARM, p['name']))
    return False


def _denied_type(node_type, original):
    """Node types that run code, shell commands or external processes are never created."""
    name = node_type.nameComponents()[2].lower()
    if node_type.category().name() == 'Top':
        return 'nodo TOP: lanzan procesos externos, no se admiten'
    if name in DENIED_TYPES or 'python' in name:
        return 'tipo de nodo que ejecuta codigo, no se admite'
    if any(t.tags().get('editorlang', '').lower() == 'python' for t in _templates(original.entries())):
        return 'tipo de nodo que ejecuta codigo, no se admite'
    return None


def _review(records, category, prefix='', depth=0):
    """Check every record before the scene is touched. Whatever is unsafe, unknown on this
    machine or malformed is left out and reported; the rest is still pasted.
    Returns (plan, skipped, flagged): plan maps record index -> (spare group or None,
    suspicious spare names, parms, parms to verify locally, indirect inputs, child plan or None,
    editable networks). Networks inside nodes are reviewed the same way."""
    import hou
    plan, skipped, flagged = {}, [], []
    for number, record in enumerate(records):
        try:
            _check_record(record, len(records))
        except ValueError as exc:
            skipped.append('%sNodo %d: %s' % (prefix, number + 1, exc))
            continue
        label = '%s%s (%s)' % (prefix, record['name'], record['type'])
        node_type = category.nodeTypes().get(record['type'])
        if node_type is None or not _standard_type(node_type):
            skipped.append(label + ': el tipo no existe en este Houdini o es un HDA externo')
            continue
        original = node_type.parmTemplateGroup()
        reason = _denied_type(node_type, original)
        if reason:
            skipped.append('%s: %s' % (label, reason))
            continue
        spare, suspicious = None, []
        if record.get('templates'):
            try:
                spare, suspicious = _review_templates(node_type, record['templates'])
            except Exception:
                skipped.append(label + ': parametros personalizados con formato no valido; se pega sin ellos')
        # Provisional: the spare defaults are checked again at build, once only trusted ones remain.
        allowed = _type_defaults(original) | _type_defaults(spare)
        for getter in list(record['flags']):
            if getter not in FLAG_SETTERS or type(record['flags'][getter]) is not bool:
                skipped.append('%s: Valor no valido para flags (%s)' % (label, str(getter)[:40]))
                del record['flags'][getter]
        parms, verify = [], []
        for p in record['parms']:
            where = '%s.%s' % (label, str(p.get('name') if isinstance(p, dict) else '?')[:60])
            try:
                if _check_parm(p, original, spare, allowed):
                    flagged.append(where + ': codigo')
            except LocalCheck:
                verify.append(p)
                continue
            except (AttributeError, KeyError, TypeError, ValueError) as exc:
                skipped.append('%s: %s' % (where, _short(exc)))
                continue
            parms.append(p)
        indirect = record.get('indirect', [])
        if not (isinstance(indirect, list) and all(
                isinstance(link, list) and len(link) == 2 and all(type(v) is int and v >= 0 for v in link)
                for link in indirect)):
            skipped.append(label + ': entradas de la subred con formato no valido')
            indirect = []
        children = None
        if 'children' in record:
            child_category = node_type.childTypeCategory()
            if not isinstance(record['children'], list) or child_category is None:
                skipped.append(label + ': contenido con formato no valido')
            elif depth >= MAX_DEPTH:
                skipped.append(label + ': red demasiado profunda, su contenido no se pega')
            else:
                children, sub_skipped, sub_flagged = _review(
                    record['children'], child_category, prefix + record['name'] + '/', depth + 1)
                skipped.extend(sub_skipped)
                flagged.extend(sub_flagged)
        editable = []
        entries = record.get('editable', [])
        if not isinstance(entries, list):
            skipped.append(label + ': zonas editables con formato no valido')
            entries = []
        allowed_paths = _editable_paths(node_type) if entries else ()
        for entry in entries:
            if not (isinstance(entry, dict) and isinstance(entry.get('path'), str)
                    and isinstance(entry.get('category'), str) and isinstance(entry.get('nodes'), list)):
                skipped.append(label + ': zona editable con formato no valido')
                continue
            where = '%s%s/%s' % (prefix, record['name'], entry['path'][:80])
            # Only networks this machine's definition declares editable are ever written to.
            if entry['path'] not in allowed_paths:
                skipped.append(where + ': no es una zona editable de este tipo en este Houdini')
                continue
            sub_category = hou.nodeTypeCategories().get(entry['category'])
            if sub_category is None:
                skipped.append(where + ': tipo de red desconocido')
            elif depth >= MAX_DEPTH:
                skipped.append(where + ': red demasiado profunda, su contenido no se pega')
            else:
                sub_plan, sub_skipped, sub_flagged = _review(entry['nodes'], sub_category, where + '/', depth + 1)
                skipped.extend(sub_skipped)
                flagged.extend(sub_flagged)
                editable.append((entry['path'], sub_category, entry['nodes'], sub_plan))
        plan[number] = (spare, suspicious, parms, verify, indirect, children, editable)
    return plan, skipped, flagged


def _report(verb, done, total, issues, note=''):
    """Status line always; a warning listing what was left out when anything was."""
    import hou
    message = 'Parsec Nodes v%s: %s %d de %d nodos.%s' % (__version__, verb, done, total, note)
    if not issues:
        hou.ui.setStatusMessage(message)
        return
    message += ' %d elementos omitidos.' % len(issues)
    hou.ui.setStatusMessage(message, severity=hou.severityType.Warning)
    shown = '\n'.join('- ' + issue for issue in issues[:15])
    if len(issues) > 15:
        shown += '\n... y %d mas (ver detalles)' % (len(issues) - 15)
    hou.ui.displayMessage(
        '%s\n\nNo se pudo %s lo siguiente; el resto si:\n\n%s'
        % (message, 'copiar' if verb == 'copiados' else 'pegar', shown),
        buttons=('OK',), severity=hou.severityType.Warning,
        details='\n'.join(issues), details_expanded=False)


def _confirm_review(flagged):
    """One dialog before anything is created. Cancel is the default."""
    import hou
    if not flagged:
        return True
    choice = hou.ui.displayMessage(
        'El portapapeles trae %d elementos con codigo o parametros personalizados.\n'
        'Pega solo si conoces su origen.\n\n%s' % (len(flagged), '\n'.join(flagged[:20])),
        buttons=('Cancelar', 'Pegar'), default_choice=0, close_choice=0,
        severity=hou.severityType.Warning)
    return choice == 1


def paste_rebuild(kwargs=None):
    import hou
    text = hou.ui.getTextFromClipboard().strip()
    if not text.startswith(REBUILD_PREFIX):
        raise ValueError('Copia de nuevo con Copy Nodes de la version de reconstruccion. Este boton no importa archivos nativos ni el portapapeles anterior.')
    raw, envelope = decode(PREFIX + text[len(REBUILD_PREFIX):])
    data = json.loads(raw.decode('utf-8'))
    if data.get('format') not in FORMATS or not isinstance(data.get('nodes'), list):
        raise ValueError('Formato de reconstruccion no valido. Si el otro equipo tiene una version mas nueva, actualiza este.')
    records = data['nodes']
    pane = _network(kwargs)
    parent = pane.pwd()
    category = parent.childTypeCategory()
    if category is None or category.name() != envelope['category']:
        raise ValueError('Abre una red de tipo %s.' % envelope['category'])
    if not _license_gate(envelope):
        return ()
    plan, issues, flagged = _review(records, category)
    if not plan:
        raise ValueError('No se pudo pegar ningun nodo:\n\n' + '\n'.join('- ' + i for i in issues[:20]))
    if not _confirm_review(flagged):
        return ()
    created = {}
    with hou.undos.group('Rebuild Parsec Nodes'):
        try:
            created = _build(parent, records, plan, issues)
            nodes = tuple(created.values())
            if nodes:
                center = sum((n.position() for n in nodes), hou.Vector2(0, 0)) / len(nodes)
                offset = pane.visibleBounds().center() - center
                for node in nodes:
                    node.move(offset)
                for selected in parent.selectedItems():
                    selected.setSelected(False)
                for node in nodes:
                    node.setSelected(True)
        except Exception:
            if created:
                parent.deleteItems(tuple(created.values()))
            raise
    if not nodes:
        raise ValueError('No se pudo pegar ningun nodo:\n\n' + '\n'.join('- ' + i for i in issues[:20]))
    note = ''
    if data.get('fps', hou.fps()) != hou.fps():
        note = ' FPS distintos: se conservan los tiempos en segundos; no se cambia el FPS del destino.'
    _report('pegados', len(nodes), len(records), issues, note)
    return nodes


def _build(parent, records, plan, issues, prefix='', reuse=None):
    """Create the reviewed records inside parent. Every failure is reported and skipped.
    reuse maps names to nodes this machine created inside a freshly pasted node (its type's
    own contents); a record with the same name and type is applied to that node instead."""
    import hou
    created, protected_nodes = {}, set()
    for number, (spare, suspicious, parms, verify, indirect, children, editable) in plan.items():
        record = records[number]
        label = '%s%s (%s)' % (prefix, record['name'], record['type'])
        node = (reuse or {}).pop(record['name'], None)
        protected = False
        if node is not None and node.type().name() != record['type']:
            reuse[record['name']] = node
            node = None
        if node is not None:
            protected = True  # made by its parent on this machine: it may refuse edits
            for index in range(len(node.inputs())):
                try:
                    node.setInput(index, None)  # wires come from the record only
                except hou.PermissionError:
                    break
        if node is None:
            try:
                # Init scripts are this machine's own files; they run only when needed to verify
                # scripts (cameras, Karma and ROPs add spare parameters and expressions that way).
                node = parent.createNode(record['type'], node_name=record['name'],
                                         run_init_scripts=bool(suspicious or verify or children is not None),
                                         load_contents=True,
                                         exact_type_name=True)
            except Exception as exc:
                issues.append('%s: no se pudo crear (%s)' % (label, _short(exc)))
                continue
            if 'children' not in record and (suspicious or verify) and _own_contents(node):
                node.deleteItems(node.children())  # the source had nothing inside
        created[number] = node
        for p in verify:
            if not _matches_local(node.parm(p['name']), p):
                issues.append('%s.%s: expresion Python o de sistema, no se admite' % (label, p['name']))
        if spare is not None:
            try:
                if suspicious:
                    spare = _trust_spare(node, spare, suspicious, label, issues)
                node.setParmTemplateGroup(spare)
            except Exception as exc:
                issues.append('%s: parametros personalizados no aplicados (%s)' % (label, _short(exc)))
        allowed = _type_defaults(node.parmTemplateGroup())
        # The network inside comes first: VOP networks generate parameters on their parent.
        if children is not None:
            try:
                if node.type().definition() is not None and node.matchesCurrentDefinition():
                    node.allowEditingOfContents()
                local = {child.name(): child for child in node.children()}
                _delete([item for item in node.allItems() if item not in local.values()
                         and not isinstance(item, hou.SubnetIndirectInput)])
            except Exception as exc:
                issues.append('%s: no se pudo preparar su contenido (%s)' % (label, _short(exc)))
            else:
                _build(node, record['children'], children, issues, prefix + record['name'] + '/', local)
                _delete(local.values())  # what the source no longer had inside
        for path, sub_category, sub_records, sub_plan in editable:
            where = '%s%s/%s' % (prefix, record['name'], path)
            target = _editable_target(node, path)
            if target is None or target.childTypeCategory() != sub_category:
                issues.append(where + ': zona editable no encontrada en este Houdini')
                continue
            try:
                local = {child.name(): child for child in target.children()}
                _delete([item for item in target.allItems() if item not in local.values()
                         and not isinstance(item, hou.SubnetIndirectInput)])
            except Exception as exc:
                issues.append('%s: no se pudo preparar su contenido (%s)' % (where, _short(exc)))
                continue
            _build(target, sub_records, sub_plan, issues, where + '/', local)
            _delete(local.values())
        # Multiparm counts (ramps included) are applied before the generated parameters.
        for p in parms:
            parm = node.parm(p['name'])
            if parm is not None and 'ramp' in p:
                try:
                    _apply_parm(node, p, allowed)
                except Exception:
                    pass  # reported below, when the parameter itself is applied
            elif parm is not None and parm.isMultiParmParent():
                try:
                    parm.set(p.get('value', 0))
                except Exception:
                    pass  # reported below, when the parameter itself is applied
        for p in parms:
            try:
                _apply_parm(node, p, allowed)
            except hou.PermissionError:
                if not protected:
                    issues.append('%s.%s: protegido, no se puede modificar' % (label, p['name']))
            except Exception as exc:
                issues.append('%s.%s: %s' % (label, p['name'], _short(exc)))
        if protected:
            protected_nodes.add(number)
        try:
            node.setPosition(record['position'])
            if node.color() != hou.Color(record['color']):
                node.setColor(hou.Color(record['color']))
            if node.comment() != record['comment']:
                node.setComment(record['comment'])
        except hou.PermissionError:
            pass  # cosmetic only
        except Exception as exc:
            issues.append('%s: posicion, color o comentario (%s)' % (label, _short(exc)))
    # Resolve wires only after all siblings exist (handles name collisions).
    # Wires from a node that was left out are dropped; that node is already reported.
    for number, node in created.items():
        for input_index, source_index, output_index in records[number]['inputs']:
            if source_index not in created:
                continue
            try:
                node.setInput(input_index, created[source_index], output_index)
            except Exception as exc:
                issues.append('%s%s: entrada %d sin conectar (%s)' % (prefix, node.name(), input_index, _short(exc)))
        for input_index, subnet_input in plan[number][4]:
            try:
                node.setInput(input_index, parent.indirectInputs()[subnet_input])
            except Exception as exc:
                issues.append('%s%s: entrada %d de la subred sin conectar (%s)' % (prefix, node.name(), input_index, _short(exc)))
    for number, node in created.items():
        for getter, value in records[number]['flags'].items():
            try:
                if getattr(node, getter)() != value:
                    getattr(node, FLAG_SETTERS[getter])(value)
            except hou.PermissionError:
                if number not in protected_nodes:
                    issues.append('%s%s: flag %s protegido' % (prefix, node.name(), getter))
            except Exception as exc:
                issues.append('%s%s: flag %s (%s)' % (prefix, node.name(), getter, _short(exc)))
    return created


def _delete(items):
    """Delete network items one by one. Houdini raises on mere warnings (a parameter reference
    that breaks) and some items take others with them; only items still there matter."""
    import hou
    for item in tuple(items):
        try:
            item.destroy()
        except hou.ObjectWasDeleted:
            pass
        except hou.OperationFailed:
            pass  # deleted with a warning, or kept by its network: checked by the caller's report


def _apply_parm(node, p, allowed=frozenset()):
    import hou
    parm = node.parm(p['name'])
    if parm is None:
        raise ValueError('no existe en este Houdini (version distinta?)')
    if set(p) <= {'name', 'locked', 'value'} and 'value' in p and not parm.keyframes():
        # Already right (nodes the destination created itself may refuse edits): leave it.
        kind = parm.parmTemplate().type()
        current = parm.unexpandedString() if kind == hou.parmTemplateType.String else parm.eval()
        if current == p['value'] and parm.isLocked() == p['locked']:
            return
    if (p.get('keyframes') and parm.isLocked() == p['locked']
            and [_describe_key(key) for key in parm.keyframes()] == p['keyframes']
            and [parm.keyframeExtrapolation(b).name() for b in (True, False)] == p.get('extrapolation')):
        return
    parm.lock(False)
    parm.deleteAllKeyframes()
    restored = False
    if 'channel_text' in p:
        try:
            _restore_channel(parm, p['channel_text'])
            restored = True
        except ValueError:
            # chread also reports mere warnings (a reference to a node that is not there yet):
            # the curve is in place then. Otherwise the keys below carry the animation.
            restored = bool(parm.keyframes())
            if not restored and 'keyframes' not in p:
                raise
    if restored:
        pass
    elif 'keyframes' in p:
        parm.setKeyframes([_restore_key(key, allowed) for key in p['keyframes']])
        for before, extrapolation in zip((True, False), p['extrapolation']):
            parm.setKeyframeExtrapolation(before, _enum('parmExtrapolate', extrapolation))
    elif 'expression' in p:
        if _unsafe_expression(p['expression'], p.get('language'), allowed):
            raise ValueError('Expresion Python o de sistema no permitida.')
        parm.setExpression(p['expression'], language=_enum('exprLanguage', p.get('language')))
    elif 'dict' in p:
        parm.set(p['dict'])
    elif 'ramp' in p:
        ramp = p['ramp']
        parm.set(hou.Ramp([_enum('rampBasis', b) for b in ramp['basis']], ramp['keys'], ramp['values']))
    else:
        parm.set(p['value'], follow_parm_reference=False)
    parm.lock(p['locked'])


# Shelf entry point. Only the reconstruction mode ships.
def run(action, kwargs=None):
    import hou
    try:
        return {'copy': copy_rebuild, 'paste': paste_rebuild}[action](kwargs)
    except Exception as exc:
        hou.ui.displayMessage('Parsec Nodes v%s - Reconstruccion\n\n' % __version__ + str(exc), severity=hou.severityType.Error)
