"""Round trip of every standard node type: create it, Copy Nodes, Paste Nodes, compare.

Run with hython in an isolated session (never in a working scene):
    /path/to/houdini/bin/hython test_roundtrip.py [--verbose] [--min 0.97]

A node passes when the copy and the paste report nothing left out and every copied
parameter and every node inside it matches the original. Types refused on purpose
(code-running nodes, TOP nodes) count as expected. Exits with an error when the pass
rate falls below --min.
"""
import collections
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import parsec_nodes as bridge
import hou


class UI:
    text = ''
    def copyTextToClipboard(self, text): self.text = text
    def getTextFromClipboard(self): return self.text
    def setStatusMessage(self, text, **kwargs): pass
    def displayMessage(self, text, **kwargs): return 1  # "Pegar" on the code confirmation


class Pane:
    def __init__(self, parent): self.parent = parent
    def pwd(self): return self.parent
    def visibleBounds(self): return hou.BoundingRect(-5, -5, 5, 5)


reports = []
bridge._report = lambda verb, done, total, issues, note='': reports.append((verb, list(issues)))
original_ui = getattr(hou, 'ui', None)
hou.ui = UI()


def containers():
    """(label, source network, target network) for each context checked."""
    obj = hou.node('/obj')
    def geo(name):
        node = obj.createNode('geo', name)
        node.deleteItems(node.children())
        return node
    def vop(name):
        node = geo(name).createNode('attribvop')
        node.deleteItems(node.children())
        return node
    yield 'SOP', geo('rt_sop_src'), geo('rt_sop_dst')
    yield 'OBJ', obj.createNode('subnet', 'rt_obj_src'), obj.createNode('subnet', 'rt_obj_dst')
    yield 'VOP', vop('rt_vop_src'), vop('rt_vop_dst')
    yield 'DOP', obj.createNode('dopnet', 'rt_dop_src'), obj.createNode('dopnet', 'rt_dop_dst')
    yield 'LOP', hou.node('/stage').createNode('subnet', 'rt_lop_src'), hou.node('/stage').createNode('subnet', 'rt_lop_dst')
    yield 'CHOP', hou.node('/ch').createNode('ch', 'rt_chop_src'), hou.node('/ch').createNode('ch', 'rt_chop_dst')
    yield 'COP', hou.node('/img').createNode('copnet', 'rt_cop_src'), hou.node('/img').createNode('copnet', 'rt_cop_dst')
    yield 'ROP', hou.node('/out').createNode('subnet', 'rt_rop_src'), hou.node('/out').createNode('subnet', 'rt_rop_dst')


def same(a, b):
    if isinstance(a, float) or isinstance(b, float):
        return abs(a - b) <= 1e-6 * max(1.0, abs(a))
    return a == b


def compare(src, dst, path=''):
    """Differences between two nodes and, recursively, the networks inside them."""
    problems = []
    for parm in src.parms():
        try:
            if bridge._describe_parm(parm) is None:
                continue
        except Exception:
            continue  # already reported by the copy
        twin = dst.parm(parm.name())
        where = path + parm.name()
        if twin is None:
            problems.append('%s: falta' % where)
        elif parm.keyframes():
            if [k.expression() if k.isExpressionSet() else None for k in parm.keyframes()] != \
               [k.expression() if k.isExpressionSet() else None for k in twin.keyframes()]:
                problems.append('%s: claves distintas' % where)
        elif isinstance(parm.parmTemplate(), hou.RampParmTemplate):
            ra, rb = parm.evalAsRamp(), twin.evalAsRamp()
            if list(ra.keys()) != list(rb.keys()) or list(ra.values()) != list(rb.values()):
                problems.append('%s: rampa distinta' % where)
        elif isinstance(parm.parmTemplate(), hou.StringParmTemplate):
            if parm.unexpandedString() != twin.unexpandedString():
                problems.append('%s: %r != %r' % (where, parm.unexpandedString()[:40], twin.unexpandedString()[:40]))
        else:
            try:
                if not same(parm.eval(), twin.eval()):
                    problems.append('%s: %r != %r' % (where, parm.eval(), twin.eval()))
            except hou.OperationFailed:
                pass
    if bridge._own_contents(src):
        mine = {c.name(): c for c in src.children()}
        theirs = {c.name(): c for c in dst.children()}
        if set(mine) != set(theirs):
            problems.append('%scontenido: %s' % (path, sorted(set(mine) ^ set(theirs))[:6]))
        for name in set(mine) & set(theirs):
            a, b = mine[name], theirs[name]
            if [(c.inputIndex(), c.inputItem().name(), c.outputIndex()) for c in a.inputConnections()] != \
               [(c.inputIndex(), c.inputItem().name(), c.outputIndex()) for c in b.inputConnections()]:
                problems.append('%s%s: conexiones distintas' % (path, name))
            problems += compare(a, b, '%s%s/' % (path, name))
    return problems


def roundtrip(label, src_net, dst_net, type_name):
    try:
        node = src_net.createNode(type_name, exact_type_name=True)
    except Exception:
        return None, 'no se crea en origen'
    try:
        node.setSelected(True, clear_all_selected=True)
        del reports[:]
        bridge._network = lambda kwargs: Pane(dst_net)
        try:
            bridge.copy_rebuild()
        except ValueError as exc:
            return 'copy', bridge._short(exc)
        if reports[-1][1]:
            return 'copy', '; '.join(reports[-1][1][:3])
        try:
            pasted = bridge.paste_rebuild()
        except ValueError as exc:
            return 'paste', bridge._short(exc)
        if reports[-1][1]:
            if all('nodo TOP' in issue for issue in reports[-1][1]):
                return 'refused', ''  # a TOP scheduler inside: refused on purpose
            return 'paste', '; '.join(reports[-1][1][:3])
        problems = compare(node, pasted[0])
        for item in pasted:
            item.destroy()
        return ('diff', '; '.join(problems[:3])) if problems else ('ok', '')
    except Exception as exc:
        return 'error', '%s: %s' % (exc.__class__.__name__, bridge._short(exc))
    finally:
        try:
            node.destroy()
        except hou.ObjectWasDeleted:
            pass
        for item in dst_net.children():
            item.destroy()


def expected_refusal(node_type):
    try:
        return bridge._denied_type(node_type, node_type.parmTemplateGroup()) is not None
    except Exception:
        return False


def editable_roundtrip(src_net, dst_net, type_name):
    """Plant a null in every editable network of a locked HDA (inside a Solver SOP, the
    forces of Pyro/FLIP/Vellum/RBD, SOP Create...), copy, paste and look for each one."""
    try:
        node = src_net.createNode(type_name, exact_type_name=True)
    except Exception:
        return None, 'no se crea en origen'
    try:
        planted = []
        for path in bridge._editable_paths(node.type()):
            target = bridge._editable_target(node, path)
            if target is None or target.childTypeCategory() is None:
                continue
            if 'null' not in target.childTypeCategory().nodeTypes():
                continue
            try:
                target.createNode('null', 'RT_EDIT')
                planted.append(path)
            except hou.Error:
                continue
        if not planted:
            return None, 'ninguna zona editable admite un null'
        node.setSelected(True, clear_all_selected=True)
        bridge._network = lambda kwargs: Pane(dst_net)
        bridge.copy_rebuild()
        pasted = bridge.paste_rebuild()[0]
        missing = [path for path in planted
                   if bridge._editable_target(pasted, path) is None
                   or bridge._editable_target(pasted, path).node('RT_EDIT') is None]
        return ('ok', '') if not missing else ('lost', 'falta dentro de: ' + ', '.join(missing))
    except Exception as exc:
        return 'error', '%s: %s' % (exc.__class__.__name__, bridge._short(exc))
    finally:
        try:
            node.destroy()
        except hou.ObjectWasDeleted:
            pass
        for item in dst_net.children():
            item.destroy()


def main():
    verbose = '--verbose' in sys.argv
    minimum = float(sys.argv[sys.argv.index('--min') + 1]) if '--min' in sys.argv else 0.0
    totals = collections.Counter()
    editable_totals = collections.Counter()
    failures = collections.defaultdict(list)
    for label, src, dst in containers():
        category = src.childTypeCategory()
        counts = collections.Counter()
        for name, node_type in sorted(category.nodeTypes().items()):
            if node_type.hidden() or node_type.deprecated() or not bridge._standard_type(node_type):
                continue
            if expected_refusal(node_type):
                counts['refused'] += 1
                continue
            outcome = roundtrip(label, src, dst, name)
            if outcome[0] is None:
                counts['skipped'] += 1
                continue
            counts[outcome[0]] += 1
            if outcome[0] not in ('ok', 'refused'):
                failures[label].append((name, outcome[0], outcome[1]))
        tested = sum(v for k, v in counts.items() if k not in ('skipped', 'refused'))
        print('%-5s %4d probados, %4d ok (%.1f%%), rechazados a proposito %d, sin crear %d  %s' % (
            label, tested, counts['ok'], 100.0 * counts['ok'] / max(tested, 1),
            counts['refused'], counts['skipped'],
            dict((k, v) for k, v in counts.items() if k not in ('ok', 'skipped', 'refused'))))
        totals.update(counts)
        # Locked HDAs with editable networks: what the user puts inside must travel too.
        edit = collections.Counter()
        for name, node_type in sorted(category.nodeTypes().items()):
            if (node_type.hidden() or node_type.deprecated() or not bridge._standard_type(node_type)
                    or not bridge._editable_paths(node_type) or expected_refusal(node_type)):
                continue
            outcome = editable_roundtrip(src, dst, name)
            if outcome[0] is None:
                edit['skipped'] += 1
                continue
            edit[outcome[0]] += 1
            if outcome[0] != 'ok':
                failures[label].append((name + ' [zona editable]', outcome[0], outcome[1]))
        if edit:
            print('%-5s %4d HDAs con zonas editables: %d ok, %d sin null posible  %s' % (
                label, sum(v for k, v in edit.items() if k != 'skipped'), edit['ok'], edit['skipped'],
                dict((k, v) for k, v in edit.items() if k not in ('ok', 'skipped'))))
        editable_totals.update(edit)
    for label, items in failures.items():
        for name, kind, why in (items if verbose else items[:15]):
            print('  %s %-40s %-5s %s' % (label, name, kind, why[:200]))
        if not verbose and len(items) > 15:
            print('  %s ... %d mas (--verbose)' % (label, len(items) - 15))
    tested = sum(v for k, v in totals.items() if k not in ('skipped', 'refused'))
    rate = totals['ok'] / max(tested, 1)
    print('TOTAL %d probados, %d ok (%.1f%%)' % (tested, totals['ok'], 100 * rate))
    edit_tested = sum(v for k, v in editable_totals.items() if k != 'skipped')
    print('ZONAS EDITABLES %d probadas, %d ok' % (edit_tested, editable_totals['ok']))
    if rate < minimum:
        raise SystemExit('FAIL: %.1f%% < %.1f%%' % (100 * rate, 100 * minimum))
    if editable_totals['ok'] != edit_tested:
        raise SystemExit('FAIL: %d HDAs pierden lo que hay en sus zonas editables' % (edit_tested - editable_totals['ok']))
    print('PASS: round trip of every standard node type')


try:
    main()
finally:
    hou.ui = original_ui
