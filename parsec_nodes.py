"""Houdini node transport over a plain-text clipboard. No executable text payloads."""
import base64
import hashlib
import json
import os
import tempfile
import zlib

__version__ = "2.3"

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


def _restore_key(record):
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
        if _unsafe_expression(record['expression'], record.get('language', 'Hscript')):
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
    if kind in (hou.parmTemplateType.Button, hou.parmTemplateType.Label,
                hou.parmTemplateType.Separator):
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
    else:
        raise ValueError('%s contiene datos especiales incrustados que no admite la reconstruccion.' % parm.path())
    return record


def copy_rebuild(kwargs=None):
    import hou
    nodes = tuple(hou.selectedNodes())
    if not nodes:
        raise ValueError('Selecciona una cadena de nodos estandar.')
    parent = nodes[0].parent()
    if any(n.parent() != parent for n in nodes):
        raise ValueError('Selecciona nodos de una sola red.')
    # Nodes this mode cannot describe are left out and reported; the rest is still copied.
    issues, kept = [], []
    for node in nodes:
        if not _standard_type(node.type()):
            issues.append('%s: HDA externo; solo se copian nodos incluidos con Houdini' % node.name())
        elif (node.children() and (node.type().definition() is None or not node.matchesCurrentDefinition())):
            issues.append('%s: tiene una red dentro, que no se copia. Entra y copia su contenido' % node.name())
        elif hasattr(node, 'isHardLocked') and node.isHardLocked():
            issues.append('%s: geometria bloqueada (lock), no se copia' % node.name())
        else:
            kept.append(node)
    if not kept:
        raise ValueError('No se pudo copiar ningun nodo:\n\n' + '\n'.join('- ' + i for i in issues[:20]))
    index = {n: i for i, n in enumerate(kept)}
    records = []
    for node in kept:
        record = {'name': node.name(), 'type': node.type().name(),
                  'position': list(node.position()), 'color': list(node.color().rgb()),
                  'comment': node.comment(), 'parms': [], 'flags': {}}
        if node.spareParms():
            try:
                record['templates'] = node.parmTemplateGroup().asDialogScript()
            except Exception as exc:
                issues.append('%s: parametros personalizados (%s)' % (node.name(), _short(exc)))
        for parm in node.parms():
            try:
                data = _describe_parm(parm)
            except Exception as exc:
                issues.append('%s.%s: %s' % (node.name(), parm.name(), _short(exc)))
                continue
            if data is not None:
                record['parms'].append(data)
        for getter in ('isBypassed', 'isDisplayFlagSet', 'isRenderFlagSet', 'isTemplateFlagSet'):
            if hasattr(node, getter):
                record['flags'][getter] = getattr(node, getter)()
        record['inputs'] = [[c.inputIndex(), index[c.inputNode()], c.outputIndex()]
                            for c in node.inputConnections() if c.inputNode() in index]
        records.append(record)
    raw = json.dumps({'format': 'rebuild-json-v1', 'fps': hou.fps(), 'nodes': records}, ensure_ascii=False).encode('utf-8')
    text = encode(raw, parent.childTypeCategory().name(), hou.applicationVersionString(), hou.licenseCategory().name())
    text = REBUILD_PREFIX + text[len(PREFIX):]
    hou.ui.copyTextToClipboard(text)
    _report('copiados', len(kept), len(nodes), issues, ' (%d caracteres)' % len(text))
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


def _unsafe_expression(text, language='Hscript'):
    """Only HScript expressions that cannot start a process or run Python are accepted."""
    import re
    return language != 'Hscript' or not isinstance(text, str) or re.search(UNSAFE_CALL, text) is not None


def _unsafe_string(text):
    import re
    return isinstance(text, str) and '`' in text and re.search(UNSAFE_CALL, text) is not None


def _review_templates(node_type, text, label, denied):
    """Spare parameters only: built-in templates always come from the destination type."""
    import hou
    if not isinstance(text, str):
        raise TypeError('templates')
    original = node_type.parmTemplateGroup()
    group = hou.ParmTemplateGroup()
    group.setToDialogScript(text)
    for template in tuple(_templates(group.entries())):
        known = original.find(template.name())
        folder = isinstance(template, hou.FolderParmTemplate)
        if known is not None and not folder:
            group.replace(template.name(), known)
            continue
        allowed = known.tags() if known is not None else {}
        unsafe = template.scriptCallback() != (known.scriptCallback() if known is not None else '')
        unsafe = unsafe or any(key.startswith('script_') and allowed.get(key) != value
                               for key, value in template.tags().items())
        if hasattr(template, 'itemGeneratorScript') and template.itemGeneratorScript():
            unsafe = True
        if hasattr(template, 'defaultExpression'):
            expressions, languages = template.defaultExpression(), template.defaultExpressionLanguage()
            if isinstance(expressions, str):
                expressions, languages = (expressions,), (languages,)
            for expression, language in zip(expressions, languages):
                if expression and _unsafe_expression(expression, language.name()):
                    unsafe = True
        if isinstance(template, hou.StringParmTemplate) and any(_unsafe_string(v) for v in template.defaultValue()):
            unsafe = True
        if unsafe:
            denied.append('%s: parametro personalizado %s con script' % (label, template.name()))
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


def _check_parm(p, original, spare):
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
    unsafe = any('expression' in key and _unsafe_expression(key['expression'], key.get('language', 'Hscript'))
                 for key in keys)
    if 'expression' in p and _unsafe_expression(p['expression'], p.get('language')):
        unsafe = True
    channel = p.get('channel_text')
    if channel is not None and (_channel_shape(channel) is None or re.search(UNSAFE_CALL, channel) or
                                re.search(r'language\s*=\s*(?!\s|hscript\b)', channel, re.IGNORECASE)):
        unsafe = True
    value = p.get('value')
    if _unsafe_string(value):
        unsafe = True
    if unsafe:
        raise ValueError('expresion Python o de sistema, no se admite')
    if isinstance(value, str) and value:
        template = original.find(p['name'])
        if template is None and spare is not None:
            template = spare.find(p['name'])
        tags = template.tags() if template is not None else {}
        return bool('editor' in tags or 'editorlang' in tags or re.search(CODE_PARM, p['name']))
    return False


def _review(records, category):
    """Check every record before the scene is touched. Whatever is unsafe, unknown on this
    machine or malformed is left out and reported; the rest is still pasted.
    Returns (plan, skipped, flagged): plan maps record index -> (spare group or None, parms)."""
    plan, skipped, flagged = {}, [], []
    for number, record in enumerate(records):
        try:
            _check_record(record, len(records))
        except ValueError as exc:
            skipped.append('Nodo %d: %s' % (number + 1, exc))
            continue
        label = '%s (%s)' % (record['name'], record['type'])
        node_type = category.nodeTypes().get(record['type'])
        if node_type is None or not _standard_type(node_type):
            skipped.append(label + ': el tipo no existe en este Houdini o es un HDA externo')
            continue
        original = node_type.parmTemplateGroup()
        if (node_type.nameComponents()[2] in DENIED_TYPES or
                any(t.tags().get('editorlang', '').lower() == 'python' for t in _templates(original.entries()))):
            skipped.append(label + ': tipo de nodo que ejecuta codigo, no se admite')
            continue
        spare = None
        if record.get('templates'):
            reasons = []
            try:
                spare = _review_templates(node_type, record['templates'], label, reasons)
            except Exception:
                reasons.append(label + ': parametros personalizados con formato no valido')
            if reasons:
                spare = None
                skipped.extend(reasons)
                skipped.append(label + ': se pega sin sus parametros personalizados')
            else:
                flagged.append(label + ': parametros personalizados')
        for getter in list(record['flags']):
            if getter not in FLAG_SETTERS or type(record['flags'][getter]) is not bool:
                skipped.append('%s: Valor no valido para flags (%s)' % (label, str(getter)[:40]))
                del record['flags'][getter]
        parms = []
        for p in record['parms']:
            where = '%s.%s' % (label, str(p.get('name') if isinstance(p, dict) else '?')[:60])
            try:
                if _check_parm(p, original, spare):
                    flagged.append(where + ': codigo')
            except (AttributeError, KeyError, TypeError, ValueError) as exc:
                skipped.append('%s: %s' % (where, _short(exc)))
                continue
            parms.append(p)
        plan[number] = (spare, parms)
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
    if data.get('format') != 'rebuild-json-v1' or not isinstance(data.get('nodes'), list):
        raise ValueError('Formato de reconstruccion no valido.')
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
            for number, (spare, parms) in plan.items():
                record = records[number]
                label = '%s (%s)' % (record['name'], record['type'])
                try:
                    node = parent.createNode(record['type'], node_name=record['name'],
                                             run_init_scripts=False, load_contents=True,
                                             exact_type_name=True)
                except Exception as exc:
                    issues.append('%s: no se pudo crear (%s)' % (label, _short(exc)))
                    continue
                created[number] = node
                if spare is not None:
                    try:
                        node.setParmTemplateGroup(spare)
                    except Exception as exc:
                        issues.append('%s: parametros personalizados no aplicados (%s)' % (label, _short(exc)))
                # Multiparm counts are applied before the generated parameters.
                for p in parms:
                    parm = node.parm(p['name'])
                    if parm is not None and parm.isMultiParmParent():
                        try:
                            parm.set(p.get('value', 0))
                        except Exception:
                            pass  # reported below, when the parameter itself is applied
                for p in parms:
                    try:
                        _apply_parm(node, p)
                    except Exception as exc:
                        issues.append('%s.%s: %s' % (label, p['name'], _short(exc)))
                try:
                    node.setPosition(record['position'])
                    node.setColor(hou.Color(record['color']))
                    node.setComment(record['comment'])
                except Exception as exc:
                    issues.append('%s: posicion, color o comentario (%s)' % (label, _short(exc)))
            # Resolve wires only after all nodes exist (handles name collisions).
            # Wires from a node that was left out are dropped; that node is already reported.
            for number, node in created.items():
                for input_index, source_index, output_index in records[number]['inputs']:
                    if source_index not in created:
                        continue
                    try:
                        node.setInput(input_index, created[source_index], output_index)
                    except Exception as exc:
                        issues.append('%s: entrada %d sin conectar (%s)' % (node.name(), input_index, _short(exc)))
            for number, node in created.items():
                for getter, value in records[number]['flags'].items():
                    try:
                        getattr(node, FLAG_SETTERS[getter])(value)
                    except Exception as exc:
                        issues.append('%s: flag %s (%s)' % (node.name(), getter, _short(exc)))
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


def _apply_parm(node, p):
    import hou
    parm = node.parm(p['name'])
    if parm is None:
        raise ValueError('no existe en este Houdini (version distinta?)')
    parm.lock(False)
    parm.deleteAllKeyframes()
    if 'channel_text' in p:
        _restore_channel(parm, p['channel_text'])
    elif 'keyframes' in p:
        parm.setKeyframes([_restore_key(key) for key in p['keyframes']])
        for before, extrapolation in zip((True, False), p['extrapolation']):
            parm.setKeyframeExtrapolation(before, _enum('parmExtrapolate', extrapolation))
    elif 'expression' in p:
        if _unsafe_expression(p['expression'], p.get('language')):
            raise ValueError('Expresion Python o de sistema no permitida.')
        parm.setExpression(p['expression'], language=_enum('exprLanguage', p.get('language')))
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
